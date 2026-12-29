# Scalatron and native IPOPT scaling on EMTG missions

**Keep Scalatron experimental and opt-in.** With both additional solver
changes the tighter mass case converged and both offset cases reached
941.715 kg. Minimum flight time regressed and all three methods still
exhausted the reduced asteroid budget.

## Results with #40 and #41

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

For the latest results, combine the four revisions above. For the
historical comparison the recorded build combined master at `6739fe66` with the following
independent commits and the Scalatron changes in this branch. To reproduce
before all four changes land, combine these commits in a temporary checkout
of master, then merge the Scalatron branch into that checkout.

| Change | Tested commit |
|---|---|
| Feasible initialization (#34) | `92d0ea77` |
| Feasible input retention (#35) | `27f7f98a` |
| Launch vehicle declination (#36) | `5d55c409` |
| Zero-speed launch coordinates (#37) | `a3ccf1db` |

Build the resulting tree in Release mode with IPOPT. For the earlier
control use the same dependent commits with Scalatron at `c976e484`.
That benchmark runner predates the +20 degree case. From the source
root run the following command with a new output directory.

```sh
python scripts/benchmark_ipopt_scaling.py _local/builds/ipopt-only/bin/EMTGv9 --output _local/scaling-comparison
```

The runner prepares the checksum-verified SPICE subset, isolates working
directories and saves inputs, logs and reports. Use repeated `--case`
arguments to limit the workload. Each case uses direct NLP with the
chaperone off. The CSV records IPOPT termination and first-solve feasibility
separately from any retained input, published mass and feasibility. Function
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

Both comparisons ran on Windows x64, MinGW GCC 15.1, IPOPT 3.14.11 and MUMPS 5.8.2
with one OpenBLAS and OpenMP thread. In the historical comparison all five Scalatron Mars runs repeated
with matching results. An independent two-body propagation and rocket
equation check on 25 feasible Mars outputs including repeat and restart
controls agreed within 5.8e-9 normalized closure and 0.000005 kg.
Different builds may take different paths.
