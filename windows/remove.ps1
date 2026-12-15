# Stop the daily run and forget the saved app password. Your letters and request history are kept.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

$removed = $false
foreach ($name in @($TaskName) + $OldTaskNames) {
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
        Write-Host "Removed the task ""$name""."
        $removed = $true
    }
}
if (-not $removed) { Write-Host 'No scheduled task to remove.' }

if (Test-Path $SecretFile) {
    Remove-Item $SecretFile
    Write-Host 'Deleted the saved app password. Also revoke it in your email account''s security settings.'
} else { Write-Host 'No saved app password.' }

Write-Host "Your requests and letters are still in $FdbHome."
