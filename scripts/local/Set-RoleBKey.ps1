[CmdletBinding()]
param(
    [ValidateSet('deepseek', 'hkust-deepseek', 'hkgai')]
    [string]$Provider = 'hkgai',
    [switch]$PrepareOnly
)

$ErrorActionPreference = 'Stop'
# Select this PowerShell installation's own module, even when a parent process
# passed a PSModulePath containing modules from another PowerShell version.
Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1') -ErrorAction Stop
if (-not [System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::Windows)) {
    throw 'Run this credential setup in Windows PowerShell.'
}
$vault = Join-Path $env:LOCALAPPDATA 'EvoCollab\credentials'
[System.IO.Directory]::CreateDirectory($vault) | Out-Null
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
$accessSection = [System.Security.AccessControl.AccessControlSections]::Access
$acl = [System.Security.AccessControl.DirectorySecurity]::new($vault, $accessSection)
$acl.SetAccessRuleProtection($true, $false)
foreach ($existingRule in @($acl.GetAccessRules($true, $false, [System.Security.Principal.SecurityIdentifier]))) {
    $acl.RemoveAccessRuleSpecific($existingRule)
}
$rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
    $sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow'
)
$acl.AddAccessRule($rule)
# Persist only the DACL. Set-Acl can request audit/security privileges that an
# ordinary interactive user does not possess. Never modify the owner or SACL.
$directoryInfo = [System.IO.DirectoryInfo]::new($vault)
if ($PSVersionTable.PSVersion.Major -ge 6) {
    [System.IO.FileSystemAclExtensions]::SetAccessControl($directoryInfo, $acl)
} else {
    $directoryInfo.SetAccessControl($acl)
}
$verifiedAcl = [System.Security.AccessControl.DirectorySecurity]::new($vault, $accessSection)
$verifiedRules = @($verifiedAcl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]))
if (-not $verifiedAcl.AreAccessRulesProtected -or $verifiedRules.Count -ne 1 -or
    $verifiedRules[0].IdentityReference.Value -ne $sid.Value -or
    $verifiedRules[0].AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow -or
    ($verifiedRules[0].FileSystemRights -band [System.Security.AccessControl.FileSystemRights]::FullControl) -ne
    [System.Security.AccessControl.FileSystemRights]::FullControl) {
    throw 'Credential directory access verification failed.'
}
if ($PrepareOnly) {
    Write-Output 'CREDENTIAL_DIRECTORY_ACCESS_VERIFIED'
    return
}

$secret = Read-Host "Paste the $Provider API key once (hidden input)" -AsSecureString
if ($secret.Length -lt 8) { throw 'The API key appears empty or incomplete.' }
$ciphertext = ConvertFrom-SecureString -SecureString $secret
$record = [ordered]@{
    version = 1
    provider = $Provider
    protected_with = 'Windows DPAPI CurrentUser'
    created_at_utc = [DateTime]::UtcNow.ToString('o')
    ciphertext = $ciphertext
}
$target = Join-Path $vault ($Provider + '.json')
$temporary = Join-Path $vault ([Guid]::NewGuid().ToString('N') + '.tmp')
try {
    $record | ConvertTo-Json | Set-Content -LiteralPath $temporary -Encoding UTF8
    if (Test-Path -LiteralPath $target -PathType Leaf) {
        # A plain $null binds to an empty backup path in PowerShell.
        [System.IO.File]::Replace($temporary, $target, [System.Management.Automation.Language.NullString]::Value)
    } else {
        [System.IO.File]::Move($temporary, $target)
    }
} finally {
    if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
    $secret.Dispose()
    Remove-Variable ciphertext, record -ErrorAction SilentlyContinue
}
Write-Host "Saved encrypted $Provider credential for this Windows account."
Write-Host 'Future trusted launches can reuse it without entering the key again.'
