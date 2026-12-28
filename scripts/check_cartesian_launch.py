"""Check the Earth-Mars departure chart, physical bounds and solver derivatives."""
import csv
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from prepare_test_ephemeris import prepare


ROOT = Path(__file__).resolve().parents[1]
POLAR = ('magnitude of outgoing velocity asymptote', 'RA of departure asymptote',
         'DEC of departure asymptote')
XYZ = tuple('V_infinity_out_' + axis for axis in 'xyz')
DLA = math.radians(28.5)


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def launch(source, values, labels=POLAR):
    for label, target, value in zip(POLAR, labels, values):
        source, count = re.subn(label + ' ,.*', f'{target} ,{value:.17g}', source)
        require(count == 1, f'missing {label}')
    return source


def run(exe, directory, options, *, probe=False, evaluate=False):
    directory.mkdir()
    if probe:
        (directory / 'ipopt.opt').write_text(
            'derivative_test first-order\nderivative_test_print_all yes\npoint_perturbation_radius 0\n',
            encoding='ascii')
    if evaluate:
        options = options.replace('run_inner_loop 3', 'run_inner_loop 0')
    (directory / 'case.emtgopt').write_text(options, encoding='utf8')
    result = subprocess.run([exe, '--output-dir', directory, 'case.emtgopt'], cwd=directory,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors='replace', timeout=60)
    require(not result.returncode and 'SPICE failed' not in result.stdout, result.stdout)
    report, = directory.glob('*.emtg')
    rows = report.read_text(encoding='utf8').splitlines()

    def row(name):
        return next(line for line in rows if line.startswith(name + ',')).split(',')[1:]

    values = list(map(float, row('Constraint_Vector')))
    vector = list(map(float, row('Decision Vector:')))
    require(all(map(math.isfinite, values + vector)), 'non-finite solution')
    labels = [name.split(': ')[-1] for name in row('Xdescriptions')]
    return result.stdout, tuple(labels[1:4]), vector, values


def check_replay(exe, root, source):
    # Put the actual reported vector back into a trialX file. Verify that
    # objective, cone and trajectory rows all describe the same physical point.
    directory = root / 'angles-0'
    report, = directory.glob('*.emtg')
    lines = report.read_text(encoding='utf8').splitlines()

    def fields(name):
        return next(line for line in lines if line.startswith(name + ',')).split(',')[1:]

    trial = [f'{label[2:]} ,{x}' for label, x in zip(fields('Xdescriptions'), fields('Decision Vector:'))]
    require(len(trial) == 16, 'incomplete launch decision vector')
    replay = re.sub(r'BEGIN_TRIALX.*?END_TRIALX', 'BEGIN_TRIALX\n' + '\n'.join(trial) + '\nEND_TRIALX',
                    source, flags=re.S)
    _, labels, _, values = run(exe, root / 'restart', replay, evaluate=True)
    expected = list(map(float, fields('Constraint_Vector')))
    require(labels == XYZ and len(expected) == len(values) and
            all(math.isclose(x, y, abs_tol=1e-11) for x, y in zip(values, expected)),
            'cannot replay the exported Cartesian trajectory')


def derivatives(exe, root, source, tag, xyz):
    # The mission objective is -initial mass / 5000, including the launch
    # vehicle's polynomial in C3. Probe the full sparse solver callbacks.
    source = source.replace('objective_type 2', 'objective_type 3')
    options = launch(source, xyz, XYZ)
    log, labels, _, _ = run(exe, root / tag, options, probe=True)
    require(labels == XYZ, labels)
    gradient = {int(j): float(x) for j, x in re.findall(r'grad_f\[\s*(\d+)\]\s*=\s*(\S+)', log)}
    jacobian = {(int(i) + 1, int(j)): float(x) for i, j, x in
                re.findall(r'jac_g\s*\[\s*(\d+),\s*(\d+)\]\s*=\s*(\S+)', log)}
    with (root / tag / 'XFfile.csv').open(encoding='utf8') as stream:
        rows = list(csv.reader(stream))
    # Resolve the regularized cone at speeds below sqrt(epsilon) times
    # the launch speed limit. The other rows need a larger step.
    step = 1e-12 if tag == 'slow' else 1e-6
    for j in range(1, 4):
        scale = float(rows[j+1][-2])

        def sample(sign):
            point = list(xyz)
            point[j-1] += sign * step * scale
            return run(exe, root / f'{tag}-{j}-{sign}', launch(source, point, XYZ), evaluate=True)[3]

        # Centered differences avoid a first-order bias on the quadratic
        # speed, cone and mass terms at the zero vector.
        plus, minus = sample(1), sample(-1)
        require(len(plus) == len(minus) == 15, 'missing launch inequalities')
        for i, (p, m) in enumerate(zip(plus, minus)):
            if tag == 'slow' and i != 2:
                continue
            analytic = jacobian[i, j] if i else gradient[j]
            numeric = (p - m) / (2 * step)
            require(math.isclose(analytic, numeric, abs_tol=2e-6, rel_tol=1e-5),
                    f'{tag} F[{i}] X[{j}] analytic {analytic} centered {numeric}')
        require(any(abs(jacobian[i, j]) > 1e-4 for i in range(4, 10)), 'lost match-point sensitivity')
        expected = 2 * 89.5 * xyz[j-1] * scale / 5000
        require(math.isclose(gradient[j], expected, abs_tol=1e-12), 'launch mass gradient')
    print(f'{tag}  Cartesian centered differences passed')


def main(exe, root):
    prepare(root / 'u')
    source = (ROOT / 'tests/fixtures/filament_earth_mars.emtgopt').read_text(encoding='utf8')
    source = source.replace('NLP_solver_mode 2', 'NLP_solver_mode 1').replace('objective_type 1', 'objective_type 2')
    source = source.replace('virtual chemical fuel ,588.', 'virtual chemical fuel ,587.')
    source = source.replace('NLP_iteration_limit 500', 'NLP_iteration_limit 0')
    source = (f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
              f'universe_folder {(root / "u").as_posix()}/\nDLA_bounds -28.5 28.5\n' + source)

    derivatives(exe, root, source, 'origin', (0., 0., 0.))
    derivatives(exe, root, source, 'interior', (1.1, .7, .33))
    derivatives(exe, root, source, 'slow', (3e-10, -2e-10, 1e-10))

    # A bounded number of iterations isolates the coordinate invariance
    # without requiring a particular local solution across IPOPT versions.
    trajectories = []
    for k, (ra, dec) in enumerate(((0., 0.), (math.pi / 2, -.35), (math.pi, .35))):
        options = launch(source, (0., ra, dec)).replace('NLP_iteration_limit 0', 'NLP_iteration_limit 5')
        log, labels, _, _ = run(exe, root / f'angles-{k}', options)
        require(labels == XYZ, 'zero speed retained arbitrary angles')
        path = re.findall(r'^\s*(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+', log, re.M)
        require(len(path) >= 2, log)
        trajectories.append(path)
    require(trajectories.count(trajectories[0]) == 3, 'arbitrary angles changed optimizer path')

    check_replay(exe, root, source)

    # Legacy trialX remains a physical evaluation. The optimized chart must
    # preserve a tiny nonzero vector, including its direction.
    tiny = launch(source, (3.4e-10, 1.3, -.21))
    _, labels, initial, _ = run(exe, root / 'tiny', tiny)
    require(labels == XYZ, 'tiny launch remained singular')
    _, labels, _, polar = run(exe, root / 'polar', tiny, evaluate=True)
    require(labels == POLAR, 'legacy evaluation changed coordinates')
    v = 3.4e-10
    xyz = (v * math.cos(1.3) * math.cos(.21), v * math.sin(1.3) * math.cos(.21), -v * math.sin(.21))
    require(all(math.isclose(x, y, abs_tol=2e-15) for x, y in zip(initial[1:4], xyz)),
            'conversion discarded a small nonzero impulse')
    _, labels, _, cart = run(exe, root / 'replay', launch(source, xyz, XYZ), evaluate=True)
    require(labels == XYZ and len(cart) == len(polar) + 2 and
            all(math.isclose(x, y, abs_tol=1e-12) for x, y in zip(polar, cart[:1] + cart[3:])),
            'physical trajectory changed on Cartesian replay')

    # Test the actual nonlinear rows. Each bad component fits its box.
    for k, xyz in enumerate(((3., 1.5, 0.), (1., 0., 1.), (1., 0., -1.), (0., 0., 1e-9))):
        _, _, _, f = run(exe, root / f'outside-{k}', launch(source, xyz, XYZ), evaluate=True)
        c3 = sum(x*x for x in xyz)
        cone = (xyz[2]**2 - c3 * math.sin(DLA)**2) / (c3 + sys.float_info.epsilon * 10)
        require(math.isclose(f[1], c3 / 10 - 1, abs_tol=1e-12)
                and math.isclose(f[2], cone, abs_tol=1e-12)
                and f[1 if k == 0 else 2] > 1e-8, 'launch limits bypassed')

    # A fixed-mass departure has unrestricted direction and no vehicle cone.
    free = source.replace('Falcon_9_FT_(RTLS)', 'Fixed_Initial_Mass').replace('DLA_bounds -28.5 28.5', '')
    _, labels, _, f = run(exe, root / 'unrestricted', launch(free, (0., 0., 0.)))
    require(labels == XYZ and len(f) == 14, 'unexpected restriction on a full-sphere launch')

    for k, options in enumerate((
            launch(source, (1., .4, .3)),
            launch(source, (0., 1., -.1)).replace('objective_type 2', 'objective_type 25'),
            'RLA_bounds 0 90\n' + launch(source, (0., 1., -.1)),
            launch(source, (0., 1., -.1)).replace('DLA_bounds -28.5 28.5', 'DLA_bounds -10 20'))):
        _, labels, vector, _ = run(exe, root / f'legacy-{k}', options)
        require(labels == POLAR, 'unexpected conversion for scalar impulse or restricted direction')
        if k:
            midpoint = (math.pi / 4 if k == 2 else 0., math.radians(5) if k == 3 else 0.)
            require(all(math.isclose(x, y, abs_tol=1e-12) for x, y in zip(vector[2:4], midpoint)),
                    'undefined launch direction was not canonicalized')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-launch-') as temp:
        main(Path(sys.argv[1]).resolve(), Path(temp))
