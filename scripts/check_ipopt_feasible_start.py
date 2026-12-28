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
    (directory / 'case.emtgopt').write_text(options, encoding='utf8')
    if overrides:
        (directory / 'ipopt.opt').write_text(overrides, encoding='ascii')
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


def check(executable, root):
    prepare(root / 'u')
    options = (f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
               f'universe_folder {(root / "u").as_posix()}/\n'
               + (ROOT / 'tests/fixtures/feasible_earth_mars.emtgopt').read_text(encoding='utf8'))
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
