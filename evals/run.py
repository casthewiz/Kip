"""Run Kip's skill evals: each case under evals/<skill>/<case>/ in a fresh sandbox, --trials times, then print each
case's pass rate and write every trial's failures to --out.

  python evals/run.py                          # every case, 3 trials, the CLI's default model
  python evals/run.py kip-decompose --trials 1 --model claude-haiku-5-5
  python evals/run.py --stub good              # no model: each case's canned good outcome (bad: its bad one)

A case is a folder with case.py and, optionally, fixture/ (the repo the agent starts in, committed on main). case.py
has PROMPT, and grade(o), which yields a line for each way the outcome falls short (none is a pass); good(o) and
bad(o) act out an outcome grade() passes and one it fails, for test_evals.py; an optional setup(o) runs before
either or the agent (say, to commit a feature branch). `o` is a graders.Outcome. Exit 1 if any trial failed.
"""
import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path

import sandbox
from graders import Outcome

EVALS = Path(__file__).resolve().parent


def cases(only=()):
    """Case folders, those whose <skill>/<case> path contains one of `only` if any are given."""
    return [p.parent for p in sorted(EVALS.glob("*/*/case.py"))
            if not only or any(o in p.parent.relative_to(EVALS).as_posix() for o in only)]


def load(case):
    spec = importlib.util.spec_from_file_location(f"case_{case.parent.name}_{case.name}".replace("-", "_"),
                                                  case / "case.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def trial(case, a):
    """One sandboxed run of a case: {"box", "failures", "error"}. Failures are the grader's; an error (the sandbox
    wouldn't build, the run hit its budget or timeout, a grader crashed) means it wasn't graded."""
    m = load(case)
    box = None
    try:
        box, repo, env = sandbox.sandbox(case / "fixture" if (case / "fixture").is_dir() else None)
        o = Outcome(box, repo, env)
        if hasattr(m, "setup"):
            m.setup(o)
        if a.stub:
            getattr(m, a.stub)(o)
        else:
            args = ["--max-budget-usd", str(a.budget)] + (["--model", a.model] if a.model else [])
            o = Outcome(box, repo, env, sandbox.claude(repo, env, m.PROMPT, *args, timeout=a.timeout))
            (box / "transcript.jsonl").write_text("".join(json.dumps(m) + "\n" for m in o.msgs), encoding="utf-8")
        return {"box": str(box), "failures": list(m.grade(o)), "error": None}
    except Exception as e:  # the rest of the cases still run
        return {"box": str(box) if box else None, "failures": [], "error": f"{type(e).__name__}: {e}"}
    finally:
        if box and not a.keep:
            sandbox.remove(box)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("only", nargs="*", help="run only cases whose <skill>/<case> contains one of these")
    p.add_argument("--trials", type=int, default=3)
    p.add_argument("--model", help="passed to claude --model (default: the CLI's)")
    p.add_argument("--budget", type=float, default=2, help="claude --max-budget-usd, per trial")
    p.add_argument("--timeout", type=int, default=900, help="seconds per trial")
    p.add_argument("--stub", choices=("good", "bad"), help="act out each case's canned outcome instead of a model")
    p.add_argument("--keep", action="store_true", help="keep each trial's sandbox (and its transcript.jsonl) to look at")
    p.add_argument("--out", type=Path, default=EVALS / "results.json", help="default gitignored")
    a = p.parse_args(argv)
    found = cases(a.only)
    if not found:
        sys.exit(f"no cases under {EVALS} match {' '.join(a.only)}")
    results = {}
    for case in found:
        name = case.relative_to(EVALS).as_posix()
        results[name] = ts = [trial(case, a) for _ in range(a.trials)]
        graded = [t for t in ts if not t["error"]]
        passed = sum(not t["failures"] for t in graded)
        errors = f" ({len(ts) - len(graded)} errored)" if len(graded) < len(ts) else ""
        first = next((t["failures"][0] for t in graded if t["failures"]), next((t["error"] for t in ts if t["error"]), ""))
        print(f"{name:40} {passed}/{len(graded)}{errors}  {first}", flush=True)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "model": a.model,
                                 "stub": a.stub, "trials": a.trials, "cases": results}, indent=2) + "\n",
                     encoding="utf-8")
    return 1 if any(t["failures"] or t["error"] for ts in results.values() for t in ts) else 0


if __name__ == "__main__":
    sys.exit(main())
