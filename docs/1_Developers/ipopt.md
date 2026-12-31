# IPOPT backend

See [native solver results](solver_results.md) for machine-readable termination,
feasibility, convergence and attempt history in `<mission_name>.result.json`.

IPOPT is EMTG's default nonlinear-programming backend. SNOPT remains optional
for licensed users. The managed Windows and experimental Ubuntu builds use
IPOPT 3.14.11; the separate Linux solver CI graph uses 3.14.19. The adapter targets
the 3.14 C interface through `IpStdCInterface.h`, but this does not qualify every
3.14-or-newer provider. See [support and compatibility](../../SUPPORT.md).
Fresh-machine qualification of the public candidate remains pending.

Use [BUILDING.md](../../BUILDING.md) for the managed release build. The custom
provider and MSVC/MinGW bridge instructions below describe developer capabilities
that require their own build and scientific qualification. macOS discovery is
implemented, but macOS builds and binaries remain unqualified.

## Install and discover IPOPT

EMTG tries an installation-provided CMake config first, then `pkg-config`, then
explicit CMake hints. Any one of these forms is sufficient:

```text
-DIPOPT_ROOT_DIR=/path/to/ipopt/prefix
```

or:

```text
-DIPOPT_INCLUDE_DIR=/path/containing/IpStdCInterface.h
-DIPOPT_LIBRARY=/path/to/libipopt.so
```

Windows DLL installations may also specify:

```text
-DIPOPT_BIN_DIR=C:/path/to/ipopt/bin
-DIPOPT_LIBRARY_DIR=C:/path/to/ipopt/lib
-DIPOPT_MINGW_BIN_DIR=C:/path/to/mingw/runtime/bin
```

`IPOPT_RUNTIME_LIBRARY` and `IPOPT_LIBRARY` accept exact files when a prefix is
not laid out conventionally. `IPOPTDIR_OVRD` remains a compatibility alias for
older EMTG scripts.

On Linux, install IPOPT development headers and a sparse linear solver through
the system package manager. On macOS, install an IPOPT package that exposes a
CMake config, `pkg-config` file, or conventional `include` and `lib`
directories. A source build following IPOPT's own `INSTALL.md` is also valid.

For a MinGW-built IPOPT DLL consumed by MSVC, EMTG verifies the required C API
exports with `dumpbin` and generates a small MSVC import library in
`<build>/ipopt_bridge`. No `.def` file or binary from the source tree is used.
The Visual Studio developer environment must provide `dumpbin.exe` and
`lib.exe`. Runtime DLLs from the IPOPT and optional MinGW runtime directories
are copied next to `EMTGv9.exe` after a successful build.

## Configure and build

The reusable IPOPT-only preset builds the full executable and analytic solver
tests:

```powershell
$env:IPOPT_ROOT_DIR = 'C:/path/to/ipopt'
cmake --preset ipopt-only
cmake --build --preset ipopt-only --target EMTGv9 ipopt_interface_tests
ctest --preset ipopt-only -R ipopt
```

The equivalent explicit configuration is:

```text
cmake -S . -B _local/builds/ipopt-only -G Ninja \
  -DENABLE_SNOPT=OFF -DENABLE_IPOPT=ON \
  -DIPOPT_ROOT_DIR=/path/to/ipopt \
  -DBUILD_EMTG_TESTBED=ON -DRUN_IPOPT_INTERFACE_TESTBED=ON
```

`EMTG-Config.cmake` is optional. A clean checkout can be configured entirely
with cache variables, presets, environment hints, and standard packages.
Configuration fails early if the C header, link library, Windows runtime, C API
exports, or MSVC bridge tools are missing.

To build both solvers, enable both flags and provide both dependencies. A
requested solver that is not compiled into the executable is an error; EMTG
does not silently substitute another backend.

## Select the solver

IPOPT is the default for newly created options. Its stable numeric ID is `2`:

```text
NLP_solver_type 2
```

SNOPT remains ID `0`. ID `1` is reserved for legacy WORHP files but is
unsupported and is not offered by PyEMTG. Existing files that intentionally
use SNOPT should keep an explicit `NLP_solver_type 0`; files that omitted the
old SNOPT default now select IPOPT. This is the deliberate migration that makes
a default open-source build runnable.

The build writes `bin/solver_capabilities.json`. PyEMTG uses that file (or the
`EMTG_AVAILABLE_NLP_SOLVERS` environment override) to show only solvers in the
current executable. The legacy `snopt_*` option names remain accepted for file
compatibility, but feasibility tolerance, optimality tolerance, major iteration
limit, and maximum run time are applied to either backend.

## External IPOPT options and migration

EMTG now disables automatic loading of `ipopt.opt`. A mission without an
`IPOPT_options_file` setting uses `none`. EMTG warns if it ignores a local
`ipopt.opt`. This also applies to MBH, scaling comparisons and flight-time
starts.

If you previously relied on an `ipopt.opt` in the solver working directory,
add this line to the mission file or set **IPOPT options file** in PyEMTG
to `ipopt.opt`.

```text
IPOPT_options_file ipopt.opt
```

You can also select a named file. The mission setting takes the rest of the
line as the path, including internal spaces. Relative paths resolve from the
process working directory. The CLI overrides the mission setting for a run
and the saved mission options reflect that selection.

```sh
EMTGv9 --ipopt-options-file "solver settings/probe.opt" mission.emtgopt
EMTGv9 --ipopt-options-file none mission.emtgopt
```

IPOPT parses the selected file. Its entries can override EMTG requests,
including iteration limits, tolerances and scaling. For example, a file
containing `max_iter 0` limits each attempt to iteration zero. The `.emtg`
report records `none` or the resolved path and the file's non-comment
settings. Keep the file with the saved `.emtgopt` for replay. EMTG fails if
the selected file is missing, unreadable or changes between solves. An
explicit file requires the IPOPT backend. NASA export omits the inactive
default and rejects active overrides.

## Optional scaling

Select **IPOPT scaling** in PyEMTG's solver panel or set `IPOPT_scaling_method`
in the mission options. This setting is independent of `NLP_solver_mode`.

| Value | Scaling used for a local solve |
| --- | --- |
| `0` (default) | Keep EMTG variable and mission scaling. Set IPOPT's `nlp_scaling_method` to `none`. |
| `1` | Add experimental Scalatron PJRN row scaling through IPOPT's `user-scaling` interface. |
| `2` | Add IPOPT's native `gradient-based` scaling with its usual thresholds. |

Old files often contain `enable_Scalatron 1`. Earlier builds prepared its
inputs but never applied factors. Both values of that legacy flag still
round-trip and leave the choice above unchanged. Nonzero methods require
`NLP_solver_type 2`. The NASA exporter omits the default and rejects either
opt-in mode. For scaling comparisons, keep `IPOPT_options_file none` so
that an external file cannot override the compared methods.

### How Scalatron works

At the start of each solve, including each MBH slide, EMTG takes the
derivatives at the physical seed projected onto the decision-variable
bounds. Projection applies only to the scaling reference. IPOPT receives
the original starting vector. When projection moves a coordinate, EMTG
evaluates the original seed separately for feasibility and the chaperone.
An in-bounds start uses the normal exact-point derivative cache.
The PJRN implementation
uses the same objective gradient and sparse Jacobian as the solver callbacks.
It first sums linear and nonlinear contributions at each row and column,
then takes the largest absolute derivative in each row. The derivatives
already account for EMTG's decision-variable scale factors.

For row maximum `m`, the PJRN divisor is `clamp(m, 1e-8, 1e8)`.
Empty and zero rows use 1. The IPOPT adapter also limits amplification
of an inactive inequality. For a value `f` between bounds `l` and `u`,
the divisor is at least `min(1, f - l, u - f)`. This keeps a nearly
flat launch energy row with a unit margin from acquiring a factor of
100 million. The objective, equalities and violated constraints keep
the usual PJRN divisor. IPOPT receives the reciprocal of each divisor.
Invalid values abort the solve. Factors stay fixed during the solve.
The standalone Scalatron API takes physical derivatives, performs
bound scaling and returns the original PJRN divisors through `get_Kf()`.

Feasible point mode has a constant objective. FilamentFinder keeps its
existing penalty scaling and only applies PJRN to retained hard constraints.
The original mission values remain available for feasibility checks, goals,
incumbent comparisons and reporting. MBH validates start values before
launching a solver, so a rejected start never needs derivative work.

Scaling can change the solution reached and the meaning of a solver's
optimality tolerance. Compare independently checked feasibility and mission
objectives alongside iteration counts. See the [benchmark results and
reproduction instructions](../benchmarks/ipopt_scaling.md).

## Solver semantics and limitations

- `NLP_solver_mode` selects Feasible point (0), Optimize (1, default) or
  FilamentFinder (2). `NLP_solver_type 2` selects IPOPT independently.
- FilamentFinder minimizes the sum of squared distances to the allowed equality
  intervals. EMTG classifies rows with width at most `NLP_feasibility_tolerance`
  as equalities. The signed residual is the value minus the nearest bound
  outside the interval and zero inside. All mission inequalities remain hard
  constraints. The derivative of each squared term is twice the residual
  times the scaled row derivative. Linear and nonlinear contributions are
  summed once per solver entry, including duplicates.
- EMTG scales decision variables before calling IPOPT. By default, additional
  NLP scaling is off. In FilamentFinder, IPOPT scales the penalty by the reciprocal
  of the feasibility tolerance so a residual near tolerance still matters
  relative to the barrier. It starts close to supplied bounds and uses the
  tighter of the two NLP tolerances for optimality. To prevent a zero-length
  barrier step, FilamentFinder gives IPOPT a fixed midpoint for variables
  spanning at most twice EMTG's SMALL constant in physical units and at most
  64 machine epsilons in scaled units. Mission bounds remain unchanged.
- A FilamentFinder callback can stop at full feasibility. EMTG checks the
  returned point again, including variable bounds. This is a feasible point,
  with no claim of stationarity for the original mission objective. A small
  penalty alone cannot establish feasibility. Checkpoints, movie frames,
  MBH comparisons and reports use the original objective and mission rows.
- The solver objective is row zero and is excluded from IPOPT's
  constraint vector. Repeated linear/nonlinear Jacobian entries at the same
  row and column are summed before being passed to IPOPT.
- With `NLP_stop_on_goal_attain 1` in Optimize mode (`NLP_solver_mode 1`),
  a goal stop requires `F[0] < NLP_objective_goal` at the current iterate
  and a finite threshold. Use the signed `J` from the mission result,
  including the negative sign for maximization objectives. Both normalized
  constraint and variable-bound violations must be below the feasibility
  tolerance. The check runs independently of the chaperone. Only Optimize
  mode supports goal stopping on the original mission objective.
- IPOPT uses its limited-memory Hessian approximation. EMTG does not provide
  exact second derivatives.
- For each Optimize solve, EMTG checks the evaluated physical start against
  both mission constraints and decision bounds. When both violations are
  within `NLP_feasibility_tolerance`, EMTG requests `bound_push` and
  `bound_frac` of `1e-6`. This keeps IPOPT's first interior point near a
  feasible trajectory, including a flight time at its upper bound. Infeasible
  starts use the usual `0.01` for both settings, even on a later MBH slide
  using the same solver. Feasible point and FilamentFinder modes retain
  their own initialization. An explicitly selected options file takes precedence.
  This reduces initial displacement. The starting point can still move
  outside the feasibility tolerance, and the objective can change during
  optimization.
- If IPOPT rejects an option in a selected file, EMTG reports `Invalid_Option`
  and exits with solver error code `4`, even when the starting point is feasible.
  Direct NLP and basin hopping both stop before writing a mission trajectory.
  The JSON result records the failed solve.
- `NLP_max_run_time` (legacy `snopt_max_run_time`) requires a whole number of
  seconds from 1 to 2147483647 per solve. The default is 15. Replace a zero
  runtime with a positive budget or omit the option to use the default.
  `NLP_iteration_limit 0` still permits an iteration-zero check, and
  `flight_time_start_timeout 0` still disables the additional per-start cap.
- `snopt_major_iterations` maps to IPOPT `max_iter`. `snopt_max_run_time` maps
  to `max_wall_time` and is backed by EMTG's intermediate callback. SNOPT minor
  iterations and `NLP_max_step` have no exact IPOPT equivalent and are not
  applied by the IPOPT adapter.
- When IPOPT converges or EMTG accepts another solver exit, including a goal
  stop, the IPOPT adapter keeps the exit point and checks its constraint and variable-bound
  violations. An earlier iterate can have a lower objective by using some of
  the feasibility tolerance while failing stationarity.
- With `enable_NLP_chaperone 1`, a recoverable unsuccessful solve can return
  an earlier candidate, including the evaluated seed before IPOPT moves it
  away from a bound. EMTG keeps the physical vector with its function values
  and checks feasibility at the returned point. The solver status and raw
  return code still describe the unsuccessful solve.
- If a single direct Optimize solve with the chaperone enabled times out
  without a feasible trajectory, EMTG can try one linearized correction
  after IPOPT returns. This applies only to exact equalities with a maximum
  violation at most ten times the requested tolerance and at most `1e-6`.
  It excludes additional starts and alternate scaling policies. The step
  uses the analytic Jacobian for at most 32 equations and 4096 variables.
  Each scaled change is capped at `1e-6`. Variables at or near bounds and
  those involved in nearly active inequalities stay fixed. A fresh physical
  evaluation must pass all original constraint and decision bounds at the
  requested tolerance. The first-solve feasibility and objective fields
  describe the chaperone's verified result, as with an earlier iterate.
  The log reports the timeout code and both violations on recovery. IPOPT
  still reports a time limit and the result has no optimality certificate.
  There is no additional IPOPT solve or change to the solver time limit.
- All exceptions and non-finite values are contained at the C callback boundary
  and reported as failed solves. Zero-constraint problems are supported;
  zero-variable or missing-objective problems are rejected during construction.

IPOPT and SNOPT need not return identical decision vectors. Cross-solver
regressions should compare mission feasibility, objective envelopes, event
sequence, time of flight, propellant/final mass, and other physical outputs.

## Selecting the mission result

For Optimize and FeasiblePoint, direct NLP and seeded MBH consider the
original physical input alongside the returned trajectory. An input qualifies
only when a fresh evaluation supplies every objective and constraint value,
all entries are finite, and both the constraint and scaled decision-bound
violations are within `NLP_feasibility_tolerance`. This check includes a seed
whose first MBH slide was skipped. It adds a value-only input evaluation
once per mission.

Both modes publish the qualifying input if the solver produced no usable
feasible candidate. FeasiblePoint keeps any feasible solver result, regardless
of the mission objective. In Optimize mode the input also wins if it has a
strictly smaller signed `F[0]`. Maximization objectives already include the
negative sign. A tie keeps the solver's candidate. The comparison excludes
random hops, arbitrary intermediate iterates and FilamentFinder. Solver
initialization errors still stop the run.

When the input wins, the console and the `.emtg` report identify the feasible
initial guess. Attempt zero at time zero means that this point predates the
search. The first-solve fields still describe the NLP result. The input may
be nonstationary even if IPOPT converged on a different trajectory. IPOPT's
status, endpoint and multipliers remain paired. EMTG evaluates the selected
trajectory again to restore event data, the mass budget and the function
vector before writing the mission and `XFfile.csv`.

The Earth-Mars regression forces a bound adjustment and an iteration stop to
exercise result selection independently of the solver's normal initialization.
To also run the full optimization from the same 941.715 kg starting point,
use the following command with the path to your executable.

```text
python scripts/check_feasible_start.py path/to/EMTGv9 --full-solve
```

## Tests

Fast, dependency-free checks:

```text
python -m pytest
cmake --preset ci-fast
cmake --build --preset ci-fast
ctest --preset ci-fast
```

IPOPT adapter and full-build checks:

```text
cmake --preset ipopt-only
cmake --build --preset ipopt-only --target EMTGv9 ipopt_interface_tests
ctest --preset ipopt-only -R ipopt
```

The analytic suite covers selection/unavailable errors, scaled constrained and
unconstrained solutions, objective/constraint/Jacobian callbacks, duplicate
sparsity, caching, status mapping, iteration and goal termination, and
NaN/invalid-scale failures.

The deterministic asteroid mission uses numerical acceptance envelopes:

```text
python testatron/run_asteroid_integration.py --emtg bin/EMTGv9.exe
```

It rejects `FAILURE_` output and checks feasibility, final event/body, final
mass, constraint violation, and ephemeris production. Large SPICE assets remain
a manual/nightly dependency and are not committed as a source fix.

## Troubleshooting

- **Header not found:** point `IPOPT_INCLUDE_DIR` either at the directory that
  contains `IpStdCInterface.h` or at its parent `include` directory.
- **No usable link artifact:** set `IPOPT_LIBRARY` to the exact `.lib`, `.so`,
  `.dylib`, or `.dll.a`. With MSVC and `.dll.a`, also provide the runtime DLL.
- **Missing C API export:** rebuild IPOPT with the standard C interface enabled
  and use IPOPT 3.14 or newer.
- **Windows runtime load error:** put the IPOPT, MUMPS/linear-solver, Fortran,
  BLAS/LAPACK, and MinGW runtime DLLs beside the executable or on `PATH`.
- **Linear solver unavailable:** use an IPOPT provider built with a supported
  sparse linear solver. EMTG does not force a provider-specific solver name.
- **Requested solver unavailable:** inspect `bin/solver_capabilities.json` and
  reconfigure with the corresponding `ENABLE_*` option and dependency.

## Direct-SPICE time derivatives

With `ephemeris_source 1`, EMTG uses the geometric J2000 velocity for the
position rate. The default acceleration estimate differences velocities
at offsets of -10 and +10 seconds. Where the coverage window precludes a
centered estimate, EMTG uses a second-order one-sided formula with two
samples on the available side and shortens the spacing if needed. An explicit
`SPICE_high_fidelity_derivatives 0` uses one extra sample at 0.125 seconds
for a cheaper first-order acceleration. Value-only queries need no extra
samples. Static and spline ephemerides are unchanged.

Run `ctest --preset ipopt-only -R spice_epoch_derivatives -V` after building
EMTGv9 with Python 3 available at configure time. The test uses the bounded
Earth-Mars kernel and checks the initial IPOPT Jacobian against independent
trialX perturbations in launch epoch and flight time. It covers all six
position and velocity match rows, including launches near the first Earth
epoch and arrivals near the last Mars epoch. The portable ephemeris test
also checks exact endpoints, narrow windows, sample counts and derivatives
of a synthetic trajectory.

## FilamentFinder regression checks

Build `EMTGv9` and `ipopt_interface_tests`, then run
`ctest --preset ipopt-only -L filament --output-on-failure`. With Python 3
available at configure time, the CLI tests also run from the normal IPOPT CI
suite. They need only the standard library. The coast starts at 90 days
and should recover a quarter orbit of about 91.3142 days. It exercises direct
NLP, seeded MBH, the walker archive and trial exhaustion.

The Earth to Mars test stages the bounded, checksum-verified test ephemeris
in a temporary directory. It perturbs virtual fuel by 1 kg and checks all
13 mission rows with the chaperone on and off. A separate derivative probe
changes flight time and the burn split to exercise the penalty gradient
away from the minimum. It enables `SPICE_high_fidelity_derivatives` for the
epoch and flight-time terms. IPOPT uses forward differences, which can
show curvature error near zero penalty. The regression also checks 48
entries by centered differences using independent trialX evaluations of
the full mission. The native test checks both sides of an equality band.
