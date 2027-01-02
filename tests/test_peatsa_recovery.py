"""Qualification of Propulator-backed PEATSA studies and legacy handoffs."""
from dataclasses import replace
import math
import os
import sys
from pathlib import Path
from types import SimpleNamespace as Box

import pytest

from PyEMTG.PEATSA import Case, Engine, Mode, load_study, missed_thrust, monte_carlo, run
from PyEMTG.MissionOptions import MissionOptions
from PyEMTG.PEATSA.PEATSAchef import PEATSAchef, _spacecraft
from PyEMTG.PEATSA.PEATSAwaiter import PEATSAwaiter
from PyEMTG.PEATSA.model import descriptions, seeded
from PyEMTG.PEATSA.recovery import DAY, Reference, perturb
from PyEMTG.PEATSA.workspace import Workspace
from PyEMTG.Propulator import Propulator

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/peatsa"
BASE = Case((ROOT / "examples/propulator/finite_thrust.emtgopt").read_text())


@pytest.fixture
def engine(monkeypatch):
    if not os.getenv("PEATSA_PROPULATOR"):
        pytest.skip("Set PEATSA_PROPULATOR and PEATSA_EMTG for native recovery")
    driver = Path(os.environ["PEATSA_PROPULATOR"]).resolve()
    exe = Path(os.environ["PEATSA_EMTG"]).resolve()
    assert driver.is_file() and exe.is_file()
    monkeypatch.setenv("EMTG_DATA_DIR", str(ROOT))
    monkeypatch.setenv("EMTG_PROPULATOR", str(driver))
    return Engine(exe, ROOT / "Universe", ROOT / "HardwareModels", iterations=80)


def test_local_pointing_and_throttle_errors():
    assert perturb((.5, 0, 0), (.1, math.pi/2, 0)) == pytest.approx((0, 0, .55))
    assert perturb((.5, 0, 0), (0, 0, math.pi/2)) == pytest.approx((0, .5, 0))
    assert math.hypot(*perturb((0, 0, -.7), (-.1, .1, .2))) == pytest.approx(.63)
    with pytest.raises(ValueError, match="throttle"):
        perturb((1, 0, 0), (.1, 0, 0))
    with pytest.raises(ValueError, match="nonzero"):
        perturb((0, 0, 0), (0, 0, 0))


def test_invalid_recoveries_fail_before_launch():
    for setting in ("duty_cycle_type 1", "SpacecraftModelInput 1", "trackACS 1"):
        with pytest.raises(ValueError, match=setting.split()[0]):
            missed_thrust(Case(setting + "\n" + BASE.options), [54001], outage_s=100)
    for epoch in (53999, 54091.314, 54092):
        with pytest.raises(ValueError, match="Outages"):
            missed_thrust(BASE, [epoch], outage_s=100)
    with pytest.raises(ValueError, match="step"):
        monte_carlo(BASE, 1, [0]*3, step=3)
    with pytest.raises(ValueError, match="either"):
        missed_thrust(BASE, [54000], lambda c, t: c.options, outage_s=10)
    with pytest.raises(ValueError, match="ordered"):
        Reference(Case(BASE.options.replace("step 0 u_x", "step 0 u_i")))
    assert _spacecraft(Box(SpacecraftModelInput=2)) is None


def test_legacy_inline_chef_writes_two_initialized_steps(tmp_path, monkeypatch):
    chef = PEATSAchef()
    options = MissionOptions()
    options.SpacecraftModelInput = 2
    options.num_timesteps = 3
    start = 2454000.5
    labels = ["j0p0PSFB: phase flight time", "j0p0PSFB: virtual chemical fuel",
              "j0p0PSFB: virtual electric propellant"]
    labels.extend(f"j0p0PSFB_Step{i}: virtual electric propellant" for i in range(3))
    report = Box(Journeys=[Box(missionevents=[Box(JulianDate=start), Box(JulianDate=start+4)])],
                 Xdescriptions=labels, DecisionVector=[4, 0, 4, 0, 1, 2])
    order = Box(emtg_root_directory=str(ROOT), thin_crust=False, nSamples=1, stop_after_journey=0,
                reference=Box(PEATSAdough=options, PEATSAcrust=report), MBH_max_run_time=10,
                reference_files_location="", maneuver_file="", reference_spk_data_file="",
                epoch_range=(start, start+4), cases_directory=str(tmp_path), results_directory=str(tmp_path),
                override_options=[])
    burns = [Box(name=f"j0p0PSFB_Step{i}", start_epoch=start+i) for i in range(3)]
    states = [Box(epoch=start+i, mass=500-i, getList=lambda: [7000, 0, 0, 0, 7, 0]) for i in range(2)]
    monkeypatch.setattr(chef, "process_reference", lambda order: order)
    monkeypatch.setattr(chef, "parse_maneuver_spec", lambda path: burns)
    monkeypatch.setattr(chef, "parse_ephem_file", lambda path: states)
    monkeypatch.setitem(sys.modules, "PyHardware", None)
    monkeypatch.setitem(sys.modules, "PEATSAbox", Box(PEATSAbox=lambda order, folder, name: name))
    monkeypatch.setattr(sys, "path", sys.path.copy())
    assert len(chef.MonteCarlo(order)) == 2
    written = [MissionOptions(str(path)) for path in tmp_path.glob("*.emtgopt")]
    written.sort(key=lambda m: m.user_data["MonteCarloDepthIndex"])
    assert [m.user_data["InitialConditionsSet"] for m in written] == [1, 1, 0]
    assert written[0].user_data["InitialStateWithAllErrors"][-1] == 500
    assert written[1].maximum_mass == 499
    assert written[1].Journeys[0].number_of_steps == 2


def test_restart_preserves_boundary_on_reseed_and_debits_tank():
    source = ("enable_electric_propellant_tank_constraint 1\nmaximum_electric_propellant 40\n"
              "total_flight_time_bounds 45 100\n" + BASE.options)
    ref = Reference(Case(source.replace("step 2 u_x ,0.2", "step 2 u_x ,0.3")))
    restart = ref.recovery(replace(ref.state, mass_kg=487), 46*DAY)
    recovered = Reference(Case(restart))
    assert recovered.tank == 27
    assert recovered.bounds == (0, 54)
    assert recovered.controls[0] == (.3, .6, -.3)
    labels = descriptions(restart)
    result = seeded(restart, labels, [1.0]*len(labels))
    assert "event left state mass ,487.0" in result
    assert "event left state epoch ,54046.0" in result
    assert "step 0 u_x ,1.0" in result
    with pytest.raises(ValueError, match="tank"):
        ref.recovery(replace(ref.state, mass_kg=450), 46*DAY)


@pytest.mark.emtg_integration
def test_native_outage_and_trade(engine, tmp_path):
    plan = load_study(EXAMPLES / "outage.json", engine=engine)
    assert plan.mode == Mode.MISSED_THRUST
    first, second = map(Reference, plan.cases)
    radius = 149597870.691
    speed = math.sqrt(132712440018 / radius)
    angle = 100 * speed / radius
    assert first.state.position_km == pytest.approx((radius*math.cos(angle), radius*math.sin(angle), 0), abs=1e-6)
    assert first.state.velocity_km_s == pytest.approx((-speed*math.sin(angle), speed*math.cos(angle), 0), abs=1e-10)
    assert first.state.mass_kg == 500
    assert second.state.mass_kg == pytest.approx(500 - .25*.7*.6*23*DAY/(3000*9.80665), abs=1e-7)
    assert second.start == pytest.approx(54023 + 100/DAY, abs=1e-10)
    assert second.start + second.duration/DAY == pytest.approx(54091.31422458158, abs=1e-10)
    trade = load_study(EXAMPLES / "outage_trade.json", engine=engine)
    assert trade.mode == Mode.MISSED_THRUST_TRADE
    assert [tuple(c.coordinates.values()) for c in trade.cases] == [
        (.25, 54001), (.25, 54023), (.251, 54001), (.251, 54023)]
    assert Reference(trade.cases[3]).state.mass_kg < second.state.mass_kg
    assert trade.cases[1].options == plan.cases[1].options
    single = replace(plan, cases=plan.cases[:1])
    row, = run(single, engine, tmp_path / "outage")
    assert row["feasible"] and row["converged"]
    assert row["vector"][:7] == pytest.approx(first.state.vector, abs=1e-5)
    assert row["vector"][7] == pytest.approx(first.start, abs=1e-8)


@pytest.mark.emtg_integration
def test_native_maneuver_batch_and_restart(engine, tmp_path, monkeypatch):
    calls = []
    original = Propulator.batch
    def record(self, arcs, **kwargs):
        arcs = list(arcs)
        calls.append(len(arcs))
        return original(self, arcs, **kwargs)
    monkeypatch.setattr(Propulator, "batch", record)
    plan = load_study(EXAMPLES / "maneuver.json", engine=engine)
    assert plan.mode == Mode.MANEUVER_MONTE_CARLO
    assert calls[-1] == 3 and len(calls) <= 2
    smaller = monte_carlo(BASE, 2, [.002, .0003, .0004], step=0, engine=engine, seed=17)
    assert smaller.cases == plan.cases[:2]
    assert len({c.family for c in plan.cases}) == 3
    assert len({c.options for c in plan.cases}) == 3
    nominal = monte_carlo(BASE, 1, [0, 0, 0], step=1, engine=engine)
    ref = Reference(nominal.cases[0])
    assert ref.state.mass_kg == pytest.approx((500 + 471.84214638692214)/2, abs=1e-7)
    row, = run(nominal, engine, tmp_path / "nominal")
    assert row["feasible"] and row["converged"]
    assert row["vector"][:7] == pytest.approx(ref.state.vector, abs=1e-5)
    assert row["vector"][7] == pytest.approx(ref.start, abs=1e-8)
    reopened = Workspace(nominal, None, engine, tmp_path / "nominal", 1)
    assert reopened.status()["state"] == "Saved"
    assert reopened.rows[0]["vector"] == row["vector"]


@pytest.mark.emtg_integration
@pytest.mark.parametrize("split", [False, True])
def test_legacy_mixed_duration_and_checkpoint(engine, tmp_path, split):
    # Sample zero finishes before sample one. In the old runner the active
    # list shrank while durations and controls still used the original indices.
    reference = tmp_path / "ref.emtgopt"
    source = (ROOT / "examples/propulator/solar.emtgopt").read_text()
    reference.write_text(source.replace("duty_cycle_type 0", f"duty_cycle_type {int(split)}"))
    order = Box(emtg_root_directory=str(engine.executable.parent), reference_files_location=tmp_path,
                reference_options_file_name=reference.name, cases_directory=tmp_path, nSamples=2,
                max_or_min="min", objective_type=0, peatsa_goal_objective=1,
                thrusting_standard_deviations=(0, 0, 0), override_propulated_duty_cycle=.5)
    initial = [149597870.691, 0, 0, 0, 29.784691832592745, 0, 500]
    boxes, saved = [], []
    for sample, duration in enumerate([120, 90000]):
        for depth in range(3):
            data = dict(MonteCarloSampleIndex=sample, MonteCarloDepthIndex=depth,
                        MonteCarloOriginalJourney=0, InitialConditionsSet=int(depth < 2))
            if not depth:
                data["InitialStateWithAllErrors"] = initial
            journey = Box(num_interior_control_points=1, override_integration_step_size=False)
            options = Box(user_data=data, Journeys=[journey], launch_window_open_date=54000,
                          integration_time_step_size=600, duty_cycle_type=int(split),
                          ManeuverConstraintDefinitions=[], write_options_file=saved.append)
            event = Box(EventType="PSFBthrust", TimestepLength=(duration if not depth else 180)/DAY,
                        Thrust=(0, 1, 0), DVmagorThrottle=.7)
            report = Box(Journeys=[Box(missionevents=[None, event, Box(JulianDate=2454100.5)])],
                         Xdescriptions=["j0p0PSFB: phase flight time", "j0p0PSFB: virtual chemical fuel",
                                        "j0p0PSFB: virtual electric propellant",
                                        "j0p0PSFB_Step1: virtual electric propellant"],
                         DecisionVector=[100, 0, 5, 1])
            boxes.append(Box(PEATSAdough=options, PEATSAcrust=report, objective_value=int(depth == 2)*2,
                             PEATSApath=str(tmp_path), PEATSAdough_path=f"{sample}.emtgopt"))
    targets, _ = PEATSAwaiter().propulate(order, boxes)
    assert len(targets) == len(saved) == 2
    for box, seconds in zip(targets, [300, 90180]):
        mo = box.PEATSAdough
        assert mo.launch_window_open_date == pytest.approx(54000 + seconds*(2 if split else 1)/DAY, abs=2e-9)
        assert mo.maximum_mass == pytest.approx(500 - .25*.7*(1 if split else .5)*seconds/(3000*9.80665), abs=1e-7)
        assert mo.trialX[6][1] == mo.maximum_mass
        assert mo.trialX[7][1] == mo.launch_window_open_date
        assert mo.trialX[-2][1] == 4
        assert mo.ManeuverConstraintDefinitions == ["j0p0b0_dutycycle_0.5"]
    assert (tmp_path / "PropulationOutFinal2.csv").is_file()
