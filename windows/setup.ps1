# Guided setup on Windows: your details, your app password (saved encrypted), and a daily scheduled run.
# Run from the project folder:
#   powershell -ExecutionPolicy Bypass -File windows\setup.ps1
param(
    [int]$Limit = 40,
    [string]$At = '09:00'
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

function Ask-YesNo([string]$Question, [bool]$Default = $true) {
    $hint = if ($Default) { '[Y/n]' } else { '[y/N]' }
    $answer = Read-Host "$Question $hint"
    if ([string]::IsNullOrWhiteSpace($answer)) { return $Default }
    return $answer.Trim().ToLower().StartsWith('y')
}

Write-Host "`n== 1. Check Python ==" -ForegroundColor Cyan
& (Get-PythonLauncher) -3 --version

Write-Host "`n== 2. Your details ==" -ForegroundColor Cyan
Write-Host 'Enter your full legal name, the address the letters are sent from, and every other email brokers may know you by.'
Write-Host 'Tip: a separate free mailbox for sending keeps broker replies out of your main inbox. Put your real addresses under "other emails".'
Invoke-Tool setup

Write-Host "`n== 3. App password for the sending mailbox ==" -ForegroundColor Cyan
Write-Host 'Create one in your email account''s security settings (two-step sign-in must be on):'
Write-Host '  Gmail:   https://myaccount.google.com/apppasswords'
Write-Host '  Outlook: https://account.microsoft.com/security  (Advanced security options > App passwords)'
Write-Host '  Yahoo:   https://login.yahoo.com/account/security  (Generate app password)'
Write-Host '  iCloud:  https://account.apple.com  (Sign-In and Security > App-Specific Passwords)'
Write-Host 'It is saved encrypted so that only your Windows account on this PC can read it.'
if ((Test-Path $SecretFile) -and -not (Ask-YesNo 'An app password is already saved. Replace it?' $false)) {
    Write-Host 'Keeping the saved one.'
} else {
    $secure = Read-Host 'App password' -AsSecureString
    Save-AppPassword $secure
    Write-Host 'Saved.'
}

Write-Host "`n== 4. Test the mailbox (reads only, sends nothing) ==" -ForegroundColor Cyan
try {
    $env:FDB_SMTP_PASS = Read-AppPassword
    Invoke-Tool inbox
} finally { Remove-Item Env:FDB_SMTP_PASS -ErrorAction SilentlyContinue }
if ($LASTEXITCODE -ne 0) { Write-Host 'The mailbox test did not pass. Check the app password and run setup again.' -ForegroundColor Yellow }

Write-Host "`n== 5. Daily schedule ==" -ForegroundColor Cyan
Write-Host "Every day at $At it will write up to $Limit new letters, send them, read replies and chase late brokers."
Write-Host "At $Limit a day the whole list takes about $([math]::Ceiling(960 / $Limit)) days."
if (Ask-YesNo 'Create the daily task in Task Scheduler?') {
    $runner = Join-Path $PSScriptRoot 'run-daily.ps1'
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`" -Limit $Limit" -WorkingDirectory $Root
    $trigger = New-ScheduledTaskTrigger -Daily -At $At
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
        -Description 'Sends data broker deletion letters and reads replies (fuck_data_brokers).' -Force | Out-Null
    Write-Host "Created the task ""$TaskName"". Logs go to $LogDir"
}

Write-Host "`n== Done ==" -ForegroundColor Green
Write-Host 'Run once now:          powershell -ExecutionPolicy Bypass -File windows\run-daily.ps1'
Write-Host 'Fill in broker forms:  py fuck_data_brokers.py fill'
Write-Host 'See where things are:  py fuck_data_brokers.py status'
Write-Host 'Stop everything:       powershell -ExecutionPolicy Bypass -File windows\remove.ps1'
