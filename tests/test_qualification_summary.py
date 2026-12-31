"""Requested expensive tests cannot turn skipped XML into release evidence."""
import importlib.util
import json
from pathlib import Path
import pytest


@pytest.fixture
def summary():
    script = Path(__file__).resolve().parents[1] / "scripts/summarize-qualification.py"
    spec = importlib.util.spec_from_file_location("summary", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("xml,passed", [
    (None,False), ("<broken>",False),
    ("<testsuite><testcase><skipped/></testcase></testsuite>",False),
    ("<testsuite/>",False),
    ("<testsuite>"+'<testcase/>'*4+"</testsuite>",True),
    ("<testsuite>"+'<testcase/>'*3+"</testsuite>",False),
])
def test_aeps_accounting(summary, tmp_path, xml, passed):
    (tmp_path/"commands.json").write_text(json.dumps([{"name":"aeps","exit_code":0}]))
    if xml is not None:(tmp_path/"aeps.xml").write_text(xml)
    assert summary.summarize(tmp_path)["passed"] is passed


def write_evidence(root, names):
    commands = [{"name": name, "exit_code": 0} for name in names]
    (root / "commands.json").write_text(json.dumps(commands))
    for suite, count in (("python", 1), ("fast", 7), ("release", 42),
                         ("bounded-native", 8), ("aeps", 4), ("package", 2)):
        xml = "<testsuite>" + "<testcase/>" * count + "</testsuite>"
        (root / f"{suite}.xml").write_text(xml)


BOUNDED = ("provenance-before", "provenance-staged", "universe", "bounded-native")
FAST = ("python", "fast-configure", "fast-build", "fast-ctest")


def test_bounded_evidence_does_not_qualify_a_release(summary, tmp_path):
    write_evidence(tmp_path, BOUNDED)
    result = summary.summarize(tmp_path, "bounded")
    assert result["scope"] == "bounded" and result["passed"]
    assert result["suites"]["bounded-native"]["passed"] == 8
    full = summary.summarize(tmp_path, "full")
    assert not full["passed"]
    assert "aeps: missing qualification step" in full["failures"]
    assert "offline-identity: missing qualification step" in full["failures"]


@pytest.mark.parametrize("missing", BOUNDED)
def test_bounded_requires_each_command_even_with_valid_xml(summary, tmp_path, missing):
    write_evidence(tmp_path, [name for name in BOUNDED if name != missing])
    assert not summary.summarize(tmp_path, "bounded")["passed"]


@pytest.mark.parametrize("last", ["", "<skipped/>", "<failure/>", "<error/>"])
def test_bounded_rejects_missing_or_unsuccessful_case(summary, tmp_path, last):
    write_evidence(tmp_path, BOUNDED)
    cases = "<testcase/>" * 7
    if last:
        cases += f"<testcase>{last}</testcase>"
    (tmp_path / "bounded-native.xml").write_text(f"<testsuite>{cases}</testsuite>")
    assert not summary.summarize(tmp_path, "bounded")["passed"]


def test_fast_and_full_scopes_accept_complete_evidence(summary, tmp_path):
    write_evidence(tmp_path, FAST)
    assert summary.summarize(tmp_path, "fast")["passed"]
    write_evidence(tmp_path, (*FAST, *BOUNDED, "release-ctest", "aeps", "provenance-package",
                              "package", "dll-audit", "path-audit", "offline-build", "offline-identity"))
    assert summary.summarize(tmp_path, "full")["passed"]
