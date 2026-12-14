# One scheduled run: refresh the broker list, write the next letters, read replies, chase late brokers, send.
# Task Scheduler runs this every day; you can also run it by hand.
param(
    [int]$Limit = 40,          # new letters per run; 30-50 a day keeps a mailbox clear of spam limits
    [switch]$NoSend,           # write and read only, send nothing
    [switch]$NoInbox           # do not read replies from the mailbox
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$log = Join-Path $LogDir ('auto-' + (Get-Date -Format 'yyyy-MM-dd') + '.log')
# Every line goes in as UTF-8. (Tee-Object and ">>" in Windows PowerShell write UTF-16, which mixed with plain
# lines makes a log that reads as "s e n t   a n d".)
function Write-Log([string]$Line) { Add-Content -Path $log -Value $Line -Encoding UTF8 }

$arguments = @('auto', '--limit', "$Limit")
if (-not $NoSend)  { $arguments += '--send' }
if (-not $NoInbox) { $arguments += '--inbox' }

$password = Read-AppPassword
if (-not $password -and -not $NoSend) {
    Write-Log "$(Get-Date -Format s)  No saved app password: run windows\setup.ps1 first. Running without sending."
    $arguments = $arguments | Where-Object { $_ -ne '--send' -and $_ -ne '--inbox' }
}

try {
    # The password lives only in this process's environment, for the length of this run.
    if ($password) { $env:FDB_SMTP_PASS = $password }
    Write-Log "==== $(Get-Date -Format s)  $($arguments -join ' ')"
    # Windows PowerShell turns each stderr line of a native program into an error record; "Stop" would end the run on the first one.
    $ErrorActionPreference = 'Continue'
    Invoke-Tool @arguments *>&1 | ForEach-Object { $line = "$_"; Write-Log $line; $line }
    Write-Log "==== exit code $LASTEXITCODE"
}
finally {
    Remove-Item Env:FDB_SMTP_PASS -ErrorAction SilentlyContinue
    $password = $null
}

# Keep 60 days of logs.
Get-ChildItem $LogDir -Filter 'auto-*.log' | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-60) } | Remove-Item
