"""Check both IPOPT dual tolerances and solver-only bound removal on a real FBLT."""
from pathlib import Path
import csv
import re
import sys
import tempfile

from check_ipopt_feasible_start import ROOT, run
from prepare_test_ephemeris import prepare


def asteroid(universe):
    models = ROOT / 'testatron' / 'HardwareModels'
    source = ROOT / 'testatron/tests/integration_asteroid_missions/A20136163_AEPS_IPOPT_FBLT.emtgopt'
    text = source.read_text(encoding='utf8')
    for old, new in (
            ('HardwarePath ../../HardwareModels', f'HardwarePath {models.as_posix()}'),
            ('universe_folder ../../universe', f'universe_folder {universe.as_posix()}'),
            ('generate_forward_integrated_ephemeris 1', 'generate_forward_integrated_ephemeris 0'),
            ('integration_time_step_size 86400', 'integration_time_step_size 604800'),
            ('perturb_thirdbody 1', 'perturb_thirdbody 0'), ('quiet_NLP 1', 'quiet_NLP 0')):
        if text.count(old) != 1:
            raise AssertionError(old)
        text = text.replace(old, new)
    return 'enable_NLP_chaperone 0\n' + text


def check(executable, root):
    prepare(root / 'u')
    case = asteroid(root / 'u')
    for name, extra, retain_bounds in [('unused', '', False), ('attitude', 'trackACS 1\nACS_kg_per_day 0.1\n', True),
                                  ('maneuver', 'TCM_post_launch 0.02\n', True),
                                  ('feasibility', 'NLP_solver_mode 0\n', True)]:
        directory = root / name
        log = run(executable, directory, extra + case, 'max_iter 0\nprint_user_options yes\n')
        dual_limits = ('dual_inf_tol', 'acceptable_dual_inf_tol') if name != 'feasibility' else ()
        for key in dual_limits:
            value = re.search(rf'^\s*{key}\s*=\s*(\S+)', log, re.M)
            if not value or float(value[1]) != 1e-5:
                raise AssertionError(log)
        with (directory / 'XFfile.csv').open(encoding='utf8') as stream:
            rows = list(csv.reader(stream))
        tank, = [r for r in rows if len(r) == 6 and r[1].endswith(': virtual chemical fuel')]
        balance, = [r for r in rows if len(r) == 5 and r[1].endswith('match point virtual chemical fuel')]
        # The physical mission always has the original box and exact equation.
        if ([float(tank[i]) for i in (2, 3)] != [0, 2500] or
                [float(balance[i]) for i in (2, 3)] != [0, 0]):
            raise AssertionError((tank, balance))
        # Only the IPOPT Optimize box disappears, never the equation.
        for pattern, count in [(r'Total number of variables\.+', 129),
                               (r'variables with lower and upper bounds', 129 if retain_bounds else 128),
                               (r'Total number of equality constraints\.+', 9)]:
            if not re.search(pattern + rf':\s+{count}\b', log):
                raise AssertionError((name, pattern, log))

    # A nonzero tank seed must still be driven to zero by the equality.
    shifted, count = re.subn(r'(: virtual chemical fuel,).*', r'\g<1>100.0', case)
    if count != 1:
        raise AssertionError('missing virtual tank')
    directory = root / 'shifted'
    log = run(executable, directory, shifted, 'max_iter 5\n')
    report, = directory.glob('*.emtg')
    vector = re.search(r'^Decision Vector:,(.+)', report.read_text(encoding='utf8'), re.M)
    if not vector or not (abs(float(vector[1].split(',')[int(tank[0])])) < 2.5e-5):
        raise AssertionError(log)
    if 'EXIT: Maximum Number of Iterations Exceeded' not in log:
        raise AssertionError(log)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-dual-') as directory:
        check(Path(sys.argv[1]).resolve(), Path(directory))
