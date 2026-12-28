#!/usr/bin/env python3
"""Self-check for kip.py (config layers, doctor, install): python3 test_kip.py"""
import ast
import json
import os
import plistlib
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import contextmanager, suppress
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RULES = ROOT / "rules" / "user-rules.md"
RECEIPT = ROOT / "skills" / "verification" / "kip-receipts" / "receipt.py"
RECEIPT_Q = shlex.quote(str(RECEIPT))  # as kip.py writes it into hook commands (quoted on Windows)
# the interpreter install writes into hooks: python3, or on Windows the python.exe running this (see kip.python)
PY = Path(sys.executable).with_name("python.exe").as_posix() if os.name == "nt" else "python3"
GLOSSARY = ROOT / "docs" / "glossary.md"
FAKE_CODEX = """
import json, os, sys
from pathlib import Path
path = Path.home() / ".codex" / "hooks.json"
for line in sys.stdin:  # Codex's app server, as far as doctor asks it: hooks/list over ~/.codex/hooks.json
    m = json.loads(line)
    if m.get("method") == "hooks/list":
        hooks = [{"command": h["command"], "sourcePath": str(path), "trustStatus": os.environ.get("FAKE_TRUST", "untrusted")}
                 for groups in json.loads(path.read_text(encoding="utf-8"))["hooks"].values() for g in groups for h in g["hooks"]]
        print(json.dumps({"id": m["id"], "result": {"data": [{"hooks": hooks}]}}), flush=True)
"""


@contextmanager
def connect(db):
    """sqlite3's own with commits but leaves the file open, which Windows won't let the temp dir's cleanup delete."""
    con = sqlite3.connect(db)
    try:
        with con:
            yield con
    finally:
        con.close()


def glossary_terms():
    """Every term defined in code that docs/glossary.md must name, as the text it must contain."""
    def choices(script, *args):  # argparse's "{a,b,c}" usage line, so the CLI itself is the source
        r = subprocess.run([sys.executable, str(script), *args, "--help"], capture_output=True, encoding="utf-8")
        m = re.search(r"\{([\w,-]+)\}", r.stdout)
        assert m, f"{script.name} --help: exit {r.returncode}\n{r.stdout}{r.stderr}"
        return m.group(1).split(",")

    tree = ast.parse(RECEIPT.read_text(encoding="utf-8"))
    stages = next(ast.literal_eval(n.value) for n in tree.body
                  if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "STAGES")
    verdicts = set()
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("verdict", "waiting", "rerun_note")):
        for r in (n for n in ast.walk(fn) if isinstance(n, ast.Return)):
            head = r.value.values[0] if isinstance(r.value, ast.JoinedStr) else r.value
            if isinstance(head, ast.Constant) and isinstance(head.value, str):
                verdicts.add(re.split(r"[:;]", head.value.split(" ", 1)[-1])[0].strip())
    defaults = json.loads((ROOT / "defaults.json").read_text(encoding="utf-8"))
    return ([f"`receipt.py {c}" for c in choices(RECEIPT)] + [f"`kip.py {c}" for c in choices(ROOT / "kip.py")] +
            [f"`{m}`" for m in choices(RECEIPT, "check")] + [f"**{s}**" for s in stages] +
            [f"**{v}**" for v in verdicts if v] + [f"`{k}`" for k in defaults] +
            [f"`workflow.{k}`" for k in defaults["workflow"]])


def check_glossary():
    text = GLOSSARY.read_text(encoding="utf-8")
    missing = [t for t in glossary_terms() if t not in text]
    assert not missing, f"docs/glossary.md is missing: {missing}"
    broken = [l for l in re.findall(r"\]\(([^)#:]+)[)#]", text) if not (GLOSSARY.parent / l).exists()]
    assert not broken, f"docs/glossary.md links to missing files: {broken}"


def check_submodule_worktree():
    """worktree new in a submodule lands under the submodule's checkout, not its git dir in .git/modules."""
    with tempfile.TemporaryDirectory() as tmp:
        lib, sup = Path(tmp, "lib"), Path(tmp, "super")
        env = {**os.environ, "HOME": tmp, "USERPROFILE": tmp, "KIP_HOME": str(Path(tmp, ".kip")), "GIT_AUTHOR_NAME": "t",
               "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        for cwd, cmd in ((lib, ["init", "-q"]), (lib, ["commit", "-q", "--allow-empty", "-m", "lib"]),
                         (sup, ["init", "-q"]),
                         (sup, ["-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "lib"])):
            cwd.mkdir(exist_ok=True)
            subprocess.run(["git", *cmd], cwd=cwd, env=env, check=True, capture_output=True)
        r = subprocess.run([sys.executable, str(ROOT / "kip.py"), "worktree", "new", "probe"], cwd=sup / "lib", env=env,
                           capture_output=True, encoding="utf-8")
        assert Path(r.stdout.strip()) == (sup / "lib").resolve() / ".kip" / "worktrees" / "probe", r


FAKE_CARGO = """
import sys
from pathlib import Path
with open(Path(__file__).with_name("calls"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
if Path(__file__).with_name("fail").exists():
    sys.exit("error: linking with `cc` failed")
target = Path(sys.argv[sys.argv.index("--target-dir") + 1]) / "release"
target.mkdir(parents=True, exist_ok=True)
(target / "kip-app").write_text("binary")
(target / "kip-app.exe").write_text("binary")
for arch in ("x64", "arm64", "x86"):  # what webview2-com-sys leaves in a GNU build
    dll = target / "build" / "webview2-com-sys-0" / "out" / arch / "WebView2Loader.dll"
    dll.parent.mkdir(parents=True, exist_ok=True)
    dll.write_text(arch)
"""
FAKE_SHELL = r"""
import os, sys, winreg
from pathlib import Path
try:  # the old pythonw shell's --quit, recording whether install had switched the Run key yet
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
        run = winreg.QueryValueEx(k, os.environ["KIP_APP_RUN_VALUE"])[0]
except FileNotFoundError:
    run = None
Path(os.environ["USERPROFILE"], "quit").write_text(repr((sys.argv[1:], run)))
"""


def check_app():
    """kip-app: install builds it with cargo into a target dir outside the dashboard copy, skips cargo when app/ is
    unchanged, and points a login entry at the built binary; without cargo, or when the build fails, install still
    succeeds and says why. On Windows the login entry is the HKCU Run key, set after quitting the old pythonw shell,
    with WebView2Loader.dll beside the exe. Uninstall removes it."""
    with tempfile.TemporaryDirectory() as tmp:
        bin_, empty, home = Path(tmp, "bin"), Path(tmp, "empty"), Path(tmp, "home")
        bin_.mkdir()
        empty.mkdir()
        (bin_ / "fake_cargo.py").write_text(FAKE_CARGO, encoding="utf-8")
        if os.name == "nt":
            (bin_ / "cargo.cmd").write_text(f'@"{sys.executable}" "{bin_ / "fake_cargo.py"}" %*\n', encoding="utf-8")
        else:
            (bin_ / "cargo").write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} "
                                        f"{shlex.quote(str(bin_ / 'fake_cargo.py'))} \"$@\"\n")
            (bin_ / "cargo").chmod(0o755)
        env = {k: v for k, v in os.environ.items() if k not in ("KIP_HOME", "KIP_APP", "KIP_RECEIPTS_DIR")}
        env.update(HOME=str(home), USERPROFILE=str(home), PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}",
                   KIP_DASHBOARD="0", KIP_GIT_HOOKS="0", KIP_INSTALL_FROM_WORKTREE="1",
                   KIP_APP_RUN_VALUE=f"KipTest{os.getpid()}")  # never the real Run value
        calls = lambda: len((bin_ / "calls").read_text().splitlines()) if (bin_ / "calls").exists() else 0
        binary = home / ".kip" / "app-target" / "release" / "kip-app"
        bundle = home / ".kip" / "app-target" / "Kip.app"
        def launched(plat):
            return bundle / "Contents" / "MacOS" / "kip-app" if plat == "darwin" else binary

        def py(*code, **extra):  # kip.py's functions for a given platform, in a child with this HOME
            r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); import kip; "
                                + "; ".join(code)], env={**env, **extra}, capture_output=True, encoding="utf-8")
            assert r.returncode == 0, f"{code}: exit {r.returncode}\n{r.stdout}{r.stderr}"
            return r.stdout

        # A copy over files rmtree couldn't remove (Windows keeps files in use) still succeeds.
        py("kip.shutil.rmtree = lambda *a, **k: None", "kip.copy_dashboard()", "kip.copy_dashboard()")
        shutil.rmtree(home / ".kip")
        for plat, entry in (("linux", home / ".config" / "autostart" / "kip-app.desktop"),
                            ("darwin", home / "Library" / "LaunchAgents" / "com.kip.app.plist")):
            out = py(f"kip.install_app({plat!r})")
            exe = launched(plat)
            assert f"built {exe}" in out and calls() == 1 and "--target-dir" in (bin_ / "calls").read_text(), out
            text = entry.read_text(encoding="utf-8")
            assert str(exe) in text and str(ROOT) not in text, text
            assert ("RunAtLoad" if plat == "darwin" else "Type=Application") in text, text
            if plat == "darwin":
                plist = plistlib.loads((bundle / "Contents" / "Info.plist").read_bytes())
                assert plist["CFBundleName"] == "Kip" and plist["CFBundleIconFile"] == "Kip", plist
                icon = bundle / "Contents" / "Resources" / "Kip.icns"
                assert icon.read_bytes() == (ROOT / "app" / "macos" / "Kip.icns").read_bytes()
                link = home / "Applications" / "Kip.app"
                assert link.is_symlink() and os.path.samefile(link, bundle), link  # Windows' readlink adds a \\?\ prefix
            out = py("kip.copy_dashboard()", f"kip.install_app({plat!r})")  # the copy every install makes
            assert f"up to date: {exe}" in out and calls() == 1 and exe.exists(), out
            assert f"removed {entry}" in py(f"kip.uninstall_app({plat!r})")
            assert not entry.exists() and not binary.parent.parent.exists()
            if plat == "darwin":
                assert not (home / "Applications" / "Kip.app").exists()
            (bin_ / "fail").touch()
            out = py(f"kip.install_app({plat!r})")
            assert "skipped: cargo build failed (error: linking with `cc` failed) (KIP_APP=0 stops trying)" in out, out
            assert not entry.exists() and calls() == 2, out
            (bin_ / "fail").unlink()
            out = py(f"kip.install_app({plat!r})", PATH=str(empty))
            assert "skipped: cargo not found; install Rust" in out and not entry.exists(), out
            broken = empty / ("cargo.exe" if os.name == "nt" else "cargo")  # on PATH, but won't run
            broken.write_text("#!/nonexistent/sh\n")
            broken.chmod(0o755)
            out = py(f"kip.install_app({plat!r})", PATH=str(empty))
            assert "skipped: cargo build failed (" in out and not entry.exists(), out
            broken.unlink()
            assert py(f"kip.install_app({plat!r})", KIP_APP="0") == "" and calls() == 2
            (bin_ / "calls").unlink()
            shutil.rmtree(home / ".kip", ignore_errors=True)

        # macOS and Linux: an out-of-date binary is quit and started again. The fake cargo then replaces the
        # script with a non-executable, so the start fails and says so.
        if os.name != "nt":  # no shebangs there
            mac = launched("darwin")
            mac.parent.mkdir(parents=True)
            mac.write_text("#!/bin/sh\nexit 0\n")
            mac.chmod(0o755)
            (binary.parent.parent / "kip-app.stamp").write_text("old")
            out = py("kip.install_app('darwin')")
            assert "quit the running kip-app" in out and "not started again" in out, out
            shutil.rmtree(home / ".kip", ignore_errors=True)

            # The bare binary the bundle replaces is quit too, or the upgrade leaves it holding the lock.
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\nexit 0\n")
            binary.chmod(0o755)
            (binary.parent.parent / "kip-app.stamp").write_text("old")
            out = py("kip.install_app('darwin')")
            assert "quit the running kip-app" in out and "not started again" in out, out
            shutil.rmtree(home / ".kip", ignore_errors=True)

        # The whole install on this OS: the login entry points into ~/.kip, and uninstall takes it out.
        def kip(*args):
            r = subprocess.run([sys.executable, str(ROOT / "kip.py"), *args], cwd=tmp, env=env, capture_output=True,
                               encoding="utf-8")
            assert r.returncode == 0, f"{args}: exit {r.returncode}\n{r.stdout}{r.stderr}"
            return r.stdout

        doctor = lambda: kip("doctor").split("kip-app\n")[1].splitlines()[0]
        if os.name == "nt":
            import winreg
            run = env["KIP_APP_RUN_VALUE"]

            def value():
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                        return winreg.QueryValueEx(k, run)[0]
                except FileNotFoundError:
                    return None

            try:
                exe, shell = binary.with_name("kip-app.exe"), home / ".kip" / "dashboard" / "app" / "windows"
                shell.mkdir(parents=True)
                (shell / "kip_app.pyw").write_text(FAKE_SHELL, encoding="utf-8")
                out = kip("install", "--host", "claude-code")
                assert f"built {exe}" in out and calls() == 1, out
                assert f"starts at login: HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run\\{run}" in out, out
                assert value() == subprocess.list2cmdline([str(exe)]) and str(ROOT) not in value(), value()
                arch = {"AMD64": "x64", "ARM64": "arm64"}.get(os.environ.get("PROCESSOR_ARCHITECTURE"), "x86")
                assert (exe.parent / "WebView2Loader.dll").read_text() == arch
                assert (home / "quit").read_text() == repr((["--quit"], None)), (home / "quit").read_text()
                assert not shell.exists() and "quit the pythonw shell" in out, out
                assert "started again" in out and "quit the running kip-app" not in out, out  # the fake exe won't run
                assert f"up to date: {exe}" in kip("install", "--host", "claude-code") and calls() == 1
                assert doctor() == "  starts at login", doctor()
                assert "removed HKCU" in kip("uninstall", "--host", "claude-code") and value() is None
                assert not binary.parent.parent.exists()
                out = py("kip.install_app('win32')", PATH=str(empty))
                assert "skipped: cargo not found; install Rust" in out and value() is None, out
                (bin_ / "fail").touch()
                out = kip("install", "--host", "claude-code")
                assert "skipped: cargo build failed (error: linking with `cc` failed)" in out and value() is None, out
            finally:  # an interrupted run still leaves no KipTest value behind
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k, \
                        suppress(FileNotFoundError):
                    winreg.DeleteValue(k, run)
        else:
            entry = home / ("Library/LaunchAgents/com.kip.app.plist" if sys.platform == "darwin"
                            else ".config/autostart/kip-app.desktop")
            out = kip("install", "--host", "claude-code")
            exe = launched(sys.platform)
            assert f"starts at login: {entry}" in out and str(exe) in entry.read_text(encoding="utf-8"), out
            if sys.platform == "darwin":
                link = home / "Applications" / "Kip.app"
                assert link.is_symlink() and os.readlink(link) == str(bundle)
            assert doctor() == "  starts at login", doctor()
            assert f"removed {entry}" in kip("uninstall", "--host", "claude-code") and not binary.exists()
            assert not entry.exists()
            (bin_ / "fail").touch()
            assert "skipped: cargo build failed" in kip("install", "--host", "claude-code") and not entry.exists()
        assert doctor() == "  not set to start at login (run install)", doctor()


def check_refresh():
    """A dashboard that answers with no version is stale. refresh copies and restarts once per difference."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"mood": "waiting", "active": 0, "approval": [], "blocked": []}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp, "home")
        code = (
            "import kip\n"
            "kip.KIP_HOME.mkdir(parents=True)\n"
            "kip.install_service = lambda: open(kip.KIP_HOME / 'did', 'a').write('x')\n"
            "assert kip.dashboard_stale()\n"
            "assert kip.refresh_dashboard() is True\n"
            "assert kip.refresh_dashboard() is False\n"
            "assert (kip.KIP_HOME / 'did').read_text() == 'x'\n"
            "kip.served_version = lambda: kip.page_version()\n"
            "for rel in ('skills/verification/kip-receipts/receipt.py', 'skills/verification/kip-receipts/dashboard.html'):\n"
            "    dst = kip.APP / rel\n"
            "    dst.parent.mkdir(parents=True, exist_ok=True)\n"
            "    dst.write_bytes((kip.ROOT / rel).read_bytes())\n"
            "assert not kip.dashboard_stale()\n"
            "assert kip.refresh_dashboard() is False\n"
            "print('ok')\n"
        )
        r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); exec({code!r})"],
                           env={**os.environ, "HOME": str(home), "USERPROFILE": str(home), "KIP_HOME": str(home / ".kip"),
                                "KIP_DASHBOARD_PORT": str(port), "KIP_DASHBOARD": "0"},
                           capture_output=True, encoding="utf-8")
        httpd.shutdown()
        assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr


def main():
    check_glossary()
    check_refresh()
    check_submodule_worktree()
    check_app()
    with tempfile.TemporaryDirectory() as tmp:
        home, repo = Path(tmp, "home"), Path(tmp, "repo")
        (home / ".claude").mkdir(parents=True)
        (repo / ".kip").mkdir(parents=True)
        env = {k: v for k, v in os.environ.items() if k not in ("KIP_HOME", "LINEAR_API_KEY", "KIP_RECEIPTS_DIR")}
        env["HOME"] = env["USERPROFILE"] = str(home)  # USERPROFILE: Path.home() on Windows
        env["KIP_DASHBOARD"] = "0"  # never load a real login service from a test
        env["KIP_GIT_HOOKS"] = "0"  # nor touch this checkout's git hooks
        env["KIP_APP"], env["KIP_APP_RUN_VALUE"] = "0", f"KipTest{os.getpid()}"  # nor build kip-app or set the real Run key
        env["KIP_INSTALL_FROM_WORKTREE"] = "1"  # this checkout may itself be a linked worktree

        def kip(*args, ok=True, **extra):
            r = subprocess.run([sys.executable, str(ROOT / "kip.py"), *args], cwd=repo, env={**env, **extra},
                               capture_output=True, encoding="utf-8")
            assert (r.returncode == 0) == ok, f"{args}: exit {r.returncode}\n{r.stdout}{r.stderr}"
            return (r.stdout + r.stderr).strip()

        def write(path, cfg):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(cfg), encoding="utf-8")

        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)

        # Layers: project beats user beats defaults; null deletes; doc paths resolve from their own file.
        write(home / ".kip" / "config.json", {"destinations": {"linear": {"env": {"LINEAR_API_KEY": "MY_LINEAR"}}},
                                              "default_destination": "linear"})
        write(repo / ".kip" / "config.json", {"default_destination": "local", "destinations": {"jira": None},
                                              "evidence": {"api": {"doc": "api.md"}}})
        cfg = json.loads(kip("config"))
        assert cfg["default_destination"] == "local" and "jira" not in cfg["destinations"], cfg
        assert cfg["destinations"]["linear"]["env"] == {"LINEAR_API_KEY": "MY_LINEAR"}, cfg
        assert cfg["evidence"]["api"]["doc"] == str((repo / ".kip" / "api.md").resolve()), cfg
        assert cfg["evidence"]["generic"]["doc"].startswith(str(ROOT)), cfg
        # A layer still naming Cursor's old host key lands on grok-build; null still removes it.
        write(repo / ".kip" / "config.json", {"hosts": {"cursor": {"skills": "~/elsewhere"}}})
        hosts = json.loads(kip("config"))["hosts"]
        assert "cursor" not in hosts and hosts["grok-build"]["skills"] == "~/elsewhere", hosts
        assert hosts["grok-build"]["project_skills"] == ".cursor/skills", hosts
        write(repo / ".kip" / "config.json", {"hosts": {"cursor": None}})
        assert "grok-build" not in json.loads(kip("config"))["hosts"]

        # Your config's repos.<name> applies in that repository only, worktrees included, after your layer and
        # before the repo's own; its docs resolve from your config's folder.
        write(home / ".kip" / "config.json", {"default_destination": "linear", "repos": {
            "repo": {"workflow": {"stages": ["tidy", "review", "house"]}, "default_destination": "jira",
                     "evidence": {"house": {"doc": "repos/repo/house.md"}}},
            "other": {"workflow": {"stages": []}}}})
        write(repo / ".kip" / "config.json", {"default_destination": "local"})
        cfg = json.loads(kip("config"))
        assert cfg["workflow"]["stages"] == ["tidy", "review", "house"] and cfg["default_destination"] == "local", cfg
        assert cfg["evidence"]["house"]["doc"] == str((home / ".kip" / "repos" / "repo" / "house.md").resolve()), cfg
        (repo / ".kip" / "config.json").unlink()
        assert json.loads(kip("config"))["default_destination"] == "jira"
        g = ["-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", *g, "commit", "-q", "--allow-empty", "-m", "init"], cwd=repo, check=True)
        subprocess.run(["git", "worktree", "add", "-q", str(Path(tmp, "repo-wt"))], cwd=repo, check=True)
        r = subprocess.run([sys.executable, str(ROOT / "kip.py"), "config"], cwd=Path(tmp, "repo-wt"), env=env,
                           capture_output=True, encoding="utf-8", check=True)
        assert json.loads(r.stdout)["workflow"]["stages"] == ["tidy", "review", "house"], r.stdout
        subprocess.run(["git", "worktree", "remove", "--force", str(Path(tmp, "repo-wt"))], cwd=repo, check=True)
        for bad, msg in [({"repos": {"repo": {"repos": {}}}}, "can't sit in a repo's config or inside another repos"),
                         ({"repos": {"repo": "tidy"}}, "repos must map a repository's folder name to a config layer"),
                         ({"repos": {"repo": {"stages": []}}}, "unknown surface kind stages")]:
            write(home / ".kip" / "config.json", bad)
            assert msg in kip("config", ok=False), msg
        write(home / ".kip" / "config.json", {"destinations": {"linear": {"env": {"LINEAR_API_KEY": "MY_LINEAR"}}},
                                              "default_destination": "linear"})
        write(repo / ".kip" / "config.json", {"repos": {"repo": {}}})
        assert "can't sit in a repo's config" in kip("config", ok=False)

        # Doctor: missing names the aliased env var; MCP/tool surfaces are never "ready" from a script.
        write(repo / ".kip" / "config.json", {"connectors": {"linear-mcp": {"kind": "mcp"}},
                                              "destinations": {"tracker": {"via": "linear-mcp"}}})
        doc = kip("doctor")
        assert "linear         missing MY_LINEAR" in doc, doc
        assert "ready" in kip("doctor", MY_LINEAR="x").split("linear ")[1].splitlines()[0]
        assert "tracker        agent-confirm via linear-mcp (mcp)" in doc, doc
        assert "linear-mcp     agent-confirm (mcp)" in doc, doc
        assert "browser        agent-confirm via browser (tool) → falls back to generic" in doc, doc

        # Validation fails loudly and names what's valid.
        for bad, msg in [({"surfaces": {}}, "unknown surface kind surfaces; valid: hosts, connectors, evidence"),
                         ({"destinations": {"x": {"via": "nope"}}}, "via nope isn't a connector"),
                         ({"connectors": {"x": {"kind": "magic"}}}, "kind must be one of mcp, tool"),
                         ({"destinations": {"x": {"settings": {"X_TOKEN": "s"}}}}, "X_TOKEN looks secret"),
                         ({"evidence": {"x": {"fallback": "nope"}}}, "fallback nope isn't an evidence surface"),
                         ({"default_destination": "nope"}, "default_destination nope isn't a destination"),
                         ({"workflow": {"stages": "tidy"}}, "workflow.stages must be a list"),
                         ({"workflow": {"checks": ["make test"]}}, "workflow.checks must map check names"),
                         ({"workflow": {"checks": {"tests": ""}}}, "workflow.checks.tests must be a command"),
                         ({"workflow": {"worktrees": "always"}}, "workflow.worktrees must be off, nudge or required"),
                         ({"workflow": {"split": {"policy": "always"}}}, "workflow.split must have a policy"),
                         ({"workflow": {"split": {"depth": 0}}}, "workflow.split must have a policy"),
                         ({"workflow": {"worktree": "kip"}}, "workflow.worktree must be an object"),
                         ({"dashboard": {"conversation": "no"}}, "dashboard.conversation must be true or false"),
                         ({"setup": {"x": {"about": "a"}}}, "setup.x needs about, run, and requires")]:
            write(repo / ".kip" / "config.json", bad)
            assert msg in kip("doctor", ok=False), msg
        (repo / ".kip" / "config.json").unlink()

        # worktree new: a linked worktree at .kip/worktrees/NAME on kip/NAME that the main checkout doesn't list as
        # untracked, with the gitignored files .worktreeinclude names (and no others), set up by its own config,
        # and with --parent its unit's receipts run started there.
        proj, store = Path(tmp, "proj"), {"KIP_RECEIPTS_DIR": str(Path(tmp, "store"))}
        proj.mkdir()
        (proj / ".gitignore").write_text(".env\nsecret.txt\n.kip/config.json\n", encoding="utf-8")
        (proj / ".worktreeinclude").write_text(".env\n.kip/config.json\nnot-ignored.txt\n", encoding="utf-8")
        (proj / "app.txt").write_text("app\n", encoding="utf-8")
        g = ["-c", "user.name=t", "-c", "user.email=t@t"]
        for cmd in (["init", "-q"], ["add", "."], [*g, "commit", "-qm", "proj"]):
            subprocess.run(["git", *cmd], cwd=proj, check=True, capture_output=True)
        (proj / ".env").write_text("TOKEN=dev\n", encoding="utf-8")
        (proj / "secret.txt").write_text("not named\n", encoding="utf-8")
        (proj / "not-ignored.txt").write_text("untracked but not ignored\n", encoding="utf-8")
        write(proj / ".kip" / "config.json", {"workflow": {"stages": [], "worktree": {"setup": "touch setup-ran"}}})

        def kip_in(cwd, *args, ok=True, **extra):
            r = subprocess.run([sys.executable, str(ROOT / "kip.py"), *args], cwd=cwd, env={**env, **store, **extra},
                               capture_output=True, encoding="utf-8")
            assert (r.returncode == 0) == ok, f"{args}: exit {r.returncode}\n{r.stdout}{r.stderr}"
            return r.stdout.strip(), r.stderr.strip()

        wt = Path(kip_in(proj, "worktree", "new", "feat")[0])
        assert wt == proj.resolve() / ".kip" / "worktrees" / "feat", wt
        branch = subprocess.run(["git", "branch", "--show-current"], cwd=wt, capture_output=True, encoding="utf-8").stdout
        assert branch.strip() == "kip/feat", branch
        assert (wt / ".env").read_text(encoding="utf-8") == "TOKEN=dev\n" and (wt / ".kip" / "config.json").is_file()
        assert not (wt / "secret.txt").exists() and not (wt / "not-ignored.txt").exists()
        assert (wt / "setup-ran").exists() and not (proj / "setup-ran").exists()
        status = subprocess.run(["git", "status", "--porcelain"], cwd=proj, capture_output=True, encoding="utf-8").stdout
        assert ".kip/worktrees" not in status, status
        assert "already exists" in kip_in(proj, "worktree", "new", "feat", ok=False)[1]
        receipt = lambda cwd, *args: subprocess.run([sys.executable, str(RECEIPT), *args], cwd=cwd,  # noqa: E731
                                                    env={**env, **store}, capture_output=True, encoding="utf-8").stdout.strip()
        plan = Path(receipt(proj, "init")).name
        receipt(proj, "claim", "unit one works", "--unit", "1")
        unit_wt = Path(kip_in(proj, "worktree", "new", "unit-1", "--parent", plan, "--unit", "1")[0])
        unit_run = json.loads(receipt(unit_wt, "json"))
        assert (unit_run["parent"], unit_run["unit"], unit_run["claims"][0]["text"]) == (plan, "1", "unit one works"), unit_run
        write(proj / ".kip" / "config.json", {"workflow": {"worktree": {"setup": "exit 3"}}})
        assert "setup failed" in kip_in(proj, "worktree", "new", "broken", ok=False)[1]
        write(proj / ".kip" / "config.json", {"workflow": {"worktree": {"setup": ""}}})
        assert "workflow.worktree.setup must be a command" in kip_in(proj, "doctor", ok=False)[1]

        # A user install from a linked worktree is refused: what it links would go when the worktree is removed.
        clone, linked = Path(tmp, "kip-clone"), Path(tmp, "kip-linked")
        clone.mkdir()
        for name in ("kip.py", "defaults.json", "rules", "skills"):
            src = ROOT / name
            (shutil.copytree if src.is_dir() else shutil.copy2)(src, clone / name)
        for cmd in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "kip"],
                    ["worktree", "add", "-q", "--detach", str(linked)]):
            subprocess.run(["git", *cmd], cwd=clone, check=True, capture_output=True)
        unset = {k: v for k, v in env.items() if k != "KIP_INSTALL_FROM_WORKTREE"}
        r = subprocess.run([sys.executable, str(linked / "kip.py"), "install"], cwd=repo, env=unset,
                           capture_output=True, encoding="utf-8")
        assert r.returncode == 1 and "is a linked worktree" in r.stderr and str(clone.resolve() / "kip.py") in r.stderr, r
        assert not (home / ".kip" / "kip").exists(), "a refused install linked something"

        # Install: detected hosts only, every skill linked, rules imported once, idempotent.
        skills = sorted(p.parent.name for p in (ROOT / "skills").rglob("SKILL.md"))
        settings = home / ".claude" / "settings.json"
        mine = {"hooks": [{"type": "command", "command": "say done"}]}
        stale = {"hooks": [{"type": "command", "command": "python3 /old/skills/verification/kip-receipts/receipt.py check --hook stop"}]}
        write(settings, {"model": "x", "hooks": {"Stop": [mine, stale]}})
        assert "claude-code    ready · hooks not installed" in kip("doctor")
        # Receipts: install creates kip.db and imports the JSON store from before it; doctor reports it.
        kipdb = home / ".kip" / "receipts" / "kip.db"
        assert f"receipts\n  {kipdb} · not created yet" in kip("doctor")
        old_run = home / ".kip" / "receipts" / "demo" / "20250101-000000-abcd"
        write(old_run / "receipt.json", {"id": old_run.name, "repo": "demo", "branch": "main", "level": "full",
                                         "created_at": "2025-01-01T00:00:00+00:00", "claims": []})
        out = kip("install")
        assert f"receipts\n  imported 1 runs and 0 session starts from the JSON store\n  {kipdb} · schema v4 of 4 · 1 runs" \
            in out, out
        assert f"receipts\n  {kipdb} · schema v4 of 4 · 1 runs" in kip("doctor")
        first = settings.read_text(encoding="utf-8")
        assert "grok-build: skipped, missing ~/.cursor" in out, out
        for d in (home / ".kip" / "skills", home / ".claude" / "skills"):
            assert sorted(p.name for p in d.iterdir()) == skills, d
            assert all(p.is_symlink() and ROOT in p.resolve().parents for p in d.iterdir())
        assert (home / ".kip" / "kip").resolve() == ROOT
        claude_md = home / ".claude" / "CLAUDE.md"
        assert claude_md.read_text(encoding="utf-8") == f"@{RULES}\n", claude_md.read_text(encoding="utf-8")
        assert "rules: already imported" in kip("install") and claude_md.read_text(encoding="utf-8") == f"@{RULES}\n"

        # Hooks: Kip's groups are added once, a stale Kip path is replaced, the user's own hooks and keys stay.
        on = json.loads(settings.read_text(encoding="utf-8"))
        assert on["model"] == "x" and on["hooks"]["Stop"][0] == mine and len(on["hooks"]["Stop"]) == 2, on
        assert on["hooks"]["Stop"][1]["hooks"][0]["command"] == f"{PY} {RECEIPT_Q} check --hook stop", on
        pre = on["hooks"]["PreToolUse"]
        assert [g["matcher"] for g in pre] == \
            ["Bash", "mcp__.*(create_pull_request|create_pr)", "Edit|MultiEdit|Write|NotebookEdit", "*"], pre
        assert [g["hooks"][0]["command"].split()[-1] for g in pre] == ["pr", "pr", "edit", "tool"], pre
        assert on["hooks"]["SessionStart"][0]["hooks"][0]["command"].endswith("check --hook start"), on
        assert on["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"].endswith("check --hook prompt"), on
        assert on["hooks"]["SessionEnd"][0]["hooks"][0]["command"].endswith("check --hook end"), on
        assert on["hooks"]["SubagentStop"][0]["hooks"][0]["command"] == f"{PY} {RECEIPT_Q} check --hook subagent", on
        assert settings.read_text(encoding="utf-8") == first, "second install changed hooks"
        assert "claude-code    ready · hooks installed" in kip("doctor")
        write(settings, {**on, "hooks": {**on["hooks"], "PreToolUse": pre[:2]}})  # installed before the tool hook
        assert "claude-code    ready · hooks not installed" in kip("doctor")
        kip("install", "--host", "claude-code")
        assert settings.read_text(encoding="utf-8") == first, "install didn't add the missing hook"
        assert "grok-build     missing ~/.cursor · hooks not installed (run install)" in kip("doctor")
        settings.write_text("{not json", encoding="utf-8")
        assert "fix it before installing hooks" in kip("install", "--host", "claude-code", ok=False)
        assert settings.read_text(encoding="utf-8") == "{not json"
        write(settings, on)
        # An existing ~-relative import counts as already imported.
        (home / "Kip").symlink_to(ROOT)
        claude_md.write_text("# mine\n@~/Kip/rules/user-rules.md\n", encoding="utf-8")
        before = claude_md.read_text(encoding="utf-8")
        kip("install", "--host", "claude-code")
        assert claude_md.read_text(encoding="utf-8") == before, claude_md.read_text(encoding="utf-8")

        # A link to a skill that moved is pruned; a real dir in the way is left alone.
        stale = home / ".claude" / "skills" / "kip-old"
        stale.symlink_to(ROOT / "skills" / "gone" / "kip-old")
        (home / ".claude" / "skills" / "mine").mkdir()
        kip("install", "--host", "claude-code")
        assert not stale.is_symlink() and (home / ".claude" / "skills" / "mine").is_dir()

        # --host forces an undetected host (cursor is grok-build's old name); --project links into the repo instead.
        out = kip("install", "--host", "cursor")
        assert "rules: Paste" in out and len(list((home / ".cursor" / "skills").iterdir())) == len(skills), out
        # With the state DB Grok Build keeps from Cursor present, rules go into its User Rules value, once, beside the user's own.
        db = home / ".config" / "Cursor" / "User" / "globalStorage" / "state.vscdb"
        db.parent.mkdir(parents=True)
        with connect(db) as con:
            con.execute("CREATE TABLE ItemTable (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
            con.execute("INSERT INTO ItemTable VALUES ('aicontext.personalContext', 'my own rule')")
        assert "rules: written to" in kip("install", "--host", "grok-build")
        assert "rules: already in" in kip("install", "--host", "grok-build")
        with connect(db) as con:
            value = con.execute("SELECT value FROM ItemTable WHERE key = 'aicontext.personalContext'").fetchone()[0]
        assert value.startswith("my own rule\n\n<!-- kip rules: ") and value.count("<!-- /kip rules -->") == 1, value
        assert RULES.read_text(encoding="utf-8").strip() in value
        # Grok Build hooks: flat entries in ~/.cursor/hooks.json with the version it expects, beside the user's own.
        cursor_hooks = home / ".cursor" / "hooks.json"
        on = json.loads(cursor_hooks.read_text(encoding="utf-8"))
        assert on["version"] == 1 and on["hooks"]["stop"] == [{"command": f"{PY} {RECEIPT_Q} check --hook stop"}], on
        assert on["hooks"]["beforeShellExecution"][0]["command"].endswith("check --hook pr"), on
        assert on["hooks"]["beforeMCPExecution"][0]["command"].endswith("check --hook pr"), on
        assert on["hooks"]["afterFileEdit"][0]["command"].endswith("check --hook tool"), on
        assert on["hooks"]["preToolUse"] == [{"command": f"{PY} {RECEIPT_Q} check --hook tool"}], on
        assert on["hooks"]["beforeSubmitPrompt"][0]["command"].endswith("check --hook prompt"), on
        assert on["hooks"]["afterAgentResponse"][0]["command"].endswith("check --hook response"), on
        on["hooks"]["stop"].insert(0, {"command": "say hi"})
        write(cursor_hooks, on)
        kip("install", "--host", "grok-build")
        assert json.loads(cursor_hooks.read_text(encoding="utf-8"))["hooks"]["stop"] == on["hooks"]["stop"], cursor_hooks.read_text(encoding="utf-8")
        assert "grok-build     ready · hooks installed · rules current" in kip("doctor")
        assert on["hooks"]["sessionStart"][0]["command"].endswith("check --hook start"), on
        # Grok Build holds a copy of the rules, so doctor says when it's behind rules/user-rules.md.
        with connect(db) as con:
            con.execute("UPDATE ItemTable SET value = replace(value, 'Lazy senior developer', 'Old rule')")
        assert "rules stale (run install)" in kip("doctor")
        kip("install", "--host", "grok-build")
        assert "rules current" in kip("doctor")
        # A block whose line endings an editor changed is still Kip's: replaced, never doubled.
        with connect(db) as con:
            con.execute("UPDATE ItemTable SET value = replace(value, char(10), char(13) || char(10))")
        kip("install", "--host", "grok-build")
        with connect(db) as con:
            value = con.execute("SELECT value FROM ItemTable WHERE key = 'aicontext.personalContext'").fetchone()[0]
        assert value.count("<!-- /kip rules -->") == 1 and "rules current" in kip("doctor"), value
        # Codex: Claude Code's hook layout, each command naming its host, beside the user's own hooks; rules as a
        # marked block in AGENTS.md beside the user's text. Kip never trusts its own hooks; doctor asks Codex.
        if os.name == "nt":  # no shebangs there: a .cmd, as Codex's own npm shim is
            Path(tmp, "fake-codex.py").write_text(FAKE_CODEX, encoding="utf-8")
            fake = Path(tmp, "fake-codex.cmd")
            fake.write_text(f'@"{sys.executable}" "{Path(tmp, "fake-codex.py")}" %*\n', encoding="utf-8")
        else:
            fake = Path(tmp, "fake-codex")
            fake.write_text(f"#!{sys.executable}\n{FAKE_CODEX}", encoding="utf-8")
            fake.chmod(0o755)
        write(repo / ".kip" / "config.json", {"hosts": {"codex": {"hooks": {"trust": {"app_server": [str(fake)]}}}}})
        assert "codex          missing ~/.codex" in kip("doctor")
        codex = home / ".codex"
        codex.mkdir()
        codex_hooks, agents = codex / "hooks.json", codex / "AGENTS.md"
        write(codex_hooks, {"hooks": {"Stop": [mine]}})
        agents.write_text("# my own\n", encoding="utf-8")
        assert "codex          ready · hooks not installed (run install) · rules not installed" in kip("doctor")
        out = kip("install")
        assert "codex\n" in out and "trust Kip's hooks with /hooks" in out, out
        assert sorted(p.name for p in (codex / "skills").iterdir()) == skills
        on = json.loads(codex_hooks.read_text(encoding="utf-8"))
        assert on["hooks"]["Stop"] == [mine, {"hooks": [{"type": "command",
                                                         "command": f"{PY} {RECEIPT_Q} check --hook stop --host codex"}]}], on
        assert sorted(on["hooks"]) == sorted(["SessionStart", "Stop", "SubagentStop", "PreToolUse", "PermissionRequest",
                                              "UserPromptSubmit", "SessionEnd"]), on
        pre = on["hooks"]["PreToolUse"]
        assert [g["matcher"] for g in pre] == ["Bash", "mcp__.*(create_pull_request|create_pr)", "apply_patch|Edit|Write|Bash", "*"]
        assert [g["hooks"][0]["command"].split()[-3] for g in pre] == ["pr", "pr", "edit", "tool"], pre
        mcp = json.loads(RECEIPT.with_name("codex-hooks.json").read_text(encoding="utf-8"))["PreToolUse:mcp__github__create_pull_request"]
        assert re.fullmatch(pre[1]["matcher"], mcp["tool_name"]), "the PR gate misses Codex's real MCP tool name"
        kips = [h["command"] for gs in on["hooks"].values() for g in gs for h in g["hooks"] if g != mine]
        assert len(kips) == 10 and all(c.endswith(" --host codex") for c in kips), kips
        text = agents.read_text(encoding="utf-8")
        assert text.startswith("# my own\n\n<!-- kip rules: ") and text.count("<!-- /kip rules -->") == 1, text
        assert RULES.read_text(encoding="utf-8").strip() in text
        first = codex_hooks.read_text(encoding="utf-8"), agents.read_text(encoding="utf-8")
        again = kip("install", "--host", "codex")
        assert "rules: already in" in again and "trust Kip's hooks" not in again, again  # unchanged hooks keep their trust
        assert (codex_hooks.read_text(encoding="utf-8"), agents.read_text(encoding="utf-8")) == first, "second install changed Codex's files"
        changed = json.loads(first[0])
        changed["hooks"]["Stop"][-1]["hooks"][0]["command"] += " --old"
        write(codex_hooks, changed)
        assert "hooks: new or changed; open Codex and trust" in kip("install", "--host", "codex"), \
            "a changed hook Codex now skips went unmentioned"
        # Trust comes from the hashes Codex keeps in config.toml (none yet: untrusted, no app server needed);
        # a hash Kip can't match falls back to asking the app server.
        nope = {"hosts": {"codex": {"hooks": {"trust": {"app_server": [str(Path(tmp, "nope"))]}}}}}
        write(repo / ".kip" / "config.json", nope)
        assert "codex          ready · hooks installed · 10 of 10 hooks untrusted (open Codex" in kip("doctor")
        sys.path.insert(0, str(ROOT))
        import kip as kip_py
        on = json.loads(codex_hooks.read_text(encoding="utf-8"))["hooks"]
        state = {f"{codex_hooks}:{kip_py.snake(e)}:{i}:{j}": kip_py.codex_hash(kip_py.snake(e), g, h)
                 for e, gs in on.items() for i, g in enumerate(gs) for j, h in enumerate(g["hooks"]) if g != mine}
        conf = codex / "config.toml"
        conf.write_text("".join(f'[hooks.state.{json.dumps(k)}]\ntrusted_hash = "{v}"\n' for k, v in state.items()), encoding="utf-8")
        assert "hooks installed · hooks trusted · rules current" in kip("doctor")
        conf.write_text(conf.read_text(encoding="utf-8").replace(next(iter(state.values())), "sha256:old", 1))
        assert "hooks installed · hook trust unknown (Codex not found)" in kip("doctor")
        write(repo / ".kip" / "config.json", {"hosts": {"codex": {"hooks": {"trust": {"app_server": [str(fake)]}}}}})
        assert "hooks installed · hooks trusted · rules current" in kip("doctor", FAKE_TRUST="trusted")
        agents.write_text(text.replace("Lazy senior developer", "Old rule"), encoding="utf-8")
        assert "rules stale (run install)" in kip("doctor", FAKE_TRUST="trusted")
        kip("install", "--host", "codex")
        assert (codex_hooks.read_text(encoding="utf-8"), agents.read_text(encoding="utf-8")) == first
        conf.unlink()
        # Codex's own hashes for two of Kip's hooks (codex-cli 0.155.0, hooks/list currentHash).
        cmd = "python3 /Users/cassidyschaufele/Documents/GitHub/Kip/skills/verification/kip-receipts/receipt.py check --hook {} --host codex"
        assert kip_py.codex_hash("session_end", {}, {"type": "command", "command": cmd.format("end")}) == \
            "sha256:d15a6eaac498953a5b36d54e9b580281272fcd542eb0156c19666fa40bab5ac8"
        assert kip_py.codex_hash("pre_tool_use", {"matcher": "Bash"}, {"type": "command", "command": cmd.format("pr")}) == \
            "sha256:be40177aafb274aabdd694bc752d2ad2de00ee19a355f17cb3487839cb6313ec"
        out = kip("install", "--host", "codex", "--project")
        assert "trust this project" in out and "Stop" in json.loads((repo / ".codex" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        assert sorted(p.name for p in (repo / ".codex" / "skills").iterdir()) == skills
        assert not (repo / ".codex" / "AGENTS.md").exists() and agents.read_text(encoding="utf-8") == first[1]
        kip("uninstall", "--host", "codex", "--project")
        assert not (repo / ".codex" / "hooks.json").exists() and not list((repo / ".codex" / "skills").iterdir())
        kip("uninstall", "--host", "codex")
        assert agents.read_text(encoding="utf-8") == "# my own\n" and json.loads(codex_hooks.read_text(encoding="utf-8")) == {"hooks": {"Stop": [mine]}}
        assert not list((codex / "skills").iterdir())
        agents.unlink()
        kip("install", "--host", "codex")
        kip("uninstall", "--host", "codex")
        assert not agents.exists(), "uninstall left an AGENTS.md only Kip wrote to"
        (repo / ".kip" / "config.json").unlink()

        # The conversation switch: install saves it into the user's layer (the repo's with --project),
        # beside what's already there; no flag leaves it as it was.
        kip("install", "--host", "grok-build", "--no-conversation")
        user = json.loads((home / ".kip" / "config.json").read_text(encoding="utf-8"))
        assert user["dashboard"] == {"conversation": False} and user["default_destination"] == "linear", user
        kip("install", "--host", "grok-build")
        assert json.loads(kip("config"))["dashboard"]["conversation"] is False
        kip("install", "--host", "grok-build", "--project", "--conversation")
        assert json.loads(kip("config"))["dashboard"]["conversation"] is True
        assert "not allowed with" in kip("install", "--conversation", "--no-conversation", ok=False)
        kip("install", "--project")
        assert "Stop" in json.loads((repo / ".claude" / "settings.json").read_text(encoding="utf-8"))["hooks"]
        assert sorted(p.name for p in (repo / ".claude" / "skills").iterdir()) == skills
        kip("uninstall", "--project")
        assert not (repo / ".claude" / "settings.json").exists() and not list((repo / ".claude" / "skills").iterdir())
        # The dashboard service: KIP_DASHBOARD=0 and --project write none; Linux's restarts it whenever it exits.
        assert not [p for p in home.rglob("*") if "kip.dashboard" in p.name or "kip-dashboard" in p.name]
        path, text, load, unload = kip_py.service("linux")
        assert path.name == "kip-dashboard.service" and "Restart=always" in text and "serve --idle 0" in text, text
        assert kip_py.service("win32") is None
        win = r"python3 'C:\Users\me\Kip\skills\verification\kip-receipts\receipt.py' check --hook start"
        assert kip_py.is_kip({"hooks": [{"type": "command", "command": win}]})  # backslashes, and shlex's quotes
        # Hooks call python3 off Windows; on it, the Python running install (python3 is the Store alias there).
        cmd = kip_py.fill({"command": "{python} {receipt} check --hook stop"})["command"]
        assert cmd == f"{kip_py.python()} {shlex.quote(str(RECEIPT))} check --hook stop", cmd
        assert kip_py.python("linux") == kip_py.python("darwin") == "python3"
        exe, = shlex.split(kip_py.python("win32"))  # one word, even with spaces in the path
        assert exe == Path(sys.executable).with_name("python.exe").as_posix() and "\\" not in exe, exe
        os.environ["KIP_DASHBOARD_PORT"] = "7400"
        assert "--port 7400" in kip_py.service("linux")[1]
        del os.environ["KIP_DASHBOARD_PORT"]
        assert "unknown host nope" in kip("install", "--host", "nope", ok=False)
        # Setup a person still has to do: listed with its command, in doctor too, until skipped.
        out = kip("setup")
        assert "playwright: Playwright for desk tests" in out and "setup.sh" in out, out
        assert "playwright     missing" in kip("doctor") and "→ bash" in kip("doctor")
        assert "skipped playwright" in kip("setup", "--skip", "playwright")
        assert "playwright" not in kip("setup") + kip("doctor").split("setup\n")[-1]
        # Git hooks re-run install; someone else's hook is left alone, and uninstall takes only Kip's.
        hooks = Path(tmp, "hooks")
        hooks.mkdir()
        (hooks / "post-merge").write_text("#!/bin/sh\nmine\n", encoding="utf-8")
        kip_py.install_git_hooks(hooks)
        kip_py.install_git_hooks(hooks)  # idempotent
        commit = (hooks / "post-commit").read_text(encoding="utf-8")
        assert f"{shlex.quote(str(ROOT / 'kip.py'))} install" in commit and os.access(hooks / "post-commit", os.X_OK), commit
        assert (hooks / "post-merge").read_text(encoding="utf-8") == "#!/bin/sh\nmine\n"
        kip_py.uninstall_git_hooks(hooks)
        assert [p.name for p in hooks.iterdir()] == ["post-merge"]

        # Uninstall undoes install: the user's own settings, rules, and hooks are as they were,
        # files install created are gone, and nothing links back into Kip.
        home = Path(tmp, "home2")
        db = home / ".config" / "Cursor" / "User" / "globalStorage" / "state.vscdb"
        db.parent.mkdir(parents=True)
        with connect(db) as con:
            con.execute("CREATE TABLE ItemTable (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
            con.execute("INSERT INTO ItemTable VALUES ('aicontext.personalContext', 'my own rule')")
        write(home / ".claude" / "settings.json", {"model": "x", "hooks": {"Stop": [mine]}})
        (home / ".claude" / "CLAUDE.md").write_text("# mine\n", encoding="utf-8")

        def snapshot():
            with connect(db) as con:
                rules = con.execute("SELECT value FROM ItemTable").fetchall()
            files = [home / ".claude" / "settings.json", home / ".claude" / "CLAUDE.md", home / ".cursor" / "hooks.json"]
            return rules, [f.read_text(encoding="utf-8") if f.exists() else None for f in files]

        before = snapshot()
        kip("install", "--host", "claude-code", "--host", "grok-build", HOME=str(home), USERPROFILE=str(home))
        assert snapshot() != before and (home / ".cursor" / "hooks.json").exists()
        out = kip("uninstall", HOME=str(home), USERPROFILE=str(home))
        kept = home / ".kip" / "receipts" / "kip.db"
        assert f"receipts\n  kept: {kept} · schema v4 of 4 · 0 runs" in out and kept.exists(), out
        assert json.loads(snapshot()[1][0]) == json.loads(before[1][0]) and snapshot()[1][1:] == before[1][1:], snapshot()
        assert snapshot()[0] == before[0], snapshot()
        assert not [p for p in home.rglob("*") if p.is_symlink() and os.readlink(p).startswith(str(ROOT))], out
        kip("uninstall", HOME=str(home), USERPROFILE=str(home))  # idempotent
        with connect(db) as con:  # a rules value Kip never wrote to is left byte for byte
            con.execute("UPDATE ItemTable SET value = '  spaced rule  '")
        kip("uninstall", HOME=str(home), USERPROFILE=str(home))
        assert snapshot()[0] == [("  spaced rule  ",)], snapshot()[0]
        assert json.loads(snapshot()[1][0]) == json.loads(before[1][0])
    print("kip.py: all checks passed")


if __name__ == "__main__":
    main()
