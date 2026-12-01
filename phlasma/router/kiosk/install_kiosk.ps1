# Registers the logon task that runs kiosk.ps1 in the signed-in desktop session. Does not start it unless -Start.
# Does not touch any other task, and needs no password: it runs as the current user, interactive, only while logged on.
param([string]$Script = 'C:\router\phlasma-studio\phlasma\router\kiosk\kiosk.ps1', [switch]$Start)
$name = 'PhlasmaKiosk'
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Script`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 99 -RestartInterval (New-TimeSpan -Minutes 1) `
  -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Get-ScheduledTask -TaskName $name | Select-Object TaskName, State | Format-Table -AutoSize
if ($Start) { Start-ScheduledTask -TaskName $name; Write-Output 'started' }
