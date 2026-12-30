# Optional second IPOPT scaling attempt

With a direct IPOPT mission (`run_inner_loop 3`, `NLP_solver_type 2`), select
the primary method in the mission file using `IPOPT_scaling_method`.
For example, with Scalatron PJRN (1) as primary, use one of these commands.

```sh
EMTGv9 --ipopt-retry-with emtg mission.emtgopt
EMTGv9 --ipopt-compare-with gradient mission.emtgopt
```

Both flags accept `emtg` (0), `scalatron` (1) and `gradient` (2). Choose
one alternate that differs from the primary. The flag applies only to this
invocation. Without either flag EMTG runs one solve as usual. These controls
do not apply to basin hopping or FilamentFinder.

- Retry once if the solver did not accept its endpoint or EMTG's independent
  evaluation failed to confirm feasibility. A feasible point alone does
  not certify stationarity for Optimize.
- Compare runs both solves even after convergence. An accepted objective-goal
  stop ends either policy. Fatal configuration errors propagate.
- Both attempts use the original physical vector with fresh solver state.
  Each gets the mission's iteration and runtime limits. For example, 500
  iterations and 60 seconds allow up to two 500-iteration, 60-second solves,
  plus setup, evaluation and reporting. Local IPOPT overrides still apply.
  There is no shared wall-clock deadline.

EMTG re-evaluates each candidate and checks finite values, constraints
and decision bounds. Accepted feasible results rank first. With no accepted
result, feasible progress can still be reported with `accepted=0`. Optimize
compares the smaller signed mission objective within each class. FeasiblePoint
keeps the first eligible solution. The original feasible input remains protected.
If no point is feasible, inspect the failure report.

The log records each method, return code, feasibility, acceptance and cost.
The selection identifies attempt 1 or 2, or 0 for a retained input. The last
IPOPT EXIT line describes the last attempt only. The mission report, XF file,
best attempt and time describe the published trajectory. The first-solve
fields always describe the primary attempt.

## Validation

Run `ctest -R scaling_policy --output-on-failure` in the build directory.
The regression compares full XF outputs to independent solves for positive
and negative objectives in both orders, checks the one-solve path, preserves
a feasible input at zero iterations in both modes and rejects invalid options.

The [validation table](ipopt_policy_runs.csv) uses the workloads and input
budgets from [the scaling comparison](ipopt_scaling.md). For each listed case,
run both policies with primary 1 and alternate 0, then compare primary 0 with alternate 2. Each method has
the full per-solve budget. This experiment measures recovery and selection,
without assuming that a second solve will outperform one longer solve.
