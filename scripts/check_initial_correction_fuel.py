"""Verify the correction-burn mass transfer on public low-thrust missions."""
import csv
import math
from pathlib import Path
import re
import sys
import tempfile

from benchmark_low_thrust import case_options
from check_ipopt_feasible_start import run
from prepare_test_ephemeris import prepare


def check(exe, root, name, burn, acs=False):
    directory = root / (name + ('-burn' if burn else '-unused'))
    options = case_options(name + '-mass', root / 'u')
    if burn:
        options = 'TCM_post_launch 0.02\n' + options
    if acs:
        options = 'trackACS 1\nACS_kg_per_day 0.1\n' + options
    settings = ('max_iter 0\npoint_perturbation_radius 0\nderivative_test first-order\n'
                'derivative_test_print_all yes\nderivative_test_perturbation 1e-7\n'
                'bound_push 1e-12\nbound_frac 1e-12\n')
    log = run(exe, directory, options, settings)
    with (directory / 'XFfile.csv').open(encoding='utf8') as stream:
        data = [row for row in csv.reader(stream) if row and row[0].isdigit()]
    columns = {int(r[0]): r for r in data if len(r) == 6}
    rows = {int(r[0]) - 1: r for r in data if len(r) == 5}
    pattern = r'jac_g\s*\[\s*(\d+),\s*(\d+)\]\s*=\s*(\S+)\s*(v?)\s*~\s*(\S+)'
    jac = {(int(i), int(j)): (float(a), bool(present), float(fd))
           for i, j, a, present, fd in re.findall(pattern, log)}

    def partial(i, j, nonzero):
        analytic, present, numerical = jac[i, j]
        if (not math.isclose(analytic, numerical, rel_tol=2e-5, abs_tol=1e-7)
                or (nonzero and (not present or abs(analytic) < 1e-5))
                or (not nonzero and analytic != 0)):
            raise AssertionError((directory, rows[i], columns[j], jac[i, j]))

    speed, = [j for j, col in columns.items() if col[1].endswith('magnitude of outgoing velocity asymptote')]
    for suffix in ('mass', 'virtual chemical fuel'):
        i, = [k for k, r in rows.items() if r[1].startswith('j0p0') and r[1].endswith('match point ' + suffix)
              and ('_Step' not in r[1] or '_Step0:' in r[1])]
        partial(i, speed, burn or suffix == 'mass')

    if name == 'earth-return':
        # The next journey receives the previous arrival mass. Perturbing
        # another variable must not reuse the preceding evaluation's tank.
        i, = [k for k, r in rows.items() if r[1].startswith('j1p0')
              and r[1].endswith('match point virtual chemical fuel')]
        j, = [k for k, c in columns.items() if c[1].startswith('j0p0') and c[1].endswith('event left state mass')]
        partial(i, j, True)
        vx, = [k for k, c in columns.items() if c[1].startswith('j0p0') and c[1].endswith('V_infinity_x')]
        partial(i, vx, False)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-tcm-') as temp:
        root = Path(temp)
        prepare(root / 'u')
        exe = Path(sys.argv[1]).resolve()
        check(exe, root, 'mars-fblt', False)
        for mission in ('mars-fblt', 'mars-mgalt', 'mars-psbi', 'mars-psfb', 'earth-return'):
            check(exe, root, mission, True, acs=mission == 'mars-fblt')
