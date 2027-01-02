"""Compatibility adapter for legacy PEATSA propagation rows and PSFB steps."""
import math
from pathlib import Path

if __package__ and __package__.startswith("PyEMTG."):
    from ..Propulator import Arc, Propulator
else:
    from Propulator import Arc, Propulator


def propagate(driver, options, states, *, timeout=300):
    """Return JD, position, velocity and mass in the original row order."""
    engine = Propulator(options, driver=driver, timeout=timeout)
    results = engine.batch(Arc.from_row(row) for row in states)
    return [(result.state.jd, *result.state.vector) for result in results]


def propagate_legacy(order, suffix, rows=None):
    """Preserve the input/output filenames consumed by the original PEATSA waiter."""
    root = Path(order.cases_directory)
    source = root / f"PropulationIn{suffix}.csv"
    target = root / f"PropulationOut{suffix}.csv"
    if rows is not None:
        source.write_text("#JD,journey,duty,step_s,x,y,z,vx,vy,vz,mass,[ux,uy,uz,]duration_s\n" +
                          "".join(",".join(map(str, row)) + "\n" for row in rows), encoding="ascii")
    states = [line.split(",") for line in source.read_text().splitlines()
              if line.strip() and not line.startswith("#")]
    installation = Path(order.emtg_root_directory)
    driver = next((folder / name for folder in (installation, installation / "bin")
                   for name in ("PropulatorDriver.exe", "PropulatorDriver") if (folder / name).is_file()), None)
    output = propagate(driver, Path(order.reference_files_location) / order.reference_options_file_name, states)
    # Propulator verified each epoch. Advance the independent variable from the
    # requested duration so RK substep rounding never accumulates between CSVs.
    output = [(float(row[0]) + float(row[-1]) / 86400, *result[1:])
              for row, result in zip(states, output)]
    with target.open("w", encoding="ascii") as stream:
        stream.write("JD,x,y,z,vx,vy,vz,mass\n")
        for row in output:
            stream.write(",".join(map(str, row)) + "\n")
    return output


def _burn(order, box):
    options = box.PEATSAdough
    journey = options.Journeys[0]
    if journey.num_interior_control_points != 1:
        raise ValueError("Legacy propagation requires one control point per PSFB step")
    event = box.PEATSAcrust.Journeys[0].missionevents[1]
    norm = math.hypot(*event.Thrust)
    if event.EventType != "PSFBthrust" or not norm:
        raise ValueError("Expected a nonzero PSFBthrust event after departure")
    control = tuple(u * event.DVmagorThrottle / norm for u in event.Thrust)
    duty = order.override_propulated_duty_cycle or (
        journey.duty_cycle if journey.override_duty_cycle else options.engine_duty_cycle)
    seconds = event.TimestepLength * 86400
    if not 0 < duty <= 1 or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Invalid PSFB burn time or duty cycle")
    # The high-fidelity report lists thrust and coast separately. Averaged
    # duty reports the entire step and scales thrust and mass flow instead.
    coast = 0.0
    if options.duty_cycle_type == 1:
        coast = seconds * (1 / duty - 1)
        duty = 1.0
    step = journey.integration_step_size if journey.override_integration_step_size else options.integration_time_step_size
    return options.user_data["MonteCarloOriginalJourney"], step, control, duty, seconds, coast


def legacy_steps(order, pairs, draw):
    """Execute one perturbed step then one nominal step for each sample."""
    burns = [_burn(order, first) for first, second in pairs]
    following = [_burn(order, second) for first, second in pairs]
    states = [(first.PEATSAdough.user_data.get("InitialEpochWithAllErrors",
                                            first.PEATSAdough.launch_window_open_date + 2400000.5),
               *first.PEATSAdough.user_data["InitialStateWithAllErrors"]) for first, second in pairs]
    remaining = [burn[4] for burn in burns]
    coasts = [burn[5] for burn in burns]
    counter = 0
    while any(remaining) or any(coasts):
        active, rows = [], []
        for i, (journey, step, control, duty, _, _) in enumerate(burns):
            jd, *state = states[i]
            if remaining[i]:
                duration = min(86400.0, remaining[i])
                remaining[i] -= duration
                row = (jd, journey, duty, step, *state, *draw(control), duration)
            elif coasts[i]:
                row = (jd, journey, 0, step, *state, coasts[i])
                coasts[i] = 0.0
            else:
                continue
            active.append(i)
            rows.append(row)
        for i, result in zip(active, propagate_legacy(order, counter, rows)):
            states[i] = result
        counter += 1

    rows = [(state[0], j, duty, step, *state[1:], *control, duration)
            for state, (j, step, control, duty, duration, _) in zip(states, following)]
    ends = propagate_legacy(order, "Final", rows)
    rows = [(state[0], j, 0, step, *state[1:], coast)
            for state, (j, step, _, _, _, coast) in zip(ends, following)]
    return states, propagate_legacy(order, "Final2", rows)
