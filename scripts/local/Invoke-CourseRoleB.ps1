[CmdletBinding(DefaultParameterSetName='Trial')]
param(
    [Parameter(Mandatory)][string]$OutputDir,
    [Parameter(Mandatory, ParameterSetName='Trial')][ValidateSet('s1t1','s1t2','s2t1','s2t2','s3t1','s3t2','local-files','prompt-only','missing-file','design-brief')][string[]]$CaseId,
    [Parameter(Mandatory, ParameterSetName='Step')][string]$Packet,
    [Parameter(Mandatory, ParameterSetName='Check')][switch]$Preflight,
    [Parameter(ParameterSetName='Trial')][switch]$ContinueTrial,
    [Parameter(ParameterSetName='Trial')][switch]$LastRevision,
    [ValidateRange(1,1000)][int]$MaxCalls = 12
)
$ErrorActionPreference = 'Stop'
$repo = (Get-Item -LiteralPath $PSScriptRoot).Parent.Parent.FullName
$python = Join-Path (Split-Path $repo -Parent) '.venv\Scripts\python.exe'
$runner = Join-Path $PSScriptRoot 'course_trial.py'
$arguments = @('-B', '-X', 'utf8', $runner, '--output', $OutputDir, '--max-calls', $MaxCalls)
if ($ContinueTrial) { $arguments += '--continue-trial' }
if ($LastRevision) { $arguments += '--last-revision' }
if ($Preflight) {
    $arguments += '--preflight'
} elseif ($PSCmdlet.ParameterSetName -eq 'Step') {
    $arguments += @('--packet', $Packet)
} else {
    foreach ($id in $CaseId) { $arguments += @('--case', $id) }
}
Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1') -ErrorAction Stop
$record = Get-Content -LiteralPath (Join-Path $env:LOCALAPPDATA 'EvoCollab\credentials\hkgai.json') -Raw | ConvertFrom-Json
if ($record.provider -ne 'hkgai' -or $record.version -ne 1) { throw 'Expected the saved course HKGAI credential.' }
$secret = ConvertTo-SecureString -String $record.ciphertext
$pointer = [IntPtr]::Zero
$variables = @('EVO_LLM_API_KEY', 'EVO_LLM_CREDENTIAL_PROVIDER', 'MID_HKGAI_APPTAINER')
$previous = @{}
foreach ($name in $variables) { $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
try {
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    $env:EVO_LLM_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    $env:EVO_LLM_CREDENTIAL_PROVIDER = 'hkgai'
    $env:MID_HKGAI_APPTAINER = '1'
    & $python @arguments
    $result = $LASTEXITCODE
} finally {
    foreach ($name in $variables) { [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process') }
    if ($pointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    $secret.Dispose()
}
exit $result
