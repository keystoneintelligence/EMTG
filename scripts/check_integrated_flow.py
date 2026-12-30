"""Compare integrated mass-flow gradients with same-direction finite differences."""
import csv
import math
from pathlib import Path
import re
import sys
import tempfile

from benchmark_low_thrust import case_options
from check_ipopt_feasible_start import run
from prepare_test_ephemeris import prepare


def check(executable, root, phase):
    case = case_options(f'mars-{phase.lower()}-mass', root / 'u')
    prefix = f'j0p0{phase}'
    parallel = phase == 'PSFB'

    def control(step):
        return f'{prefix}_Step{step}: substep0' if parallel else f'{prefix}: step {step}'

    for step, x in enumerate(('1e-13', '0', '1e-6')):
        for axis in 'xyz':
            key = control(step)[2:] + ' u_' + axis
            case, count = re.subn(rf'^{key}\s*,.*$', f'{key} ,{x if axis == "x" else 0}', case, flags=re.M)
            if count != 1:
                raise AssertionError(key)
    directory = root / phase
    log = run(executable, directory, case,
              'max_iter 0\nderivative_test first-order\npoint_perturbation_radius 0\n'
              'derivative_test_print_all yes\nderivative_test_perturbation 1e-7\n'
              'bound_push 1e-12\nbound_frac 1e-12\n')
    with (directory / 'XFfile.csv').open(encoding='utf8') as stream:
        rows = [r for r in csv.reader(stream) if r and r[0].isdigit()]
    columns = {r[1]: (int(r[0]), float(r[-1])) for r in rows if len(r) == 6}
    constraints = {r[1]: int(r[0]) - 1 for r in rows if len(r) == 5}
    pattern = r'jac_g\s*\[\s*(\d+),\s*(\d+)\]\s*=\s*(\S+)\s*v\s*~\s*(\S+)'
    jac = {(int(i), int(j)): (float(a), float(fd)) for i, j, a, fd in re.findall(pattern, log)}
    for step in range(3):
        col, x = columns[control(step) + ' u_x']
        if step == 0 and not 0 < x < 2e-13:
            raise AssertionError((phase, step, x))
        boundary = f'{prefix}_Step{step + 1}: left' if parallel else f'{prefix}:'
        for state in ('mass', 'virtual electric propellant'):
            row = constraints[f'{boundary} match point {state}']
            a, fd = jac[row, col]
            # Along the positive x axis the physical norm is linear, even
            # below the smoothing scale used by the magnitude constraint.
            if step != 1:
                if abs(fd) < 1e-5 or not math.isclose(a, fd, rel_tol=5e-4, abs_tol=1e-7):
                    raise AssertionError((phase, step, state, a, fd))
            # At exact coast only the downstream trajectory response remains.
            # PSFB's next match point is local to this single coasting arc.
            elif x != 0 or not math.isfinite(a) or (parallel and a != 0):
                raise AssertionError((phase, step, state, x, a))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-flow-') as temp:
        root = Path(temp)
        prepare(root / 'u')
        for phase in ('FBLT', 'PSFB'):
            check(Path(sys.argv[1]).resolve(), root, phase)
