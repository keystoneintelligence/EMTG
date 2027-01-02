# Propulator qualification and issue log

See the [user guide](../0_Users/propulator.md), [Python interface](../../PyEMTG/Propulator.py), [native driver](../../src/Propulator/PropulatorDriver.cpp) and [scientific regressions](../../tests/test_propulator.py).

## Support boundary

The supported standalone entry points are PropulatorDriver and PyEMTG.Propulator. They use the same C++ equations, force models, spacecraft stages and integrated propagator factory used by EMTG. The client launches one process per batch to isolate SPICE state and avoid a compiler-specific Python extension. This also allows the same script to use either release build. Supplying the correct reference frame, spacecraft configuration and kernel coverage remains the caller's responsibility.

The historical Boost.Python extension is optional. Its wrappers now check dimensions and return epoch in the JD units they accept. It is outside the release qualification matrix. Existing scripts using that extension should check whether they assumed the old output in seconds past MJD zero. The CSV column order and PEATSA row and return formats are unchanged.

## Run the checks

After configuring a release build, build both executables for the internal trajectory comparison. The standalone application itself requires no EMTGv9 process.

```powershell
cmake --build --preset windows-release --target EMTGv9 PropulatorDriver
ctest --preset windows-release -R EMTG.propulator --no-tests=error
$env:EMTG_PROPULATOR = (Resolve-Path _local/builds/windows-release/bin/PropulatorDriver.exe).Path
$env:PEATSA_PROPULATOR = $env:EMTG_PROPULATOR
python -m pytest tests/test_propulator.py tests/test_peatsa.py -k propulator -q
```

```bash
cmake --build --preset linux-release --target EMTGv9 PropulatorDriver
ctest --preset linux-release -R EMTG.propulator --no-tests=error
export EMTG_PROPULATOR="$PWD/_local/builds/linux-release/bin/PropulatorDriver"
export PEATSA_PROPULATOR="$EMTG_PROPULATOR"
python3 -m pytest tests/test_propulator.py tests/test_peatsa.py -k propulator -q
```

The numerical tests require NumPy and SciPy. Normal Python calls need only the standard library. Both IPOPT PR jobs run the Propulator tests with an explicit driver path. A missing configured binary fails the suite. With no environment variable, native tests skip for source-only development. For relocation checks set `EMTG_RELEASE_ROOT` to the extracted root containing bin, python and share and run `python -m pytest tests/test_packaged_runtime.py -q`. This checks the Python demo with site packages disabled and no executable or data environment overrides.

## Scientific acceptance

| Test | Reference and acceptance |
| --- | --- |
| Solar coast | Compare both directions with a circular two-body analytic solution. Require maximum scaled error below 1e-11. Check zero-duration state and identity matrix, zero control, zero duty and repeated rows. |
| EMTG coast | Integrate the two ends of the public circular coast to the native integrated match point. Require position error below 0.0001 km and velocity error below 1e-8 km/s per component. |
| Controlled flight | Run four equal FBLT controls in the native mission and compare the four step midpoints and match point. The 91.31422458-day endpoint comes from independent SciPy DOP853 propagation with point-mass solar gravity, 0.25 N, Isp 3000 s, 60% duty and control (0.2, 0.6, −0.3). Compare six sampled states against that independent solution within 0.0001 km, 1e-9 km/s and 1e-8 kg. The printed native event mass is rounded to four decimal places. |
| Physical STM | Perturb all seven coordinates by ±1e-5 of their characteristic scales and integrate without variational equations. Compare all 49 scaled entries with centered differences to 2e-8. The scales are initial orbital radius, circular speed and initial mass. Require the product of the reverse and forward matrices to differ from identity by less than 2e-10 after scaling. |
| Duty cycle | Exercise both fixed and adaptive integration with averaged and switched thrust. Check a separately propagated burn and coast and multiply the later matrix on the left. Require mass-flow error below 1e-9 kg. |
| Journeys and stages | Alternate Sun and Earth journeys with the checksum-verified test SPK. Check an Earth quarter orbit to 1e-6 km and 1e-10 km/s and reject unavailable epochs. Alternate two electric engines, verify coast ACS usage and reject stage exhaustion. |
| Error paths | Reject nonfinite input, bad column counts, fractional or out-of-range journeys, invalid control, mass, duty or step, aliased files, missing SPICE data, truncated matrices and invalid output epochs. An invalid later row must not replace previous output. |

On the development Windows x64 build the largest scaled finite-difference error for the four duty and integrator combinations was 2.72e-10. The reverse matrix product was within 3.6e-15 of identity. These measurements are for smooth test arcs. Recheck the derivatives when switching throttle tables, crossing force-model discontinuities or adding an event.

## Local qualification record

Both Windows x64 and Ubuntu 22.04 x86-64 passed all 15 Propulator tests, 28 selected native CLI and propagation CTests and three extracted-package tests. These were managed release-preset builds with the pinned dependency installation. The Windows executable imported only KERNEL32 and msvcrt. The Linux dependency audit passed. For the three example arcs, all 24 returned state values and all 588 augmented matrix entries matched numerically across the two extracted packages. Exact cross-platform identity is an observation for this example, not a general acceptance criterion.

The Windows Python suite with Testatron and package evidence passed 502 tests. Twelve optional desktop, NASA checkout and OuterLoop integration cases were skipped. Testatron checked all three public missions and 137 NASA replays. It recorded 10 passes, 130 known differences and zero unexpected failures. These are local results. The separate hosted runner configurations require their own CI results.

## Performance sample

For the example 600-second burn with 60-second fixed steps, one Windows x64 run took 13.7 ms for one state, 44.1 ms for 100 independent states in one batch, and 247.8 ms for 100 with matrices. These are medians of five timed Python calls after one warm-up, including native startup, CSV and validation. They are indicative measurements, not CI timing thresholds. The driver buffers formatted results until every row propagates successfully. Split very large matrix workloads into bounded batches.

## Findings and residual risks

* A backward split-duty arc previously applied negative thrust before coasting. It now reverses the forward schedule. The earlier matrix multiplication order was also reversed, and CSV matrices were rounded to six significant digits. Both are corrected.
* The former driver could silently reuse another row's step, accept partial numeric strings and leave partial results when a later request failed. Input validation and deferred publication cover those cases. As with any two separate files, an I/O failure during final publication can leave only one replacement. Use fresh output paths and check the exit status. The Python interface always uses private temporary files.
* The previous journey path did not reselect the active spacecraft for every integration and missed stage changes after arrival. A non-solar origin with a static ephemeris could also proceed without a valid heliocentric state. Those cases now select the requested hardware or fail explicitly.
* The supported derivative contract is the seven-state physical block at fixed duration. The other native slots are internal and do not certify event-time, throttle-switch or staging sensitivities. The model tracks virtual tanks within each arc. A batch does not model staging impulses, refueling or frame transformations between rows.
* Both paths multiplied the flight-time upper bound by 86400 twice when extending a truncated spline window. They now share a calculation in seconds. The Earth fixture checks native match-point agreement inside the requested interval and rejection beyond its padded limit. The internal coast phase also uses its own forward and backward step-length options. Set these explicitly when comparing with the driver.
* Linux uses the project's experimental release profile. Passing the checks on the managed Linux toolchain does not establish portability to other C libraries or processors.
