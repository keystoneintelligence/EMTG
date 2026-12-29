import hashlib
import os
from pathlib import Path
import subprocess
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

def test_results_import_needs_only_standard_library(tmp_path):
    code = "import sys; sys.path.insert(0, %r); from PyEMTG.Results import EMTGResultParser; r=EMTGResultParser().parse('absent.emtg'); assert not r.complete; assert not any('OuterLoop' in n for n in sys.modules)" % str(ROOT)
    subprocess.run([sys.executable, '-I', '-S', '-c', code], cwd=tmp_path, check=True)

def test_legacy_parser_is_a_reexport():
    from PyEMTG.Results import EMTGResultParser, ParsedEMTGResult
    from PyEMTG.OuterLoop.evaluator import EMTGResultParser as old_parser, ParsedEMTGResult as old_result
    assert EMTGResultParser is old_parser
    assert ParsedEMTGResult is old_result

def test_inventory_has_explicit_missing_context_and_per_journey_frames(tmp_path):
    from PyEMTG.Results import artifact_inventory
    native = tmp_path / 'mission.emtg'
    native.write_text('Journey: 0\nCentral Body: Sun\nFrame: ICRF\nJourney: 1\nCentral Body: Mars\nFrame: J2000_BCI\n')
    inventory = artifact_inventory({'emtg-output': native, 'options': tmp_path/'absent.emtgopt'})
    assert inventory['schema_version'] == 'emtg-artifacts/v1'
    output, missing = inventory['artifacts']
    assert output['sha256'] == hashlib.sha256(native.read_bytes()).hexdigest()
    assert output['journeys'] == [{'journey': '0', 'central_body': 'Sun', 'frame': 'ICRF'}, {'journey': '1', 'central_body': 'Mars', 'frame': 'J2000_BCI'}]
    assert output['time_system'] is None
    assert output['units']['position'] == 'km'
    assert missing['status'] == 'missing'
    assert missing['sha256'] is None
    assert missing['journeys'] == []
    assert missing['units'] == {}


@pytest.mark.parametrize("retained, best, first, feasible", [
    (True, 0, 0, True),
    (True, 0, 1, True),
    (False, 0, 0, False),
    (False, 0, 1, True),
    (False, 2, 0, True),
])
def test_result_source_keeps_solver_statistics_separate(tmp_path, monkeypatch, retained, best, first, feasible):
    from PyEMTG.Results import EMTGResultParser
    monkeypatch.syspath_prepend(str(ROOT / "testatron"))
    from adaptive_ab_campaign import RunResult, parse_run_output

    source = "Mission result source: feasible initial guess (before solution attempts)\n" if retained else ""
    report = (
        f"J = -0.18834\n{source}"
        "Number of solution attempts: 2\n"
        f"Solution attempt that produced a feasible solution with the best objective value: {best}\n"
        "Time to completion of solution attempt that produced a feasible solution (seconds): 0\n"
        f"Was first NLP solve feasible: {first}\n"
        "Objective function value from first NLP solve: -0.14788\n"
    )
    path = tmp_path / "case.emtg"
    path.write_text(report, encoding="utf8")
    parser = EMTGResultParser()
    result = parser.parse(path)
    assert result.complete and result.feasible is feasible
    assert result.objective == -0.18834
    assert result.metrics["optimizer_retained_initial_guess"] is retained
    assert result.metrics["optimizer_best_feasible_attempt"] == best
    assert result.metrics["optimizer_first_nlp_feasible"] == bool(first)
    assert result.metrics["optimizer_first_nlp_objective"] == -0.14788
    assert result.metrics["optimizer_time_to_best_seconds"] == 0
    assert not parser.parse(path, failure_file=True).feasible

    def campaign():
        run = RunResult("fixed", 1, 0, 0, 1.0, str(tmp_path), "case.emtgopt")
        return parse_run_output(run, "case")

    parsed = campaign()
    assert parsed.feasible is feasible
    assert parsed.failure_category == (None if feasible else "reported_infeasible")
    failure = path.rename(tmp_path / "FAILURE_case.emtg")
    assert not parser.parse(failure).feasible
    assert campaign().failure_category == "infeasible_output"
