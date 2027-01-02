"""Run from an installed package with its python directory on PYTHONPATH."""
from math import dist
from pathlib import Path

from PyEMTG.Propulator import Propulator, State

engine = Propulator(Path(__file__).with_name("solar.emtgopt"))
start = State(2454000.5, (149597870.691, 0, 0), (0, 29.784691832592745, 0), 500)
settings = dict(step_s=60, control=(0, 1, 0), duty_cycle=0.75)
forward = engine.propagate(start, 600, stm=True, **settings)
back = engine.propagate(forward.state, -600, **settings)
print("Final state", forward.state)
print("Mass used [kg]", start.mass_kg - forward.state.mass_kg)
print("Derivative of final x with respect to initial vx [s]", forward.stm[0][3])
print("Round-trip position error [km]", dist(start.position_km, back.state.position_km))
