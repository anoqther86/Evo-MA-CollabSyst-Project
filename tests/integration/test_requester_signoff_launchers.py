"""The requester can sign stopped work without agent credentials or execution services."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[2]
DECISIONS = [
    (["--decision", "accept-current"], True),
    (["--decision=accept-current"], True),
    (["--decision=revise", "--feedback", "accept-current"], False),
]


@pytest.mark.skipif(os.name == "nt", reason="Ubuntu classroom launcher")
@pytest.mark.parametrize(("options", "offline"), DECISIONS)
def test_linux_signoff_launcher(tmp_path, options, offline):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("Bash is not installed")

    python = tmp_path / "fake-python"
    python.write_bytes(b"#!/usr/bin/env bash\nprintf '%s\\n' \"$@\"\n")
    python.chmod(0o700)
    env = {**os.environ, "EVO_TEAM_PYTHON": python.as_posix(), "EVO_MANUAL_ROOT": tmp_path.as_posix()}
    env.pop("EVO_CODE_RUNNER_SOCKET", None)
    result = subprocess.run(
        [bash, "scripts/local/scenario-team.sh", "review-delivery", "sample", *options],
        cwd=ROOT, env=env, text=True, capture_output=True, timeout=12,
    )
    if offline:
        assert result.returncode == 0, result.stderr
        assert result.stdout.splitlines() == ["-m", "evo_ma", "team", "review-delivery", "--session", "sample", *options]
    else:
        # This group deliberately has no deployment for the execution service.
        assert result.returncode != 0 and "runner.lock" in result.stderr


@pytest.mark.skipif(os.name != "nt", reason="Windows classroom launcher")
@pytest.mark.parametrize(("options", "offline"), DECISIONS)
def test_windows_signoff_launcher(tmp_path, options, offline):
    wrapper = tmp_path / "probe.ps1"
    wrapper.write_text("""
        $ErrorActionPreference = 'Stop'
        $launcher = (Resolve-Path 'scripts/local/ScenarioTeam.ps1').Path
        $keyHelper = Join-Path (Split-Path $launcher) 'Invoke-RoleBWithKey.ps1'
        Set-Item -Path "Function:global:$env:SystemRoot\\System32\\wsl.exe" -Value { 'Direct' }
        Set-Item -Path "Function:global:$keyHelper" -Value { param($Provider) "Credential helper: $Provider" }
        $global:LASTEXITCODE = 0
        & $launcher review-delivery sample @args
    """)
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(wrapper), *options],
        cwd=ROOT, text=True, capture_output=True, timeout=12,
        env={k:v for k,v in os.environ.items() if k != "EVO_TEAM_PROVIDER"},
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ("Direct" if offline else "Credential helper: deepseek")


@pytest.mark.skipif(os.name == "nt", reason="Ubuntu classroom launcher")
@pytest.mark.parametrize(("provider", "marker", "model", "base_url"), [
    ("", "", "deepseek-v4-pro", "https://api.deepseek.com/v1"),
    ("hkgai", "hkgai", "t2_hkgai-v3_fp8_1m_e10", "https://api1.hkgai.net"),
    ("deepseek", "hkgai", None, None),
])
def test_active_team_selects_bound_credential_and_official_model(tmp_path, provider, marker, model, base_url):
    interpreter = tmp_path / "print-route"
    interpreter.write_text('#!/bin/sh\nprintf "%s %s" "$EVO_MODEL" "$EVO_LLM_BASE_URL"\n')
    interpreter.chmod(0o700)
    env = {**os.environ, "EVO_TEAM_PYTHON":str(interpreter), "EVO_MANUAL_ROOT":str(tmp_path),
           "EVO_TEAM_PROVIDER":provider, "EVO_LLM_CREDENTIAL_PROVIDER":marker,
           "EVO_LLM_API_KEY":"offline-dummy" if marker else ""}
    p = subprocess.run(["bash","scripts/local/scenario-team.sh","chat","sample"], cwd=ROOT, env=env,
                       text=True, capture_output=True, timeout=10)
    if model:
        assert p.returncode == 0 and p.stdout == f"{model} {base_url}"
    else:
        assert p.returncode != 0 and "Use the saved deepseek credential" in p.stderr
