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
LIMIT = math.sqrt(10.0)  # Falcon 9 RTLS C3 bound in km^2/s^2


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def launch(source, values, labels=POLAR):
    for label, target, value in zip(POLAR, labels, values):
        source, count = re.subn(label + ' ,.*', f'{target} ,{value:.17g}', source)
        require(count == 1, f'missing {label}')
    if labels == XYZ and len(values) == 4:
        # Supply speed independently, including off the linkage surface.
        source, count = re.subn(r'^(.+: )V_infinity_out_z ,.*$',
                                rf'\g<0>\n\g<1>V_infinity_out_speed ,{values[3]:.17g}',
                                source, flags=re.M)
        require(count == 1, 'missing Cartesian launch')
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


def check_replay(exe, root, source, case, variables):
    # Put the actual reported vector back into a trialX file. Verify that
    # objective, cone and trajectory rows all describe the same physical point.
    directory = root / case
    report, = directory.glob('*.emtg')
    lines = report.read_text(encoding='utf8').splitlines()

    def fields(name):
        return next(line for line in lines if line.startswith(name + ',')).split(',')[1:]

    trial = [f'{label[2:]} ,{x}' for label, x in zip(fields('Xdescriptions'), fields('Decision Vector:'))]
    require(len(trial) == variables, 'incomplete launch decision vector')
    replay = re.sub(r'BEGIN_TRIALX.*?END_TRIALX', 'BEGIN_TRIALX\n' + '\n'.join(trial) + '\nEND_TRIALX',
                    source, flags=re.S)
    _, labels, _, values = run(exe, root / f'restart-{case}', replay, evaluate=True)
    expected = list(map(float, fields('Constraint_Vector')))
    require(labels == XYZ and len(expected) == len(values) and
            all(math.isclose(x, y, abs_tol=1e-11) for x, y in zip(values, expected)),
            'cannot replay the exported Cartesian trajectory')


def solver_derivatives(log):
    gradient = {int(j): float(x) for j, x in re.findall(r'grad_f\[\s*(\d+)\]\s*=\s*(\S+)', log)}
    jacobian = {(int(i) + 1, int(j)): float(x) for i, j, x in
                re.findall(r'jac_g\s*\[\s*(\d+),\s*(\d+)\]\s*=\s*(\S+)', log)}
    return gradient, jacobian


def derivatives(exe, root, source, tag, point, objective=3, launch_rows=2):
    # Probe full sparse solver callbacks, including the scalar speed column
    # when the objective requires an independent impulse magnitude.
    source = source.replace('objective_type 2', f'objective_type {objective}')
    options = launch(source, point, XYZ)
    log, labels, vector, values = run(exe, root / tag, options, probe=True)
    require(labels == XYZ, labels)
    gradient, jacobian = solver_derivatives(log)
    if tag == 'slow-sector':
        # The derivative checker runs at the input, before the interior
        # push moves the auxiliary speed. Read input values at that point.
        _, _, vector, values = run(exe, root / (tag + '-input'), options, evaluate=True)
    with (root / tag / 'XFfile.csv').open(encoding='utf8') as stream:
        rows = list(csv.reader(stream))
    if len(point) == 4:
        speed = point[3]
        require(len(vector) == 17 and rows[5][1].endswith('V_infinity_out_speed')
                and float(rows[5][-4]) == 0.0 and math.isclose(float(rows[5][-3]), LIMIT)
                and math.isclose(float(rows[5][-2]), LIMIT)
                and math.isclose(vector[4], speed, abs_tol=1e-12), 'wrong speed bounds, scale or replay')
        link_row = rows[next(i for i, row in enumerate(rows) if row[0] == 'Findex') + 2]
        require(float(link_row[-3]) == float(link_row[-2]) == 0.0, 'speed linkage must be an equality')
        c3 = sum(x*x for x in point[:3])
        link = (c3 - speed**2) / (min(1., LIMIT) * math.sqrt(c3 + speed**2 + sys.float_info.epsilon**2 * 10))
        require((speed < 1e-8 or abs(link) > 1e-3) and math.isclose(values[1], link, abs_tol=1e-12), 'speed linkage')
        impulse = speed if objective == 25 else speed + math.hypot(*vector[-4:-1])
        require(math.isclose(values[0], impulse, abs_tol=1e-12), f'{tag} impulse cost in km/s')
    # Resolve the regularized cone at speeds below sqrt(epsilon) times
    # the launch speed limit. The other rows need a larger step.
    step = {'slow': 1e-12, 'slow-sector': 1e-14}.get(tag, 1e-6)
    for j in range(1, len(point) + 1):
        scale = float(rows[j+1][-2])

        def sample(sign):
            shifted = list(point)
            shifted[j-1] += sign * step * scale
            return run(exe, root / f'{tag}-{j}-{sign}', launch(source, shifted, XYZ), evaluate=True)[3]

        # Centered differences avoid a first-order bias on the quadratic
        # speed, cone and mass terms at the zero vector.
        plus, minus = sample(1), sample(-1)
        require(len(plus) == len(minus) == 13 + launch_rows, 'wrong launch row count')
        for i, (p, m) in enumerate(zip(plus, minus)):
            if (tag == 'slow' and i != 2) or (tag == 'slow-sector' and i not in (2, 3, 4)):
                continue
            analytic = jacobian[i, j] if i else gradient[j]
            numeric = (p - m) / (2 * step)
            require(math.isclose(analytic, numeric, abs_tol=2e-6, rel_tol=1e-5),
                    f'{tag} F[{i}] X[{j}] analytic {analytic} centered {numeric}')
        if j <= 3:
            first_match = launch_rows + 2
            require(any(abs(jacobian[i, j]) > 1e-4 for i in range(first_match, first_match + 6)),
                    'lost match-point sensitivity')
        # Initial mass uses the vehicle polynomial in C3. Objectives 0 and
        # 25 differentiate the impulse magnitude in km/s, once.
        if objective == 3:
            expected = 2 * 89.5 * point[j-1] * scale / 5000
        else:
            expected = LIMIT if j == 4 else 0.0
        require(math.isclose(gradient[j], expected, abs_tol=1e-12), f'{tag} objective gradient X[{j}]')
    print(f'{tag}  Cartesian centered differences passed')


def zero_paths(exe, root, source, tag, directions, variables):
    # A bounded number of iterations isolates the coordinate invariance
    # without requiring a particular local solution across IPOPT versions.
    trajectories = []
    for k, (ra, dec) in enumerate(directions):
        options = launch(source, (0., ra, dec)).replace('NLP_iteration_limit 0', 'NLP_iteration_limit 5')
        log, labels, _, _ = run(exe, root / f'{tag}-{k}', options)
        require(labels == XYZ, 'zero speed retained arbitrary angles')
        path = re.findall(r'^\s*(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+', log, re.M)
        require(len(path) >= 2, log)
        trajectories.append(path)
    require(trajectories.count(trajectories[0]) == len(directions), 'arbitrary angles changed optimizer path')

    check_replay(exe, root, source, f'{tag}-0', variables)


def out_of_sector_starts(exe, root, source):
    # This is the nonzero Earth-Mars stress-test vector, with a declination
    # outside the Falcon 9 range. Converting must not rotate or erase it.
    speed = 3.3951732372e-10
    angle = 0.7255965062392402
    sector = 'RLA_bounds 0 90\n' + source
    asym = source.replace('DLA_bounds -28.5 28.5', 'DLA_bounds -10 20')
    fixed = 'RLA_bounds 35 35\n' + source
    cases = [
        ('north-cone', source, 13.372331710677258, angle, 2),
        ('south-cone', source, 0., -angle, 2),
        ('azimuth', sector, math.pi, 0., 3),
        ('asymmetric', asym, .2, angle, 3),
        ('asymmetric-south', asym, .2, -angle, 2),
        ('fixed-angle', fixed, math.radians(125), 0., 3),
    ]
    for tag, options, ra, dec, constraint in cases:
        h = speed * math.cos(dec)
        xyz = (h * math.cos(ra), h * math.sin(ra), speed * math.sin(dec))
        seed = launch(options, (speed, ra, dec))
        _, labels, vector, f = run(exe, root / tag, seed)
        require(labels == XYZ, f'{tag} kept singular launch angles')
        require(all(math.isclose(v, a, abs_tol=2e-15) for v, a in zip(vector[1:4], xyz)),
                f'{tag} changed the physical launch vector')
        _, _, _, initial = run(exe, root / (tag + '-trial'), launch(options, xyz, XYZ), evaluate=True)
        require(abs(initial[constraint]) > 1e-8 and (tag == 'fixed-angle' or initial[constraint] > 0),
                f'{tag} hid the invalid direction')
        # Both runs must include the same iteration-zero interior push.
        # A plain trial evaluation would leave the flight time at its bound.
        _, _, _, replay = run(exe, root / (tag + '-xyz'), launch(options, xyz, XYZ))
        require(len(replay) == len(f) and all(math.isclose(x, y, abs_tol=5e-9)
                for x, y in zip(f, replay)), f'{tag} disagrees with explicit Cartesian replay')
        _, labels, _, _ = run(exe, root / (tag + '-legacy'), seed, evaluate=True)
        require(labels == POLAR, f'{tag} changed legacy trial evaluation')

    _, labels, _, _ = run(exe, root / 'outside-fast', launch(source, (1., 0., angle)))
    require(labels == POLAR, 'ordinary launch switched coordinates')


def restricted_launches(exe, root, source):
    # One point away from both the origin and the linkage surface exercises
    # all derivatives, including both DLA planes and both fixed RLA rows.
    asymmetric = source.replace('DLA_bounds -28.5 28.5', 'DLA_bounds -10 20')
    wrap = 'RLA_bounds 300 390\n' + asymmetric
    fixed = 'RLA_bounds 35 35\n' + source.replace('DLA_bounds -28.5 28.5', 'DLA_bounds 10 10')
    point = (1.1, .45, .33, 1.6)
    # Keep both sector partials well away from cancellation. An IPOPT
    # scale/unscale round trip can shift a tiny component by a few ulps of L.
    derivatives(exe, root, wrap, 'slow-sector', (3e-10, 2e-10, 1e-10, 4e-10),
                objective=25, launch_rows=4)
    derivatives(exe, root, wrap, 'impulse', point, objective=25, launch_rows=4)
    derivatives(exe, root, 'include_initial_impulse_in_cost 1\n' + fixed,
                'deltav', point, objective=0, launch_rows=4)
    zero_paths(exe, root, wrap.replace('objective_type 2', 'objective_type 25'), 'sector',
               ((math.radians(315), -.1), (math.radians(380), .3)), 17)

    def geometry(tag, options, ra, dec, violations, speed=False):
        # Send components alone. The auxiliary speed, if needed, must be
        # reconstructed during replay. Inspect actual row bounds so that
        # accidentally changing an equality to an inequality also fails.
        ra, dec = math.radians(ra), math.radians(dec)
        xyz = (math.cos(ra) * math.cos(dec), math.sin(ra) * math.cos(dec), math.sin(dec))
        _, labels, x, values = run(exe, root / tag, launch(options, xyz, XYZ), evaluate=True)
        require(labels == XYZ and len(x) == 16 + int(speed), f'{tag} wrong coordinates')
        if speed:
            require(math.isclose(x[4], 1.0) and abs(values[1]) < 1e-12, f'{tag} missing synthesized speed')
        with (root / tag / 'XFfile.csv').open(encoding='utf8') as stream:
            rows = iter(csv.reader(stream))
            next(row for row in rows if row[0] == 'Findex')
            functions = list(rows)
        bad = {i for i in range(1, len(values) - 12)
               if max(float(functions[i][-3]) - values[i], values[i] - float(functions[i][-2])) > 1e-8}
        require(bad == violations, f'{tag} wrong launch violations {bad}, expected {violations}')

    geometry('ra-narrow', 'RLA_bounds 0 90\n' + source, -30, 0, {3})
    geometry('ra-wide-in', 'RLA_bounds -90 180\n' + source, 165, 0, set())
    geometry('ra-wide-out', 'RLA_bounds -90 180\n' + source, 225, 0, {3})
    geometry('wrapped-in', wrap, 350, 5, set(), True)
    geometry('wrapped-out', wrap, 90, 5, {4}, True)
    geometry('below', asymmetric, 0, -15, {2}, True)
    geometry('above', asymmetric, 0, 25, {3}, True)
    geometry('fixed-in', fixed, 35, 10, set(), True)
    geometry('fixed-backward', fixed, 215, 10, {4}, True)
    geometry('fixed-off', fixed, 30, 5, {2, 3}, True)
    free = source.replace('Falcon_9_FT_(RTLS)', 'Fixed_Initial_Mass')
    geometry('north', free.replace('-28.5 28.5', '5 90'), 0, -10, {2}, True)
    geometry('south', free.replace('-28.5 28.5', '-90 -5'), 0, 10, {2}, True)
    # At a prescribed pole there is no right ascension. Check the three
    # independent equations and reject a tiny horizontal component even
    # when it has no resolvable effect on the speed.
    for pole in (90, -90):
        options = 'RLA_bounds 35 35\n' + free.replace('-28.5 28.5', f'{pole} {pole}')
        geometry(f'pole-{pole}', options, 0, pole, set(), True)
        trial = launch(options, (1e-6, 0., math.copysign(1., pole), 1.), XYZ)
        _, _, _, f = run(exe, root / f'off-pole-{pole}', trial, evaluate=True)
        require(len(f) == 16 and f[2] > 1e-8, 'horizontal component at fixed pole')

    # An auxiliary speed cannot understate an impulse by more than the
    # feasibility tolerance, even when both are close to zero.
    impulse = source.replace('objective_type 2', 'objective_type 25')
    replay = launch(impulse, (2e-8, 0., 0., 0.), XYZ)
    _, _, x, f = run(exe, root / 'understated-speed', replay, evaluate=True)
    require(x[4] == f[0] == 0. and f[1] > 1e-8, 'near-zero speed mismatch was hidden')

    # Isolate scalar costs without asymmetric declination or sector bounds.
    for objective in (25, 0):
        options = source.replace('objective_type 2', f'objective_type {objective}')
        if objective == 0:
            options = 'include_initial_impulse_in_cost 1\n' + options
        _, labels, x, _ = run(exe, root / f'cost-{objective}', launch(options, (0., .2, .1)))
        require(labels == XYZ and len(x) == 17, f'objective {objective} retained polar launch')


def biprop_launch(exe, root, source):
    # An on-board burn has an encoded mass and a separate multiplier. Check
    # both derivatives, as well as speed and the two virtual tank variables.
    source = source.replace('Falcon_9_FT_(RTLS)', 'Depart_With_Spacecraft_Thrusters')
    source = 'allow_initial_mass_to_vary 1\n' + source.replace('objective_type 2', 'objective_type 3')
    prefix = 'p0MGAnDSMsEphemerisPeggedLaunchDirectInsertion: '
    for tag, speed, mass in [('zero', 0., 2215.625), ('burn', 1.1, 4000.)]:
        alpha, delta, multiplier = .4, .3, .8
        # At zero the 1772.5 kg post-launch mass recovers the feasible transfer.
        final = mass * multiplier * math.exp(-1000 * speed / (320 * 9.80665))
        fuel = (mass * multiplier - final) / 1.925
        settings = {'event left state mass': mass, 'initial mass multiplier': multiplier,
                    'virtual chemical fuel': fuel, 'virtual chemical oxidizer': fuel * .925}
        polar = launch(source, (speed, alpha, delta))
        xyz = (speed * math.cos(alpha) * math.cos(delta), speed * math.sin(alpha) * math.cos(delta),
               speed * math.sin(delta))
        cart = launch(source, xyz, XYZ)

        def options(template, **changes):
            fields = {**settings, **changes}
            lines = ''.join(f'{prefix}{name} ,{value:.17g}\n' for name, value in fields.items())
            return template.replace('END_TRIALX', lines + 'END_TRIALX')

        directory = root / f'biprop-{tag}'
        directory.mkdir()
        _, _, _, reference = run(exe, directory / 'polar', options(polar), evaluate=True)
        if speed:
            # The legacy scalar chart must also differentiate encoded mass
            # and its multiplier independently on the same flight.
            log, _, _, _ = run(exe, directory / 'polar-probe', options(polar), probe=True)
            require('No errors detected by derivative checker' in log, log)
        settings['V_infinity_out_speed'] = speed
        _, _, _, actual = run(exe, directory / 'replay', options(cart), evaluate=True)
        # All physical rows after the launch constraints must agree, including
        # trajectory matching, fuel and oxidizer. Skip added coordinate rows.
        require(len(reference) == 15 and len(actual) > len(reference)
                and abs(actual[1]) < 1e-12
                and abs(actual[0] + final / 5000) < 1e-12
                and abs(reference[0] - actual[0]) < 1e-12
                and max(map(abs, reference[1:3])) < 1e-12
                and all(math.isclose(x, y, abs_tol=2e-11)
                        for x, y in zip(reference[1:], actual[-14:])), f'{tag} mass or propellant mismatch')

        # At zero, verify automatic conversion from the original input too.
        query = options(cart)
        if speed == 0.:
            require((directory / 'replay' / 'FilamentMars.emtg').is_file(),
                    'zero-speed transfer is no longer feasible')
            del settings['V_infinity_out_speed']
            query = options(polar)
        log, _, _, _ = run(exe, directory / 'probe', query, probe=True)
        require('Initial guess missing value' not in log, log)
        with (directory / 'probe/XFfile.csv').open(encoding='utf8') as stream:
            rows = list(csv.reader(stream))
        index = next(i for i, row in enumerate(rows) if row[0] == 'Findex')
        columns = {row[1].split(": ", 1)[1]: (int(row[0]), float(row[-2])) for row in rows[1:index]
                   if row[1].startswith('j0' + prefix)}
        require(set(XYZ).issubset(columns) and 'V_infinity_out_speed' in columns, 'missing biprop lift')
        if speed == 0.:
            continue

        # Compare the full cost and trajectory derivatives with physical
        # centered differences, varying speed independently of direction.
        gradient, jacobian = solver_derivatives(log)
    if tag == 'slow-sector':
        # The derivative checker runs at the input, before the interior
        # push moves the auxiliary speed. Read input values at that point.
        _, _, vector, values = run(exe, root / (tag + '-input'), options, evaluate=True)
        h = 1e-6
        for name, value in settings.items():
            j, scale = columns[name]
            plus, minus = (run(exe, directory / f'fd-{j}-{sign}',
                               options(cart, **{name: value + sign * h * scale}), evaluate=True)[3]
                           for sign in (1, -1))
            require(len(plus) == len(minus) == len(actual), name)
            for i, (p, m) in enumerate(zip(plus, minus)):
                analytic = jacobian[i, j] if i else gradient[j]
                fd = (p - m) / (2 * h)
                require(math.isclose(analytic, fd, abs_tol=2e-6, rel_tol=1e-5),
                        f'biprop F[{i}] {name} analytic {analytic} centered {fd}')
    print('Biprop launch, rocket equation and centered differences passed.')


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

    zero_paths(exe, root, source, 'angles', ((0., 0.), (math.pi / 2, -.35), (math.pi, .35)), 16)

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

    _, labels, _, _ = run(exe, root / 'legacy', launch(source, (1., .4, .3)))
    require(labels == POLAR, 'unexpected conversion of ordinary nonzero polar launch')
    out_of_sector_starts(exe, root, source)
    restricted_launches(exe, root, source)
    biprop_launch(exe, root, source)
    print('Launch bounds, zero-speed invariance and trajectory replay passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-launch-') as temp:
        main(Path(sys.argv[1]).resolve(), Path(temp))
