# Open the dashboard: a page in your browser with where everything stands and a button for every command.
# It reads your saved app password so its send and inbox buttons work. Close this window to stop it.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
$Host.UI.RawUI.WindowTitle = 'Data broker dashboard (close to stop)'

$password = Read-AppPassword
try {
    # The password lives only in this window's environment, for as long as the dashboard runs.
    if ($password) { $env:FDB_SMTP_PASS = $password }
    $password = $null
    Set-Location -LiteralPath $Root
    $ErrorActionPreference = 'Continue'
    Invoke-Tool dashboard
}
finally {
    Remove-Item Env:FDB_SMTP_PASS -ErrorAction SilentlyContinue
}
