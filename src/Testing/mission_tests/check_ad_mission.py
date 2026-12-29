"""Compare EMTG's analytic and forward AD Jacobians at a fixed Earth–Mars trial."""

import csv
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))
from prepare_test_ephemeris import prepare


def check(executable, universe, name, source, high_fidelity):
    work = universe.parent / name
    reports = work / 'tests'
    reports.mkdir(parents=True)
    options = (ROOT / 'tests/fixtures/filament_earth_mars.emtgopt').read_text(encoding='utf8')
    # Evaluate the supplied trial once, with a launch direction inside the
    # vehicle limits. No optimization or feasibility assertion is intended.
    for key, value in [('run_inner_loop', 0), ('NLP_solver_mode', 1), ('objective_type', 2),
                       ('ephemeris_source', source), ('SPICE_high_fidelity_derivatives', high_fidelity),
                       ('p0MGAnDSMsEphemerisPeggedLaunchDirectInsertion: DEC of departure asymptote ,', 0.4)]:
        options, count = re.subn(rf'^({re.escape(key)}\s*)\S+$', rf'\g<1>{value}', options, flags=re.M)
        if count != 1:
            raise AssertionError(f'Expected one {key} in the Earth–Mars fixture')
    (work / 'case.emtgopt').write_text(
        f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
        f'universe_folder {universe.as_posix()}/\n'
        'earliestPossibleEpoch 53700\nlatestPossibleEpoch 56000\n' + options, encoding='utf8')
    result = subprocess.run([executable, 'case.emtgopt'], cwd=work, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30)
    if result.returncode or 'Completed loading SPICE kernels.' not in result.stdout or 'SPICE failed' in result.stdout:
        raise AssertionError(f'{name} exited with {result.returncode}\n{result.stdout}')

    # The fixture allows a 1000-day launch window starting at MJD 53701.
    # An uninitialized spline window used to clip the upper bound to zero
    # while still producing apparently correct derivatives at the trial.
    with (reports / 'Mission_XFout.csv').open(newline='') as stream:
        rows = csv.reader(stream)
        next(rows)
        epoch = next(rows)
    lower, upper, _, value = map(float, epoch[2:6])
    if ('event left state epoch' not in epoch[1] or not lower <= value <= upper
            or (lower, upper) != (53701 * 86400, 54701 * 86400)):
        raise AssertionError(f'{name} unexpected launch epoch bounds {epoch}')

    missing = (reports / 'Mission_MissingEntries.csv').read_text().splitlines()
    if len(missing) != 1:
        raise AssertionError(f'{name} missing Jacobian entries {missing}')
    # Match-point position/velocity versus launch epoch and flight time.
    required = {(i, j) for i in range(2, 8) for j in (0, 4)}
    with (reports / 'Mission_Gout.csv').open(newline='') as stream:
        rows = list(csv.reader(stream))[1:]
    errors = []
    for row in rows:
        ij = (int(row[1]), int(row[2]))
        # The report's unquoted free-text description may contain commas.
        analytic, automatic = map(float, row[-8:-6])
        if not (math.isfinite(analytic) and math.isfinite(automatic)
                and math.isclose(analytic, automatic, abs_tol=1e-9, rel_tol=1e-9)):
            raise AssertionError(f'{name} Jacobian {ij} analytic={analytic} AD={automatic}')
        if automatic != 0.0:
            required.discard(ij)
        errors.append(abs(analytic - automatic))
    if required or len(rows) < 96:
        raise AssertionError(f'{name} found {len(rows)} derivatives, missing time partials {required}')
    print(f'{name} checked {len(rows)} partials, largest absolute error {max(errors):.3g}')


if __name__ == '__main__':
    testbed = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as scratch:
        staged = Path(scratch) / 'u'
        prepare(staged)
        check(testbed, staged, 'spice', 1, 0)
        check(testbed, staged, 'spice-high', 1, 1)
        if sys.argv[2] == '1':
            check(testbed, staged, 'spline', 2, 1)
