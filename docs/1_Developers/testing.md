# EMTG Testing Commands

## Fast Python Checks

Run the pure Python regression harness and schema checks without launching EMTG:

```powershell
python -m pytest
```

The Python checks also enforce `testatron/test_inventory.json`, which is the source of truth for fast unit folders, slow integration folders, expected-no-truth cases, expected-failure cases, and solver/SPICE requirements.

GitHub installs these dependencies from `requirements-dev.txt`.

## Fast C++ Smoke Checks

Configure and run the registered portable CTest smoke targets with the Visual Studio compiler environment:

```powershell
cmd /c "call F:\Microsoft\vs_build_tools\Common7\Tools\VsDevCmd.bat -arch=x64 && cmake --preset ci-fast && cmake --build --preset ci-fast && ctest --preset ci-fast"
```

The `ci-fast` preset enables `EMTG_PORTABLE_TESTBED_ONLY`, which intentionally avoids `EMTG-Config.cmake`, CSPICE, SNOPT, IPOPT, GSL, and the full `EMTGv9` executable. It currently builds and runs `EMTG.adouble_tests` and `EMTG.missionoptions_testbed`.

GitHub also runs direct compile smoke jobs for `adouble` and `missionoptions` so parser-adjacent code gets checked before the broader CTest lane.

## Launch declination limits

For an ephemeris-pegged launch or a periapse launch the departure
declination must satisfy both `DLA_bounds` and the selected launch vehicle's
interval. Both input files use degrees. The trial vector and `XFfile.csv`
use radians. A common endpoint fixes the angle. Disjoint intervals stop
mission setup. `Fixed_Initial_Mass` and `Depart_With_Spacecraft_Thrusters`
use only the mission limits. Later direct insertions remain independent
of the original launch vehicle.

Older trajectories may now violate the hardware limits. Recheck them in
trial-vector mode before using them as seeds. Freezing decision variables
can only narrow their physical intervals. EMTG snaps values just outside
a bound within the scaled feasibility tolerance to that bound and rejects
larger violations on a frozen journey.

Run `ctest --preset ipopt-only -R launch_vehicle_declination -V` to check
the Falcon 9 RTLS limits on a SPICE Earth-Mars transfer, asymmetric vehicle
limits, invalid and frozen inputs, and the periapse B-plane angle. The
transfer starts near the lower vehicle limit at a nonzero departure speed.
The test removes the explicit mission restriction and checks the bounds
in the native report, then restarts IPOPT with a small initial bound push.

## Testatron scientific regression

From the repository root, run the three public missions first. See the
[Testatron and Comparatron guide](testatron.md) for NASA replay, independent
propagation, solver acceptance, benchmark comparison and known differences.

```powershell
$exe = "_local/builds/windows-release/bin/EMTGv9.exe"
python testatron/testatron.py -m -e $exe
python testatron/testatron.py --smoke -e $exe
python testatron/testatron.py --nasa -e $exe
```

## Automatic differentiation on Earth–Mars

With the IPOPT-only build dependencies and Python 3 available, use a separate build directory for the instrumented mission library.

```sh
cmake --preset ipopt-only -B _local/ad-tests -DRUN_MISSION_TESTBED=ON -DUSE_AD_INSTRUMENTATION=ON
cmake --build _local/ad-tests --target mission_testbed adouble_tests
ctest --test-dir _local/ad-tests -R '^EMTG[.](adouble_tests|mission_testbed)$' --output-on-failure
```

The default mission test stages the checksum-verified ephemeris and compares the analytic Jacobian with forward-mode automatic differentiation at a fixed Earth–Mars trial. It exercises both SPICE derivative settings and SplineEphem when enabled. The test checks the launch window as well as the launch epoch and flight time derivatives. It rejects missing Jacobian entries. It does not run the optimizer. Set `EMTG_TESTBED_DEFAULT_OPTIONS` to a custom options file to run the driver directly on a different mission.

## Full And Nightly

Use full sweeps only after the fast checks pass:

```powershell
cd testatron
python testatron.py -a -e path\to\EMTGv9.exe -p ..\PyEMTG
```

The IPOPT asteroid integration uses reviewed numerical acceptance envelopes rather than byte-identical truth output. Run it with `python testatron/run_asteroid_integration.py --emtg path/to/EMTGv9`.

The bounded electric-propulsion Atlas gate runs two baseline and two nearby
hardware cases through the real EMTG solver. Its current qualification scope,
evidence, and reproduction command are recorded in
[`atlas_electric_propulsion_qualification.md`](atlas_electric_propulsion_qualification.md).
GitHub can repeat the gate by manually dispatching `IPOPT Open-Source Solver`
with `run_aeps_atlas_qualification` enabled.
