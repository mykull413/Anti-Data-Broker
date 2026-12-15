# Guided setup on Windows: Python, your details, your app password (saved encrypted), a daily scheduled run and a
# desktop shortcut. Double-click Setup.cmd in the main folder, or run from the project folder:
#   powershell -ExecutionPolicy Bypass -File windows\setup.ps1
param(
    [int]$Limit = 40,
    [string]$At = '09:00'
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
$Host.UI.RawUI.WindowTitle = "$AppName setup"

function Ask-YesNo([string]$Question, [bool]$Default = $true) {
    $hint = if ($Default) { '[Y/n]' } else { '[y/N]' }
    $answer = Read-Host "$Question $hint"
    if ([string]::IsNullOrWhiteSpace($answer)) { return $Default }
    return $answer.Trim().ToLower().StartsWith('y')
}

Write-Host "`n  $AppName" -ForegroundColor Green
Write-Host '  Asks data brokers to delete what they hold about you, and keeps after them until they do.'
Write-Host '  Everything you type stays on this computer.'

Write-Host "`n== 1. Python ==" -ForegroundColor Cyan
$python = $null
try { $python = Get-PythonLauncher } catch {}
if (-not $python) {
    Write-Host 'Python 3 runs this tool, and it is not installed yet.'
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if ($winget -and (Ask-YesNo 'Install Python 3 now, from Microsoft''s app installer (winget)?')) {
        & $winget.Source install --exact --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
        try { $python = Get-PythonLauncher } catch {}
    }
    if (-not $python) {
        Write-Host 'Install Python 3 from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), then run Setup again.' -ForegroundColor Yellow
        exit 1
    }
}
& $python -3 --version

# Records from a version before the install folder: offered, never taken unasked. A second copy of this folder for
# someone else in the family says no, and starts with records of its own.
if ((Test-Path (Join-Path $LegacyHome 'state.json')) -and -not (Test-Path (Join-Path $FdbHome 'state.json'))) {
    Write-Host "`nFound records from an earlier version in $LegacyHome."
    if (Ask-YesNo "Copy them into this folder ($FdbHome) and carry on with them?") {
        Invoke-Tool bring-over
        if ($LASTEXITCODE -ne 0) { Write-Host 'The records were not copied; nothing was changed. Run Setup again.' -ForegroundColor Yellow; exit 1 }
    }
}

Write-Host "`n== 2. Your details ==" -ForegroundColor Cyan
Write-Host 'Best: make a new free Gmail account just for this. It sends the letters and gets the brokers'' replies,'
Write-Host 'so none of it lands in your own inbox. Your real email addresses go under "other email addresses".'
Invoke-Tool setup
if ($LASTEXITCODE -ne 0) { Write-Host 'Setup stopped before your details were saved. Run Setup again.' -ForegroundColor Yellow; exit 1 }

Write-Host "`n== 3. App password for the sending mailbox ==" -ForegroundColor Cyan
Write-Host 'The tool sends from that mailbox with an "app password": a code just for this tool, not your normal password.'
Write-Host 'For Gmail:'
Write-Host '  1. Sign in to the sending Gmail account in your browser.'
Write-Host '  2. Turn on 2-Step Verification:  https://myaccount.google.com/signinoptions/twosv'
Write-Host '  3. Create an app password:       https://myaccount.google.com/apppasswords'
Write-Host "     Name it $AppName and copy the 16-letter code it shows."
Write-Host '  4. Paste it below (right-click pastes). Nothing shows as you type; that is normal.'
Write-Host 'Other providers: Outlook, Yahoo and iCloud have app passwords in their security settings too.'
Write-Host 'The code is saved encrypted, so only your Windows account on this PC can read it.'
if ((Test-Path $SecretFile) -and -not (Ask-YesNo 'An app password is already saved. Replace it?' $false)) {
    Write-Host 'Keeping the saved one.'
} else {
    $secure = Read-Host 'App password' -AsSecureString
    # Gmail shows the code in groups of four; the spaces are not part of it.
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $plain = ([Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)) -replace '\s', '' }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
    Save-AppPassword (ConvertTo-SecureString $plain -AsPlainText -Force)
    $plain = $null
    Write-Host 'Saved.'
}

Write-Host "`n== 4. Test the mailbox (reads only, sends nothing) ==" -ForegroundColor Cyan
try {
    $env:FDB_SMTP_PASS = Read-AppPassword
    Invoke-Tool inbox
} finally { Remove-Item Env:FDB_SMTP_PASS -ErrorAction SilentlyContinue }
if ($LASTEXITCODE -ne 0) { Write-Host 'The mailbox test did not pass. Check the app password and run Setup again.' -ForegroundColor Yellow }

Write-Host "`n== 5. Daily run ==" -ForegroundColor Cyan
Write-Host "Every day at $At it writes up to $Limit new letters, sends them, reads replies and chases late brokers."
Write-Host "At $Limit a day it works through the whole broker list in a few weeks. The PC needs to be on, or it runs when it next is."
if (Ask-YesNo 'Set up the daily run?') {
    foreach ($old in $OldTaskNames) {
        if (Get-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $old -Confirm:$false }
    }
    $runner = Join-Path $PSScriptRoot 'run-daily.ps1'
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`" -Limit $Limit" -WorkingDirectory $Root
    $trigger = New-ScheduledTaskTrigger -Daily -At $At
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
        -Description "Sends data broker deletion letters and reads replies ($AppName)." -Force | Out-Null
    Write-Host "Done. It shows in Task Scheduler as ""$TaskName"". Logs go to $LogDir"
}

Write-Host "`n== 6. Desktop shortcut ==" -ForegroundColor Cyan
$desktop = [Environment]::GetFolderPath('Desktop')
$shell = New-Object -ComObject WScript.Shell
foreach ($old in @('Data broker dashboard.lnk')) {   # from before the rename
    $path = Join-Path $desktop $old
    if ((Test-Path $path) -and $shell.CreateShortcut($path).Arguments -like '*dashboard.ps1*') { Remove-Item $path }
}
$link = $shell.CreateShortcut((Join-Path $desktop "$AppName.lnk"))
$link.TargetPath = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
$link.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $PSScriptRoot 'dashboard.ps1')`""
$link.WorkingDirectory = $Root
$link.IconLocation = (Join-Path $env:WINDIR 'System32\shell32.dll') + ',21'
$link.Description = "Open the $AppName dashboard"
$link.Save()
Write-Host "Added ""$AppName"" to your desktop. It opens the dashboard: where everything stands, and a button for everything."

Write-Host "`n== All set ==" -ForegroundColor Green
Write-Host "Open the dashboard from the ""$AppName"" shortcut on your desktop."
Write-Host 'Some brokers only take requests through a form on their website. They show under "Forms to do" in the dashboard,'
Write-Host 'and its "Set up the browser button" fills those forms in for you with one click.'
Write-Host 'To stop everything later: powershell -ExecutionPolicy Bypass -File windows\remove.ps1'
if (Ask-YesNo 'Open the dashboard now?') {
    Start-Process -FilePath $link.TargetPath -ArgumentList $link.Arguments -WorkingDirectory $Root
}
