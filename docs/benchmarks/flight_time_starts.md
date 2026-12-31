# Searching initial phase durations

Run a direct NLP Optimize mission with a complete trial vector. In PyEMTG
open **Solver Options**, select direct NLP and Optimize, then set
**Additional flight-time starts** above zero to reveal the other controls.
Save the mission and run EMTG normally. All three options default to zero.

| Mission option | Meaning of a positive value | Zero |
| --- | --- | --- |
| `flight_time_additional_starts` | Maximum number of additional duration allocations | Disable the search |
| `flight_time_total_days` | Sum of all phase durations for generated starts, excluding waits | Sample one free phase or redistribute the input sum across multiple free phases |
| `flight_time_start_timeout` | Shared solver budget in whole seconds for each start, including the original | Use existing solver limits |

For example, to request six starts including the original, set these values
in the mission file before the first journey.

```text
flight_time_additional_starts 5
flight_time_total_days 1000
flight_time_start_timeout 120
```

The same settings are available on a PyEMTG mission object.

```python
from MissionOptions import MissionOptions

mission = MissionOptions("direct.emtgopt")
mission.flight_time_additional_starts = 5
mission.flight_time_total_days = 1000.0
mission.flight_time_start_timeout = 120
mission.write_options_file("search.emtgopt", writeAll=False)
```

The total affects starting guesses only. EMTG optimizes the original
objective with unchanged constraints. The native search runs the input
first, screens additional allocations, and keeps the feasible result with
the lowest signed J. A feasible input remains eligible. An accepted
objective-goal stop ends the search. The final report identifies the
selected start (zero for the original) and counts solver attempts across
all starts. Skipped samples consume no solver attempts.

Each start uses the configured scaling policy. With five additional starts
and comparison enabled, at most twelve solver attempts run. A positive
timeout caps each solve at the smaller of the remaining whole-second
budget and `NLP_max_run_time`. The alternate is skipped if time has run
out. Solver time checks are cooperative and exclude setup and screening
outside the solves. Use a process timeout if you need a hard deadline.

## Standalone driver

Use `scripts/flight_time_starts.py` to retain per-start artifacts. It reads
the options above from the file. Explicit command-line values take
precedence. Supply a positive count in the file or with
`--additional-starts`. The driver disables native diversification in every
child process to keep the two searches from nesting. It preserves launch
epoch, waits, controls and all other decision variables in each new guess.

```sh
python scripts/flight_time_starts.py path/to/EMTGv9 mission.emtgopt --additional-starts 5 --output search
```

Use a new output directory. Run from a directory where the mission's relative
paths resolve. Each process inherits the caller's working directory and
IPOPT options.

## Scaling and budgets

Each start uses the mission's [IPOPT scaling policy](ipopt_scaling_policy.md).
For example, a PyEMTG mission with primary 1 (PJRN), policy 1 (retry)
and alternate 0 (EMTG) will retry an unsuccessful PJRN solve at each start.
To compare both methods even after a successful PJRN solve, use

```sh
python scripts/flight_time_starts.py path/to/EMTGv9 mission.emtgopt --additional-starts 5 --ipopt-compare-with emtg --output comparison
```

Use either `--ipopt-retry-with` or `--ipopt-compare-with` to override the file
policy and alternate on all direct solves. Choose `emtg`, `scalatron` or
`gradient`, distinct from the primary. Omit both flags to use the file.
Both attempts at a given start use the same physical input.

The driver makes a trial-only copy of each start for timing checks. These
copies use `run_inner_loop 0` with scaling retries and comparisons disabled.
The direct inputs keep all scaling options. The source file stays unchanged.
With N extra starts there are at most N + 1 trial evaluations and N + 1
optimization processes, each running up to two solver attempts if enabled.
Each attempt gets the mission's solver limits. The driver's `--timeout`
(1200 wall seconds when no positive file timeout or override is given) covers one process, including both attempts.

## Generating and screening starts

- EMTG's trial evaluation provides phase bounds in seconds via XFfile.csv.
  The script matches journey and phase descriptions to trial entries in days.
  It rejects ambiguous or incomplete mappings.
- With one free phase, sample its interior. With multiple free phases, keep
  the total across all phases at the input value. Supply
  `--total-days` to request a different sum for generated starts. Waits
  are excluded. This option changes starting guesses only.
- For two phases, evenly space the first duration over the feasible interval
  and assign the remainder to the second. For more phases rotate the order,
  reserving enough capacity for the remaining durations. Fixed phases stay
  fixed and duplicates are skipped. The count is an upper bound.
- Screen new starts with EMTG's trial evaluation before optimization.
  Reject violations of the phase box, mission flight time and journey
  flight time, departure and arrival date rows. Other constraints can be
  infeasible at the starting point. Tight windows may reject every proposal.

Inspect `results.json` for the phase names, bounds, input, starts, errors,
skips and best report. The best feasible published trajectory minimizes
EMTG's signed J, including the original feasible input. Solver termination
is reported separately when present in the log. A feasible retained point
does not establish convergence. Trial-only screening reports are excluded
from the ranking. The script exits with code 1 when no feasible report exists.

When retry or comparison is active, each completed start records `attempts`,
`selected_attempt` and `accepted`. The selected attempt is one-based.
Zero indicates that EMTG retained the input. The `termination` field follows
the selected attempt and is null for a retained input or a missing IPOPT
exit message. Raw return codes remain available in quiet mode. The ranking
across starts uses the signed J of feasible published reports, including
feasible progress without an accepted solver exit.

## Native validation against the standalone driver

[Native results](flight_time_native.csv) use the same four searches and
three scaling policies as the table below. Set the indicated count, use
zero for the automatic phase sum or 1000 for the explicit sum, and set
the timeout to 120 seconds. The native sampler uses the same 13 significant
digits as the driver's XFfile.csv bounds for generating guesses in days.
Solver bounds retain full precision. Small differences in the initial
guess can change which local optimum IPOPT reaches.

On Windows Release, all 12 native searches (72 starts, 102 solver attempts)
selected byte-identical XFfile.csv files to the standalone driver. Replaying
each winner in evaluation mode on the earlier executable reproduced its
objective and confirmed feasibility. A separate zero-iteration Earth-Mars
case retained the feasible input after six unsuccessful IPOPT attempts.

## Standalone validation after #54

The [72 starts](flight_time_runs.csv) cover four searches and three policies.
Single uses EMTG scaling alone. Retry and compare use PJRN first and EMTG
second. All three use the same starts within each search. The policy runs
use compact mission files saved by PyEMTG. Retry used 30 solver attempts
for 24 starts, comparison used 48 and single used 24.

| Objective | Extra starts | Initial phase sum | EMTG single | PJRN retry | PJRN compare |
| --- | ---: | --- | ---: | ---: | ---: |
| Staged return mass | 5 | Input | 1,042.119 kg | 1,042.119 kg | 1,042.119 kg |
| Staged return mass | 9 | 1,000 days | 1,278.056 kg | 973.598 kg | 1,278.056 kg |
| Mars PSBI mass | 3 | Sample one phase | 1,547.051 kg | 1,548.050 kg | 1,548.050 kg |
| Mars flight time | 3 | Sample one phase | 268.876 days | 85.032 days | 85.032 days |

In the nine-alternative search, PJRN converged at start 9, so retry stopped
there after one attempt. Comparison also ran EMTG scaling at that same start
and selected the higher-mass solution. An iteration-limited endpoint with a
more favorable J at start 6 failed feasibility and was excluded.

All 72 published trajectories replayed on master at `e7d1a2b8` with matching
objectives and feasibility classifications (63 feasible, 9 infeasible).
All 24 single-solve XF files matched the pre-policy baseline byte for byte.
These local Windows Release tests use the staged and PSBI cases in
`scripts/benchmark_low_thrust.py` and the impulsive Earth-Mars minimum-time
fixture in `scripts/benchmark_ipopt_scaling.py`. The staged return uses the
public substitute spacecraft. The results depend on the model and starts.
No split or target mass is built into the search.

Run `ctest -R flight_time_starts --output-on-failure` in the build directory
to check allocation, trajectory screening, policy overrides and reporting.
