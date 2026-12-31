"""Broken native version queries must not stop the prerequisite inventory."""
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell environment handling")
def test_visual_studio_setup_preserves_empty_git_config_value(tmp_path):
    tools = tmp_path / "Common7" / "Tools"
    tools.mkdir(parents=True)
    (tools / "VsDevCmd.bat").write_text("@echo off\nset EMTG_TEST_VS=ready\n")
    script = tmp_path / "setup.ps1"
    script.write_text(r"""
$ErrorActionPreference = 'Stop'
. .\scripts\windows-environment.ps1
function Get-EmtgVisualStudio { [pscustomobject]@{ installationPath = $PSScriptRoot } }
Initialize-EmtgVisualStudio
if ($env:EMTG_TEST_VS -ne 'ready') { throw 'Missing toolchain environment' }
if ($null -eq $env:GIT_CONFIG_VALUE_0) { throw 'Deleted empty Git setting' }
""")
    env = dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="test.empty",
               GIT_CONFIG_VALUE_0="")
    env.pop("PSMODULEPATH", None)
    run = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell prerequisite checks")
def test_preflight_aggregates_failing_native_version_queries(tmp_path):
    def quote(path):
        return "'" + str(path).replace("'", "''") + "'"

    stub = tmp_path / "broken-tool.cmd"
    stub.write_text("@echo off\necho simulated unusable prerequisite 1>&2\nexit /b 42\n")
    script = tmp_path / "preflight.ps1"
    script.write_text(f"""
$ErrorActionPreference = 'Stop'
. {quote(ROOT / 'scripts/windows-environment.ps1')}
foreach ($Name in @('cmake', 'ninja', 'python')) {{ Set-Alias $Name {quote(stub)} }}
try {{
    Assert-EmtgPrerequisites
    throw 'Unexpected preflight success'
}} catch {{
    $Message = $_.Exception.Message
    if ($Message -notmatch 'Missing or incompatible prerequisites:' -or
        $Message -notmatch 'cmake 3.25' -or $Message -notmatch 'ninja 1.10' -or
        $Message -notmatch 'python 3.12') {{ throw $Message }}
}}
if ($ErrorActionPreference -ne 'Stop') {{ throw 'Caller error preference changed' }}
""")
    env = dict(os.environ)
    env.pop("PSMODULEPATH", None)
    run = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell prerequisite checks")
def test_qualification_rejects_other_python_minor_versions(tmp_path):
    def quote(path):return "'"+str(path).replace("'","''")+"'"
    stub=tmp_path/"python.cmd"
    stub.write_text("@echo off\necho Python 3.13.0\nexit /b 0\n")
    script=tmp_path/"preflight.ps1"
    script.write_text(f"""
. {quote(ROOT/'scripts/windows-environment.ps1')}
Set-Alias python {quote(stub)}
try {{ Assert-EmtgPrerequisites; throw 'Unexpected success' }}
catch {{ if ($_.Exception.Message -notmatch 'python 3.12.x') {{ throw }} }}
""")
    env=dict(os.environ);env.pop("PSMODULEPATH",None)
    result=subprocess.run(["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-File",str(script)],
                           env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr
