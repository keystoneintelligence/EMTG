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

## Stationarity and redundant fuel balances

Optimize mode sets both IPOPT dual feasibility limits to the configured
NLP optimality tolerance. This checks the unscaled dual residual at both
normal and acceptable exits. Large bound and equation multipliers can
otherwise reduce the overall error while the Lagrangian gradient remains
large. A tiny search direction alone is a failed solver exit. A feasible
incumbent may still be reported separately. Explicit ipopt.opt settings
take precedence. Use quiet_NLP 0 to inspect the primal, dual and overall
errors and IPOPT termination.

For FBLT without an initial correction maneuver or ACS consumption, the
virtual chemical fuel is fixed at zero in IPOPT Optimize mode. Its
match row is unconstrained so it cannot duplicate that bound. The row
and column are retained in the mission output for replay and accounting.
Trials, FilamentFinder and phases that can consume chemical fuel retain
the original formulation.
