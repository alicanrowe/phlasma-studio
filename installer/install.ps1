# Windows install: PHLASMA in its own folder, a Start menu shortcut that opens it, and its tools in your LLM clients.
#   install.ps1              install, or upgrade what is there
#   install.ps1 -DryRun      say what it would do
#   install.ps1 -Uninstall   take away what it made (your runs in %USERPROFILE%\.phlasma\app-data stay)
param([switch]$DryRun, [switch]$Uninstall)
$ErrorActionPreference = "Stop"
$Dir = if ($env:PHLASMA_HOME) { $env:PHLASMA_HOME } else { "$env:LOCALAPPDATA\phlasma" }
$Src = if ($env:PHLASMA_SOURCE) { $env:PHLASMA_SOURCE } else { "git+https://github.com/alicanrowe/phlasma-studio" }
$Exe = "$Dir\Scripts\phlasma.exe"
function Must { if ($LASTEXITCODE -ne 0) { Write-Host "The install stopped. The lines above say why."; exit 1 } }

if ($Uninstall) {
  if (-not (Test-Path "$Dir\.phlasma-install")) { Write-Host "PHLASMA is not installed in $Dir."; exit 0 }
  if ($DryRun) {
    if (Test-Path $Exe) { & $Exe install --uninstall --dry-run }
    Write-Host "Would remove $Dir. Your runs stay."
    exit 0
  }
  if (Test-Path $Exe) { & $Exe app --stop; & $Exe install --uninstall }
  Remove-Item -Recurse -Force $Dir
  Write-Host "PHLASMA is removed. Your runs are still in $env:USERPROFILE\.phlasma\app-data."
  exit 0
}

$Py = $null
foreach ($c in @(@("python3"), @("python"), @("py", "-3"))) {
  if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
  $rest = @($c | Select-Object -Skip 1)
  try { & $c[0] @rest -c "import sys; sys.exit(sys.version_info < (3, 11))" 2>$null } catch { continue }
  if ($LASTEXITCODE -eq 0) { $Py = $c; break }
}
if (-not $Py) { Write-Host "PHLASMA needs Python 3.11 or newer: install it from https://www.python.org/downloads/ and run this again."; exit 1 }
if ((Test-Path $Dir) -and (Get-ChildItem -Force $Dir) -and -not (Test-Path "$Dir\pyvenv.cfg")) { Write-Host "$Dir already holds something else. Move it, or set PHLASMA_HOME to another folder."; exit 1 }
if ($DryRun) { Write-Host "Would install PHLASMA in $Dir, add a Start menu shortcut and register its tools."; exit 0 }
$rest = @($Py | Select-Object -Skip 1)
if (Test-Path $Exe) { & $Exe app --stop }  # Windows can't replace files that are in use
& $Py[0] @rest -m venv $Dir; Must
New-Item -ItemType File -Force "$Dir\.phlasma-install" | Out-Null
& "$Dir\Scripts\python.exe" -m pip install --quiet --upgrade pip; Must
Write-Host "Installing PHLASMA. This takes a few minutes."
& "$Dir\Scripts\python.exe" -m pip install --quiet --upgrade "phlasma-studio[app,cad,robot,sign] @ $Src"; Must
# pip keeps what it has while the version number is the same, so an upgrade puts PHLASMA itself in again
& "$Dir\Scripts\python.exe" -m pip install --quiet --force-reinstall --no-deps "phlasma-studio @ $Src"; Must
& $Exe install | Out-File "$Dir\install.json"; Must  # what it registered and where
Write-Host "PHLASMA is installed. Open it from the Start menu, or run: $Exe app"
Write-Host "Your LLM client can use it too: tell it to start with phlasma_help."
