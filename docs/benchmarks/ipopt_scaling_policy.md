# Optional second IPOPT scaling attempt

For a direct IPOPT mission (`run_inner_loop 3`, `NLP_solver_type 2`) in Optimize
or FeasiblePoint mode, set the scaling policy in the mission file or in
PyEMTG's Solver Options panel. Existing files continue to use a single solve.

| Mission option | Values | Default |
| --- | --- | --- |
| `IPOPT_scaling_method` | 0 EMTG, 1 experimental Scalatron PJRN, 2 IPOPT gradient | 0 |
| `IPOPT_scaling_policy` | 0 single solve, 1 retry on failure, 2 compare both methods | 0 |
| `IPOPT_alternate_scaling_method` | Same methods as the primary, or -1 for unset | -1 |

Retry and compare require an explicit alternate different from the primary.
For example, to try PJRN first and fall back to EMTG scaling, use

```text
IPOPT_scaling_method 1
IPOPT_scaling_policy 1
IPOPT_alternate_scaling_method 0
```

The same settings are available through the Python API.

```python
from PyEMTG.MissionOptions import MissionOptions

options = MissionOptions("mission.emtgopt")
options.IPOPT_scaling_method = 1
options.IPOPT_scaling_policy = 1
options.IPOPT_alternate_scaling_method = 0
options.write_options_file("retry.emtgopt")
```

In the panel, selecting retry or compare reveals the alternate method.
For a new selection, the panel suggests EMTG if the primary is PJRN or
gradient, and gradient if the primary is EMTG. Changing the primary to
the current alternate swaps them. Switching to a single solve or an
unsupported mode clears the alternate and disables the policy.

Either command below overrides both the policy and the alternate in the
input file. The run's saved options record the effective configuration.

```sh
EMTGv9 --ipopt-retry-with emtg mission.emtgopt
EMTGv9 --ipopt-compare-with gradient mission.emtgopt
```

Both flags accept `emtg`, `scalatron` and `gradient`. The primary always
comes from the mission options. Use policy 0 for other modes, including
trial evaluation, basin hopping and FilamentFinder.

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
It also exercises a compact PyEMTG file, CLI precedence and the native
options file read back by PyEMTG.

The [validation table](ipopt_policy_runs.csv) uses the workloads and input
budgets from [the scaling comparison](ipopt_scaling.md). For each listed case,
run both policies with primary 1 and alternate 0, then compare primary 0
with alternate 2. Each method has
the full per-solve budget. This experiment measures recovery and selection,
without assuming that a second solve will outperform one longer solve.

After moving the policy into mission options, all 24 cases were repeated
with compact files written by PyEMTG and no scaling flags. Each run matched
its CLI counterpart in method order, solver codes, iteration counts,
selection and the complete XFfile.csv contents. Reading the native options
back into PyEMTG recovered all three settings in every case. The 23 accepted
results and the one infeasible result were unchanged.
