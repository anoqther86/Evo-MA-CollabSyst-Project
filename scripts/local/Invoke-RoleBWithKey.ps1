[CmdletBinding()]
param(
    [ValidateSet('deepseek', 'hkust-deepseek', 'hkgai')]
    [string]$Provider = 'hkgai',
    [Parameter(Mandatory = $true)]
    [string[]]$WslArguments
)

$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1') -ErrorAction Stop
$vault = Join-Path $env:LOCALAPPDATA 'EvoCollab\credentials'
$path = Join-Path $vault ($Provider + '.json')
if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
    throw 'First run Set-RoleBKey.ps1 in Windows PowerShell to store your key.'
}
$record = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
if ($record.version -ne 1 -or $record.provider -ne $Provider) { throw 'Credential record is inconsistent.' }
$secret = ConvertTo-SecureString -String $record.ciphertext
$pointer = [IntPtr]::Zero
$previousKey = [Environment]::GetEnvironmentVariable('EVO_LLM_API_KEY', 'Process')
$previousProvider = [Environment]::GetEnvironmentVariable('EVO_LLM_CREDENTIAL_PROVIDER', 'Process')
$previousWslEnv = [Environment]::GetEnvironmentVariable('WSLENV', 'Process')
try {
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    $env:EVO_LLM_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    $env:EVO_LLM_CREDENTIAL_PROVIDER = $Provider
    $entries = @($previousWslEnv -split ':' | Where-Object { $_ -and $_ -notmatch '^EVO_LLM_(?:API_KEY|CREDENTIAL_PROVIDER)(?:/|$)' })
    $env:WSLENV = ($entries + 'EVO_LLM_API_KEY/u' + 'EVO_LLM_CREDENTIAL_PROVIDER/u') -join ':'
    # WslArguments is a trusted human/controller launch configuration. The key
    # travels only in the child environment, never in arguments or a JSON task.
    & "$env:SystemRoot\System32\wsl.exe" @WslArguments
    $code = $LASTEXITCODE
} finally {
    [Environment]::SetEnvironmentVariable('EVO_LLM_API_KEY', $previousKey, 'Process')
    [Environment]::SetEnvironmentVariable('EVO_LLM_CREDENTIAL_PROVIDER', $previousProvider, 'Process')
    [Environment]::SetEnvironmentVariable('WSLENV', $previousWslEnv, 'Process')
    if ($pointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    $secret.Dispose()
    Remove-Variable record -ErrorAction SilentlyContinue
}
exit $code
