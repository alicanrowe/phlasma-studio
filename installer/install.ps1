# Windows install: private venv, phlasma with the CAD and robot kits, MCP registration for installed LLM clients.
$ErrorActionPreference = "Stop"
$Dir = if ($env:PHLASMA_HOME) { $env:PHLASMA_HOME } else { "$env:LOCALAPPDATA\phlasma" }
python -m venv $Dir
& "$Dir\Scripts\pip.exe" install --upgrade pip
& "$Dir\Scripts\pip.exe" install "phlasma-studio[cad,robot,sign] @ git+https://github.com/alicanrowe/phlasma-studio"
& "$Dir\Scripts\phlasma.exe" install
Write-Host "phlasma installed. Open your LLM client and tell it to use the phlasma tools (start with phlasma_help)."
