# Scalatron and native IPOPT scaling on EMTG missions

**Keep the current EMTG default.** Scalatron improved the minimum-time result
on this Earth-Mars transfer. On two mass-maximizing starts it stopped sooner
with a lighter spacecraft. On the tighter mass case it found another 0.704 kg
after 826 additional iterations. None of the three methods found a feasible
asteroid rendezvous within the bounded run.

## Results

Each cell shows the mission result followed by the IPOPT iteration count.
The [raw CSV](ipopt_scaling.csv) also records the solver exit, objective,
function and gradient counts, elapsed time, final mass, flight time and
EMTG's own constraint and bound violations.

| Mission and target | EMTG only | Scalatron PJRN | IPOPT gradient-based |
| --- | ---: | ---: | ---: |
| Mars, maximize final mass | 641.357 kg / 122 | 497.065 kg / 55 | 641.357 kg / 122 |
| Mars, tighter optimality | 641.357 kg / 127 | 642.062 kg / 953 | 641.357 kg / 127 |
| Mars, offset start | 690.839 kg / 395 | 642.062 kg / 20 | 690.839 kg / 395 |
| Mars, minimize flight time | 321.56 days / 143 | 85.03 days / 58 | 321.56 days / 143 |
| Reduced asteroid, maximum constraint violation | 7.98e-5 / 300 | 0.137 / 300 | 7.98e-5 / 300 |

All 12 Mars solves returned IPOPT success and met EMTG's feasibility check.
The three asteroid solves hit the iteration limit. Their masses in the CSV
are diagnostics from infeasible points. Native gradient-based scaling matched
the default numerically on these inputs. This comparison uses a small set of
fixed starts, with no claim of global optimality or statistically significant
timing differences. The time objective does not reward preserving final mass.

## Reproduce

Use a Release build of this branch with IPOPT. From the repository root, run
the following command with the path to the built executable and a new output
directory.

```sh
python scripts/benchmark_ipopt_scaling.py _local/builds/ipopt-only/bin/EMTGv9 --output _local/scaling-comparison
```

The runner stages the repository's checksum-verified SPICE subset, runs each
configuration in a separate working directory, and keeps all option files,
logs, reports and `results.csv`. Only the scaling selection varies within a
case. All runs use direct NLP with the chaperone off. The two timing columns
measure seconds in IPOPT and end-to-end process time. Evaluation counts come
from IPOPT and exclude EMTG's seed preparation. The runner returns nonzero for
missing or invalid data. Nonconvergence with a usable report remains in the CSV.

- `mars` uses [the Earth-Mars MGAnDSMs fixture](../../tests/fixtures/filament_earth_mars.emtgopt)
  in Optimize mode with the 1 kg virtual fuel perturbation removed. The
  feasibility tolerance is 1e-8, the optimality tolerance is 0.002 and the
  iteration budget is 2,000.
- `mars-tight` changes optimality to 1e-8. `mars-offset` keeps the initial
  1 kg fuel mismatch and launches a day later. `mars-time` uses the linear
  flight-time objective on the original mass-case seed.
- `asteroid-reduced` starts from the [AEPS FBLT rendezvous case](../../testatron/tests/integration_asteroid_missions/A20136163_AEPS_IPOPT_FBLT.emtgopt).
  It uses a seven-day fixed integration step, omits third-body perturbations
  and caps the solve at 300 iterations. Feasibility and optimality tolerances
  are 1e-8 and 1e-5. This workload does not qualify the full mission dynamics.
  Use `--case asteroid-full` for the original force model, step size and
  iteration budget. The full case is excluded from the table. Repeat
  `--case` to run any subset.

Recorded on Windows x64 with MinGW GCC 15.1, IPOPT 3.14.11, MUMPS 5.8.2
and one OpenBLAS and OpenMP thread. Separate CTest regressions exercise
the analytic row factors and check IPOPT's own scaling options, the physical
objective and its flight-time derivative on an Earth-Mars iterate. Those
tests avoid pinning a platform-dependent iteration count or local optimum.

[Solver options and scaling formulas](../1_Developers/ipopt.md#optional-scaling)
