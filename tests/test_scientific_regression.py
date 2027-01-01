"""Scientific gate tests. CI also injects corruptions into native output copies."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from comparatron import differences, read_report
import regression
from mission_checks import MISSIONS, check_closure, check_solution
from regression import TESTS, configure, inventory
from verify_ci import verify

DRIVER = TESTS.parent / "testatron.py"


@pytest.mark.parametrize("profile", ["full", "missions"])
def test_ci_requires_exact_coverage_even_when_failed_count_is_zero(profile):
    rows = [dict(case="mission_tests/" + name, repeat=index, status="passed", feasible=True,
                 returncode=0, position_km=0, velocity_km_s=0, mass_kg=0)
            for name in MISSIONS for index in range(1, 2 if profile == "full" else 4)]
    if profile == "full":
        rows.extend(dict(case=name, repeat=1, status="known_difference", returncode=0,
                         feasible=entry["feasible"], nasa_differences=1)
                    for name, entry in inventory().items())
    summary = dict(legacy=False, counts={"failed": 0}, results=rows)
    verify(summary, profile)
    last = rows.pop()
    with pytest.raises(ValueError, match="Missing runs"):
        verify(summary, profile)
    rows.append(rows[0])
    with pytest.raises(ValueError, match="extra runs"):
        verify(summary, profile)
    rows[-1] = dict(last, status="failed")
    with pytest.raises(ValueError):
        verify(summary, profile)
    rows[-1] = last
    del rows[0]["position_km"]
    with pytest.raises(ValueError, match="closure"):
        verify(summary, profile)


def test_all_replays_have_pinned_inputs_and_solved_vectors(tmp_path):
    refs = inventory()
    assert len(refs) == 137
    assert len(MISSIONS) == 3
    for case, expected in refs.items():
        truth = read_report(TESTS / (case + ".emtg"))
        options = configure(case, tmp_path, truth)
        assert [line for line in options.splitlines() if line.startswith("run_inner_loop ")] == ["run_inner_loop 0"]
        assert "C:/emtg/testatron/universe/" not in options
        assert "journey_central_body SUN\n" not in options
        assert "journey_central_body EARTH\n" not in options
        assert not list(differences(truth, truth))
        # No field-level baseline may simply suppress a NASA difference.
        assert len(list(differences(truth, truth, deltas=expected.get("deltas")))) == len(expected.get("deltas", {}))


def test_missing_or_edited_truth_is_an_inventory_error(monkeypatch, tmp_path):
    monkeypatch.setattr(regression, "TESTS", tmp_path)
    with pytest.raises(ValueError, match="Inventory mismatch"):
        inventory()


@pytest.mark.parametrize("key", ["x", "vz", "jd", "mass", "type"])
def test_replay_detects_scientific_drift(key):
    ref = read_report(TESTS / "transcription_tests/FBLT_EMintercept.emtg")
    candidate = deepcopy(ref)
    candidate["events"][2][key] = "corrupt" if key == "type" else candidate["events"][2][key] + 100
    mismatch, = differences(ref, candidate)
    assert mismatch[0] == f"events[2].{key}"


def test_replay_deltas_are_checked_not_ignored():
    ref = read_report(TESTS / "transcription_tests/FBLT_EMintercept.emtg")
    candidate = deepcopy(ref)
    candidate["events"][1]["x"] += 200
    known = {"events[1].x": candidate["events"][1]["x"]}
    assert not list(differences(ref, candidate, deltas=known))
    candidate["events"][1]["x"] += 1
    assert list(differences(ref, candidate, deltas=known))
    candidate["events"].pop()
    assert list(differences(ref, candidate))


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", ""])
def test_parser_rejects_nonfinite_and_truncated_fields(tmp_path, bad):
    source = (TESTS / "transcription_tests/FBLT_EMintercept.emtg").read_text()
    p = tmp_path / "bad.emtg"
    p.write_text(source.replace("2454058.51017544", bad, 1))
    with pytest.raises(ValueError):
        read_report(p)
    p.write_text(source.split("Fdescriptions,")[0])
    with pytest.raises(ValueError, match="Missing fields"):
        read_report(p)


def cli(tmp_path, *selection):
    return subprocess.run([sys.executable, DRIVER, "-e", sys.executable, "--output", tmp_path / "out",
                           *selection], cwd=tmp_path, capture_output=True, text=True, timeout=60)


def test_empty_selection_fails_before_output(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    result = cli(tmp_path, "-c", empty)
    assert result.returncode != 0
    assert "Empty Testatron selection" in result.stderr
    assert not (tmp_path / "out").exists()


def test_nonzero_exit_propagates_and_records_rerun_list(tmp_path):
    # Python is a deterministic wrong executable. It rejects the native options.
    result = cli(tmp_path, "-m")
    assert result.returncode == 1
    out = tmp_path / "out"
    summary = json.loads((out / "summary.json").read_text())
    assert summary["counts"]["failed"] == 3
    assert all(r["returncode"] != 0 for r in summary["results"])
    assert set((out / "failed_tests.csv").read_text().splitlines()[1:]) == {
        "mission_tests/" + name for name in MISSIONS}
    # Even a subsequent command with a valid selection cannot reuse stale files.
    assert cli(tmp_path, "--failure", out).returncode != 0


@pytest.fixture(scope="module")
def native():
    if "TESTATRON_RESULTS" not in os.environ:
        pytest.skip("Requires Testatron mission evidence from the native CI job")
    root = Path(os.environ["TESTATRON_RESULTS"]).resolve()
    summary = json.loads((root / "summary.json").read_text())
    assert summary["counts"]["failed"] == 0
    missions = {}
    for r in summary["results"]:
        if not r["case"].startswith("mission_tests/"):
            continue
        assert r["status"] == "passed"
        folder = root / r["folder"]
        missions[Path(r["case"]).name] = (
            read_report(folder / "candidate.emtg"),
            json.loads((folder / "candidate.result.json").read_text()))
    assert missions.keys() == MISSIONS.keys()
    return missions, list((root / "universe/ephemeris_files").glob("*.bsp"))


@pytest.mark.parametrize("name", MISSIONS)
def test_corrupt_interior_state_fails_propagation(native, name):
    missions, kernels = native
    report, result = deepcopy(missions[name])
    check_solution(name, report, result)
    check_closure(name, report, kernels)
    report["events"][3]["y"] += 500
    with pytest.raises(ValueError, match="position_km"):
        check_closure(name, report, kernels)


@pytest.mark.parametrize("key,value", [
    ("converged", False), ("solver", "SNOPT"), ("termination_reason", "iteration_limit"),
    ("solution_source", "initial_guess"), ("selected_attempt", 999), ("objective", -100),
    ("iteration_count", 9999), ("bound_violation", .01), ("constraint_violation", .01),
    ("feasible", False), ("run_completed", False), ("solver_accepted", False),
])
def test_feasible_looking_output_is_not_enough(native, key, value):
    report, result = deepcopy(native[0]["mars_rendezvous"])
    result[key] = value
    with pytest.raises(ValueError):
        check_solution("mars_rendezvous", report, result)


@pytest.mark.parametrize("field", ["mass", "epoch", "constraint", "impulse", "quality"])
def test_corruption_is_not_hidden_by_native_success(native, field):
    report, result = deepcopy(native[0]["mars_rendezvous"])
    if field == "mass":
        report["electric"] += 10
    elif field == "epoch":
        report["events"][-1]["jd"] += .1
    elif field == "constraint":
        report["F"][1] = 2
    elif field == "impulse":
        report["events"][1]["dvx"] += 1
    else:
        report["events"][-1]["mass"] = 2000
    with pytest.raises(ValueError):
        check_solution("mars_rendezvous", report, result)


def test_successful_process_with_damaged_output_fails_driver(native, tmp_path, monkeypatch):
    import testatron as driver

    root = Path(os.environ["TESTATRON_RESULTS"]).resolve()
    summary = json.loads((root / "summary.json").read_text())
    row = next(r for r in summary["results"] if r["case"] == "mission_tests/circular_coast")
    original = root / row["folder"]
    lines = (original / "candidate.emtg").read_text().splitlines()
    i = next(i for i, line in enumerate(lines) if " departure " in line and "|" in line)
    fields = lines[i].split("|")
    fields[12] = str(float(fields[12]) + 1000)
    lines[i] = "|".join(fields)
    damaged = "\n".join(lines)

    def write_bad_output(args, folder, metrics):
        metrics.update(returncode=0, wall_seconds=0.01)
        (folder / "candidate.emtg").write_text(damaged)
        (folder / "candidate.result.json").write_bytes((original / "candidate.result.json").read_bytes())

    out = tmp_path / "negative"
    monkeypatch.setattr(driver, "launch", write_bad_output)
    monkeypatch.setattr(sys, "argv", [str(DRIVER), "-e", sys.executable, "--output", str(out),
                                      "-c", row["case"]])
    assert driver.main() == 1
    failed, = json.loads((out / "summary.json").read_text())["results"]
    assert failed["status"] == "failed"
    assert "position_km" in failed["error"]


def test_timeout_is_bounded_and_counted(tmp_path, monkeypatch):
    import testatron as driver

    def expire(*args, **kwargs):
        assert kwargs["timeout"] == 2
        raise subprocess.TimeoutExpired(args[0], 2)

    out = tmp_path / "timeout"
    from types import SimpleNamespace
    monkeypatch.setattr(driver, "subprocess", SimpleNamespace(run=expire, DEVNULL=subprocess.DEVNULL,
                                                         STDOUT=subprocess.STDOUT))
    monkeypatch.setattr(sys, "argv", [str(DRIVER), "-e", sys.executable, "--output", str(out),
                                      "--timeout", "2", "-c", "mission_tests/circular_coast"])
    assert driver.main() == 1
    failed, = json.loads((out / "summary.json").read_text())["results"]
    assert "TimeoutExpired" in failed["error"]
