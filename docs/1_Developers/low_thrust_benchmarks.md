# Low-thrust scaling benchmarks

Use these fixed inputs to compare direct IPOPT builds on missions outside the
single-maneuver Mars and AEPS asteroid examples. The runner uses the executable's
default scaling policy. It requires only Python's standard library, an IPOPT
build of EMTG and the repository's bounded test ephemeris.

```sh
python scripts/benchmark_low_thrust.py path/to/EMTGv9 --output _local/low-thrust-baseline
```

Choose a new, short output directory. Each case gets an isolated working
directory with its own `case.emtgopt`, `run.log` and mission report. The runner
stages the checksum-verified test universe once and sets OpenMP and OpenBLAS
to one thread. It writes `results.csv` after all ten runs complete.

## Inputs

| Case stem | Testatron source | Trajectory |
| --- | --- | --- |
| mars-fblt | transcription_tests/FBLT_EMintercept | Earth to Mars, two-point shooting with integrated thrust |
| mars-mgalt | transcription_tests/MGALT_EMintercept | Earth to Mars, two-point shooting with impulsive thrust approximations |
| mars-psbi | transcription_tests/PSBI_EMintercept | Earth to Mars, parallel shooting with bounded impulses |
| mars-psfb | transcription_tests/PSFB_EMintercept | Earth to Mars, parallel shooting with finite burns |
| earth-return | journey_options/EME_stageAfterArrival | Earth to Mars to Earth, two MGALT journeys with staging and a Mars flyby |

The generator reads each `.emtgopt` under `testatron/tests/` and keeps every
trial vector, including the 20 control intervals per journey. The historical
return mission references an unavailable `snapier_multistage.emtg_spacecraftopt`.
This benchmark explicitly substitutes the repository's
`default_2stage.emtg_spacecraftopt`. Treat the result as a separate test
configuration. These trajectories share an Earth–Mars leg and cannot establish
performance across the full mission catalog.

Each `-feasible` case uses FeasiblePoint with 60 iterations. Its `-mass` pair
uses Optimize with 500 iterations and maximizes final mass. Only the mode and
iteration cap differ within a pair. Both use a 900-second solver time limit,
1e-8 feasibility tolerance, 0.002 optimality tolerance and a disabled chaperone.
For scaling comparisons use `case_options(case, universe)` once per case and
change only the scaling method across runs. Keep solver defaults for the
initial bound multiplier and bound pushes.

## Interpreting results

- `ipopt_status`, `iterations`, `ipopt_objective`, `ipopt_primal` and
  `ipopt_dual` describe IPOPT's exit. The residuals use the unscaled column.
- `first_solve_feasible` and `retained_initial_guess` distinguish solver recovery
  from restoration of a feasible input. The remaining mission fields describe
  what EMTG reported, including failed trajectories for diagnostic purposes.
- Compare mass only among feasible, converged Optimize results. FeasiblePoint
  has a constant objective. Its final mass describes the trajectory it found.
  An iteration limit is a benchmark outcome. Missing or contradictory reports,
  incomplete executions and nonfinite metrics fail the run.

The IPOPT CI job runs `EMTG.cli.low_thrust_benchmark` via CTest. To reproduce
that subset use `--check` in place of `--output`. The five recovery cases and
the two-journey mass solve must terminate successfully and meet feasibility
without falling back to the seed. The mass solve must also meet the unscaled
dual tolerance. CI does not pin iteration counts, wall time or final mass.
