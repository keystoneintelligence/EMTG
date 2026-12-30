# Searching initial phase durations

Use `scripts/flight_time_starts.py` for a direct Optimize mission with a
complete trial vector. The script schedules independent runs of the supplied
EMTG executable. It preserves the mission objective, solver, hardware,
constraints, launch epoch, waits, controls and all other input values.
EMTG remains free to optimize the decision variables during each solve.

```sh
python scripts/flight_time_starts.py path/to/EMTGv9 mission.emtgopt --additional-starts 5 --output search
```

Use a new output directory. Run from a directory where the mission's relative
paths resolve. Each process inherits the caller's working directory and
IPOPT options. The unmodified seed gets a trial evaluation and a direct
solve. Each additional start costs at most one trial evaluation and one
solve. Each invocation has a separate `--timeout` in wall seconds (1200 by
default). Solver budgets in the mission file apply to every direct solve.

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

## Validation on master after #53

The staged and PSBI cases use the public inputs in
`scripts/benchmark_low_thrust.py`. The minimum-time case uses the impulsive
Earth-Mars fixture from the scaling benchmark. These are local Windows
Release results. The staged case uses the public substitute spacecraft.
The [24 runs](flight_time_runs.csv) include the original direct solve in each search.

| Mission objective | Extra starts | Initial phase sum | Original solve | Best feasible |
| --- | ---: | --- | ---: | ---: |
| Staged return mass | 5 | Input | 741.978 kg | 1,042.119 kg |
| Staged return mass | 9 | 1,000 days | 741.978 kg | 1,278.056 kg |
| Mars PSBI mass | 3 | Sample one phase | 1,161.382 kg | 1,547.051 kg |
| Mars flight time | 3 | Sample one phase | 321.56 days | 268.88 days |

A staged result with a more favorable objective missed feasibility at the
iteration limit and was excluded. None of these masses or durations is a
search default or a guaranteed optimum. Run the registered
`EMTG.cli.flight_time_starts` test to check multi-phase allocation,
mapping, duplicate suppression, report selection and real timing rejection.
