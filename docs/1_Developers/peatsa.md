# PEATSA qualification and issue log

See the [user guide](../0_Users/peatsa.md) for commands and the [regression tests](../../tests/test_peatsa.py) for executable examples.

## What was reproduced

The [NASA tutorial archive](../0_Users/tutorial/Tutorial_EMTG_Files/EVM_PEATSA.zip) contains an Earth–Venus–Mars study over 12 launch-window opening dates (MJD 61041 through 61371 in 30-day increments) and six upper limits on launch excess speed (5 through 10 km/s). The CSV trades speed. The actual launch C3 in the reports is in km²/s². The archived ExampleRocket also caps C3 at 50 km²/s².

[The importer](../../PyEMTG/PEATSA/evm.py) checks the ZIP digest, reconstructs the Cartesian product in historical order, verifies the initial template and checks both coordinates for every generated input. It parses 143 native trajectory files using PyEMTG.Results. For each iteration it recomputes the best feasible trajectory per case and checks filenames, final mass and deterministic delta-v against all 72 rows of the corresponding historical CSV. The second-round input filenames independently verify the 72 selected parent IDs.

The archive used two rounds of wall-time-limited basin hopping. The direct IPOPT runs used 300 iterations per attempt, the archived hardware, a bounded test universe and a fixed seed. These are separate experiments. The following measurements used Windows x64, CPython 3.12 and IPOPT 3.14.11. The benchmark executable SHA-256 is `57eea6829929e4fb52789ea5c56a391363205fee7e77cf42bd61002a5a74fc99`.

| Measure | NASA reconstruction | IPOPT from archived first-round vectors | IPOPT from common template |
| --- | ---: | ---: | ---: |
| Reports present | 143/144 | 144/144 | 144/144 |
| Feasible attempts by iteration | 72, 71 | 72, 72 | 69, 66 |
| Cases with a feasible result after two rounds | 72 | 72 | 72 |
| Seed transfers from a different case | 69 | 68 | 61 |
| Strictly improved or newly feasible in round two | 39 | 14 | 47 |
| Solver-converged attempts | unavailable | 53/144 | 79/144 |
| Cases with at least one solver-converged point | unavailable | 49 | 47 |
| Lowest feasible delta-v (km/s) | 2.86117903 | 3.11883562 | 3.11882629 |
| Lowest solver-converged delta-v (km/s) | unavailable | 3.70820518 | 3.84599466 |

With the common initial guess, cases 13, 48 and 61 first became feasible in the second round after receiving vectors from 14, 49 and 67 respectively. This is evidence of useful seed transfer in this example. It does not quantify a general advantage over independent restarts.

For the archived-vector experiment, serial, four-worker and paused/resumed executions agreed across all 144 attempts on parent, score, final mass, constraint violation, feasibility, iteration count, convergence and termination reason. The common-template run also repeated with identical values on this machine. This reproducibility claim excludes paths, timestamps, resource usage, wall-time cutoffs, other binaries and other platforms.

## Launch declination audit

The EVM template leaves the mission declination interval at its default of ±90°. The archived report for the best vector also lists these bounds on X[3]. The selected vehicle, ExampleRocket, specifies ±28.5° in the archived hardware file. Community takes the intersection in [LaunchVehicle.cpp](../../src/HardwareModels/LaunchVehicle.cpp) and uses radians in the optimizer. This is a model constraint for this fixture, not a claim about a real launch site.

The archive regression rotates each printed launch impulse from ecliptic to equatorial J2000 using the mean obliquity 84381.448 arcseconds. It computes declination as asin((vy sin ε + vz cos ε) / |v|) without reading the solver's angle. The reconstructed angles agree with the decision vector within 0.0000002° and the rounded event column within 0.000501° across all 143 reports. In total, 32 reports covering 16 cases fall outside the vehicle envelope. Of the 111 remaining reports across 56 cases, the lowest Δv is 3.78369173 km/s at zero-based case 19. Filtering the archive alone raises its minimum by 0.92251270 km/s. This comparison screens only launch declination.

The native regression evaluates the same second-round case 14 vector twice with optimization disabled. Its reconstructed launch declination is +33.8620814°, exceeding the upper bound by 5.3620814°. On Windows, both evaluations returned 2.861179062 km/s and a maximum constraint violation of 9.74801e-6. With the original vehicle, the normalized bound violation was 0.01489467 and the point was infeasible. Changing only a temporary copy of the vehicle to ±90° reduced that violation to zero and made the point feasible. Neither evaluation claimed convergence. This isolates the rejection of NASA's best vector. It does not attribute the entire gap between independently optimized campaigns to this bound.

## Execution contract

* The case index is the order in the immutable plan. Iteration zero uses the supplied input. Later iterations draw from the best prior feasible results. Selection waits for every case in the previous iteration. A tie retains the earliest result. Incompatible or absent trial labels prevent vector transfer.
* Each attempt runs in its own working directory. The OuterLoop launcher bounds the process tree, sets single-threaded BLAS defaults and honors cancellation. A failed process, missing file or malformed sidecar cannot become a seed. The sidecar distinguishes solver convergence, retained initial guesses and feasible points from the chaperone.
* The operating-system writer lock is released when a process exits. The manifest checks plan, executable, budgets and input-directory contents. Workers can change on resume. Each checkpoint has a content hash covering the parent vector and result, plus hashes for the options, report and sidecar. The runner retries missing, corrupted and failed attempts in new directories. It preserves previous logs. A long-running study should use dedicated, stable input directories outside the output tree.
* `summary.json` records per-attempt metrics. The per-case JSON records under `results/IterationN` retain full decision vectors. `docs/IterationN.csv` gives the incumbent and identifies the iteration supplying it. `docs/PEATSAhistory.csv` counts outcomes. The static HTML embeds the analysis data. Keep the work directory to preserve the underlying evidence.
* The bundled example rebuilds a temporary bounded universe at launch. To rerun a copied input by hand, stage those assets and update its paths. The bounded kernels only support the tested coverage. Verify new dates and bodies independently.

## Regression checks

The separate driver build also produced an EMTG executable with SHA-256 `944ba1851045b8a617f3256f695f4f82fa9648e8739af8ee05c47035b50de8c3`. Its 144 common-template attempts matched the first build on the fields above. Testatron recorded 10 passes, 130 documented historical differences and zero unexpected failures on this build.

The required Windows and Linux PR checks exercise native PEATSA runs and OuterLoop's result handling. An IPOPT convergence claim requires an accepted feasible Optimize endpoint, the matching native code (0 for converged or 1 for acceptable), residuals within tolerance, and agreement with a unique selected attempt. Solver time limits, retained inputs and iteration limits do not inherit another attempt's convergence. Results without solver evidence remain unverified. The legacy PEATSA box now requires solver evidence for its convergence flag too. Use the archive reader for pre-sidecar historical data.

Reparsing the two 144-attempt Windows experiments with the stricter reader preserved every feasibility and convergence flag, termination reason, solution source and score. A separate bounded OuterLoop MBH integration run verified the selected native attempt against the evaluator metrics. The export tests follow a feasible iteration-limited vector through CSV, JSONL, seed discovery and promotion. On reopen, the desktop workspace reconstructs rows from checked evidence instead of trusting an editable summary.

The fast Python matrix covers archive reconstruction, trade formats, legacy menu restrictions, mode providers, OuterLoop inventory exchange, isolation, error recovery, GUI session checks and reporting. The Linux IPOPT job additionally builds the optional standalone driver, tests two neighboring cases over two rounds and compares a heliocentric coast against an analytic circular orbit. A 600-second thrust check compares propellant use and velocity change to the constant-thrust solution. The full 144-attempt solver experiments remain opt-in.

To repeat native checks on Windows, enable the CSV driver when configuring the existing release preset with the normal [build environment](../../BUILDING.md). The driver target itself has no Boost.Python dependency.

```powershell
cmake --preset windows-release -DEMTG_BUILD_PROPULATOR_DRIVER=ON
cmake --build --preset windows-release --target EMTGv9 PropulatorDriver
$env:PEATSA_EMTG = (Resolve-Path _local/builds/windows-release/bin/EMTGv9.exe).Path
$env:PEATSA_PROPULATOR = (Resolve-Path _local/builds/windows-release/bin/PropulatorDriver.exe).Path
python -m pytest tests/test_peatsa.py tests/test_peatsa_recovery.py -q
```

For an interactive Windows session with wxPython and Astropy installed, also set `$env:PEATSA_DESKTOP="1"` and run `python -m pytest tests/test_peatsa.py -k desktop`. The test opens PyEMTG.py, loads a saved EVM file into its mission editor and dispatches a real menu event. It supplies picker selections and captures the browser URL to exercise the local server directly. It checks a missing executable, a nonempty unrelated folder, two live IPOPT cases and reopening with the same case folders. The native desktop check is opt-in.

The [Python driver adapter](../../PyEMTG/PEATSA/propagation.py) accepts a batch of 12-column coast or 15-column controlled inputs. Each row contains JD, zero-based journey index, duty cycle, step in seconds, Cartesian position in km, velocity in km/s, mass in kg, optional three control components, and duration in seconds. It checks output count, finite state, positive mass and propagated epoch. Use a mission with verified force models and coverage.

## Propulator recovery qualification

Both IPOPT jobs run [the recovery tests](../../tests/test_peatsa_recovery.py). For the [single-phase reference](../../examples/propulator/finite_thrust.emtgopt), check the initial outage against analytic circular motion and the later outage against constant mass flow. Check changed thrust across trade rows, deterministic sample prefixes, zero-error mass, fixed boundary preservation on reseeding, reduced tank and time budgets, successful IPOPT handoff and reopening the saved workspace. See [the operating limits](../0_Users/peatsa.md#fly-a-recovery-study-with-propulator).

The [recovery generator](../../PyEMTG/PEATSA/recovery.py) propagates shared nominal prefixes once, batches partial intervals, and batches coasts or perturbed controls. It uses elapsed seconds to advance the restart epoch after the driver checks time consistency. It resamples remaining controls at the new mesh midpoints and scales virtual electric propellant by remaining time. These are initial guesses. Actual restart mass comes from Propulator. Without ACS, staging or other mass changes, the mass loss also debits an enabled electric tank. The global time bounds lose the elapsed duration.

## Findings and follow-up

| Finding | Consequence and action |
| --- | --- |
| Case 36 has a second input and no second report. Case 69 has an exact tie. | Keep the first feasible result for case 36. The archive chose the later filename for case 69. The Community runner keeps the earlier tied result. Both have the same mass and score. |
| The archive and Community enforce different departure bounds. | Preserve the vehicle limit. See the [launch declination audit](#launch-declination-audit) for the independent calculation and paired replay. |
| A feasible point can survive solver failure. | The archived-vector run included 45 retained inputs, 38 iteration-limit outcomes and 8 numerical failures. The common-template run included 51 iteration limits, 10 numerical failures, 3 retained inputs and one infeasible outcome. Review scaling, derivatives and convergence before using these as optimal designs. Preserve separate feasible and converged views. |
| Original menu paths target unavailable machines. | Import literal data with explicit paths. The small developer test needs Sun_OREx and names its CSV differently on disk. With those corrections, all 12 local direct IPOPT attempts were feasible, all at their iteration limit. |
| Community modes 1, 3 and 5 previously required user propagation code. | Built-in FBLT recovery now uses the shipped driver. The historical chef can use inline hardware without importing PyHardware for spacecraft edits. External spacecraft edits and stage removal still require PyHardware. Full historical menu campaigns need validated reference files. |
| The historical PSFB waiter forced a full first day, discarded throttle and mixed sample indices after shorter cases ended. The chef also reset both reference steps to uninitialized. | Preserve each sample's state and epoch, shorten the last burn, apply reported throttle and distinguish averaged step duration from split burn duration. Synthetic PSFB reports with the real driver cover two unequal samples and both duty models. The waiter supports one control point per step in the same journey. Crossing a journey boundary requires explicit frame and staging logic. |
| Legacy Monte Carlo uses global NumPy randomness and shifted pointing draws. | The new provider uses independent deterministic zero-mean draws. Confirm the intended stochastic model and sample statistics before comparing distributions. |
| Historical custom dispatch omitted its order argument. Hardware paths assumed trailing separators. Propulator commands used shell strings and sleeps. | The dispatcher and joins are fixed. The waiter delegates to the [Propulator interface](../0_Users/propulator.md) and preserves historical CSV names. The [native checks](propulator.md) include stages, mixed journeys and state transition matrices. |
| Native throttle tables write diagnostics beside their source. | Direct table modes now use per-attempt copies. Embedded absolute paths in external spacecraft files still need care. Use self-contained hardware and verify isolation before parallel use. |
| GUI and platform coverage | Chromium exercised the archive grid, plot and SVG download, mobile layout, case navigation, a custom study, pause and recovery. Windows wxPython 4.4.0 passed the desktop test. The existing journey editor emitted wxStaticBoxSizer parent warnings when loading the mission. Review that layout separately. |
