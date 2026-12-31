# Native solver results

After the CLI runs a mission it writes `<mission_name>.result.json` to the mission
output directory, including when EMTG writes `FAILURE_*.emtg`. Use a fresh output
directory for each run. Intermediate checkpoints do not publish this record.
An error before optimization starts, a process kill or an output I/O error can
leave it missing. Check the process exit status too. Optional postprocessing
can fail after EMTG has written the solver result.

## Reading schema version 1

Check `schema_version == 1` before interpreting the fields. Read the top level
for the trajectory EMTG selected. Use `attempts` to diagnose the solver calls
in execution order. Never assume the last call produced the output.

| Question | Fields |
| --- | --- |
| Did EMTG produce a final point? | `run_completed` can be true for an infeasible point. |
| Does it satisfy the mission constraints? | `feasible` requires both `constraint_violation` and `bound_violation` to be within `requested.feasibility_tolerance`. Unavailable measurements are JSON null. |
| What was evaluated? | `objective` is the signed mission function F[0]. Violations use EMTG's full mission rows and scaled decision bounds, including in FilamentFinder mode. |
| What did the backend report? | `raw_solver_code`, `termination_reason` and `iteration_count` describe the selected solve. `solver_accepted` reflects the adapter's acceptance check. |
| Did the selected point converge? | `converged` requires an accepted, physically feasible solver endpoint in Optimize mode with `optimality` of `converged` or `acceptable`. For strict convergence require `optimality == "converged"`. |
| Which settings were requested? | `inner_loop`, `solver`, `solver_mode` and `requested` identify the mission settings, including both tolerances and the iteration and time limits. An explicit solver file can override these. See the saved mission options and the IPOPT overrides in the .emtg report. |
| How long did it take? | `runtime_seconds` measures elapsed wall time in mission optimization. Each attempt has its own elapsed time and configured `time_limit_seconds`, which may be shortened by the flight-time budget. |

A feasible trajectory alone leaves optimality `unverified` in Optimize mode.
Evaluation, FeasiblePoint and FilamentFinder use `not_applicable`.

| Example outcome | termination_reason | solution_source | feasible | converged |
| --- | --- | --- | --- | --- |
| Strict convergence | converged | solver | true | true |
| Acceptable convergence | acceptable | solver | true | true |
| Feasible endpoint at the iteration limit | iteration_limit | solver | true | false |
| Timeout with a recovered feasible iterate | time_limit | chaperone | true | false |
| Timeout with a successful equality correction | time_limit | equality_correction | true | false |
| Objective threshold reached | objective_goal | solver | true | false |
| Input retained | retained_initial_guess | initial_guess | true | false |
| Numerical failure with an infeasible endpoint | numerical_failure | solver | false | false |
| Feasible trial evaluation | evaluation_only | trialX | true | false |

A backend failure can still yield a usable point. A run without a final point
has `solution_source` of `none`, null measurements and no selected attempt.
An exception during a solve preserves available backend diagnostics, including
`invalid_option`. Use the attempt history for other unsuccessful searches.
Treat an unfamiliar reason as unclassified.

## Attempt identity and diagnostics

- Match `selected_attempt` to `attempts[].attempt`. Positive IDs start at 1.
  MBH can skip solves, so IDs can have gaps. A screened MBH fallback has
  source `mbh_hop` and no corresponding backend call.
- ID 0 means a retained input. Evaluation only has a null ID and an empty
  array. Neither inherits a solver code or iteration count.
- Direct NLP records `selected_flight_time_start` and each call's
  `flight_time_start` (0 for the original allocation). The latter stays 0
  outside direct NLP. IPOPT's `scaling_method` uses the mission option numbers.
- IPOPT reports the last callback iteration, including 0. The attempt's
  `last_dual_infeasibility` is the callback's solver diagnostic. It describes
  the solver iterate even if EMTG returns a different candidate. Missing
  callbacks and unavailable diagnostics give null.
- SNOPT uses the [snOptA INFO codes](https://ccom.ucsd.edu/~optimizers/static/pdfs/sndoc7.pdf#page=22).
  Only INFO 1 can establish optimality. EMTG distinguishes its own goal and
  timer stops. The adapter does not expose a reliable iteration count or
  dual infeasibility, so both are null.
