# Shared settings for the Windows scripts. Dot-sourced by setup.ps1, run-daily.ps1 and remove.ps1.

$Root       = Split-Path -Parent $PSScriptRoot
$Tool       = Join-Path $Root 'fuck_data_brokers.py'
$SecretDir  = Join-Path $env:LOCALAPPDATA 'fuck_data_brokers'
$SecretFile = Join-Path $SecretDir 'app-password.dpapi'   # encrypted for this Windows user only (DPAPI)
$TaskName   = 'Data broker removal (daily)'
$FdbHome    = if ($env:FDB_HOME) { $env:FDB_HOME } else { Join-Path $HOME '.fuck_data_brokers' }
$LogDir     = Join-Path $FdbHome 'logs'

function Get-PythonLauncher {
    # The plain "python" command on many Windows PCs is a Microsoft Store placeholder; the "py" launcher is the real thing.
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) { return $py.Source }
    throw 'The Python launcher "py" was not found. Install Python 3 from https://www.python.org/downloads/ and run this again.'
}

function Invoke-Tool {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
    & (Get-PythonLauncher) -3 $Tool @Arguments
}

function Save-AppPassword([System.Security.SecureString]$Secure) {
    New-Item -ItemType Directory -Force -Path $SecretDir | Out-Null
    # With no key, ConvertFrom-SecureString encrypts with DPAPI: only this Windows account on this PC can decrypt it.
    ConvertFrom-SecureString $Secure | Set-Content -Path $SecretFile -Encoding ascii
}

function Read-AppPassword {
    if (-not (Test-Path $SecretFile)) { return $null }
    $secure = (Get-Content $SecretFile -Raw).Trim() | ConvertTo-SecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}
