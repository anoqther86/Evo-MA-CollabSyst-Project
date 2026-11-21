[CmdletBinding(DefaultParameterSetName='Trial')]
param(
    [Parameter(Mandatory)][string]$OutputDir,
    [Parameter(Mandatory, ParameterSetName='Trial')][ValidateSet('s1t1','s1t2','s2t1','s2t2','s3t1','s3t2','local-files','prompt-only','missing-file','design-brief')][string[]]$CaseId,
    [Parameter(Mandatory, ParameterSetName='Step')][string]$Packet,
    [Parameter(Mandatory, ParameterSetName='Audit')][ValidateSet('campus-good','campus-error','routing-good','routing-error','campus-fresh','routing-fresh','routing-length','routing-resume','routing-scope')][string]$AuditCase,
    [Parameter(Mandatory, ParameterSetName='Metadata')][ValidateSet('good','publisher','fact','whole','quotation','fresh','replay')][string]$MetadataCase,
    [Parameter(ParameterSetName='Metadata')][string]$DraftRun,
    [Parameter(Mandatory, ParameterSetName='Coverage')][ValidateSet('campus-good','campus-missing','loan-good','loan-reordered','loan-missing')][string]$CoverageCase,
    [Parameter(Mandatory, ParameterSetName='Transfer')][ValidateSet('oral-history','fruit-crates','night-ferry','attendance-pilot')][string]$TransferCase,
    [Parameter(Mandatory, ParameterSetName='Transfer')][ValidateSet('original','omission')][string]$TransferPhase,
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
if ($PSCmdlet.ParameterSetName -eq 'Transfer') {
    $runner = Join-Path $PSScriptRoot 'course_final_transfer.py'
    $arguments = @('-B', '-X', 'utf8', $runner, '--case', $TransferCase, '--phase', $TransferPhase, '--output', $OutputDir, '--max-calls', $MaxCalls)
} elseif ($PSCmdlet.ParameterSetName -eq 'Coverage') {
    $runner = Join-Path $PSScriptRoot 'course_coverage_cases.py'
    $arguments = @('-B', '-X', 'utf8', $runner, '--case', $CoverageCase, '--output', $OutputDir, '--max-calls', $MaxCalls)
} elseif ($PSCmdlet.ParameterSetName -eq 'Metadata') {
    $runner = Join-Path $PSScriptRoot 'course_metadata_cases.py'
    $arguments = @('-B', '-X', 'utf8', $runner, '--case', $MetadataCase, '--output', $OutputDir, '--max-calls', $MaxCalls)
    if ($DraftRun) { $arguments += @('--draft-run', $DraftRun) }
} elseif ($PSCmdlet.ParameterSetName -eq 'Audit') {
    $runner = Join-Path $PSScriptRoot 'course_audit_trials.py'
    $arguments = @('-B', '-X', 'utf8', $runner, '--case', $AuditCase, '--output', $OutputDir, '--max-calls', $MaxCalls)
} elseif ($Preflight) {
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
