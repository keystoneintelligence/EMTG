"""Declarative PEATSA studies. A case number is its position in the plan."""
from __future__ import annotations

import csv
import itertools
import math
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
import re
from typing import Mapping


class Mode(IntEnum):
    CUSTOM = 0
    MISSED_THRUST = 1
    TRADE = 2
    MISSED_THRUST_TRADE = 3
    BATCH = 4
    MANEUVER_MONTE_CARLO = 5


OPTION = re.compile(r"MO\.(?:Journeys\[(\d+)\]\.)?([A-Za-z]\w*)(?:\[(\d+)\])?")
DATE = "MO.launch_window_open_date"
IMPULSE = "MO.Journeys[0].initial_impulse_bounds[1]"


def numeric(value):
    if not math.isfinite(float(value)):
        raise ValueError("Trade values must be finite")
    return float(value)


def trades(text: str, kind: int):
    """Expand historical type 0 (one factor), 1 (product) or 2 (explicit)."""
    rows = [[s.strip() for s in row] for row in csv.reader(text.splitlines()) if any(row)]
    if len(rows) < 4 or kind not in (0, 1, 2):
        raise ValueError("Expected two reference rows, option names and trade values")
    names = rows[2]
    if len(set(names)) != len(names) or not all(OPTION.fullmatch(n) for n in names):
        raise ValueError("Expected distinct numeric MO option paths")
    data = rows[3:]
    if any(len(r) > len(names) and any(r[len(names):]) for r in data):
        raise ValueError("Extra trade value")
    if kind == 2:
        if any(len(r) < len(names) or not all(r[:len(names)]) for r in data):
            raise ValueError("Incomplete explicit case")
        return [dict(zip(names, map(numeric, r[:len(names)]))) for r in data]
    columns = [[numeric(r[i]) for r in data if i < len(r) and r[i]] for i in range(len(names))]
    if not all(columns):
        raise ValueError("Empty trade axis")
    if kind == 1:
        return [dict(zip(names, values)) for values in itertools.product(*columns)]
    if len(data[0]) < len(names) or not all(data[0][:len(names)]):
        raise ValueError("Missing defaults")
    defaults = dict(zip(names, map(numeric, data[0][:len(names)])))
    return [defaults | {name: value} for name, values in zip(names, columns) for value in values[1:]]


def update_option(source, path, value):
    """Edit a scalar or indexed element in its original mission/journey scope."""
    match = OPTION.fullmatch(path)
    if not match:
        raise ValueError(f"Invalid option {path}")
    journey, key, index = match.groups()
    sections = source.split("BEGIN_JOURNEY")
    scope = 0 if journey is None else 1 + int(journey)
    if scope >= len(sections):
        raise ValueError(f"Missing journey for {path}")
    pattern = re.compile(r"(?m)^[ \t]*" + key + r"[ \t]+(.+)$")
    lines = pattern.findall(sections[scope])
    if len(lines) != 1:
        raise ValueError(f"Specify {path} explicitly once in the template")
    fields = lines[0].split()
    if (index is None and len(fields) != 1) or int(index or 0) >= len(fields):
        raise ValueError(f"Invalid element for {path}")
    i = int(index or 0)
    numeric(fields[i])
    number = numeric(value)
    fields[i] = str(int(number)) if number.is_integer() else str(number)
    sections[scope] = pattern.sub(key + " " + " ".join(fields), sections[scope])
    return "BEGIN_JOURNEY".join(sections)


TRIAL = re.compile(r"(?m)^([ \t]*p\d+[^,\n]+,)[^\n]*$")
FIXED_RESTART = "# PEATSA fixed Propulator restart"


def descriptions(options):
    names = []
    for j, section in enumerate(options.split("BEGIN_JOURNEY")[1:]):
        names.extend(f"j{j}" + n[:-1].strip() for n in TRIAL.findall(section))
    return tuple(names)


def seeded(options, labels, vector):
    if not labels or tuple(labels) != descriptions(options) or len(labels) != len(vector):
        raise ValueError("Incompatible trial-vector descriptions")
    values = iter(vector)
    fixed = FIXED_RESTART in options.splitlines()

    def apply(match):
        value = numeric(next(values))
        if fixed and match[1].strip().startswith("p0FBLTFreePointFreeDirectDeparture: event left state "):
            return match[0]
        return match[1] + repr(value)

    return TRIAL.sub(apply, options)


@dataclass(frozen=True)
class Case:
    options: str
    coordinates: Mapping[str, float] = field(default_factory=dict)
    family: str = "default"
    initial_source: str = "template"

    def __post_init__(self):
        if "BEGIN_JOURNEY" not in self.options or "END_JOURNEY" not in self.options:
            raise ValueError("Expected EMTG v2 journey options")
        for value in self.coordinates.values():
            if type(value) not in (float, int):
                raise ValueError("Coordinates must be numbers")
            numeric(value)


@dataclass(frozen=True)
class Campaign:
    cases: tuple[Case, ...]
    mode: Mode = Mode.TRADE
    rounds: int = 1
    windows: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    metric: str = "deterministic_delta_v"
    maximize: bool = False
    allow_self: bool = True
    seed: int = 0
    policy: str = "best"

    def __post_init__(self):
        Mode(self.mode)
        if not self.cases or type(self.rounds) is not int or self.rounds < 1:
            raise ValueError("Expected cases and a positive round count")
        if self.policy not in ("nearest", "best"):
            raise ValueError("Choose nearest or best")
        if type(self.maximize) is not bool or type(self.allow_self) is not bool:
            raise ValueError("Expected Boolean maximize and allow_self settings")
        if not all(isinstance(c, Case) for c in self.cases):
            raise ValueError("Expected Case objects")
        for key, (lo, hi) in self.windows.items():
            if (type(lo) not in (int, float) or type(hi) not in (int, float)
                    or numeric(lo) > numeric(hi) or any(key not in c.coordinates for c in self.cases)):
                raise ValueError(f"Invalid seed window {key}")

    @classmethod
    def trade(cls, template: str, rows, **settings):
        def build(row):
            source = template
            for name, value in row.items():
                source = update_option(source, name, value)
            return Case(source, dict(row))
        return cls(tuple(map(build, rows)), **settings)

    @classmethod
    def batch(cls, path, **settings):
        return cls((Case(Path(path).read_text(encoding="utf-8")),), Mode.BATCH, **settings)

    @classmethod
    def generate(cls, mode, generator, **settings):
        """Explicit Python provider for custom, outage and maneuver scenarios."""
        from PyEMTG.OuterLoop.randomness import random_stream
        mode = Mode(mode)
        rng = random_stream(settings.get("seed", 0), "PEATSA", mode.value)
        cases = tuple(generator(rng))
        if not all(isinstance(case, Case) for case in cases):
            raise TypeError("Generators must yield Case instances")
        return cls(cases, mode, **settings)

    def neighbor(self, target, best):
        """Choose from the immutable previous frontier. Only one axis may change."""
        case = self.cases[target]
        expected = descriptions(case.options)
        eligible = []
        for index, record in best.items():
            other = self.cases[index]
            if not record["feasible"] or case.family != other.family:
                continue
            if index == target and not self.allow_self:
                continue
            if case.coordinates.keys() != other.coordinates.keys():
                continue
            changes = [key for key, value in case.coordinates.items() if value != other.coordinates[key]]
            distance = 0
            if changes:
                if len(changes) != 1 or changes[0] not in self.windows:
                    continue
                key = changes[0]
                lo, hi = self.windows[key]
                delta = other.coordinates[key] - case.coordinates[key]
                if not lo <= delta <= hi:
                    continue
                distance = abs(delta) / max(abs(lo), abs(hi))
            elif index != target:
                continue
            if not record.get("labels") or tuple(record["labels"]) != expected:
                continue
            score = record["score"] * (-1 if self.maximize else 1)
            rank = (score, distance) if self.policy == "best" else (index == target, distance, score)
            eligible.append((rank, index))
        return min(eligible)[1] if eligible else None
