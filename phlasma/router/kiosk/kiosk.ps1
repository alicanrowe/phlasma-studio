# Keeps the Organon tower screen up: Edge in kiosk mode on the hub's kiosk page, restarted if it is closed, and
# brought to the front when nobody has touched the keyboard or mouse for a while.
# Run it in the logged-in desktop session (install_kiosk.ps1 registers it as a logon task). It changes nothing else:
# it only ever starts or foregrounds the Edge window that uses its own profile folder.
param(
  [string]$Url = 'http://127.0.0.1:8790/kiosk.html',
  [string]$CodeFile = 'C:\router\data\access_code',
  [string]$ProfileDir = 'C:\router\kiosk-profile',
  [int]$IdleSeconds = 60,
  [int]$CheckSeconds = 15
)
$ErrorActionPreference = 'Continue'
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class KioskIdle {
  [StructLayout(LayoutKind.Sequential)] public struct LASTINPUTINFO { public uint cbSize; public uint dwTime; }
  [DllImport("user32.dll")] public static extern bool GetLastInputInfo(ref LASTINPUTINFO p);
  public static double Seconds() { LASTINPUTINFO i = new LASTINPUTINFO(); i.cbSize = (uint)Marshal.SizeOf(i); GetLastInputInfo(ref i); return ((uint)Environment.TickCount - i.dwTime) / 1000.0; }
}
"@
$edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "${env:ProgramFiles}\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { Write-Error 'msedge.exe not found'; exit 1 }
New-Item -ItemType Directory -Force -Path $ProfileDir | Out-Null
$shell = New-Object -ComObject WScript.Shell

function Get-KioskEdge {
  # the main Edge process that was started with our profile folder (not its renderer/gpu children)
  Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" |
    Where-Object { $_.CommandLine -like "*$ProfileDir*" -and $_.CommandLine -notlike '*--type=*' } | Select-Object -First 1
}

while ($true) {
  $k = Get-KioskEdge
  if (-not $k) {
    $code = ''
    if (Test-Path $CodeFile) { $code = ((Get-Content $CodeFile -Raw).Trim()).Trim('"') }
    $target = if ($code) { "$Url#code=$code" } else { $Url }
    Start-Process -FilePath $edge -ArgumentList @('--kiosk', $target, '--edge-kiosk-type=fullscreen', "--user-data-dir=$ProfileDir",
      '--no-first-run', '--noerrdialogs', '--disable-session-crashed-bubble', '--disable-features=Translate,msEdgeSidebar') | Out-Null
    Start-Sleep -Seconds 8
  } elseif ([KioskIdle]::Seconds() -ge $IdleSeconds) {
    # idle machine: put the screen back in front. AppActivate by process id is allowed where SetForegroundWindow is not.
    [void]$shell.AppActivate([int]$k.ProcessId)
  }
  Start-Sleep -Seconds $CheckSeconds
}
