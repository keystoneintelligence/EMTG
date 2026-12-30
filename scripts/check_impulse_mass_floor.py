"""Check bounded impulse Jacobians on both sides of the one-gram mass floor."""
import csv
import math
from pathlib import Path
import re
import sys
import tempfile

from benchmark_low_thrust import case_options
from check_ipopt_feasible_start import run
from prepare_test_ephemeris import prepare


def replace_input(text, label, value):
    pattern = rf'({re.escape(label)}\s*,).*'
    result, count = re.subn(pattern, lambda match: match[1] + str(value), text)
    if count != 1:
        raise AssertionError(label)
    return result


def mgalt(universe, launch, arrival):
    # One impulse per half isolates the pre- and post-burn masses.
    text = case_options('mars-mgalt-mass', universe)
    text = replace_input(text, 'initial mass multiplier', launch)
    text = replace_input(text, 'event left state mass', arrival)
    text = 'num_timesteps 2\n' + text[:text.index('p0MGALT: step 0 u_x')]
    for step, control in enumerate(((0.4, 0.2, -0.1), (1e-6, 0., 0.))):
        for axis, value in zip('xyz', control):
            text += f'p0MGALT: step {step} u_{axis} ,{value}\n'
    return text + 'END_TRIALX\nEND_JOURNEY\n'


def read_partials(directory, log, prefix):
    with (directory / 'XFfile.csv').open(encoding='utf8') as stream:
        rows = list(csv.reader(stream))
    pattern = r'jac_g\s*\[\s*(\d+),\s*(\d+)\]\s*=\s*(\S+)\s*v?\s*~\s*(\S+)'
    jac = {(int(i) + 1, int(j)): (float(a), float(fd))
           for i, j, a, fd in re.findall(pattern, log)}

    def partial(row, column, tolerance=2e-4):
        i, = [int(r[0]) for r in rows if len(r) == 5 and r[1].endswith(prefix + row)]
        j, = [int(r[0]) for r in rows if len(r) == 6 and r[1].endswith(column)]
        analytic, numerical = jac[i, j]
        if not math.isclose(analytic, numerical, rel_tol=tolerance, abs_tol=2e-6):
            raise AssertionError((directory, row, column, analytic, numerical))
        return analytic

    return partial


def check_hyperbolic_coast(exe, root, universe):
    # The low launch mass drives the second impulse to a very fast
    # hyperbola. The old solver silently returned a stationary coast.
    text = replace_input(case_options('mars-mgalt-mass', universe), 'initial mass multiplier', .005)
    directory = root / 'hyperbola'
    log = run(exe, directory, text, 'max_iter 0\npoint_perturbation_radius 0\n'
              'derivative_test first-order\nderivative_test_print_all yes\n'
              'derivative_test_perturbation 1e-7\nbound_push 1e-12\nbound_frac 1e-12\n')
    partial = read_partials(directory, log, 'MGALT: match point ')
    for row in ('x', 'y', 'z', 'xdot', 'ydot', 'zdot'):
        partial(row, 'phase flight time', 5e-6)


def check(exe, directory, text, prefix, mass, control, clamped):
    # Keep perturbations inside each branch. IPOPT's checker uses scaled X.
    log = run(exe, directory, text, 'max_iter 0\npoint_perturbation_radius 0\n'
              'derivative_test first-order\nderivative_test_print_all yes\n'
              'derivative_test_perturbation 1e-9\nbound_push 1e-12\nbound_frac 1e-12\n')
    partial = read_partials(directory, log, prefix)
    for column in (mass, control):
        if (partial('mass', column) == 0.) != clamped:
            raise AssertionError((directory, 'unexpected mass sensitivity', column))
        partial('xdot', column)
    partial('mass', 'phase flight time')
    if partial('virtual electric propellant', control) == 0.:
        raise AssertionError('Lost the tank sensitivity at the mass floor')


def main(exe, root):
    universe = root / 'u'
    prepare(universe)
    check_hyperbolic_coast(exe, root, universe)
    prefix = 'MGALT: match point '
    for name, launch, arrival, mass, control in (
        ('normal', .95, 1200, 'initial mass multiplier', 'step 0 u_x'),
        ('forward', .01, 1200, 'initial mass multiplier', 'step 0 u_x'),
        ('backward', .95, .0001, 'event left state mass', 'step 1 u_x'),
    ):
        check(exe, root / name, mgalt(universe, launch, arrival), prefix, mass, control, name != 'normal')
    psbi = replace_input(case_options('mars-psbi-mass', universe), 'PSBI_Step0: left state mass', 2.)
    check(exe, root / 'parallel', psbi, 'PSBI_Step1: left match point ',
          'PSBI_Step0: left state mass', 'PSBI_Step0: substep0 u_x', True)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-mass-') as temp:
        main(Path(sys.argv[1]).resolve(), Path(temp))
