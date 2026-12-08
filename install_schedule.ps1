$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
if ((Get-TimeZone).Id -ne 'Taipei Standard Time') { throw 'Set Windows time zone to Taipei Standard Time before installing the 14:00 schedule.' }
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $pythonExe)) {
    $pythonExe = (& py -3 -c 'import sys;print(sys.executable)' | Select-Object -Last 1).Trim()
}
if (-not (Test-Path $pythonExe)) { throw 'Python interpreter not found. Install Python or create .venv first.' }
& $pythonExe -c 'import yfinance,pandas,requests'
if ($LASTEXITCODE -ne 0) { throw 'Install requirements.txt with the selected Python first.' }
$userId = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$updateScript = Join-Path $projectRoot 'update_prices_job.py'
$action = New-ScheduledTaskAction -Execute $pythonExe -Argument ('"' + $updateScript + '"') -WorkingDirectory $projectRoot
$trigger = @('14:00','14:30','15:00','15:30','16:00','17:00','18:00','20:00','22:00') | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ }
$trigger = @($trigger) + @(New-ScheduledTaskTrigger -AtLogOn -User $userId)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$userId = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $userId -LogonType Interactive -RunLevel Limited
$task = New-ScheduledTask -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Update Taiwan closing quotes after 14:00 Taipei time; log and report in project folder.'
Register-ScheduledTask -TaskName 'StockJournal_PreviousTradingDay' -InputObject $task -Force | Out-Null
Write-Host ('Installed: StockJournal_PreviousTradingDay / 14:00 + retries + at logon / ' + $pythonExe)
Write-Host 'Requires this Windows user to be logged in. Computer and network must be available.'
Write-Host 'Battery power is allowed. Logon triggers catch up after missed runs.'
Write-Host 'Review and disable other old stock-price tasks that target a different project.'
