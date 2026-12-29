# Integration-step convergence

Use the original mission options and its published .emtg report. Run
from the same directory as the solve to preserve relative paths.

```sh
python scripts/check_integration_convergence.py /path/to/EMTGv9 case.emtgopt solution.emtg --output refinement --levels 3
```

The validator reconstructs the trial vector from the report using
journey-qualified decision names. It checks the original grid and halves
the global and overridden journey integration steps at each level. It
leaves the control grid and forces unchanged. It never reoptimizes.
Each replay must preserve the reported decisions and match-point names.

The command writes convergence.json plus inputs, logs and reports under
a new output directory. Exit 0 requires a feasible original and all
replays to pass. Each grid must meet the feasibility and normalized
match tolerances. The largest absolute change in any normalized match
row must also pass, starting with the original report versus the first
replay. The tolerance defaults to the mission feasibility tolerance.
An explicit --tolerance can add a tighter comparison. It cannot override
an EMTG failure report. Exit 1 denotes a failed comparison and exit 2 an
input or execution error.

Use this with fixed-step integrated propagation and match-point shooting
missions. The check cannot certify unmodelled forces or optimality. For
mixed phase types inspect which phases actually use numerical propagation.
A reduced-force result needs separate validation in the intended model.

## Regression data

The two columns in tests/fixtures/asteroid_refinement.csv are reported
decision vectors in EMTG trial units. Both use the repository's AEPS
A20136163 Earth-to-asteroid FBLT transfer with 40 segments and third
bodies disabled. The seven-day vector came from the extended 379-step
default run. The six-hour reference used a separate feasibility solve
on the finer grid. Both sets are fixed during the regression.

On Windows the coarse point passed on its own grid at 9.31e-9 and
failed after halving with a 5.77e-6 normalized match error. The fine
point remained below 5.05e-10 on all three grids. The reference tests
use the mission tolerance instead of requiring exact machine-specific
residuals.
