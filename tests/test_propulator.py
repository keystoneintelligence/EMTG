"""Independent checks for the installed runner and its public Python interface."""
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest

from PyEMTG.Propulator import Arc, PropagationError, Propulator, State

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/propulator"
SOLAR = EXAMPLES / "solar.emtgopt"
MU = 132712440018.0
R = 14959787.0691
V = math.sqrt(MU / R)
INITIAL = State(2454000.5, (R, 0, 0), (0, V, 0), 500)
SCALE = np.array([R] * 3 + [V] * 3 + [500.])


@pytest.fixture
def driver(monkeypatch):
    if not os.getenv("EMTG_PROPULATOR"):
        pytest.skip("Set EMTG_PROPULATOR to the built PropulatorDriver")
    path = Path(os.environ["EMTG_PROPULATOR"]).resolve()
    assert path.is_file()
    monkeypatch.setenv("EMTG_PROPULATOR", str(path))
    monkeypatch.setenv("EMTG_DATA_DIR", str(ROOT))
    return path


def mission(tmp_path, duty=0, method=1):
    path = tmp_path / "test mission.emtgopt"
    text = SOLAR.read_text().replace("duty_cycle_type 0", f"duty_cycle_type {duty}")
    path.write_text(text.replace("integratorType 1", f"integratorType {method}"))
    return Propulator(path, timeout=30)


def test_python_row_contract():
    for control in (None, [0.5, 0.5, 0]):
        arc = Arc(INITIAL, -500, step_s=8, duty_cycle=0.4, control=control)
        assert Arc.from_row(arc.to_row()) == arc
    assert Propulator("unused", driver="unused").batch([]) == []
    for changes in (dict(step_s=0), dict(step_s=-1), dict(duration_s=float("inf")),
                    dict(journey=-1), dict(journey=0.3), dict(journey=True),
                    dict(control=[1, 2]), dict(control=[0, 1, 1]), dict(duty_cycle=1.1)):
        with pytest.raises(ValueError):
            replace(arc, **changes)
    for changes in (dict(position_km=[0] * 3), dict(mass_kg=0), dict(velocity_km_s=[math.nan] * 3)):
        with pytest.raises(ValueError):
            replace(INITIAL, **changes)


@pytest.mark.parametrize("data", ["", "1,2,3", ",".join(["nan"] * 196), ",".join(["1"] * 197)])
def test_python_rejects_partial_stm(monkeypatch, data):
    def fake(command, **kwargs):
        Path(command[3]).write_text("JD,x,y,z,vx,vy,vz,mass\n2454000.5,1,2,3,4,5,6,500\n")
        Path(command[4]).write_text("row ordered\n" + data)
        return subprocess.CompletedProcess(command, 0, stdout=b"")
    monkeypatch.setattr(subprocess, "run", fake)
    with pytest.raises(ValueError):
        Propulator("mission", driver="driver").propagate(INITIAL, 0, stm=True)


def scaled(stm):
    return np.asarray(stm) * SCALE / SCALE[:, None]


@pytest.mark.parametrize("duty,method", [(0, 0), (0, 1), (1, 0), (1, 1)])
def test_signed_thrust_and_every_physical_stm_column(driver, tmp_path, duty, method):
    engine = mission(tmp_path, duty, method)
    arc = Arc(INITIAL, 65000, step_s=1200, control=(0.2, 0.6, -0.3), duty_cycle=0.37)
    result, = engine.batch([arc], stm=True)
    assert np.shape(result.native_stm) == (14, 14)
    assert np.shape(result.stm) == (7, 7)
    expected = 0.25 * math.hypot(*arc.control) * arc.duration_s * arc.duty_cycle / (3000 * 9.80665)
    assert INITIAL.mass_kg - result.state.mass_kg == pytest.approx(expected, abs=1e-9)
    back, = engine.batch([replace(arc, state=result.state, duration_s=-arc.duration_s)], stm=True)
    assert abs(back.state.jd - INITIAL.jd) < 1e-8
    assert np.max(abs((np.array(back.state.vector) - INITIAL.vector) / SCALE)) < 2e-11
    assert np.max(abs(scaled(back.stm) @ scaled(result.stm) - np.eye(7))) < 2e-10

    # No variational equations during these 14 independent perturbed integrations.
    epsilon = 1e-5
    inputs = []
    for column in range(7):
        for sign in (1, -1):
            vec = list(INITIAL.vector)
            vec[column] += sign * epsilon * SCALE[column]
            inputs.append(replace(arc, state=State(INITIAL.jd, vec[:3], vec[3:6], vec[6])))
    vectors = np.array([row.state.vector for row in engine.batch(inputs)])
    fd = (vectors[::2] - vectors[1::2]).T / SCALE[:, None] / (2 * epsilon)
    assert np.max(abs(fd - scaled(result.stm))) < 2e-8

    if duty == 1:
        # Only this duty law switches from full thrust to a coast.
        burn = engine.propagate(INITIAL, arc.duration_s * arc.duty_cycle, step_s=arc.step_s,
                                control=arc.control, stm=True)
        coast = engine.propagate(burn.state, arc.duration_s * (1 - arc.duty_cycle),
                                 step_s=arc.step_s, stm=True)
        np.testing.assert_allclose(result.state.vector, coast.state.vector, atol=2e-8, rtol=1e-13)
        np.testing.assert_allclose(scaled(result.stm), scaled(coast.stm) @ scaled(burn.stm), atol=2e-11)


def test_coast_mixed_rows_multiple_journeys_and_zero_duration(driver, tmp_path):
    options = tmp_path / "two journeys.emtgopt"
    text = SOLAR.read_text()
    options.write_text(text + text[text.index("BEGIN_JOURNEY"):])
    engine = Propulator(options)
    t = 41000.0
    coast = Arc(INITIAL, t, step_s=900)
    rows = [replace(coast, journey=1, control=(0, 1, 0)), coast, replace(coast, duration_s=0),
            replace(coast, journey=1, duty_cycle=0, control=(1, 0, 0)),
            replace(coast, control=(0, 0, 0)), replace(coast, duration_s=-t), coast]
    out = engine.batch(rows, stm=True)
    assert out[0].state.mass_kg < INITIAL.mass_kg
    assert out[2].state == INITIAL
    np.testing.assert_array_equal(out[2].stm, np.eye(7))
    for i in (1, 3, 4, 5, 6):
        angle = V * rows[i].duration_s / R
        expected = [R * math.cos(angle), R * math.sin(angle), 0, -V * math.sin(angle), V * math.cos(angle), 0, 500]
        assert np.max(abs((np.array(out[i].state.vector) - expected) / SCALE)) < 1e-11
    assert out[1] == out[-1]
    assert np.max(abs(scaled(out[1].stm) - scaled(out[4].stm))) < 1e-12
    with pytest.raises(PropagationError, match="journey"):
        engine.batch([coast, replace(coast, journey=2)])


def events_of_type(report, *types):
    for line in report.splitlines():
        fields = line.split("|")
        if len(fields) > 29 and fields[3].strip() in types:
            yield fields


def test_native_consistency_with_internal_integrated_coast(driver, tmp_path):
    # Evaluate the complete native two-point shooting phase independently.
    source = ROOT / "testatron/tests/mission_tests/circular_coast.emtgopt"
    options = tmp_path / "coast.emtgopt"
    options.write_text(source.read_text().replace("propagatorType 0", "propagatorType 1").replace(
        "BEGIN_JOURNEY", "BEGIN_JOURNEY\nCoastPhaseForwardIntegrationStepLength 43200\n"
        "CoastPhaseBackwardIntegrationStepLength 43200"))
    exe = driver.with_name("EMTGv9" + driver.suffix)
    subprocess.run([exe, options], cwd=tmp_path, check=True, timeout=45)
    assert json.loads((tmp_path / "circular_coast.result.json").read_text())["feasible"] is True
    lines = (tmp_path / "circular_coast.emtg").read_text().splitlines()
    assert "Frame: ICRF" in lines
    match, = events_of_type("\n".join(lines), "match_point")
    expected = np.array(list(map(float, match[12:18])))
    start = State(2454000.5, (149597870.691, 0, 0), (0, 29.784691832592745, 0), 500)
    dt = 91.31422458157758 * 86400 / 2
    end = State(start.jd + 2 * dt / 86400, (0, 149597870.691, 0), (-29.784691832592745, 0, 0), 500)
    results = Propulator(options).batch([Arc(start, dt, step_s=43200), Arc(end, -dt, step_s=43200)], stm=True)
    for result in results:
        assert abs(result.state.jd - float(match[1])) < 1e-7
        assert np.max(abs(result.state.position_km - expected[:3])) < 1e-4
        assert np.max(abs(result.state.velocity_km_s - expected[3:])) < 1e-8
        assert result.state.mass_kg == pytest.approx(float(match[29]), abs=1e-6)


def test_controlled_arc_against_independent_and_internal_fblt(driver, tmp_path):
    from scipy.integrate import solve_ivp

    mission_path = EXAMPLES / "finite_thrust.emtgopt"
    exe = driver.with_name("EMTGv9" + driver.suffix)
    subprocess.run([exe, mission_path], check=True, timeout=45, cwd=tmp_path)
    assert json.loads((tmp_path / "finite_thrust.result.json").read_text())["feasible"] is True
    report = (tmp_path / "finite_thrust.emtg").read_text()
    events = list(events_of_type(report, "FBLTthrust", "match_point"))
    assert len(events) == 5
    start = State(2454000.5, (149597870.691, 0, 0), (0, 29.784691832592745, 0), 500)
    duration = 91.31422458157758 * 86400
    control = (0.2, 0.6, -0.3)
    times = duration * np.array([1/8, 3/8, 1/2, 5/8, 7/8, 1])

    def rates(t, state):
        r, v, mass = state[:3], state[3:6], state[6]
        force = 0.25 * 0.6 * np.asarray(control)
        a = -MU * r / np.linalg.norm(r)**3 + force / (1000 * mass)
        return [*v, *a, -np.linalg.norm(force) / (3000 * 9.80665)]

    solution = solve_ivp(rates, (0, duration), start.vector, t_eval=times, method="DOP853",
                         rtol=5e-14, atol=1e-14)
    assert solution.success and solution.y.shape == (7, 6)
    arcs = [Arc(start, t, step_s=3600, control=control, duty_cycle=0.6) for t in times]
    results = Propulator(mission_path).batch(arcs, stm=True)
    for i, result in enumerate(results):
        actual = np.array(result.state.vector)
        assert np.max(abs(actual[:3] - solution.y[:3, i])) < 1e-4
        assert np.max(abs(actual[3:6] - solution.y[3:6, i])) < 1e-9
        assert abs(actual[6] - solution.y[6, i]) < 1e-8
        if i < len(events):
            event = events[i]
            assert abs(result.state.jd - float(event[1])) < 1e-7
            assert np.max(abs(actual[:3] - np.array(event[12:15], float))) < 1e-4
            assert np.max(abs(actual[3:6] - np.array(event[15:18], float))) < 1e-8
            assert abs(actual[6] - float(event[29])) < 5.1e-5


def test_spice_earth_orbit_and_coverage(driver, tmp_path, monkeypatch):
    from scripts.prepare_test_ephemeris import prepare

    # Exercise journey selection with *different* central bodies, no external downloads.
    prepare(tmp_path / "Universe")
    shutil.copytree(ROOT / "HardwareModels", tmp_path / "HardwareModels")
    monkeypatch.setenv("EMTG_DATA_DIR", str(tmp_path))
    options = tmp_path / "mixed.emtgopt"
    solar = SOLAR.read_text()
    earth = solar[solar.index("BEGIN_JOURNEY"):].replace("body Sun", "body Earth")
    options.write_text(solar.replace("ephemeris_source 0", "ephemeris_source 1") + earth)
    engine = Propulator(options, timeout=30)
    speed = math.sqrt(398600.435436096 / 7000)
    leo = State(2454000.5, (7000, 0, 0), (0, speed, 0), 500)
    arc = Arc(leo, math.pi * 7000 / (2 * speed), journey=1, step_s=30)
    first, sun, second = engine.batch([arc, Arc(INITIAL, 900), arc], stm=True)
    assert first == second and sun.state.mass_kg == 500
    np.testing.assert_allclose(first.state.position_km, (0, 7000, 0), atol=1e-6)
    np.testing.assert_allclose(first.state.velocity_km_s, (-speed, 0, 0), atol=1e-10)
    with pytest.raises(PropagationError, match="SPICE"):
        engine.batch([replace(arc, state=replace(leo, jd=2100000))])
    options.write_text(solar + earth)
    with pytest.raises(PropagationError, match="Non-solar"):
        engine.batch([arc])

    # The six-day flight bound is already in seconds internally. The spline
    # window must include MJD 54000, but not MJD 54200 even though the SPK does.
    spline = ROOT / "tests/fixtures/propulator_earth.emtgopt"
    exe = driver.with_name("EMTGv9" + driver.suffix)
    subprocess.run([exe, spline], check=True, timeout=30, cwd=tmp_path)
    assert json.loads((tmp_path / "earth_quarter.result.json").read_text())["feasible"] is True
    match, = events_of_type((tmp_path / "earth_quarter.emtg").read_text(), "match_point")
    spline_engine = Propulator(spline, timeout=30)
    middle = spline_engine.propagate(leo, arc.duration_s / 2, step_s=30, stm=True)
    np.testing.assert_allclose(middle.state.vector[:6], np.array(match[12:18], float), rtol=0, atol=1e-8)
    with pytest.raises(PropagationError, match="SplineEphem"):
        spline_engine.propagate(replace(leo, jd=2454200.5), 30, step_s=30)


def test_mixed_stage_batch_reselects_spacecraft_and_preserves_acs(driver, tmp_path, monkeypatch):
    (tmp_path / "HardwareModels").mkdir()
    (tmp_path / "Universe").mkdir()
    shutil.copy(ROOT / "testatron/HardwareModels/default_2stage.emtg_spacecraftopt", tmp_path / "HardwareModels")
    shutil.copy(ROOT / "Universe/Sun.emtg_universe", tmp_path / "Universe")
    monkeypatch.setenv("EMTG_DATA_DIR", str(tmp_path))
    text = SOLAR.read_text().replace("trackACS 0", "trackACS 1\nACS_kg_per_day 0.1")
    text = text.replace("engine_type 0", "SpacecraftModelInput 1\nSpacecraftOptionsFile default_2stage.emtg_spacecraftopt")
    journey = text[text.index("BEGIN_JOURNEY"):]
    path = tmp_path / "stages.emtgopt"
    path.write_text(text.replace("END_JOURNEY", "stage_after_arrival 1\nEND_JOURNEY") + journey)
    engine = Propulator(path)
    state = State(2454000.5, (149597870.691, 0, 0), (0, 29.784691832592745, 0), 500)
    burns = [Arc(state, 600, journey=i, control=(0, 1, 0)) for i in (1, 0, 1, 0)]
    a, b, c, d, coast = engine.batch([*burns, Arc(state, 600)], stm=True)
    assert a == c and b == d
    assert abs(a.state.mass_kg - b.state.mass_kg) > 1e-5
    assert coast.state.mass_kg == pytest.approx(500 - 0.1 * 600 / 86400, abs=1e-9)
    assert coast.state.mass_kg - a.state.mass_kg == pytest.approx(0.1 * 600 / (3000 * 9.80665), abs=1e-9)
    path.write_text(text.replace("END_JOURNEY", "stage_after_arrival 1\nEND_JOURNEY") +
                    journey.replace("END_JOURNEY", "stage_after_departure 1\nEND_JOURNEY"))
    with pytest.raises(PropagationError, match="stage"):
        engine.batch(burns)


def test_driver_rejects_bad_rows_without_publishing_partial_results(driver, tmp_path, monkeypatch):
    good = list(map(str, Arc(INITIAL, 60).to_row()))
    source, output, stm = [tmp_path / name for name in ("arcs.csv", "out.csv", "stm.csv")]
    output.write_text("previous")
    stm.write_text("previous")
    assert "PropulatorDriver" in subprocess.check_output([driver, "--help"], text=True)
    for index, value in [(0, "nan"), (1, "-1"), (1, "2.5"), (3, "0"), (3, "1s"), (4, ""),
                         (2, "1.1"), (10, "0"), (11, "inf"), (1, "999")]:
        bad = good.copy()
        bad[index] = value
        source.write_text("# input\n" + ",".join(good) + "\n" + ",".join(bad))
        result = subprocess.run([driver, SOLAR, source, output, stm], capture_output=True, timeout=20)
        assert result.returncode and b"line 3" in result.stderr
        assert output.read_text() == stm.read_text() == "previous"
    source.write_text(",".join(good))
    assert subprocess.run([driver, SOLAR, source, source], timeout=10).returncode
    assert source.read_text() == ",".join(good)
    assert subprocess.run([driver, SOLAR, source, output, output], timeout=10).returncode
    with pytest.raises(PropagationError, match="SPICE"):
        # A developer may already have large external kernels in the source data tree.
        (tmp_path / "Universe/ephemeris_files").mkdir(parents=True)
        shutil.copy(ROOT / "Universe/Sun.emtg_universe", tmp_path / "Universe")
        (tmp_path / "HardwareModels").mkdir()
        monkeypatch.setenv("EMTG_DATA_DIR", str(tmp_path))
        options = tmp_path / "missing.emtgopt"
        options.write_text(SOLAR.read_text().replace("ephemeris_source 0", "ephemeris_source 1"))
        Propulator(options).propagate(INITIAL, 20)
