"""Propulator-backed recovery from a single, uniformly discretized FBLT phase."""
from __future__ import annotations

from dataclasses import replace
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from PyEMTG.Propulator import Arc, Propulator, State

from .engine import isolate_table, overlay
from .model import DATE, FIXED_RESTART, TRIAL, numeric

DAY = 86400.0
JD_OFFSET = 2400000.5
DEPART = "p0FBLTFreePointFreeDirectDeparture: event left state "
ARRIVE = "p0FBLTFreePointLTRendezvous: event left state "
FLIGHT = "p0FBLT: phase flight time"
ELECTRIC = "p0FBLT: virtual electric propellant"
AXES = ("x", "y", "z", "vx", "vy", "vz")


def perturb(control, errors):
    """Rotate the nominal vector in its local elevation and azimuth directions."""
    x, y, z = control
    fraction, elevation, azimuth = errors
    magnitude = math.hypot(x, y, z)
    if not magnitude:
        raise ValueError("A maneuver error requires a nonzero reference control")
    throttle = magnitude * (1 + fraction)
    if not 0 <= throttle <= 1 + 1e-12:
        raise ValueError("Sampled throttle outside [0, 1]. Check nominal throttle and sigmas.")
    if not any(errors):
        return control
    # Local orthonormal basis (along, east, north), with longitude zero at a pole.
    lon = math.atan2(y, x) if x or y else 0
    lat = math.atan2(z, math.hypot(x, y))
    east = (-math.sin(lon), math.cos(lon), 0)
    north = (-math.sin(lat)*math.cos(lon), -math.sin(lat)*math.sin(lon), math.cos(lat))
    return tuple(throttle * (math.cos(elevation) * (math.cos(azimuth)*u/magnitude
                  + math.sin(azimuth)*e) + math.sin(elevation)*n)
                 for u, e, n in zip(control, east, north))


def _fields(text):
    fields = {}
    for line in text.splitlines():
        tokens = line.partition("#")[0].split()
        if len(tokens) > 1:
            if tokens[0] in fields:
                raise ValueError(f"Duplicate option {tokens[0]}")
            fields[tokens[0]] = tokens[1:]
    return fields


class Reference:
    """Read the reference controls without executing menus or rewriting unrelated options."""

    def __init__(self, case):
        self.case = case
        if case.options.count("BEGIN_JOURNEY") != 1 or case.options.count("BEGIN_TRIALX") != 1:
            raise ValueError("Propulator recovery requires one FBLT journey with a trial vector")
        self.mission, self.journey = case.options.split("BEGIN_JOURNEY")
        head, rows = self.journey.split("BEGIN_TRIALX")
        trial, end, tail = rows.partition("END_TRIALX")
        if not end or re.search(r"(?m)^\s*(?:j\d+)?p\d", head + tail):
            raise ValueError("Use a complete trial vector and a template without custom constraints")
        mission = _fields(self.mission)
        journey = _fields(head + tail)

        def scalar(fields, key, default=0):
            value, = fields.get(key, [default])
            return numeric(value)

        def require(fields, **expected):
            for key, value in expected.items():
                if scalar(fields, key, value) != value:
                    raise ValueError(f"Propulator recovery requires {key} {value}")

        if (scalar(mission, "mission_type") not in (3, 9) or scalar(journey, "phase_type") != 3
                or scalar(journey, "departure_class") != 1 or scalar(journey, "departure_type") != 2
                or scalar(journey, "arrival_class") != 1 or scalar(journey, "arrival_type") != 3):
            raise ValueError("Expected FBLT with a free direct departure and free point rendezvous")
        require(mission, SpacecraftModelInput=2, duty_cycle_type=0, allow_initial_mass_to_vary=0,
                trackACS=0, TCM_post_launch=0, electric_propellant_margin=0, constrain_dry_mass=0)
        require(journey, departure_elements_frame=0, departure_elements_state_representation=0,
                AllowJourneyFreePointDepartureToPropagate=0, forced_initial_coast=0, forced_terminal_coast=0,
                fixed_starting_mass_increment=0, variable_mass_increment=0, fixed_ending_mass_increment=0,
                stage_after_departure=0, stage_after_arrival=0, stage_before_arrival=0, timebounded=0)
        for key in ("sequence", "departure_elements_vary_flag"):
            if any(map(numeric, journey.get(key, []))):
                raise ValueError(f"Unsupported recovery option {key}")
        steps = (scalar(journey, "number_of_steps", 20) if scalar(journey, "override_num_steps")
                 else scalar(mission, "num_timesteps", 20))
        self.duty = (scalar(journey, "duty_cycle", 1) if scalar(journey, "override_duty_cycle")
                     else scalar(mission, "engine_duty_cycle", 1))
        self.step_s = (scalar(journey, "integration_step_size", DAY) if scalar(journey, "override_integration_step_size")
                       else scalar(mission, "integration_time_step_size", DAY))
        self.bounds = None
        if scalar(mission, "global_timebounded", 1):
            self.bounds = tuple(map(numeric, mission.get("total_flight_time_bounds", [0, 302])))
        self.tank = None
        if scalar(mission, "enable_electric_propellant_tank_constraint"):
            self.tank = scalar(mission, "maximum_electric_propellant", 1000)

        values = {}
        for row in trial.splitlines():
            if row.strip() and not row.lstrip().startswith("#"):
                key, value = row.split(",")
                if key.strip() in values:
                    raise ValueError(f"Duplicate trial variable {key}")
                values[key.strip()] = numeric(value)
        if steps % 2 or steps < 2 or int(steps) * 3 > len(values):
            raise ValueError("Invalid FBLT step count")
        self.keys = [[f"p0FBLT: step {i} u_{axis}" for axis in "xyz"] for i in range(int(steps))]
        expected = ([DEPART + key for key in (*AXES, "mass", "epoch")] + [FLIGHT]
                    + [ARRIVE + key for key in (*AXES, "mass")]
                    + ["p0FBLT: virtual chemical fuel", ELECTRIC] + [k for row in self.keys for k in row])
        if list(values) != expected:
            raise ValueError("Expected ordered Cartesian FBLT trial states and three controls per step")
        self.controls = [tuple(values[key] for key in row) for row in self.keys]
        self.start = values[DEPART + "epoch"]
        if DATE in case.coordinates and FIXED_RESTART not in self.mission:
            self.start = case.coordinates[DATE]
        self.duration = values[FLIGHT] * DAY
        self.width = self.duration / steps
        elements = tuple(map(numeric, journey.get("departure_elements", [])))
        self.state = State(self.start + JD_OFFSET, elements[:3], elements[3:], scalar(mission, "maximum_mass", 525.2))
        if not math.isfinite(self.duration) or self.duration <= 0 or self.duty <= 0 or self.start < 0:
            raise ValueError("Expected positive flight time and duty cycle and a valid departure MJD")
        for control in self.controls:
            self.arc(self.state, self.width, control)
        self.electric = values[ELECTRIC]
        if self.electric < 0 or values["p0FBLT: virtual chemical fuel"] != 0:
            raise ValueError("Expected electric-only FBLT propellant accounting")

    def arc(self, state, seconds, control=None):
        return Arc(state, seconds, step_s=self.step_s, control=control, duty_cycle=self.duty)

    def recovery(self, state, elapsed):
        """Fix the restart event. Remesh the remaining controls as an IPOPT initial guess."""
        remaining = self.duration - elapsed
        if remaining <= 0:
            raise ValueError("Recovery must precede the reference arrival")
        epoch = self.start + elapsed / DAY
        mission = dict(launch_window_open_date=epoch, maximum_mass=state.mass_kg)
        if self.bounds:
            lo, hi = self.bounds
            if elapsed / DAY >= hi:
                raise ValueError("Recovery exceeds the mission flight time limit")
            mission["total_flight_time_bounds"] = f"{max(0, lo - elapsed/DAY)} {hi - elapsed/DAY}"
        if self.tank is not None:
            capacity = self.tank - (self.state.mass_kg - state.mass_kg)
            if capacity < 0:
                raise ValueError("Propagation exhausted the electric tank")
            mission["maximum_electric_propellant"] = capacity
        journey = dict(departure_elements=" ".join(map(str, state.vector[:6])),
                       departure_elements_reference_epoch=epoch, wait_time_bounds="0 0", bounded_departure_date=0)
        updates = dict(zip((DEPART + key for key in (*AXES, "mass", "epoch")), (*state.vector, epoch)))
        updates[FLIGHT] = remaining / DAY
        # Use midpoint samples for the new mesh. Propellant and arrival mass are guesses.
        for i, keys in enumerate(self.keys):
            time = elapsed + (i + 0.5)*remaining/len(self.keys)
            updates.update(zip(keys, self.controls[min(int(time/self.width), len(self.keys)-1)]))
        updates[ELECTRIC] = self.electric * (remaining / self.duration)
        updates[ARRIVE + "mass"] = state.mass_kg - updates[ELECTRIC]
        if updates[ARRIVE + "mass"] <= 0:
            raise ValueError("Nonpositive estimated arrival mass")
        def update(match):
            key = match[1][:-1].strip()
            return match[1] + repr(updates[key]) if key in updates else match[0]
        body = TRIAL.sub(update, self.journey)
        return FIXED_RESTART + "\n" + overlay(self.mission, mission) + "BEGIN_JOURNEY\n" + overlay(body, journey)


def _driver_options(reference, folder, engine, driver):
    source = reference.case.options
    if engine:
        source = isolate_table(source, engine.hardware, Path(folder))
        source = overlay(source, dict(universe_folder=engine.universe.resolve().as_posix(),
                                      HardwarePath=engine.hardware.resolve().as_posix()))
        sibling = engine.executable.with_name("PropulatorDriver" + engine.executable.suffix)
        if driver is None and sibling.is_file():
            driver = sibling
    options = Path(folder) / "reference.emtgopt"
    options.write_text(source, encoding="utf-8")
    return Propulator(options, driver=driver)


def _prefix(ref, prop, times):
    """Share full nominal steps and batch partial steps for all outages within each step."""
    state = ref.state
    results = [None] * len(times)
    last = max(times)
    for i, control in enumerate(ref.controls):
        left, right = i * ref.width, (i+1) * ref.width
        indexes = [j for j, t in enumerate(times) if left < t < right]
        for j, t in enumerate(times):
            if t == left:
                results[j] = state
        arcs = [ref.arc(state, times[j] - left, control) for j in indexes]
        if last >= right:
            arcs.append(ref.arc(state, ref.width, control))
        batch = prop.batch(arcs) if arcs else []
        for j, result in zip(indexes, batch):
            results[j] = result.state
        if last < right:
            break
        state = batch[-1].state
    return results


def outages(case, dates, outage_s, engine, driver):
    ref = Reference(case)
    length = numeric(outage_s)
    times = [(date - ref.start) * DAY for date in dates]
    if length <= 0 or not times or any(t < 0 or t + length >= ref.duration for t in times):
        raise ValueError("Outages must start within the phase and end before arrival")
    with TemporaryDirectory(prefix="peatsa-outage-") as folder:
        prop = _driver_options(ref, folder, engine, driver)
        starts = _prefix(ref, prop, times)
        ends = prop.batch(ref.arc(state, length) for state in starts)
        return [replace(case, options=ref.recovery(result.state, time + length),
                        coordinates={**case.coordinates, "Outage MJD": date}, initial_source="Propulator outage")
                for date, time, result in zip(dates, times, ends)]


def maneuvers(case, step, draws, engine, driver):
    ref = Reference(case)
    if type(step) is not int or not 0 <= step < len(ref.controls) - 1:
        raise ValueError("Select a zero-based maneuver step before the last FBLT step")
    controls = [perturb(ref.controls[step], errors) for errors in draws]
    with TemporaryDirectory(prefix="peatsa-maneuver-") as folder:
        prop = _driver_options(ref, folder, engine, driver)
        start, = _prefix(ref, prop, [step * ref.width])
        ends = prop.batch(ref.arc(start, ref.width, control) for control in controls)
        return [ref.recovery(result.state, (step+1) * ref.width) for result in ends]
