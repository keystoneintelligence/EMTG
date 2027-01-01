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

## Execution contract

* The case index is the order in the immutable plan. Iteration zero uses the supplied input. Later iterations draw from the best prior feasible results. Selection waits for every case in the previous iteration. A tie retains the earliest result. Incompatible or absent trial labels prevent vector transfer.
* Each attempt runs in its own working directory. The OuterLoop launcher bounds the process tree, sets single-threaded BLAS defaults and honors cancellation. A failed process, missing file or malformed sidecar cannot become a seed. The sidecar distinguishes solver convergence, retained initial guesses and feasible points from the chaperone.
* The operating-system writer lock is released when a process exits. The manifest checks plan, executable, budgets and input-directory contents. Workers can change on resume. Each checkpoint has a content hash covering the parent vector and result, plus hashes for the options, report and sidecar. The runner retries missing, corrupted and failed attempts in new directories. It preserves previous logs. A long-running study should use dedicated, stable input directories outside the output tree.
* `summary.json` records per-attempt metrics. The per-case JSON records under `results/IterationN` retain full decision vectors. `docs/IterationN.csv` gives the incumbent and identifies the iteration supplying it. `docs/PEATSAhistory.csv` counts outcomes. The static HTML embeds the analysis data. Keep the work directory to preserve the underlying evidence.
* The bundled example rebuilds a temporary bounded universe at launch. To rerun a copied input by hand, stage those assets and update its paths. The bounded kernels only support the tested coverage. Verify new dates and bodies independently.

## Regression checks

The separate driver build also produced an EMTG executable with SHA-256 `944ba1851045b8a617f3256f695f4f82fa9648e8739af8ee05c47035b50de8c3`. Its 144 common-template attempts matched the first build on the fields above. Testatron recorded 10 passes, 130 documented historical differences and zero unexpected failures on this build. The Python suite with Testatron results and both native PEATSA binaries recorded 473 passes and 13 skips.

The fast Python matrix covers archive reconstruction, trade formats, legacy menu restrictions, mode providers, OuterLoop inventory exchange, isolation, error recovery, GUI session checks and reporting. The Linux IPOPT job additionally builds the optional standalone driver, tests two neighboring cases over two rounds and compares a heliocentric coast against an analytic circular orbit. A 600-second thrust check compares propellant use and velocity change to the constant-thrust solution. The full 144-attempt solver experiments remain opt-in.

To repeat native checks on Windows, enable the CSV driver when configuring the existing release preset with the normal [build environment](../../BUILDING.md). The driver target itself has no Boost.Python dependency.

```powershell
cmake --preset windows-release -DEMTG_BUILD_PROPULATOR_DRIVER=ON
cmake --build --preset windows-release --target EMTGv9 PropulatorDriver
$env:PEATSA_EMTG = (Resolve-Path _local/builds/windows-release/bin/EMTGv9.exe).Path
$env:PEATSA_PROPULATOR = (Resolve-Path _local/builds/windows-release/bin/PropulatorDriver.exe).Path
python -m pytest tests/test_peatsa.py -q
```

The [Python driver adapter](../../PyEMTG/PEATSA/propagation.py) accepts a batch of 12-column coast or 15-column controlled inputs. Each row contains JD, zero-based journey index, duty cycle, step in seconds, Cartesian position in km, velocity in km/s, mass in kg, optional three control components, and duration in seconds. It checks output count, finite state, positive mass and propagated epoch. Use a mission with verified force models and coverage.

## Findings and follow-up

| Finding | Consequence and action |
| --- | --- |
| Case 36 has a second input and no second report. Case 69 has an exact tie. | Keep the first feasible result for case 36. The archive chose the later filename for case 69. The Community runner keeps the earlier tied result. Both have the same mass and score. |
| The archive and Community enforce different departure bounds. | The historical upper declination bound for case 15 was 90°. Its first-round launch was 33.862°. ExampleRocket specifies ±28.5°, and Community applies that bound. A trajectory outside it cannot be accepted as an equivalent solution. Preserve the current limit. Investigate other vintage, kernel and solver differences before attributing the whole objective gap. |
| A feasible point can survive solver failure. | The archived-vector run included 45 retained inputs, 38 iteration-limit outcomes and 8 numerical failures. The common-template run included 51 iteration limits, 10 numerical failures, 3 retained inputs and one infeasible outcome. Review scaling, derivatives and convergence before using these as optimal designs. Preserve separate feasible and converged views. |
| Original menu paths target unavailable machines. | Import literal data with explicit paths. The small developer test needs Sun_OREx and names its CSV differently on disk. With those corrections, all 12 local direct IPOPT attempts were feasible, all at their iteration limit. |
| Legacy modes 1, 3 and 5 depend on mission-specific state reconstruction. | The standard build here lacks the PyHardware Python module. The standalone driver was exercised independently. The complete legacy outage, staged hardware and Monte Carlo chains still need reference missions and a matching Python/Boost.Python build. The Community providers and prepared inputs cover execution, with separate validation needed for each supplied physical model. |
| Legacy Monte Carlo uses global NumPy randomness and shifted pointing draws. | The new provider uses independent deterministic zero-mean draws. Confirm the intended stochastic model and sample statistics before comparing distributions. |
| Historical custom dispatch omitted its order argument. Hardware paths assumed trailing separators. Propulator commands used shell strings and sleeps. | The dispatcher and joins are fixed. The waiter uses argument vectors, checks fresh output and preserves the historical CSV names. The driver now returns errors on exceptions and guards journey indices. Further test staged and multi-journey propagation and STM output. |
| Native throttle tables write diagnostics beside their source. | Direct table modes now use per-attempt copies. Embedded absolute paths in external spacecraft files still need care. Use self-contained hardware and verify isolation before parallel use. |
| GUI and platform coverage | Chromium tests exercised the archive grid, plot and SVG download, mobile layout, case navigation, a custom study, pause and recovery. The wxPython menu entry was syntax-checked. Interactive wxPython and hosted Linux qualification still need confirmation. |
