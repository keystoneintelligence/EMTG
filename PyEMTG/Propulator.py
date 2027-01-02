"""Signed, batched EMTG propagation with isolated native state and no Python dependencies.

States use the journey's central body and J2000 inertial axes. Times are Julian
dates on EMTG's dynamical time scale. All durations and integration steps are
seconds. The returned STM differentiates (x,y,z,vx,vy,vz,mass) at fixed time,
journey, control and duty cycle. See docs/0_Users/propulator.md.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from typing import Iterable

__all__ = ["Arc", "PropagationError", "Propulator", "Result", "State"]

Vector = tuple[float, float, float]
Matrix = tuple[tuple[float, ...], ...]


def _number(value, name):
    if isinstance(value, bool):
        raise ValueError(f"Invalid Propulator {name}")
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Invalid Propulator {name}") from exc
    if not math.isfinite(value):
        raise ValueError(f"Invalid Propulator {name}")
    return value


def _vector(value, name):
    vector = tuple(_number(v, name) for v in value)
    if len(vector) != 3:
        raise ValueError(f"Invalid Propulator {name}, expected three components")
    return vector


@dataclass(frozen=True)
class State:
    """A physical spacecraft state. Use the returned state directly for the next arc."""
    jd: float
    position_km: Vector
    velocity_km_s: Vector
    mass_kg: float

    def __post_init__(self):
        object.__setattr__(self, "jd", _number(self.jd, "epoch"))
        object.__setattr__(self, "position_km", _vector(self.position_km, "position"))
        object.__setattr__(self, "velocity_km_s", _vector(self.velocity_km_s, "velocity"))
        object.__setattr__(self, "mass_kg", _number(self.mass_kg, "mass"))
        if self.mass_kg <= 0 or not any(self.position_km):
            raise ValueError("Invalid Propulator mass or radial distance")

    @property
    def vector(self) -> tuple[float, ...]:
        """Seven physical variables in the row and column order of Result.stm."""
        return (*self.position_km, *self.velocity_km_s, self.mass_kg)


@dataclass(frozen=True)
class Arc:
    """One independent request. Omit control to coast. Negative durations integrate backward."""
    state: State
    duration_s: float
    journey: int = 0
    step_s: float = 60.0
    control: Vector | None = None
    duty_cycle: float = 1.0

    def __post_init__(self):
        if not isinstance(self.state, State):
            raise TypeError("Expected a Propulator State")
        journey = _number(self.journey, "journey")
        if not journey.is_integer() or not 0 <= journey <= 2147483647:
            raise ValueError("Invalid Propulator journey index")
        object.__setattr__(self, "journey", int(journey))
        for key in ("duration_s", "step_s", "duty_cycle"):
            object.__setattr__(self, key, _number(getattr(self, key), key))
        if self.step_s <= 0 or abs(self.duration_s) - self.step_s == abs(self.duration_s):
            raise ValueError("Invalid Propulator integration step")
        if not 0 <= self.duty_cycle <= 1:
            raise ValueError("Invalid Propulator duty cycle")
        if self.control is not None:
            object.__setattr__(self, "control", _vector(self.control, "control"))
            if math.hypot(*self.control) > 1 + 1e-12:
                raise ValueError("Invalid Propulator control magnitude")

    @classmethod
    def from_row(cls, row: Iterable[float]) -> Arc:
        """Import a legacy 12-column coast or 15-column controlled request."""
        row = tuple(row)
        if len(row) not in (12, 15):
            raise ValueError("Invalid Propulator row, expected 12 or 15 columns")
        return cls(State(row[0], row[4:7], row[7:10], row[10]), row[-1], row[1], row[3],
                   row[11:14] if len(row) == 15 else None, row[2])

    def to_row(self) -> tuple[float, ...]:
        return (self.state.jd, self.journey, self.duty_cycle, self.step_s,
                *self.state.vector, *(self.control or ()), self.duration_s)


@dataclass(frozen=True)
class Result:
    """Final state, optional physical 7×7 STM and EMTG's augmented 14×14 matrix."""
    state: State
    native_stm: Matrix | None = None

    @property
    def stm(self) -> Matrix | None:
        return None if self.native_stm is None else tuple(row[:7] for row in self.native_stm[:7])


class PropagationError(subprocess.CalledProcessError):
    """Native failure with driver diagnostics, compatible with the PEATSA adapter."""
    def __str__(self):
        detail = (self.stderr or self.stdout or b"").decode(errors="replace").strip()
        return f"{super().__str__()}\n{detail}"


def _driver():
    if os.getenv("EMTG_PROPULATOR"):
        return os.environ["EMTG_PROPULATOR"]
    name = "PropulatorDriver.exe" if os.name == "nt" else "PropulatorDriver"
    root = Path(__file__).resolve().parents[1]
    preset = "windows-release" if os.name == "nt" else "linux-release"
    folders = (root.parent / "bin",) if root.name == "python" else (
        root / "_local/builds" / preset / "bin", root / "bin")
    for folder in folders:
        if (folder / name).is_file():
            return folder / name
    found = shutil.which(name)
    if not found:
        raise FileNotFoundError("Set EMTG_PROPULATOR to PropulatorDriver or pass driver=...")
    return found


def _read(path, prefix, skip, count, width):
    if not path.is_file():
        raise RuntimeError(f"Propulator did not create {path.name}")
    lines = path.read_text(encoding="ascii").splitlines()
    header = next((i for i, line in enumerate(lines) if line.startswith(prefix)), None)
    if header is None:
        raise ValueError(f"Missing Propulator header in {path.name}")
    rows = []
    for line in lines[header + skip:]:
        if line.strip():
            values = tuple(_number(v, "output") for v in line.split(","))
            if len(values) != width:
                raise ValueError(f"Invalid Propulator column count in {path.name}")
            rows.append(values)
    if len(rows) != count:
        raise ValueError(f"Expected {count} results in {path.name}, received {len(rows)}")
    return rows


class Propulator:
    """Run one native process per batch. Inputs and outputs never share scratch files."""
    def __init__(self, options: str | Path, *, driver: str | Path | None = None, timeout: float = 300):
        self.options = Path(options)
        self.driver = str(_driver() if driver is None else driver)
        self.timeout = _number(timeout, "timeout")
        if self.timeout <= 0:
            raise ValueError("Invalid Propulator timeout")

    def propagate(self, state: State, duration_s: float, *, journey: int = 0, step_s: float = 60.0,
                  control: Vector | None = None, duty_cycle: float = 1.0, stm: bool = False) -> Result:
        """Propagate one arc. Use batch for multiple independent initial conditions."""
        arc = Arc(state, duration_s, journey, step_s, control, duty_cycle)
        return self.batch([arc], stm=stm)[0]

    def batch(self, arcs: Iterable[Arc], *, stm: bool = False) -> list[Result]:
        """Return results in input order. Raise on any failed or incomplete row."""
        arcs = tuple(arcs)
        if not arcs:
            return []
        if not all(isinstance(arc, Arc) for arc in arcs):
            raise TypeError("batch expects Arc instances")
        with TemporaryDirectory(prefix="emtg-propulator-") as directory:
            root = Path(directory)
            source, output, matrices = (root / name for name in ("input.csv", "output.csv", "stm.csv"))
            source.write_text("".join(",".join(map(str, arc.to_row())) + "\n" for arc in arcs), encoding="ascii")
            command = [self.driver, str(self.options), str(source), str(output)]
            if stm:
                command.append(str(matrices))
            process = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, timeout=self.timeout)
            if process.returncode or b"Propulator failed" in process.stdout:
                raise PropagationError(process.returncode or 1, command, process.stdout, process.stderr)
            rows = _read(output, "JD,", 1, len(arcs), 8)
            if stm:
                augmented = _read(matrices, "row ordered", 1, len(arcs), 196)
            results = []
            for i, (arc, row) in enumerate(zip(arcs, rows)):
                if abs(row[0] - (arc.state.jd + arc.duration_s / 86400.0)) > 1e-6:
                    raise ValueError(f"Invalid propagated epoch for row {i + 1}")
                state = State(row[0], row[1:4], row[4:7], row[7])
                matrix = tuple(augmented[i][k:k + 14] for k in range(0, 196, 14)) if stm else None
                results.append(Result(state, matrix))
            return results
