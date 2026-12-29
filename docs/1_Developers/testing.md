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

## Testatron Unit Sweep

Run the fast executable smoke lane through EMTG and Comparatron:

```powershell
cd testatron
python testatron.py --smoke -e ..\bin\EMTGv9.exe -p ..\PyEMTG --emtg_quiet_nlp 1
```

Run the checked-in unit regression cases through EMTG and Comparatron:

```powershell
cd testatron
python testatron.py -u -e path\to\EMTGv9.exe -p ..\PyEMTG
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

## GitHub Testatron Smoke Asset Strategy

`testatron --smoke` should become a separate GitHub workflow after the EMTG executable and required runtime assets are reproducible in CI. Do not commit generated EMTG binaries, Testatron output, or large SPICE kernels directly to git.

Use this asset model:

1. Keep PR-required CI small and deterministic: Python checks, direct C++ smoke jobs, and `cmake --preset ci-fast`.
2. Add a separate `testatron-smoke` workflow triggered by `workflow_dispatch`, nightly schedule, and eventually pull requests after it is stable.
3. Build `EMTGv9` inside the workflow from a CI-specific CMake preset rather than uploading `bin/EMTGv9.exe`.
4. Publish a versioned GitHub Release asset named like `testatron-smoke-assets-v1.zip`.
5. Put only the minimum files needed by the 16 `SMOKE_TEST_CASES` in that archive: required `testatron/universe/ephemeris_files` kernels, required hardware model files, and any non-generated support files not already tracked.
6. Include a manifest file in the archive with filename, byte size, SHA256, source URL, and license/source notes for each external asset.
7. In the workflow, download the release asset, verify every SHA256 from the manifest, unpack it into `testatron/`, then run:

```bash
cd testatron
python testatron.py --smoke -e ../bin/EMTGv9 -p ../PyEMTG --emtg_quiet_nlp 1
```

Use GitHub cache only as an optimization after checksum verification. Treat the release archive and manifest as the source of truth, not the cache.

Keep the large outer-planet and asteroid kernels, IPOPT/SNOPT-dependent cases, and full `testatron -a` runs in nightly or manual workflows until runtime and flake rate are known. Those should not block ordinary PRs until they are consistently reliable.
