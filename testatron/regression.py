"""Reproducible Testatron reference replay and native mission acceptance."""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

from comparatron import differences, read_report, require
from mission_checks import MISSIONS, check_closure, check_solution, close, validate_result

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TESTS = HERE / "tests"
FIXTURE = ROOT / "tests/fixtures/testatron"
sys.path.insert(0, str(ROOT / "scripts"))
from prepare_test_ephemeris import prepare, sha256


def stage(output):
    universe = output / "universe"
    prepare(universe)
    archive = FIXTURE / "ref.bsp.gz"
    require(sha256(archive) == "7510e650347c5ebd7259743d39c70f9161465a8d7ba5bf92cfa7a8d053930809",
            "Testatron archive checksum mismatch")
    folder = universe / "ephemeris_files"
    supplemental = folder / "ref.bsp"
    supplemental.write_bytes(gzip.decompress(archive.read_bytes()))
    require(sha256(supplemental) == "057f42123769b15d94ca8ebe3cbd8aee0d3112ed8b106846dc6fb6b40656b11e",
            "Testatron kernel checksum mismatch")
    return universe


def text_hash(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def inventory():
    refs = json.loads((FIXTURE / "references.json").read_text(encoding="utf-8"))
    require(len(refs) == 137, "Expected 137 NASA cases")
    missions = {"mission_tests/" + name for name in MISSIONS}
    found = {p.relative_to(TESTS).with_suffix("").as_posix()
             for p in TESTS.rglob("*.emtgopt")
             if p.parent.name != "integration_asteroid_missions"}
    require(found == refs.keys() | missions,
            f"Inventory mismatch: {sorted(found ^ (refs.keys() | missions))}")
    for case, entry in refs.items():
        for extension, key in ((".emtgopt", "options"), (".emtg", "truth")):
            require(text_hash(TESTS / (case + extension)) == entry[key + "_sha256"],
                    f"{case}{extension} differs from the pinned NASA corpus")
    return refs


def replay_options(case, source, truth):
    """Use NASA's solved X, not its sometimes different initial guess.

    Check the actual X and descriptions against truth again after execution.
    """
    values = iter(truth["X"])

    def block(match):
        def assign(row):
            value = next(values, None)
            require(value is not None, "Too many trial-vector entries")
            return row[1] + repr(value)
        return re.sub(r"(?m)^([^#\n,]+,).*$", assign, match[0])

    source = re.sub("BEGIN_TRIALX.*?END_TRIALX", block, source, flags=re.S)
    require(next(values, None) is None, "Incomplete trial vector")
    settings = {"run_inner_loop": 0}
    if not re.search("^LaunchVehicleKey ", source, re.M):
        settings["LaunchVehicleKey"] = "Atlas_V_401"
    name = Path(case).name
    if name in ("spacecraft_LT_powerFile", "spacecraft_LT_propFile"):
        settings["ElectricPropulsionSystemKey"] = "NSTAR"
    if name == "EarthMars_Depart2-2_Arrive2-2":
        settings["engine_type"] = 0  # obsolete 23, no electric burns
    if re.search("^SpacecraftModelInput 1$", source, re.M):
        settings["SpacecraftOptionsFile"] = ("default.emtg_spacecraftopt" if name == "spacecraft_LT_spacecraftFile"
                                              else "default_2stage.emtg_spacecraftopt")
    if name == "park_to_SOI_FBLT":
        settings.update(earliestPossibleEpoch=59480, latestPossibleEpoch=59530)
    if name == "physicsoptions_add3rdbody":
        settings["latestPossibleEpoch"] = 55350
    return source, settings


def configure(case, universe, truth, quiet=None):
    source = (TESTS / (case + ".emtgopt")).read_text(encoding="utf-8")
    settings = {}
    if truth is not None:
        source, settings = replay_options(case, source, truth)
    if quiet is not None:
        settings["quiet_NLP"] = quiet
    settings.update(mission_name="candidate", NLP_solver_type=2,
                    universe_folder=universe.as_posix(), HardwarePath=(HERE / "HardwareModels").as_posix(),
                    override_working_directory=1, forced_working_directory=".",
                    override_mission_subfolder=1, forced_mission_subfolder=".",
                    short_output_file_names=1, background_mode=1)
    # Some historical inputs assume a case-insensitive filesystem.
    for name in ("Sun", "Earth"):
        source = source.replace("journey_central_body " + name.upper() + "\n",
                                "journey_central_body " + name + "\n")
    source = source.replace("C:/emtg/testatron/universe/", universe.as_posix() + "/")
    body = [line for line in source.splitlines() if not line.split() or line.split()[0] not in settings]
    return "\n".join([f"{k} {v}" for k, v in settings.items()] + body) + "\n"


def write_diff(path, rows):
    with path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(["field", "expected", "actual", "absolute_tolerance"])
        writer.writerows(rows)


def accept(case, folder, entry, truth, universe, metrics, strict=False):
    def reject_nonfinite(value):
        raise ValueError(f"Non-finite solver result {value}")

    result = json.loads((folder / "candidate.result.json").read_text(encoding="utf-8"),
                        parse_constant=reject_nonfinite)
    for key in ("solution_source", "termination_reason", "solver_mode", "converged", "iteration_count",
                "runtime_seconds", "feasible", "objective", "constraint_violation", "bound_violation"):
        metrics[key] = result[key]
    filename = "candidate.emtg" if result["feasible"] else "FAILURE_candidate.emtg"
    require(list(folder.glob("*.emtg")) == [folder / filename], f"Expected exactly {filename}")
    report = read_report(folder / filename)
    metrics["final_mass_kg"] = report["events"][-1]["mass"]
    if truth is None:
        name = Path(case).name
        check_solution(name, report, result)
        metrics.update(check_closure(name, report, sorted((universe / "ephemeris_files").glob("*.bsp"))))
        return

    validate_result(result, report, None)
    historical = list(differences(truth, report))
    metrics["nasa_differences"] = len(historical)
    metrics["nasa_nonbound_differences"] = sum(not path.startswith(("Xlo[", "Xhi["))
                                               for path, *_ in historical)
    if historical:
        write_diff(folder / "nasa.csv", historical)
    regressions = list(differences(truth, report, deltas=entry.get("deltas")))
    if regressions:
        write_diff(folder / "regression.csv", regressions)
        raise ValueError(f"{len(regressions)} changes from Community, first {regressions[0]}")
    require(result["feasible"] is entry["feasible"], "Feasibility classification changed")
    for key in ("constraint_violation", "bound_violation"):
        close(key, result[key], entry[key], 1e-8)
    if strict:
        require(not historical and result["feasible"], "NASA differences or infeasible replay")
    if historical or not result["feasible"]:
        metrics["status"] = "known_difference"
