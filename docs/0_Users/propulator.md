# Propulator

Propulator integrates one arc or a batch of independent spacecraft states using EMTG's time-domain equations of motion, hardware models and numerical integrators. It does not run a mission optimizer. The distribution includes a native executable, a standard-library Python interface and runnable examples. The examples use solar point-mass gravity and need no external kernels.

## Try the installed package

Extract the Windows x64 ZIP or experimental Linux x64 tarball. From the extracted folder, run the three example arcs and the Python round trip. The working directory must be writable.

### Windows PowerShell

```powershell
$example = "share/emtg/examples/propulator"
.\bin\PropulatorDriver.exe "$example/solar.emtgopt" "$example/arcs.csv" states.csv stm.csv
$env:PYTHONPATH = (Resolve-Path python).Path
python "$example/round_trip.py"
```

### Linux

```bash
example=share/emtg/examples/propulator
./bin/PropulatorDriver "$example/solar.emtgopt" "$example/arcs.csv" states.csv stm.csv
export PYTHONPATH="$PWD/python"
python3 "$example/round_trip.py"
```

The first two rows coast one day forward and backward from the same initial state. The third applies thrust for 600 seconds at 75% averaged duty. Its final mass should be about 499.996176 kg. The Python example then reverses this last arc. Expect a position closure error below 0.00001 km.

## Python

Use Python 3.12. In the source tree, import from the repository root and use the mission at `examples/propulator/solar.emtgopt`. For a custom build, set `EMTG_PROPULATOR` to the executable or pass `driver=...`. An explicit argument takes priority, followed by the environment, the installed or local release build, and then PATH.

```python
from PyEMTG.Propulator import Arc, Propulator, State

engine = Propulator("share/emtg/examples/propulator/solar.emtgopt")
state = State(jd=2454000.5,
              position_km=(149597870.691, 0, 0),
              velocity_km_s=(0, 29.784691832592745, 0),
              mass_kg=500)

burn = engine.propagate(state, 600, control=(0, 1, 0), duty_cycle=0.75, stm=True)
print(burn.state.mass_kg, burn.stm[0][3])
back = engine.propagate(burn.state, -600, control=(0, 1, 0), duty_cycle=0.75)

cases = [Arc(state, 86400, step_s=900),
         Arc(state, -86400, step_s=900),
         Arc(state, 600, control=(0, 1, 0), duty_cycle=0.75)]
results = engine.batch(cases, stm=True)
```

Each call launches an isolated process. Batch independent requests to pay the mission and kernel loading cost once. Results stay in request order. To fly a sequence, pass the returned state into the next call and reverse the arc order when tracing back. An empty batch returns an empty list. The default timeout of 300 seconds applies to the whole call. Override it with `Propulator(options, timeout=...)`.

## Native input and output

```text
PropulatorDriver MISSION.emtgopt INPUT.csv OUTPUT.csv [STM.csv]
```

Use one row per arc. A leading `JD,` header, blank lines and lines beginning with `#` are optional. Use a decimal point and separate fields with commas. Whitespace-delimited input is supported for older scripts.

| Columns (one-based) | Meaning |
| --- | --- |
| 1 | Julian date on the EMTG ET/TDB time scale. Do not pass MJD or UTC. |
| 2 | Zero-based journey, selecting the central body, perturbations and stage. |
| 3 | Duty cycle from 0 to 1. Required even on coast rows. |
| 4 | Positive step in seconds. Fixed-step RK8 uses a shortened last step. Adaptive RK uses this as its maximum step. |
| 5–7 | Cartesian position relative to the journey central body, J2000 inertial axes, km. |
| 8–10 | Velocity in the same frame, km/s. |
| 11 | Positive total spacecraft mass, kg. |
| 12–14 on a 15-column row | Constant inertial control components. Norm from 0 to 1 gives the throttle fraction. |
| Last (12 or 15) | Signed seconds. Positive moves forward, negative moves backward, zero returns the input. |

The state file has two preamble lines, a header and eight columns per result in the order JD, x, y, z, vx, vy, vz, mass. The optional matrix file has three preamble lines and one 196-number row per result, flattened in row-major order. The native interface preserves the historical augmented 14×14 layout and writes double precision. Python exposes this as `result.native_stm`.

## What the matrix means

`result.stm` is the 7×7 partial derivative of the final physical state with respect to the initial physical state for fixed epoch, duration, control and duty cycle. Both axes follow `State.vector` in the order x, y, z, vx, vy, vz, mass. For example, element [0][3] has units of seconds. If `stm=False`, both matrix properties are `None`. The augmented slots include internal bookkeeping and sensitivities and are outside the qualified physical block. For consecutive arcs multiply the later matrix on the left. Include any frame change or discrete maneuver Jacobian separately.

## Force models and limits

* Mission options configure the integrator and forces. Propulator always uses numerical integration, including for a mission normally optimized with an analytic Kepler phase. Explicit `universe_folder` and `HardwarePath` entries take precedence. Relative paths are evaluated from the process working directory. Otherwise set `EMTG_DATA_DIR` to a folder containing Universe and HardwareModels, or use the packaged data beside the installation.
* For non-solar central bodies use SPICE or SplineEphem and supply kernels spanning the requested interval. Large BSP files are external. Supply the mission's hardware and throttle tables. The runner does not choose a launch vehicle or optimize the controls.
* With `duty_cycle_type 0` the engine averages thrust and propellant flow. With `duty_cycle_type 1` it burns first and coasts last when moving forward. Backward integration reverses that sequence. A zero duty cycle coasts. A zero control vector requests no thrust. ACS mass use can still apply.
* A negative interval reconstructs an earlier state. This can increase mass. Propagation does not enforce dry-mass, altitude, collision or other mission feasibility limits. The input carries total mass, with virtual tanks initialized to zero. Supply stage and frame transitions outside the arc.
* Use distinct paths for mission, input and outputs. The driver reports invalid rows on standard error with a one-based input line and exits nonzero on failure. Existing outputs can belong to an earlier run. Always check the exit code. The Python API checks output count, finite values, mass, epoch and matrix shape. Invalid input raises `ValueError`, driver failures raise `PropagationError`, missing executables raise `FileNotFoundError`, and timeouts raise `subprocess.TimeoutExpired`.

## Additional checks

`finite_thrust.emtgopt` is a four-control FBLT mission with independently calculated endpoints. Run it with EMTGv9 in a writable scratch directory to inspect the native trajectory and its match point. The Propulator test suite checks both propagation directions, compares this trajectory with a separate DOP853 solution, and verifies the full physical matrix with centered finite differences. Use smaller steps and check convergence for a new force model, close approach or discontinuous throttle law.
