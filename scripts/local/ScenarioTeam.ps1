# Run this checkout's scenario CLI on the configured Ubuntu host.
$ErrorActionPreference = 'Stop'
$usage = @'
ScenarioTeam.ps1 create GROUP TEACHER_FOLDER [--leader-id ACTOR_ID] [--session-seconds 600]
New groups have up to 600 seconds from the first task, including questions, feedback and retries.
ScenarioTeam.ps1 start GROUP [--material FILE ...]
ScenarioTeam.ps1 status GROUP
ScenarioTeam.ps1 git GROUP --run-id RUN --decision prepare|approve|deny [--action-hash HASH]
ScenarioTeam.ps1 COMMAND GROUP [team CLI options ...]
New DeepSeek groups use deepseek-flash by default. Set EVO_TEAM_MODEL to deepseek-v4-pro to select Pro.
Set EVO_TEAM_PROVIDER to hkgai to use the current course gateway with the school credential.
Keep the same provider when reopening a group. The saved model and gateway stay bound to that group.
'@
if (-not $args.Count -or $args[0] -in @('help','--help','-h')) {
    Write-Output $usage
    exit 0
}
if ($args.Count -lt 2) { throw $usage }
$command = [string]$args[0]
$commands = @('prepare','create','start','post','status','resume','update','compose','reply','export','artifact','private','chat','review-delivery','git')
if ($command -notin $commands) { throw $usage }

function Convert-TeamPath([string]$PathName) {
    if ($PathName.StartsWith('/')) { return $PathName }
    $path = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($PathName)
    if ($path -notmatch '^[A-Za-z]:\\') { throw "Use a local Windows or Linux path: $PathName" }
    return "/mnt/" + $path.Substring(0, 1).ToLowerInvariant() + ($path.Substring(2) -replace '\\','/')
}
$script = Convert-TeamPath (Join-Path $PSScriptRoot 'scenario-team.sh')
$forward = @($command, [string]$args[1])
$decision = $null
for ($i = 2; $i -lt $args.Count; $i++) {
    $value = [string]$args[$i]
    if ($command -eq 'review-delivery') {
        if ($value -ceq '--decision') { $decision = $args[$i+1] }
        elseif ($value.StartsWith('--decision=')) { $decision = $value.Substring('--decision='.Length) }
    }
    if (($command -eq 'create' -and $i -eq 2) -or
        ($i -gt 2 -and $args[$i-1] -in @('--material','--goal-file','--message-file','--answer-file','--download-dir','--evidence-dir','--feedback-file','--explain-file','--work-change-file','--case'))) {
        $value = Convert-TeamPath $value
    }
    $forward += $value
}
$provider = if ($env:EVO_TEAM_PROVIDER) { $env:EVO_TEAM_PROVIDER } else { 'deepseek' }
if ($provider -cnotin @('deepseek','hkgai')) { throw 'Set EVO_TEAM_PROVIDER to deepseek or hkgai.' }
$wslArgs = @('-d','Ubuntu-24.04','--exec','env',"EVO_TEAM_PROVIDER=$provider")
if ($command -eq 'create' -and $provider -eq 'deepseek' -and $env:EVO_TEAM_MODEL) {
    if ($env:EVO_TEAM_MODEL -cnotin @('deepseek-flash','deepseek-v4-pro')) { throw 'Choose a supported DeepSeek model.' }
    $wslArgs += "EVO_TEAM_MODEL=$env:EVO_TEAM_MODEL"
}
$wslArgs += @('bash',$script) + $forward
if ($command -in @('prepare','status','export','artifact','update','compose','git') -or $decision -ceq 'accept-current') {
    & "$env:SystemRoot\System32\wsl.exe" @wslArgs
} else {
    & (Join-Path $PSScriptRoot 'Invoke-RoleBWithKey.ps1') -Provider $provider -WslArguments $wslArgs
}
exit $LASTEXITCODE
