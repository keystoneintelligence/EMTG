# Scalatron and native IPOPT scaling on EMTG missions

## Current results after #50 through #53

The [48-run comparison](ipopt_scaling_after_53.csv) uses commit `1791fcfa`
with master at `0dbaf216`. The three runs of each mission use the same input
and budget. The Windows Release build passed all 40 CTests. Earlier benchmark
sections below describe historical builds.

| Scaling | Optimal exits out of 16 | Iteration limits |
| --- | ---: | --- |
| EMTG (default) | 14 | Reduced asteroid, MGALT mass |
| Scalatron PJRN | 14 | Reduced asteroid, staged return mass |
| IPOPT gradient | 12 | Reduced asteroid, both offset starts, MGALT mass |

Scalatron remains experimental. On the staged return it reached iteration 500
with a constraint violation of 0.01238. EMTG and gradient scaling reached
741.978 kg in 127 iterations. The failed run's reported mass is infeasible.
On the MGALT mass case only PJRN converged within the same 500-iteration limit.

### Sensitivity to starting flight times

In a separate diagnostic on the same source tree, scaling only inequalities
reached 1,194.495 kg on the staged return. Its departure C3 fell from 9.185
to 3.961 km^2/s^2, allowing 467.704 kg more launch mass under the fixture's
launch curve. It burned 15.187 kg more propellant. The optimized leg times
changed from 231/626 to 646/354 days. The 452.517 kg increase is consistent
with this different trajectory. Both solutions passed trial evaluation on
master. The public two-stage fixture has no active dry mass or tank limits.
Final intercept mass is specific to that model.

Changing only the initial phase durations also exposed other solutions.
Full PJRN starting at 900/100 days and default EMTG at 700/300 days reached
about 1,278 kg. These exploratory starts illustrate local sensitivity.
They do not establish global optimality or a preferred timing split.
No diagnostic scaling rule, second solve or timing search runs automatically.

## Historical expanded suite after #47

The
[48-run CSV](ipopt_scaling_expanded.csv) uses the solver at `f22d5894`
(master `0ab0ed9c` plus #32 at `1bfc8892`). It excludes the separate mass-floor
correction in #48. EMTG and PJRN each converged on 14 of 16 starts. Native
IPOPT gradient scaling converged on 13. The failures occurred on different
missions. All 41 successful runs reproduced their decision vectors, mass
and feasibility on trial evaluation with the unmodified master executable.
The seven failures also replayed as failures.

The [ten additional workloads](../1_Developers/low_thrust_benchmarks.md)
use the original low-thrust trial vectors and the public two-stage spacecraft
for the Earth–Mars–Earth return. Within each three-way comparison, the
scaling method is the only input difference. Recovery cells give iterations.
Mass cells give kg and iterations. A limit cell gives the raw constraint
violation at the common 500-iteration cap. The original six workloads
reproduced the table in the next section, including the reduced asteroid
failure. All ten additional EMTG-only decision and constraint vectors
matched the pre-Scalatron baseline exactly.

| Workload | EMTG only | Scalatron PJRN | IPOPT gradient-based |
| --- | ---: | ---: | ---: |
| FBLT recovery | 9 | 8 | 9 |
| MGALT recovery | 9 | 8 | 9 |
| PSBI recovery | 8 | 7 | 8 |
| PSFB recovery | 8 | 7 | 8 |
| Staged return recovery | 10 | 42 | 10 |
| FBLT mass | 1544.740 / 128 | 1544.711 / 116 | 1544.740 / 128 |
| MGALT mass | Limit 7.20e-8 | 1548.060 / 335 | Limit 7.20e-8 |
| PSBI mass | 1161.382 / 102 | 1161.380 / 59 | 1161.382 / 102 |
| PSFB mass | 1161.380 / 106 | 1161.381 / 39 | 1161.380 / 106 |
| Staged return mass | 741.978 / 127 | Limit 8.55e3 | 741.978 / 127 |

### Staged return investigation

All 63 PJRN constraint factors echoed by IPOPT agreed with the assembled
initial Jacobian and slack rule. Turning scaling off in IPOPT restored
the 127-iteration result. With PJRN, the third step reduced the launch
mass multiplier from 0.8656 to 0.00866. Propagation reached the one-gram
mass floor. The violation jumped from 0.506 to 2066. A direct repeat
reproduced the failure. Increasing the limit to 2000 also failed.

On that iterate, both master and #32 propagated a constant floored mass
with a nonzero mass derivative. The correction in #48 was tested in a
temporary combined build. Of 18 MGALT and PSBI runs, 17 retained identical
decision and constraint vectors. Staged PJRN still failed at 500 with
violation 0.244. In a separate 2000-step diagnostic it converged at 588
with 973.594 kg, primal violation 3.82e-9 and dual residual 7.21e-4.
Master reproduced that trajectory in trial mode. The fixed-budget table
keeps the original failure.

### Other controls

- In the FBLT mass comparison the difference was 29 grams. PJRN restarted
  from the EMTG result reached 1544.782 kg. Both restarts from the PJRN
  result retained the input. Local termination depends on the starting point.
- For minimum time the original start produced 321.56 days for all methods.
  The same 90- and 365-day starts using the multistart tool from #44 reached
  85.03 days with each method.
- The reduced asteroid failed at 300 iterations for all methods. In separate
  800-step runs with the chaperone enabled, all methods reached the limit
  and published coarse-grid feasible incumbents. All three failed the #45
  integration-step check on halving the seven-day step. Match errors rose
  to 5.78e-6 for EMTG and native scaling, and 3.54e-6 for PJRN. No asteroid
  mass from those runs qualifies as a converged solution.

## Historical results with #40 and #41

These [18 runs](ipopt_scaling_equalities_cartesian.csv) combine master
at `4367b96d` (including #38), the explicit equations in #40 (`0d543f79`),
near-zero launch handling in #41 (`515c0167`) and the Scalatron adapter
in #32 (`5b0ec2b0`). These revisions specify the tested solver code.
Use the command below on the combined tree. Only the scaling method
changes within a row. All five Mars cases now start in Cartesian coordinates.
Cells show the objective in mission units and the iteration count.
For failed runs they show the absolute constraint violation and count.

| Case | EMTG only | Scalatron PJRN | IPOPT gradient-based |
|---|---:|---:|---:|
| Mars, maximize final mass | 941.715 kg / 526 | 941.715 kg / 930 | 941.715 kg / 235 |
| Mars, tighter optimality | 941.715 kg / 536 | 941.715 kg / 939 | 941.715 kg / 255 |
| Mars, offset start | 866.419 kg / 1079 | 941.715 kg / 759 | Infeasible 5.54e-4 / 2000 |
| Mars, offset at +20 degrees | 808.644 kg / 310 | 941.715 kg / 425 | 486.211 kg / 1347 |
| Mars, minimize flight time | 321.56 days / 44 | 321.56 days / 81 | 321.56 days / 92 |
| Reduced asteroid | Infeasible 1.12e-4 / 300 | Infeasible 1.11e-7 / 300 | Infeasible 1.12e-4 / 300 |

Scalatron converged on all four mass cases, including the tighter case
that previously exceeded 2000 iterations. Native IPOPT scaling was faster
by iteration count on both nominal starts but missed the original offset.
The reduced asteroid residual with Scalatron remains above 1e-8. All
runs used the original tolerances and budgets. Timings include concurrent
build work and should be treated as illustrative.

**Minimum time regressed with Scalatron.** All three methods found the
same 321.56-day local solution from the supplied start. Forcing initial
bound multipliers to one gave the same result. Converting the earlier
85.03-day solution to Cartesian coordinates and restarting each method
preserved the feasible 85.03-day transfer. This indicates sensitivity to
the starting point and coordinate change. The shorter solution remains
admissible. A single local solve gives no guarantee of global optimality.

All five Scalatron Mars reruns produced byte-identical XFfile.csv files.
Independent SPICE and DOP853 propagation and rocket equation checks on
the 14 feasible Mars outputs, five repeats and three restarts gave maximum
normalized closure below 8.12e-9 and maximum mass error below 0.000023 kg.
The optional full-force asteroid case was excluded.

## Historical comparison with #34 through #37

The [raw CSV](ipopt_scaling.csv) records all 18 solves. Each successful
cell shows the mission result and IPOPT iterations. Failure cells show
the largest constraint violation. Mass at a failed point is diagnostic only.

| Case | EMTG only | Scalatron PJRN | IPOPT gradient-based |
|---|---:|---:|---:|
| Mars, maximize final mass | 642.062 kg / 282 | 941.715 kg / 1899 | 642.062 kg / 282 |
| Mars, tighter optimality | 642.062 kg / 297 | Infeasible 5.38e-3 / 2000 | 642.062 kg / 297 |
| Mars, offset start | 640.447 kg / 93 | 876.927 kg / 954 | 640.447 kg / 93 |
| Mars, offset at +20 degrees | 641.118 kg / 11 | 941.715 kg / 149 | 509.868 kg / 504 |
| Mars, minimize flight time | 591.99 days / 176 | 85.03 days / 179 | 591.99 days / 176 |
| Reduced asteroid | Infeasible 7.98e-5 / 300 | Infeasible 6.35e-4 / 300 | Infeasible 7.98e-5 / 300 |

The first, second, third and fifth Mars inputs retain the original
41.57 degree departure declination. This is outside the Falcon 9 RTLS
range of +/-28.5 degrees now enforced by the launch model. These starts
are deliberately retained as stress tests. The +20 degree control uses
the same launch epoch, tiny nonzero speed and 1 kg fuel mismatch as the
offset case. Its legal declination permits Cartesian launch coordinates.
Changing the trial angle therefore changes the optimization coordinates.
Only the scaling method varies *within* each row.

### Why the original offset case hit the iteration limit

The [original benchmark results](ipopt_scaling_before.csv) were measured
with the same four fixes and the previous adapter. The original offset
solve came closest at step 1727 with primal infeasibility 6.09e-8, above
the 1e-8 tolerance. The next step raised it to 4.27e-4. It ended at 1.2865,
with unscaled dual infeasibility 32.52. With a diagnostic budget of 10000
iterations it converged at step 3023. Raising the budget for the comparison
would obscure this behavior.

The old adapter used the derivative at 41.57 degrees to scale an entire
solve whose first interior point used 27.93 degrees. All 13 factors
matched the assembled objective and constraint derivatives at the supplied
point. At 13 sampled iterates, callback entries matched fresh computation,
with maximum finite difference discrepancy below 2.1e-7 when divided by
one plus the absolute analytic entry. The tiny departure speed makes the
two angular columns nearly flat at the seed.

Holding the actual IPOPT input fixed and projecting **only the scaling
reference** to 28.5 degrees changed just two factors. The x position match
multiplier moved from 0.134881 to 0.133305. The x velocity match multiplier
changed by about 1.2e-11 relative. The resulting solve converged in 954
iterations with violation 1.98e-10. A one-unit change in the last binary
place of a single original factor also changed the outcome. The arithmetic
checks and controls point to sensitivity of the local solver path. They
do not establish that any particular trajectory is optimal.

The legal-angle case revealed a separate issue. At nearly zero Cartesian
velocity the C3 inequality has nearly zero slope and a full unit of slack.
The old adapter multiplied that row by 1e8. Limiting amplification by the
distance to the nearest constraint bound restored its multiplier to 1.
At +20 degrees this changed an infeasible 2000-step result to a feasible
149-step result. The [scaling formulas](../1_Developers/ipopt.md#how-scalatron-works)
describe both safeguards.

The tighter case regressed in that comparison. The old scaling reached 637.381 kg in
1188 steps. The revised scaling reached 637.381 kg at step 2064 only
when allowed extra iterations. Its 2000-step result remains a failure.
On the reduced asteroid run the PJRN residual decreased from 0.137 to
0.000635, still above tolerance. None of these results supports changing
the default method.

## Reproduce

Build this branch in Release mode with IPOPT. From the source root run
the following command with a new output directory. The default suite runs
all 16 cases in each of the three scaling modes. The historical comparisons
above use older revisions and smaller case lists.

```sh
python scripts/benchmark_ipopt_scaling.py _local/builds/ipopt-only/bin/EMTGv9 --output _local/scaling-comparison
```

The runner prepares the checksum-verified SPICE subset, isolates working
directories and saves inputs, logs and reports. Use repeated `--case`
arguments to limit the workload. Each case uses direct NLP with the
chaperone off. The CSV records IPOPT termination, unscaled primal and dual residuals and
first-solve feasibility separately from retained inputs and mission outputs. Function
counts are IPOPT's and omit seed preparation. Timing is illustrative.

- `mars` uses [the Earth-Mars transfer](../../tests/fixtures/filament_earth_mars.emtgopt)
  with the 1 kg fuel perturbation removed. Feasibility tolerance is 1e-8,
  optimality tolerance is 0.002 and the iteration cap is 2000.
- `mars-tight` changes optimality to 1e-8. `mars-offset` keeps the original
  fuel mismatch and launches one day later. `mars-offset-legal` adds the
  +20 degree control. `mars-time` changes the objective to flight time.
- `asteroid-reduced` uses [the AEPS FBLT rendezvous](../../testatron/tests/integration_asteroid_missions/A20136163_AEPS_IPOPT_FBLT.emtgopt)
  with a seven-day integration step, third-body perturbations off and
  300 iterations. Feasibility and optimality tolerances are 1e-8 and
  1e-5. The optional `--case asteroid-full` restores the original dynamics
  and budget. It was excluded from this comparison.

The expanded suite ran on Windows x64, MinGW GCC 15.1, IPOPT 3.14.11 and MUMPS 5.8.2
with one OpenBLAS and OpenMP thread. In the historical comparison all five Scalatron Mars runs repeated
with matching results. An independent two-body propagation and rocket
equation check on 25 feasible Mars outputs including repeat and restart
controls agreed within 5.8e-9 normalized closure and 0.000005 kg.
Different builds may take different paths.
