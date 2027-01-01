# Scientific regression with Testatron and Comparatron

Use the [build instructions](../../BUILDING.md) to build the candidate executable with IPOPT, CSPICE and SplineEphem. Run from the source root. The suite stages its own bounded kernels and uses the repository hardware library. No network access or licensed solver is needed at test time.

```powershell
python -m pip install -r requirements-dev.txt
$exe = "_local/builds/windows-release/bin/EMTGv9.exe"
python testatron/testatron.py -e $exe -m --output _local/missions
python testatron/testatron.py -e $exe --nasa --output _local/references
```

On Linux use `-e _local/builds/ipopt-only/bin/EMTGv9`. Omit the selection or use `-a` or `-u` for all 140. Each invocation needs a fresh directory. Omit `--output` for a timestamped directory under `testatron/output`. Keep paths short and free of spaces because the native options format is whitespace-delimited.

| Selection | Work performed |
| --- | --- |
| `-m` | Analytic coast, chemical Earth–Venus–Mars flyby, electric Earth–Mars rendezvous |
| `--nasa` | Evaluate all 137 solved vectors against the archived trajectories and Community expectations |
| `--smoke` | The existing 16-case subset, now using the same scientific comparison as the full sweep |
| `-f transcription_tests` | Replay one folder. Multiple folders are allowed |
| `-c mission_tests/venus_flyby transcription_tests/FBLT_EMintercept` | Run selected missions and replays |
| `--failure _local/references` | Repeat failed case IDs once. Supply the original policy flags again |
| `--strict-nasa` | Also fail on any historical field outside the NASA windows or any infeasible replay |
| `--legacy -c PATH` | Use the original options, PyEMTG and Mission.Comparatron with a user-supplied truth pair |

The long [asteroid integration](../../testatron/run_asteroid_integration.py) remains a separate qualification. The public mission cases are new. [NASA's tutorial](tutorial/1-Running_EMTG_Testatron.tex) describes the omitted private suite. No claim of recovering those missions is made.

## Reading a run

Exit zero means every selected case met its policy. A nonzero exit includes empty or conflicting selections, missing inputs, altered references, process failures, timeouts, malformed output, unexpected scientific differences and missed convergence criteria. The per-process timeout defaults to 90 seconds. Logs, isolated options and reports are under the numbered directory for each attempt. Testatron continues after a case failure.

* `summary.json` records executable and kernel SHA256, platform, policy, case IDs, timings, selected solver outcomes, residuals, mass, closure maxima and repeat statistics. `test_results.csv` is the flat view. `failed_tests.csv` supports reruns.
* `passed` means the case met its checks without a historical exception. `known_difference` is restricted to NASA replays that reproduced an explicitly recorded Community difference or infeasibility. Check `feasible` separately. Never use a known infeasible point as evidence of solver convergence.
* `nasa.csv` identifies historical differences. `regression.csv` identifies unexpected changes against the pinned expectations. Both give the field path, expected and actual values, and absolute window. Read `emtg.log` for engine errors. Use `--strict-nasa` for historical compatibility work. That audit is expected to return nonzero today.

For a change to physics, numerics or optimization, attach the before and after summaries to the PR. Report any failed or changed cases, selected termination reasons, worst residuals, iteration counts, mass, closure and timing. Reproduce with the same binaries' build settings, test data and hardware. A newly fixed difference also triggers review. Change only its specific expectation, document the independent evidence and rerun the full sweep. Do not overwrite the NASA files. Use `--update_truths -c PATH` or `--update_truths -f FOLDER` to stage candidate reports for review. The command requires an explicit selection and leaves source inputs, truth files and unrelated files untouched.

## Mission acceptance

All three use one Sun-centered ICRF journey. The checks independently read event rows, boundary states, decision variables, constraints, objective, propellant and the selected native [solver result](../../src/Core/SolverResult.cpp). Both scaled constraint and bound residuals must meet the table. The reported vectors must also respect their printed intervals. The optimizer cases require IPOPT code 0, an accepted selected solver attempt and the specified mode. A retained seed, acceptable-level termination, exhausted budget or a different successful attempt cannot qualify. The requested optimality tolerance cannot exceed 0.002.

| Public input | Mode | Feasibility | Max iterations | Minimum final mass | Max position / velocity error |
| --- | --- | ---: | ---: | ---: | --- |
| [Circular coast](../../testatron/tests/mission_tests/circular_coast.emtgopt) | Trial evaluation | 1e-9 | — | 500 kg | 0.03 km / 2e-8 km/s |
| [Venus flyby](../../testatron/tests/mission_tests/venus_flyby.emtgopt) | FeasiblePoint | 1e-9 | 80 | 190 kg | 10 km / 2e-6 km/s |
| [Mars rendezvous](../../testatron/tests/mission_tests/mars_rendezvous.emtgopt) | Optimize | 1e-8 | 200 | 2525 kg | 30 km / 5e-6 km/s |

The coast comes from the analytic [exact coast fixture](../../tests/fixtures/exact_coast.emtgopt). The quarter-period, rotation, velocity and constant mass are checked at every printed epoch. The flyby seed comes from NASA's `EVM_MGAnDSMs_flybyDeparture_distance_from_Earth` solution with a fixed 525.2 kg launch mass. Its feasibility solve makes no optimality claim. The rendezvous is a warm start derived from `MGALT_EMintercept`, with zero arrival excess velocity, Atlas V 401 launch, 0.25 N constant thrust, 3000 s Isp and 20 bounded impulses. It must maximize final mass on the 990–1000 day transfer family.

[Independent propagation](../../testatron/mission_checks.py) starts from direct SPICE body states and the departure impulse. SciPy DOP853 integrates two-body motion between events without resetting at match points. The Venus check applies four chemical burns using the rocket equation, checks incoming and outgoing excess speed and the hyperbolic turn angle, then uses the reported outgoing direction. The Mars check recomputes launch mass from the performance polynomial, applies each control to the pre-impulse mass and integrates propellant consumption. It checks both position and velocity at Mars. Boundary states use the same pinned kernels through SpiceyPy. These are independent dynamics and accounting checks, with shared ephemeris data. They cover the named transcriptions and force assumptions only.

Windows allow printed state and epoch rounding, accumulation over many steps and scaled match tolerances. Mass closure is 0.0001 kg for the coast and 0.002 kg for propagated arcs. Total propellant must balance within 0.001 kg. The objective must agree with both F[0] and the interpreted physical quantity. Inspect all limits in [mission_checks.py](../../testatron/mission_checks.py).

## NASA replay and known issues

The archive has 84 trial evaluations, 7 MBH runs and 46 direct NLP cases. Optimization paths and initial guesses can differ. Testatron copies the archived decision vector into every trial block, selects evaluation mode in a generated file, and compares the resulting X values and descriptions. This measures transcription and reporting continuity. The live mission lane measures IPOPT convergence. To exercise original solver modes with a compatible installation, use `--legacy -f solver_options --emtg_solver SNOPT` with local mission kernels and hardware. Legacy runs honor `EMTG_TEST_UNIVERSE`, then local Testatron kernels, then the bounded fixture. The legacy absolute default is 1e-10. Solver overrides and custom ignores apply only to that lane.

[Comparatron](../../testatron/comparatron.py) compares journey boundaries, frames, event order and type, TDB epochs, states, masses, maneuvers, propulsion columns, decision and constraint vectors, bounds, descriptions, delta-v and objective. Gregorian labels are redundant. The historical absolute windows include 10 km for position, 2e-6 km/s for velocity, 2e-8 day for JD, 0.002 kg for event mass and 1e-6 for F. A relative allowance of 1e-11 covers printed precision. The [case ledger](../../tests/fixtures/testatron/references.json) pins normalized input and truth hashes, feasibility, residuals and individual outlying fields from Community `13447ff9`. A replacement value is checked with a tighter window. A null marks an absent field and fails if it reappears. There are no blanket expected failures.

On the reference Windows build, 72 replays were feasible and 65 infeasible. Seven met all historical windows, 100 more matched apart from decision bounds, and 30 had additional differences. These counts overlap the feasibility classification. The following findings need attention when changing the engine or recovering data.

| Finding | Treatment and remaining investigation |
| --- | --- |
| Omitted vehicle and thruster defaults | The Falcon 9 RTLS default produced negative mass for some archived high-energy launches. Atlas V 401 reproduces the historical launch masses in the affected inputs. The two library-based power/propulsion cases use NSTAR. Generated files make these choices explicit. Check extrapolation outside vehicle performance curves separately. |
| Launch declination | 118 cases have narrower hardware bounds. 49 of the 100 cases with only decision-bound changes are infeasible. Preserve the [physical limits](testing.md#launch-declination-limits) and reoptimize before using these as modern solutions. |
| Five missing spacecraft inputs | The absent `snapier_multistage` and `spacecraft_LT_multiStage_spacecraftFile` use the public two-stage model. `spacecraft_LT_spacecraftFile` uses the public single stage. These substitutions exercise the paths but cannot certify the missing hardware. Recover the original libraries, especially for EME staging and power. |
| Obsolete engine and model differences | The chemical-only `EarthMars_Depart2-2_Arrive2-2` requests unsupported engine 23. Its generated options use 0 with no electric burns. Investigate the three engine-6 conjunction cases, the `ExampleRocket` mass in `CoastPhase_EMintercept`, and the opposite objective signs in MGALT obj18/19 against current objective definitions. |
| Large closure discrepancies | Cartesian, incoming B-plane and spherical AZ/FPA periapse cases have scaled violations around 2588. The historical backward coast repeats the periapse state while current propagation moves it. Independently verify both trajectories before changing the model. Also investigate `park_to_SOI_FBLT` (about 3.04) and the staged EME cases (about 0.75). |
| Kernel and model vintage | Jupiter and small-body states, some power fields, state representation metadata and gravitational parameters differ. Two small-body cases slightly exceed 1e-5. Compare source SPKs, body aliases, constants and interpolation windows before assigning a cause. |

Two historical warnings remain outside this initial suite. The user guide describes [adapter mass at the C3 upper bound](../0_Users/emtg_user_guide/config_files/s-launch_vehicle.tex) and [the last impulse in a forward ephemeris](../0_Users/emtg_user_guide/options/s-output.tex). The three independent missions do not reproduce either boundary condition. Test those outputs explicitly before relying on them.

## Performance and CI

```powershell
python testatron/testatron.py -e $exe -m --repeat 10 --output _local/bench1
python testatron/testatron.py -e $exe -m --repeat 10 --baseline _local/bench1/summary.json --output _local/bench2
$env:TESTATRON_RESULTS = "_local/bench2"
python -m pytest tests/test_scientific_regression.py
```

The [starting benchmark](../benchmarks/testatron_windows.json) used the Windows release build, IPOPT 3.14.11 and MUMPS 5.8.2. All ten repeats of each case passed. Median executable wall times were 24 ms for the coast, 97 ms for Venus and 276 ms for Mars. The two solves took 10 and 33 iterations. Wall time includes process startup and excludes Python validation. Compare median ratios on the same host. CI enforces convergence, iteration ceilings and timeouts. Small wall-time differences are diagnostic.

The [IPOPT workflow](../../.github/workflows/ipopt-tests.yml) runs all 140 cases on Windows PR builds. Linux repeats the three missions and tests rejection of deliberately corrupted evidence. The [release workflow](../../.github/workflows/release.yml) repeats the Windows sweep. Results, differences and native logs are uploaded even on failures. Reproduction and source hashes for the supplementary SPK are in the [fixture notes](../../tests/fixtures/testatron/README.md).

## Merge checks

The GitHub ruleset **EMTG scientific regression** targets `master` and requires two GitHub Actions checks. Keep the job names in sync with the ruleset if renaming either job.

* **Windows IPOPT bounded qualification** runs all three missions and 137 replays once.
* **Linux IPOPT-only build and analytic regression** runs three repetitions per mission, corruption tests and native regressions.

Each job uses [verify_ci.py](../../testatron/verify_ci.py) to check the exact case and repetition list against the saved summary. Missing runs, duplicates and missing closure evidence fail the job. The Windows release uses the same coverage check. The checks reuse the existing builds and do not impose a wall-time benchmark threshold. For an intentional change, review the field differences and include the scientific rationale and supporting results in the PR before updating any pinned expectations.
