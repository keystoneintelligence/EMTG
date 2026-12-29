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

For FBLT without an initial correction maneuver or ACS tracking, the
chemical match equation is virtual fuel divided by maximum mass equal
to zero. Its lower bound duplicates the equation at the solution.
The phase identifies its column and equation after building the NLP.
Only IPOPT Optimize omits the redundant box. It keeps the exact equation.
EMTG retains the original physical box for initialization, feasibility,
replay and tank accounting. Trial, FeasiblePoint and FilamentFinder
modes and phases with ACS or an initial correction retain both bounds.

The AEPS regression in scripts/check_ipopt_stationarity.py checks the
equation and box counts reported by IPOPT separately from the physical
bounds. It also starts with an inconsistent 100 kg fuel estimate and
checks that the equation drives the unused tank back to zero.
