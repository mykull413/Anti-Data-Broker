# Stop the daily run and forget the saved app password. Your letters and request history are kept.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed the task ""$TaskName""."
} else { Write-Host 'No scheduled task to remove.' }

if (Test-Path $SecretFile) {
    Remove-Item $SecretFile
    Write-Host 'Deleted the saved app password. Also revoke it in your email account''s security settings.'
} else { Write-Host 'No saved app password.' }

Write-Host "Your requests and letters are still in $FdbHome."
