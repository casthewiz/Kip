# setup.sh for Windows, without nvm or bash: installs the Node pinned in .nvmrc into ~/.kip/node/v<version>,
# checked against nodejs.org's SHASUMS256.txt, then @playwright/test and Chromium into ~/.kip with that Node.
# Downloads that Node (~30 MB), @playwright/test from npm, and a Chromium build (~150 MB, unless one is cached).
#
#   powershell -ExecutionPolicy Bypass -File setup.ps1
#   $env:PLAYWRIGHT_VERSION = "1.63.0"; powershell -ExecutionPolicy Bypass -File setup.ps1   # pin Playwright too
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # Invoke-WebRequest's progress bar makes it many times slower in 5.1
$version = (Get-Content -Raw "$PSScriptRoot\.nvmrc").Trim()
$kipHome = if ($env:KIP_HOME) { $env:KIP_HOME } else { "$HOME\.kip" }
$pw = if ($env:PLAYWRIGHT_VERSION) { $env:PLAYWRIGHT_VERSION } else { "latest" }
$arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "arm64" } else { "x64" }
$name = "node-v$version-win-$arch"
$dir = "$kipHome\node\v$version"

if (-not (Test-Path "$dir\node.exe")) {
  $dist = "https://nodejs.org/dist/v$version"
  $tmp = Join-Path ([IO.Path]::GetTempPath()) "kip-$name"
  New-Item -ItemType Directory -Force $tmp | Out-Null
  Invoke-WebRequest "$dist/$name.zip" -OutFile "$tmp\$name.zip" -UseBasicParsing
  $sums = (Invoke-WebRequest "$dist/SHASUMS256.txt" -UseBasicParsing).Content
  $want = ($sums -split "`n" | Where-Object { $_ -match "  $name\.zip$" }) -replace "\s.*", ""
  $got = (Get-FileHash -Algorithm SHA256 "$tmp\$name.zip").Hash
  if (-not $want -or $got -ne $want) { throw "$name.zip doesn't match nodejs.org's SHASUMS256.txt" }
  Expand-Archive "$tmp\$name.zip" $tmp -Force
  New-Item -ItemType Directory -Force (Split-Path $dir) | Out-Null
  Move-Item "$tmp\$name" $dir
  Remove-Item -Recurse -Force $tmp
}

$env:Path = "$dir;$env:Path"  # npm and npx run on this Node, never the machine's
Set-Location $kipHome
if (-not (Test-Path package.json)) { Set-Content package.json '{ "private": true }' -Encoding ascii }
& "$dir\npm.cmd" install --save-exact --no-fund --no-audit "@playwright/test@$pw"
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& "$dir\npx.cmd" playwright install chromium
if ($LASTEXITCODE) { exit $LASTEXITCODE }
"node $(& "$dir\node.exe" --version) at $dir\node.exe"
& "$dir\npx.cmd" playwright --version
