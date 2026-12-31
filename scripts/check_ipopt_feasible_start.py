"""Inspect IPOPT iteration zero on a feasible, nearly bound-active Mars transfer."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from prepare_test_ephemeris import prepare


ROOT = Path(__file__).resolve().parents[1]


def run(executable, directory, options, overrides=''):
    directory.mkdir()
    if overrides:
        options = 'IPOPT_options_file ipopt.opt\n' + options
        (directory / 'ipopt.opt').write_text(overrides, encoding='ascii')
    (directory / 'case.emtgopt').write_text(options, encoding='utf8')
    result = subprocess.run([executable, '--output-dir', directory, 'case.emtgopt'],
                            cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors='replace', timeout=90)
    if result.returncode or 'Completed loading SPICE kernels' not in result.stdout:
        raise AssertionError(result.stdout)
    return result.stdout


def initial_violation(log):
    # Read IPOPT's unscaled primal residual before any recovery or selection.
    match = re.search(r'^ +0 +\S+ +(\S+)', log, re.M)
    if not match:
        raise AssertionError(log)
    return float(match[1])


def check_equations(executable, root, options):
    # Nine match rows and the burn sum are equations. Even an interval
    # narrower than the feasibility tolerance is still an interval.
    tight = options.replace('total_flight_time_bounds 0 1000',
                            'total_flight_time_bounds 999.999999 1000')
    unmatched = options.replace('virtual chemical fuel ,321.', 'virtual chemical fuel ,322.')
    for name, case, override, expected in (
            ('matched', tight, '', 1e-8),
            ('unmatched', unmatched, '', 1.0),
            ('override', options, 'bound_mult_init_val 0.125\n', 0.125)):
        log = run(executable, root / name, case, 'print_user_options yes\nmax_iter 0\n' + override)
        for kind, count in [('equality', 10), ('inequality', 2)]:
            if not re.search(rf'Total number of {kind} constraints\.+:\s+{count}\b', log):
                raise AssertionError(log)
        multiplier = re.search(r'bound_mult_init_val\s*=\s*(\S+)', log)
        if not multiplier or float(multiplier[1]) != expected:
            raise AssertionError(log)
    xf = (root / 'matched' / 'XFfile.csv').read_text(encoding='utf8')
    if ',Mission flight time bounds,0.999999999,1,' not in xf:
        raise AssertionError(xf)


def check(executable, root):
    prepare(root / 'u')
    options = (f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
               f'universe_folder {(root / "u").as_posix()}/\n'
               + (ROOT / 'tests/fixtures/feasible_earth_mars.emtgopt').read_text(encoding='utf8'))
    check_equations(executable, root, options)
    seed = root / 'seed'
    run(executable, seed, options.replace('run_inner_loop 3', 'run_inner_loop 0'))
    report = (seed / 'FeasibleMars.emtg').read_text(encoding='utf8')
    if not abs(float(re.search(r'^with violation (\S+)', report, re.M)[1])) <= 1e-8:
        raise AssertionError('The starting transfer must already be feasible')

    # A control also verifies that explicit ipopt.opt settings take precedence.
    original = run(executable, root / 'control', options,
                   'bound_push 0.01\nbound_frac 0.01\nmax_iter 0\n')
    solve = run(executable, root / 'solve', options)
    old, new = initial_violation(original), initial_violation(solve)
    print(f'Initial primal violation with 1% push {old:g}, with feasible-start policy {new:g}')
    if not (old > 0.1 and 0 <= new < 1e-4):
        raise AssertionError('Unexpected initial displacement of the feasible trajectory')
    if 'EXIT: Optimal Solution Found.' not in solve or 'Decision vector is feasible' not in solve:
        raise AssertionError(solve)
    # Inspect the actual IPOPT endpoint even when EMTG retains a better input.
    objective = float(re.search(r'^Objective\.+:\s+\S+\s+(\S+)', solve, re.M)[1])
    violation = float(re.search(r'^Constraint violation\.+:\s+\S+\s+(\S+)', solve, re.M)[1])
    if not (941.70 < -5000 * objective <= 1772.5 and 0 <= violation <= 1e-8):
        raise AssertionError(solve)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-start-') as temp:
        check(Path(sys.argv[1]).resolve(), Path(temp))
