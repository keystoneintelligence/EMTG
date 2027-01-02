"""PEATSA Community qualification. Keep the archived experiment independent of a local engine."""
from dataclasses import replace
import csv
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import pytest

from PyEMTG.OuterLoop.canonical import file_sha256
from PyEMTG.OuterLoop.model import JourneyPhenotype, MissionPhenotype
from PyEMTG.OuterLoop.seeds import SeedInventory
from PyEMTG.PEATSA import (Campaign, Case, Mode, export_seeds, frontier, from_legacy,
                           import_seeds, load_study, missed_thrust, monte_carlo, run, trades)
from PyEMTG.PEATSA.campaign import exclusive
from PyEMTG.PEATSA.evm import ROOT, prepare_engine, reconstruct, warm_start
from PyEMTG.PEATSA.model import DATE, IMPULSE, descriptions, seeded
from PyEMTG.PEATSA.engine import overlay
from PyEMTG.PEATSA.propagation import propagate
from PyEMTG.PEATSA.report import publish, snapshot
from PyEMTG.PEATSA.studies import design
from PyEMTG.PEATSA.workspace import Workspace, server


@pytest.fixture(scope="module")
def archive():
    return reconstruct()


def test_archive_reproduces_both_frontiers_and_seed_history(archive, tmp_path):
    plan, rows = archive
    assert len(plan.cases) == 72 and len(rows) == 144
    assert [r["case"] for r in rows if "error" in r] == [36]
    assert sum(r["feasible"] for r in rows) == 143
    assert sum(r["seed"] is not None for r in rows) == 72
    assert sum(r["seed"] == r["case"] for r in rows) == 3
    best = frontier(rows)
    assert len(best) == 72 and sum(r["round"] for r in best.values()) == 39
    assert best[36]["round"] == 0
    assert min(best, key=lambda i: best[i]["score"]) == 14
    assert best[14]["score"] == pytest.approx(2.8611790298232975, abs=1e-12)
    assert plan.cases[14].coordinates == {DATE: 61101, IMPULSE: 7}
    live = warm_start(plan, rows)
    assert str(rows[14]["vector"][0]) in live.cases[14].options
    publish(tmp_path, plan, rows, "NASA archive")
    assert len((tmp_path / "docs/Iteration1.csv").read_text().splitlines()) == 73
    assert "/*DATA*/" not in (tmp_path / "index.html").read_text(encoding="utf-8")


def test_archived_launch_declinations(archive):
    """Rotate the printed launch impulse independently of EMTG's reported DEC."""
    from PyEMTG.PEATSA.evm import BASE, archive as open_archive
    plan, rows = archive
    # J2000 mean obliquity, ECLIPJ2000 to the equatorial J2000 frame.
    tilt = math.radians(84381.448 / 3600)
    inside, outside = [], []
    with open_archive() as z:
        assert "LaunchVehicleKey ExampleRocket" in plan.cases[0].options
        vehicles = z.read(BASE + "hardware_models/default.emtg_launchvehicleopt").decode().splitlines()
        rocket, = [line.split() for line in vehicles if line.startswith("ExampleRocket ")]
        lower, upper = map(float, rocket[2:4])
        assert (lower, upper) == (-28.5, 28.5)
        for row in rows:
            if not row["feasible"]:
                continue
            lines = z.read(row["folder"] + "/" + row["filename"]).decode().splitlines()
            launch, = [line.split("|") for line in lines if "|       launch" in line]
            x, y, z_ecl = map(float, launch[18:21])
            dec = math.degrees(math.asin((y * math.sin(tilt) + z_ecl * math.cos(tilt))
                                         / math.hypot(x, y, z_ecl)))
            assert row["labels"][3].endswith("DEC of departure asymptote")
            assert abs(dec - math.degrees(row["vector"][3])) < 2e-7
            assert abs(dec - float(launch[10])) < 0.000501
            (inside if lower <= dec <= upper else outside).append(row)
    assert len(outside) == 32 and len(frontier(outside)) == 16
    assert len(inside) == 111 and len(frontier(inside)) == 56
    best = min(inside, key=lambda row: row["score"])
    assert best["case"] == 19 and best["score"] == pytest.approx(3.783691734377059, abs=1e-12)


@pytest.mark.emtg_integration
@pytest.mark.skipif(not os.environ.get("PEATSA_EMTG"), reason="Set PEATSA_EMTG to an IPOPT build")
def test_vehicle_bound_excludes_nasa_best_without_reoptimizing(archive, tmp_path):
    plan, rows = archive
    best = frontier(rows)[14]
    engine = prepare_engine(os.environ["PEATSA_EMTG"], tmp_path / "assets")
    source = seeded(plan.cases[14].options, best["labels"], best["vector"])
    vehicle = engine.hardware / "default.emtg_launchvehicleopt"
    for relaxed in (False, True):
        folder = tmp_path / ("counterfactual" if relaxed else "current")
        folder.mkdir()
        if relaxed:
            # Only the temporary fixture changes. Keep the trajectory fixed.
            vehicle.write_text(vehicle.read_text().replace("0 -28.5 28.5 0 50", "0 -90 90 0 50"))
        settings = dict(mission_name="check", background_mode=1, short_output_file_names=1,
                        override_working_directory=1, forced_working_directory=".",
                        override_mission_subfolder=1, forced_mission_subfolder=".",
                        override_default_output_file_name=0, universe_folder=engine.universe.as_posix(),
                        HardwarePath=engine.hardware.as_posix(), NLP_solver_type=2, run_inner_loop=0)
        (folder / "run.emtgopt").write_text(overlay(source, settings), encoding="utf-8")
        subprocess.run([engine.executable.resolve(), "run.emtgopt"], cwd=folder, check=True, timeout=30)
        result = json.loads((folder / "check.result.json").read_text())
        report, = folder.glob("*.emtg")
        for name, sign in (("Xupperbounds", 1), ("Xlowerbounds", -1)):
            line, = [s for s in report.read_text().splitlines() if s.startswith(name)]
            assert math.degrees(float(line.split(",")[4])) == pytest.approx(sign * (90 if relaxed else 28.5))
        assert result["termination_reason"] == "evaluation_only" and result["converged"] is False
        assert result["objective"] == pytest.approx(best["score"], abs=1e-6)
        assert result["constraint_violation"] <= result["requested"]["feasibility_tolerance"]
        assert result["bound_violation"] == pytest.approx(0 if relaxed else 0.01489467058, abs=1e-8)
        assert result["feasible"] is relaxed


def test_neighbor_excludes_diagonal_unavailable_and_incompatible(archive):
    plan, rows = archive
    first = frontier(rows[:72])
    candidates = {i: dict(first[i], score=0) for i in (7, 6, 1, 0)}
    assert plan.neighbor(0, candidates) == 0
    assert replace(plan, allow_self=False).neighbor(0, candidates) == 1
    assert replace(plan, policy="nearest").neighbor(0, candidates) == 1
    candidates[1]["feasible"] = False
    candidates[6]["labels"] = ["invalid"]
    assert replace(plan, allow_self=False).neighbor(0, candidates) is None
    with pytest.raises(ValueError, match="Incompatible"):
        seeded(plan.cases[0].options, ["invalid"], [0])


def test_outerloop_seeds_roundtrip(tmp_path, archive):
    plan, rows = archive
    assert not frontier(rows, require_converged=True)
    earlier = dict(rows[0], converged=True, source="solver", reason="converged", optimality="converged", code=0)
    later = dict(rows[0], round=1, score=0, converged=False)
    assert frontier([earlier, later], require_converged=True)[0] == earlier
    assert frontier([earlier, later])[0] == later
    phenotype = MissionPhenotype({}, (JourneyPhenotype("Earth", "Mars", ("Venus",), {"phase_type": 6}),))
    target = {0: phenotype}
    path = tmp_path / "seeds.json"
    export_seeds(rows[:1], target, path)
    seed, = SeedInventory.from_file(path).values()
    assert seed.metadata["converged"] is None and seed.metadata["optimality"] == "unverified"
    limited = dict(later, reason="iteration_limit", code=-1, source="chaperone")
    forged = dict(limited, converged=True, optimality="converged")
    with pytest.raises(ValueError, match="convergence"):
        export_seeds([forged], target, path, require_converged=True)
    with pytest.raises(ValueError, match="convergence"):
        publish(tmp_path, plan, [forged], "IPOPT")
    export_seeds([earlier, limited], target, path)
    selected, = SeedInventory.from_file(path).values()
    assert selected.metadata["converged"] is False and selected.metadata["code"] == -1
    assert selected.metadata["reason"] == "iteration_limit" and selected.metadata["source"] == "chaperone"
    publish(tmp_path, plan, [earlier, limited], "IPOPT")
    with (tmp_path / "docs/Iteration1.csv").open() as stream:
        row, = csv.DictReader(stream)
    assert row["Feasible"] == "True" and row["Converged"] == "False"
    assert row["Optimality"] == "unverified" and row["Termination"] == "iteration_limit"
    assert row["Source"] == "chaperone" and row["Solver code"] == "-1"
    imported = import_seeds(plan, target, {0: seed})
    assert seed.seed_id in imported.cases[0].initial_source
    with pytest.raises(ValueError, match="infeasible"):
        import_seeds(plan, target, {0: replace(seed, feasible=False)})
    with pytest.raises(ValueError, match="descriptions"):
        import_seeds(plan, target, {0: replace(seed, xdescriptions=seed.xdescriptions[::-1])})


def test_all_csv_formats_and_literal_import(tmp_path):
    text = f"folder,\nbase.emtgopt,\n{DATE},{IMPULSE}\n5,6\n7,8\n9,10\n"
    assert len(trades(text, 0)) == 4
    assert len(trades(text, 1)) == 9
    assert trades(text, 2)[2] == {DATE: 9, IMPULSE: 10}
    with pytest.raises(ValueError):
        trades(text.replace("7,8", "7,"), 2)
    with pytest.raises(ValueError):
        trades(text.replace("7,8", "nan,8"), 1)
    folder = ROOT / "testatron/peatsa_test"
    plan = from_legacy(folder / "peatsa_test_input.py", folder / "peatsa_test.emtgopt",
                       folder / "peatsa_test_input.csv")
    assert plan.rounds == 3
    assert [c.coordinates[DATE] for c in plan.cases] == [60136, 60137, 60138, 60146]
    menu = tmp_path / "menu.py"
    menu.write_text("raise RuntimeError('must not execute')")
    with pytest.raises(ValueError, match="literal"):
        from_legacy(menu, folder / "peatsa_test.emtgopt")


def test_modes_and_provider_boundaries(archive, tmp_path):
    base = archive[0].cases[0]
    (tmp_path / "base.emtgopt").write_text(base.options)
    path = tmp_path / "study.json"
    path.write_text(json.dumps(dict(mode=4, template="base.emtgopt")))
    assert load_study(path).mode == Mode.BATCH
    assert Campaign.generate(Mode.CUSTOM, lambda rng: [base]).cases == (base,)
    trade = Campaign.trade(base.options, [{DATE: 61101}, {DATE: 61131}])
    def recover(case, mjd):
        return case.options + f"\n# recovered at {mjd}"
    assert missed_thrust(base, [1], recover).mode == Mode.MISSED_THRUST
    assert len(missed_thrust(trade, [1, 2], recover).cases) == 4
    def sample(seed):
        return monte_carlo(base, 4, [.02, .001, .001], lambda c, e: c.options, seed=seed)
    assert sample(12) == sample(12) and sample(12) != sample(13)
    assert len({c.family for c in sample(12).cases}) == 4
    for mode in Mode:
        path.write_text(json.dumps(dict(mode=mode, prepared=[{"file": "base.emtgopt"}])))
        assert load_study(path).mode == mode


class FixtureEngine:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail

    def identity(self):
        return "fixture"

    def solve(self, plan, index, iteration, seed, folder, cancel):
        self.calls.append((iteration, index))
        if index == self.fail:
            raise TimeoutError("expired")
        report = folder / "evidence"
        report.write_text(str(index))
        labels = descriptions(plan.cases[index].options)
        return dict(score=10-index, feasible=True, labels=list(labels), vector=[index]*len(labels),
                    artifacts={report.name: file_sha256(report)})


def test_resume_validates_inputs_artifacts_and_preserves_good_results(archive, tmp_path):
    plan = replace(archive[0], cases=archive[0].cases[:4])
    engine = FixtureEngine(2)
    with pytest.raises(RuntimeError, match="retry"):
        run(plan, engine, tmp_path, workers=3)
    engine.calls.clear()
    engine.fail = None
    rows = run(plan, engine, tmp_path, resume=True)
    assert engine.calls == [(0, 2), (1, 0), (1, 1), (1, 2), (1, 3)]
    assert [r["seed"] for r in rows[4:]] == [1, 2, 3, 3]
    (tmp_path / rows[1]["folder"] / "evidence").write_text("corrupt")
    (tmp_path / "results/Iteration1/Case0.json").write_text("{")
    engine.calls.clear()
    run(plan, engine, tmp_path, workers=2, resume=True)
    assert engine.calls == [(0, 1), (1, 0)]
    with pytest.raises(ValueError, match="changed"):
        run(replace(plan, seed=10), engine, tmp_path, resume=True)
    with pytest.raises(FileExistsError):
        run(plan, engine, tmp_path)
    with exclusive(tmp_path), pytest.raises(RuntimeError, match="Another process"):
        run(plan, engine, tmp_path, resume=True)


def test_pause_and_parallel_equivalence(archive, tmp_path):
    plan = replace(archive[0], cases=archive[0].cases[:8])
    engine = FixtureEngine()
    stop = threading.Event()
    def pause(row):
        stop.set()
    partial = run(plan, engine, tmp_path / "a", cancel=stop, progress=pause)
    assert 1 <= len(partial) <= 8
    resumed = run(plan, engine, tmp_path / "a", workers=4, resume=True)
    assert len(engine.calls) == 16
    serial = run(plan, FixtureEngine(), tmp_path / "b")
    assert [(r["score"], r["seed"]) for r in resumed] == [(r["score"], r["seed"]) for r in serial]


def test_workspace_only_accepts_local_session(archive, tmp_path):
    plan, rows = archive
    workspace = Workspace(plan, snapshot(plan, rows, "NASA archive"), FixtureEngine(), tmp_path, 2)
    http, url = server(workspace)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    origin, token = url.rsplit("/", 1)
    try:
        assert b"Trade space" in urlopen(url, timeout=5).read()
        with pytest.raises(HTTPError):
            urlopen(origin + "/status", timeout=5)
        with pytest.raises(HTTPError):
            urlopen(Request(origin + "/start", b"{}", {"X-PEATSA": token, "Origin": "https://example.org"}), timeout=5)
        request = Request(origin + "/status", headers={"X-PEATSA": token})
        assert json.load(urlopen(request, timeout=5))["state"] == "Ready"
    finally:
        http.shutdown()
        http.server_close()
        thread.join()


def test_interactive_grid_reopens_and_reuses_checkpoints(archive, tmp_path):
    template = archive[0].cases[0].options
    grid = [{"name": DATE, "values": "61041, 61071", "distance": "30.1"},
            {"name": IMPULSE, "values": "5,6,7", "distance": "1.1"}]
    plan = design(template, grid)
    assert len(plan.cases) == 6 and plan.cases[3].coordinates == {DATE: 61071, IMPULSE: 5}
    with pytest.raises(ValueError):
        design(template, [dict(grid[0], name="MO.HardwarePath")])
    with pytest.raises(ValueError):
        design(template, [dict(grid[0], values="4,4")])
    engine = FixtureEngine()
    batch = design(template, [])
    workspace = Workspace(batch, None, engine, tmp_path, 2, template)
    workspace.start(dict(grid=grid, policy="nearest", rounds=2, workers=2))
    assert workspace.idle.wait(10)
    assert workspace.state == "Complete" and len(engine.calls) == 12
    (tmp_path / "summary.json").write_text('{"rows":[{"feasible":true,"converged":true}]}')
    reopened = Workspace(batch, None, engine, tmp_path, 1, template)
    assert len(reopened.rows) == 12 and not frontier(reopened.rows, require_converged=True)
    assert reopened.plan == workspace.plan
    reopened.start(dict(policy="nearest", rounds=2, workers=1))
    assert reopened.idle.wait(10)
    assert reopened.state == "Complete" and len(engine.calls) == 12
    (tmp_path / reopened.rows[0]["folder"] / "evidence").write_text("corrupt")
    recovered = Workspace(batch, None, engine, tmp_path, 1, template)
    assert len(recovered.rows) == 5 and all(row["round"] == 0 for row in recovered.rows)


def test_custom_case_generator_has_reproducible_local_randomness(archive):
    base = archive[0].cases[0]
    def generate(rng):
        yield replace(base, coordinates={"sample": rng.random()})
    first = Campaign.generate(Mode.CUSTOM, generate, seed=14)
    assert Campaign.generate(Mode.CUSTOM, generate, seed=14) == first
    assert Campaign.generate(Mode.CUSTOM, generate, seed=15) != first


def test_offline_report_escapes_untrusted_strings(archive):
    from PyEMTG.PEATSA.report import page
    malicious = "</script><script>alert(1)</script>"
    data = snapshot(archive[0], [dict(archive[1][0], filename=malicious)], "NASA archive")
    html = page(data)
    assert malicious not in html and html.count("</script>") == 1


@pytest.mark.emtg_integration
@pytest.mark.skipif(not os.environ.get("PEATSA_EMTG"), reason="Set PEATSA_EMTG to an IPOPT build")
def test_native_seeded_campaign(archive, tmp_path):
    engine = prepare_engine(Path(os.environ["PEATSA_EMTG"]), tmp_path / "assets")
    plan = warm_start(*archive)
    rows = run(replace(plan, cases=plan.cases[:2]), engine, tmp_path / "run", workers=2)
    assert len(rows) == 4
    assert all(r["feasible"] and r["score"] > 0 for r in rows[:2])
    assert all(r["seed"] in (0, 1) for r in rows[2:])
    assert all(type(r["converged"]) is bool for r in rows)
    from PyEMTG.PEATSA.PEATSAbox import verified_convergence
    for row in rows:
        report = tmp_path / "run" / row["folder"] / row["filename"]
        assert verified_convergence(report, f"TradeStudy_Case{row['case']}") == row["converged"]
        assert not verified_convergence(report, "missing")


@pytest.mark.skipif(os.environ.get("PEATSA_DESKTOP") != "1", reason="Requires wxPython and a desktop")
def test_desktop_handoff(archive, tmp_path):
    engine = prepare_engine(os.environ["PEATSA_EMTG"], tmp_path / "assets")
    mission = tmp_path / "saved mission.emtgopt"
    template = archive[0].cases[0].options
    settings = {"HardwarePath": engine.hardware.as_posix(), "universe_folder": engine.universe.as_posix()}
    mission.write_text("\n".join(f"{k} {settings[k]}" if (k := line.partition(" ")[0]) in settings else line
                                 for line in template.splitlines()) + "\n", encoding="utf-8")
    subprocess.run([sys.executable, ROOT / "tests/peatsa_desktop.py", mission, tmp_path / "study"],
                   cwd=ROOT / "PyEMTG", env=dict(os.environ, PEATSA_EMTG=str(engine.executable.resolve())),
                   timeout=135, check=True)


def test_propulator_rejects_missing_partial_or_wrong_epoch(monkeypatch):
    state = (2451545, 0, 1, 60, 7000, 0, 0, 0, 7, 0, 500, 86400)
    with pytest.raises(ValueError, match="Invalid Propulator"):
        propagate("driver", "mission", [state[:11]])
    def fake(args, **kwargs):
        assert args[:2] == ["path with spaces/driver", "mission"]
        Path(args[-1]).write_text(reply)
        return subprocess.CompletedProcess(args, 0, stdout=b"")
    monkeypatch.setattr(subprocess, "run", fake)
    for reply in ("", "JD,x\n", "JD,x\n2451545,1,2,3,4,5,6,500\n",
                  "JD,x\n2451546,1,2,nan,4,5,6,500\n"):
        with pytest.raises(ValueError):
            propagate("path with spaces/driver", "mission", [state])


@pytest.mark.emtg_integration
@pytest.mark.skipif(not os.environ.get("PEATSA_PROPULATOR"), reason="Set PEATSA_PROPULATOR for native coast")
def test_native_propulator_coast_and_thrust(tmp_path):
    driver = Path(os.environ["PEATSA_PROPULATOR"]).resolve()
    engine = prepare_engine(driver, tmp_path / "assets")
    template = (ROOT / "testatron/tests/mission_tests/circular_coast.emtgopt").read_text()
    options = tmp_path / "mission with spaces.emtgopt"
    options.write_text(overlay(template, dict(universe_folder=engine.universe.as_posix(),
                                              HardwarePath=engine.hardware.as_posix(), propagatorType=1,
                                              engine_type=0, Thrust=0.25, IspLT=3000)))
    radius = 149597870.691
    speed = math.sqrt(132712440018.0 / radius)
    angle = speed / radius * 86400
    state = (2451545, 0, 1, 900, radius, 0, 0, 0, speed, 0, 500)
    coast, controlled = propagate(driver, options, [(*state, 86400), (*state, 0, 0, 0, 86400)])
    for row in (coast, controlled):
        assert row[1:4] == pytest.approx((radius*math.cos(angle), radius*math.sin(angle), 0), abs=.001)
        assert row[4:7] == pytest.approx((-speed*math.sin(angle), speed*math.cos(angle), 0), abs=1e-8)
        assert row[7] == pytest.approx(500, abs=1e-6)
    coast, thrust = propagate(driver, options, [(*state, 600), (*state, 0, 1, 0, 600)])
    fuel = 0.25 * 600 / (3000 * 9.80665)
    assert coast[7] - thrust[7] == pytest.approx(fuel, abs=1e-9)
    delta_v = 3000 * 9.80665 * math.log(500 / (500 - fuel)) / 1000
    assert thrust[5] - coast[5] == pytest.approx(delta_v, abs=1e-9)
    with pytest.raises(subprocess.CalledProcessError):
        propagate(driver, options, [(state[0], 999, *state[2:], 86400)])
