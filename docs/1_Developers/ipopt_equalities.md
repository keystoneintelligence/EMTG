# Model equations in IPOPT

Use `append_zero_equality_bounds(*myOptions)` for a model residual that
must vanish. The source of the constraint determines whether it is an
equation. A user interval keeps its original endpoints even if its width
is smaller than the feasibility tolerance.

Direct and basin-hopping IPOPT solves use equal zero bounds on these
rows. This avoids introducing a bounded slack for each equation. Trial
evaluations, other solvers and FilamentFinder retain the historical
+/-1e-13 bands. XFfile.csv shows the bounds for the selected run mode.
The physical residuals and Jacobian entries are unchanged.

In Optimize mode each slide checks the residuals of all equations before
IPOPT starts. If there is at least one equation and they are all within
the feasibility tolerance, the initial bound multiplier uses that tolerance
clipped to [machine epsilon, 1]. Otherwise it uses IPOPT's usual value
of one. This limits the first step away from a matched trajectory.
The separate primal push policy still checks all bounds and constraints.
Explicit ipopt.opt settings take precedence.

The Earth-Mars tests in `scripts/check_ipopt_feasible_start.py` and
`scripts/check_feasible_start.py` check the solver's row counts, a narrow
flight-time interval, multiplier selection, the raw solver endpoint and
restoration of a better feasible input for direct and seeded runs.
