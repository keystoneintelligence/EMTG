"""Check the free-throttle inequality and IPOPT Jacobian on an AEPS transfer."""
import math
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
    case = asteroid(root / 'u').replace('num_timesteps 40', 'num_timesteps 20')
    radius = 1e-10
    join = math.sqrt(radius**2 - 1e-25)
    # Dyadic controls round-trip exactly through IPOPT's scaled [0, 1] box.
    controls = [(0., 0., 0.), (2**-36, -2**-35, 2**-34), (.3, -.4, 0.), (.6, .8, 0.),
                (.8, .8, 0.), (join, 0., 0.), (2**-28, 0., 0.)]
    for step, control in enumerate(controls):
        for axis, value in zip('xyz', control):
            case, count = re.subn(rf'(step {step} u_{axis},).*', rf'\g<1>{value}', case)
            if count != 1:
                raise AssertionError('Missing control')
    directory = root / 'probe'
    log = run(executable, directory, case, 'max_iter 0\nderivative_test first-order\n'
              'point_perturbation_radius 0\nderivative_test_print_all yes\n')
    jac = {(int(i), int(j)): float(x) for i, j, x in
           re.findall(r'jac_g\s*\[\s*(\d+),\s*(\d+)\]\s*=\s*(\S+)', log)}
    with (directory / 'XFfile.csv').open(encoding='utf8') as stream:
        rows = list(csv.reader(stream))
    for step, control in enumerate(controls):
        row, = [r for r in rows if len(r) == 5 and r[1].endswith(f'step {step} regularized control magnitude')]

        def limit(u):
            r2 = sum(v*v for v in u) + 1e-25
            if r2 >= radius**2:
                return math.sqrt(r2)
            q = r2 / radius**2
            return radius * (.375 + q * (.75 - .125 * q))

        if (float(row[2]) != 0 or float(row[3]) != 1 or
                not math.isclose(float(row[-1]), limit(control), abs_tol=3e-16)):
            raise AssertionError(row)
        original = math.sqrt(sum(v*v for v in control) + 1e-25)
        if abs(float(row[-1]) - original) > 1e-10:
            raise AssertionError('Smoothing exceeded its feasibility budget')
        for k, axis in enumerate('xyz'):
            col, = [int(r[0]) for r in rows if len(r) == 6 and r[1].endswith(f'step {step} u_{axis}')]
            plus, minus = list(control), list(control)
            h = 1e-14 if step in (0, 1, 5, 6) else 1e-8
            plus[k] += h
            minus[k] -= h
            numerical = (limit(plus) - limit(minus)) / (2 * h)
            analytic = jac[int(row[0]) - 1, col]
            if not math.isclose(numerical, analytic, abs_tol=3e-8, rel_tol=1e-6):
                raise AssertionError((step, axis, numerical, analytic))

    trial = root / 'trial'
    run(executable, trial, case.replace('run_inner_loop 3', 'run_inner_loop 0'))
    with (trial / 'XFfile.csv').open(encoding='utf8') as stream:
        ordinary = list(csv.reader(stream))
    if not any(r[1].endswith('step 2 control magnitude') and float(r[-1]) == .5 for r in ordinary if len(r) == 5):
        raise AssertionError('Physical trial magnitude changed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-control-') as directory:
        check(Path(sys.argv[1]).resolve(), Path(directory))
