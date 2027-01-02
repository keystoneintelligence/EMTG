# PEATSA trade studies

PEATSA runs related EMTG missions, compares feasible results and reuses compatible solutions as initial guesses. The built-in Earth–Venus–Mars study varies the launch window and the upper limit on launch excess speed. It minimizes deterministic spacecraft delta-v.

## Explore the example

Use Python 3.12 from the repository root. The [build guide](../../BUILDING.md) covers the native executable. The archive and browser report need no solver, plotting library, wxPython, Node or network service.

```powershell
python -m PyEMTG.PEATSA gui
```

The local workspace opens the [archived NASA example](tutorial/Tutorial_EMTG_Files/EVM_PEATSA.zip). Select **Plot** for curves or **Grid** to compare individual values. Choose a cell or table row to see the result and follow the seed link to its source. Select an iteration to see every attempt in that round, including a missing historical report. **Export CSV** uses the filtered table. **Save SVG** exports the plot. Close the server with **×** or Ctrl+C in its terminal. Closing a browser tab alone leaves the process running.

To generate a portable report without opening a browser, choose a new output directory.

```powershell
python -m PyEMTG.PEATSA archive -o _local/evm-archive
```

Open `_local/evm-archive/index.html` locally or share the file. It embeds the results and chart code. Review the contents before sharing mission data.

## Run a campaign

```powershell
$exe = "_local/builds/windows-release/bin/EMTGv9.exe"
python -m PyEMTG.PEATSA gui -e $exe -o _local/evm-live
```

Use **My campaign** to set workers, rounds and seed policy. An existing run restores the original settings and lets you adjust worker count. **Pause** stops native work and preserves completed cases. Reopening reads the original reports and checks their hashes before showing results. If an attempt is missing or damaged, later rounds stay hidden until their parent selection can be verified. **Resume & verify** retries unfinished or failed work and reuses valid checkpoints. Use a separate directory for a changed mission, solver budget, seed policy or executable.

The default live tutorial starts each case from its archived first-round vector. To see what the solver can recover without archived solutions, start from the shared tutorial guess. The following two commands run and then verify that study.

```powershell
python -m PyEMTG.PEATSA run -e $exe --template-start -j 4 -o _local/evm-common
python -m PyEMTG.PEATSA run -e $exe --template-start -j 2 -o _local/evm-common --resume
```

The CLI uses the same runner as the browser. On Linux, use the path to the IPOPT executable, typically `_local/builds/ipopt-only/bin/EMTGv9`. `--no-browser` prints the private local URL. Keep the URL local. The server binds only to IPv4 loopback and accepts control requests from its own session. It uses paths chosen when starting the application.

Each solve uses direct IPOPT Optimize with a default 300 iterations and a 90-second process limit. Adjust these with `--iterations` and `--timeout`. A process timeout is an execution failure. An iteration limit can return a valid feasible point. **Best feasible per case** retains the best feasible score ever seen for each case. **Best converged** requires verified IPOPT success or acceptable termination. Check the termination and optimality columns to distinguish those two outcomes. Neither certifies a global optimum. The CLI returns nonzero for execution or evidence failures and when no case was feasible. Individual infeasible attempts stay in the study.

## Design a study from a saved mission

In the source-tree PyEMTG desktop application, save your edits and choose **File → Open PEATSA trade studies**. Select an empty folder or reopen a saved campaign. Choose the saved mission or the tutorial. Configure `EMTG_path` in PyEMTG.options for live work. Relative executable paths start in the PyEMTG directory. Relative hardware and universe paths start beside the saved mission. If those folders cannot be found, select them in the dialog. The same designer is available directly.

```powershell
python -m PyEMTG.PEATSA gui -e $exe --template mission.emtgopt --universe Universe --hardware HardwareModels -o _local/my-study
```

Use a trusted v2 mission with the required kernels and hardware. The designer lists continuous inputs written explicitly in the file. Enter one or two comma-separated numeric lists. PEATSA runs their Cartesian product. A seed distance uses the units of its input. For example, dates separated by 30 days can share seeds with a distance of 30.1. A zero distance disables transfer along that axis. Leave the axes blank to run a single case. Interactive grids support up to 1,000 cases. Save the original template and assets to reopen a study.

For a reusable study write a JSON file. Paths in it are relative to that file.

```json
{
  "mode": 2,
  "template": "mission.emtgopt",
  "csv": "trade.csv",
  "format": 1,
  "rounds": 2,
  "seed": 17,
  "windows": {
    "MO.launch_window_open_date": [-30.1, 30.1],
    "MO.Journeys[0].initial_impulse_bounds[1]": [-1.1, 1.1]
  },
  "metric": "deterministic_delta_v",
  "maximize": false
}
```

```csv
.,
mission.emtgopt,
MO.launch_window_open_date,MO.Journeys[0].initial_impulse_bounds[1]
61041,5
61071,6
61101,
```

Run with `python -m PyEMTG.PEATSA run --study study.json -e PATH_TO_EMTG --universe Universe --hardware HardwareModels -o _local/grid`. Replace `run` with `gui` for interactive control. Historical CSV formats are 0 (vary one input at a time around the first data row), 1 (all combinations) and 2 (one complete case per row). The explicit template replaces the first two CSV path rows. Axis names must point to numeric options written once in the relevant scope.

The study metric ranks cases and seeds. The native mission objective is defined by the supplied options. For example, choose `delivered_mass` and `maximize: true` to rank by delivered mass. Other useful metrics include `flight_time` in days and `emtg_objective`. Scores must be finite.

## Python and OuterLoop

```python
from pathlib import Path
from PyEMTG.PEATSA import Campaign, Engine, frontier, run, trades

plan = Campaign.trade(
    Path("mission.emtgopt").read_text(),
    trades(Path("trade.csv").read_text(), 1),
    rounds=2, seed=17, windows={"MO.launch_window_open_date": (-30.1, 30.1)},
)
engine = Engine(Path("bin/EMTGv9.exe"), Path("Universe"), Path("HardwareModels"))
rows = run(plan, engine, "_local/python-study", workers=4)
best = frontier(rows, plan.maximize)
converged = frontier(rows, plan.maximize, require_converged=True)
```

Pass a `threading.Event` as `cancel` and a callable accepting each completed row as `progress` to integrate with another application. Completion notifications can arrive in any order. Returned rows are ordered by round and case.

[OuterLoop](outerloop.md) supplies the bounded process runner, content hashes, seed inventory and random streams. [PyEMTG.Results](native_results.md) reads native reports and verifies the solver sidecar. To exchange solutions, supply a mapping of case indices to corresponding OuterLoop mission phenotypes. PEATSA checks structural compatibility and ordered decision-vector descriptions before applying an explicitly assigned seed.

```python
from PyEMTG.PEATSA import export_seeds, import_seeds

inventory = export_seeds(rows, phenotypes, "seeds.json", maximize=plan.maximize)
by_case = {int(seed.family): seed for seed in inventory.values()}
next_plan = import_seeds(plan, phenotypes, by_case)
```

**Best objective** considers feasible incumbents from prior rounds. All other coordinates must agree, the changed coordinate must lie inside its signed window and both cases must share a family and ordered vector descriptions. The order is objective, normalized distance, then case number. **Nearest compatible** prefers a different case and ranks by distance before score. Set `allow_self=False` to exclude self entirely. The original guess is used if no seed qualifies. Set separate families for physically incompatible cases.

## Historical workflows

The [original executable](../../PyEMTG/PEATSA/PEATSA.py) and menu scripts remain available for trusted workflows with custom Python hooks. Legacy Python can execute arbitrary commands. The Community importer reads literal assignments and numeric trade values without running the menu. It supports fresh batch and trade studies, best-objective copy seeds, common score formulas and unconditional scalar overrides. Local paths and run budgets come from the Community command. Historical MBH timing, distributed execution, dynamic expressions, mid-run scripts and custom CSV column code remain on the original path. The Community CSV schema retains common names and adds explicit solver status.

The four-case developer example also needs the OSIRIS tutorial universe. With a fresh checkout and the Windows build, stage the bounded inputs once.

```powershell
python -c "import sys; from PyEMTG.PEATSA.evm import prepare_engine; prepare_engine(sys.argv[1], '_local/legacy-assets')" $exe
Copy-Item docs/0_Users/tutorial/Tutorial_EMTG_Files/OSIRIS_universe/Sun_OREx.emtg_universe _local/legacy-assets/universe
python -m PyEMTG.PEATSA run -e $exe --menu testatron/peatsa_test/peatsa_test_input.py --template testatron/peatsa_test/peatsa_test.emtgopt --csv testatron/peatsa_test/peatsa_test_input.csv --hardware testatron/HardwareModels --universe _local/legacy-assets/universe -o _local/legacy-study
```

| Mode | Community entry point | Inputs needed |
| --- | --- | --- |
| 0 Custom | `Campaign.generate(Mode.CUSTOM, generator, seed=17)` | A trusted function accepting a local random stream and yielding `Case` objects |
| 1 Missed thrust | `missed_thrust(case, epochs, outage_s=100, engine=engine)` | Outage start dates in MJD and duration in seconds |
| 2 Trade study | `Campaign.trade` | Base options and parameter rows |
| 3 Missed-thrust trade | `missed_thrust(plan, epochs, outage_s=100, engine=engine)` | Trade plan and the outage schedule |
| 4 Batch | `Campaign.batch(path)` | One mission file |
| 5 Maneuver execution error | `monte_carlo(case, samples, sigmas, step=0, seed=17, engine=engine)` | Sample count, three standard deviations and a zero-based burn index |

### Fly a recovery study with Propulator

From the source checkout, set `$exe` to your EMTGv9 executable. PEATSA looks beside it for PropulatorDriver. Use `--propulator PATH` to select another build. Both programs use the same universe and hardware directories. These examples need no external kernels or PyHardware.

```powershell
python -m PyEMTG.PEATSA gui --study examples/peatsa/outage.json -e $exe --universe Universe --hardware HardwareModels -o _local/outage
python -m PyEMTG.PEATSA run --study examples/peatsa/outage_trade.json -e $exe --universe Universe --hardware HardwareModels -o _local/outage-trade
python -m PyEMTG.PEATSA run --study examples/peatsa/maneuver.json -e $exe --universe Universe --hardware HardwareModels -o _local/maneuver
```

Use `load_study(path, engine=engine)` in Python. The [three plans](../../examples/peatsa/) share a [four-step reference mission](../../examples/propulator/finite_thrust.emtgopt). PEATSA generates cases before opening the workspace or starting IPOPT. Reopening a study regenerates the cases and verifies the saved plan before reusing results.

* **Outage** follows the trial controls to each requested start, then coasts for the entire outage. The restart must precede the reference arrival. A trade repeats this process with each row's hardware and mission settings. Each outage is independent.
* **Maneuver** applies one error draw across the selected step and restarts at the next step. Each sample has its own deterministic stream and seed family. The three independent zero-mean Gaussian deviations describe fractional throttle error, local elevation in radians and local azimuth in radians. A sampled throttle outside [0, 1] stops generation. Clipping or resampling would change the distribution.
* **Recovery** fixes the propagated position, velocity, mass and epoch. The original arrival target remains. IPOPT can vary the remaining flight time and controls within the remaining bounds. Propagating the initial conditions alone establishes neither feasibility nor convergence. Check both indicators in the report.

Use a single uniform FBLT phase with an even number of controls, fixed Cartesian J2000 free direct departure, free-point rendezvous, inline electric propulsion and averaged duty. The reference trial supplies the epoch, duration and controls. A traded launch date sets the departure epoch. The mission options supply the fixed departure state and maximum mass. Use a validated reference trajectory for scientific work.

For other transcriptions, staging, forced coasts, custom constraints, propellant margins or other error models, keep using `missed_thrust(case_or_plan, epochs, recover)` or `monte_carlo(case, samples, sigmas, propagate, seed=17)`. These callbacks receive a case and an outage MJD or error triple and return reconstructed v2 options.

For any mode, a JSON plan can use `"prepared": [{"file":"recovery.emtgopt","coordinates":{"Outage MJD":61101},"family":"reference-a"}]` instead of a template. Each prepared case defaults to an isolated family. These paths let teams use existing validated propagators. The [qualification notes](../1_Developers/peatsa.md) list the remaining dependencies and scientific differences.
