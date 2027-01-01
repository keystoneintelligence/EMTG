"""Strict, unit-aware comparison for Testatron's native scientific reports."""
from __future__ import annotations

import math
import re
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value):
    x = float(value)
    require(math.isfinite(x), f"Non-finite value {value}")
    return x


def vector(values):
    return [number(x) for x in values]


# Order follows the printed event table. Text in numeric fields (e.g.
# "LV-supplied") is categorical and must match exactly.
EVENT_FIELDS = (
    "number jd date type location step altitude bdotr bdott ra dec c3 "
    "x y z vx vy vz dvx dvy dvz tx ty tz magnitude thrust isp power "
    "mdot mass engines active_power throttle"
).split()
SCALARS = {
    "J = ": "objective",
    "Total deterministic deltav (km/s):": "dv",
    "Total statistical deltav (km/s):": "statistical_dv",
    "Flight time (y):": "flight_years",
    "Spacecraft: Electric propellant used (kg):": "electric",
    "Spacecraft: Chemical fuel used (kg):": "fuel",
    "Spacecraft: Chemical oxidizer used (kg):": "oxidizer",
    "Spacecraft: Dry mass (kg):": "dry",
}
VECTORS = {
    "Decision Vector:": "X", "Xupperbounds": "Xhi", "Xlowerbounds": "Xlo",
    "Constraint_Vector": "F", "Fupperbounds.": "Fhi", "Flowerbounds": "Flo",
    "Xdescriptions": "Xnames", "Fdescriptions": "Fnames",
}


def read_report(path: Path):
    """Keep full vectors and event rows. Reject partial and ambiguous reports."""
    data = {}
    events = []
    journeys = []
    boundaries = []

    def add(key, value):
        require(key not in data, f"Duplicate {key}")
        data[key] = value

    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("Journey:"):
            journeys.append([int(line.split(":")[1]), len(events)])
        elif line.startswith(("Central Body:", "Frame:", "mu (km^3/s^2):")):
            journeys[-1].append(line.split(":")[1].strip())
        elif line.startswith("Boundary: "):
            boundaries.append(vector(line.split()[2:]))
        elif re.match(r"^\s*\d+\s*\|", line):
            fields = [s.strip() for s in line.split("|")]
            require(len(fields) == len(EVENT_FIELDS) + 1 and not fields[-1], "Malformed event")
            event = {}
            for key, raw in zip(EVENT_FIELDS, fields):
                if key in ("type", "location", "date", "throttle") or raw in ("-", "impulse", "LV-supplied"):
                    event[key] = raw
                else:
                    event[key] = number(raw)
            for k in ("jd", "step", "x", "y", "z", "vx", "vy", "vz", "mass"):
                require(isinstance(event[k], float), f"Missing event {k}")
            events.append(event)
        elif line.partition(",")[0] in VECTORS:
            name, *fields = line.split(",")
            key = VECTORS[name]
            add(key, [f.strip() for f in fields] if key.endswith("names") else vector(fields))
        else:
            for prefix, key in SCALARS.items():
                if line.startswith(prefix):
                    add(key, number(line[len(prefix):]))
                    break
    missing = (set(SCALARS.values()) | set(VECTORS.values())) - data.keys()
    require(not missing, f"Missing fields {sorted(missing)}")
    require(journeys and events and all(len(j) == 5 for j in journeys), "Incomplete journeys")
    for key in ("X", "F"):
        size = len(data[key])
        require(size and all(len(data[key+s]) == size for s in ("lo", "hi", "names")),
                f"Inconsistent {key} vector length")
        require(all(a <= b for a, b in zip(data[key+"lo"], data[key+"hi"])), f"Invalid {key} bounds")
    require(math.isclose(data["F"][0], data["objective"], abs_tol=1e-12), "J differs from F[0]")
    return dict(data, journeys=journeys, events=events, boundaries=boundaries)


# Absolute windows for historical replays, including SPK vintage and report
# rounding. For Community-only deltas use the tighter same-kernel windows.
TOLERANCES = {
    "jd": 2e-8, "step": 1e-7, "flight_years": 1e-9,
    "x": 10, "y": 10, "z": 10, "vx": 2e-6, "vy": 2e-6, "vz": 2e-6,
    "ra": .002, "dec": .002, "altitude": .01, "bdotr": .01, "bdott": .01,
    "c3": 2e-5, "mass": .002, "power": 2e-5, "active_power": 2e-5,
    "mdot": 1e-11, "thrust": 1e-5, "magnitude": 1e-5, "isp": 1,
    "X": 1e-10, "F": 1e-6, "objective": 1e-7,
    "electric": .001, "fuel": .001, "oxidizer": .001, "dry": .001,
}


def fields(report):
    """Flatten with stable paths so that missing vector elements are failures."""
    for key in SCALARS.values():
        yield key, key, report[key]
    for key in (*VECTORS.values(), "journeys"):
        for i, value in enumerate(report[key]):
            yield f"{key}[{i}]", key, value
    for i, event in enumerate(report["events"]):
        for key, value in event.items():
            if key != "date":  # rounded calendar rendering of JD
                yield f"events[{i}].{key}", key, value
    for i, state in enumerate(report["boundaries"]):
        for j, value in enumerate(state):
            yield f"boundaries[{i}][{j}]", "x" if j < 3 else "vx", value


def differences(baseline, candidate, *, deltas=None):
    """Return all mismatches, including extra, missing and nonnumeric fields."""
    reference = {path: value for path, _, value in fields(baseline)}
    # Pinned differences from NASA are independent expectations, not a list
    # of fields to ignore. A deletion, new discrepancy or unexpected recovery
    # requires review. None represents a field absent from Community output.
    deltas = deltas or {}
    for path, value in deltas.items():
        if value is None:
            del reference[path]
        else:
            reference[path] = value
    for path, key, actual in fields(candidate):
        expected = reference.pop(path, None)
        tolerance = TOLERANCES.get(key, 1e-7)
        if path in deltas:
            tolerance = min(tolerance, .01 if key in ("x", "y", "z") else 1e-7)
        if isinstance(actual, float) and isinstance(expected, float):
            if math.isclose(actual, expected, abs_tol=tolerance, rel_tol=1e-11):
                continue
        elif actual == expected:
            continue
        yield path, expected, actual, tolerance
    for path, expected in reference.items():
        yield path, expected, None, 0
