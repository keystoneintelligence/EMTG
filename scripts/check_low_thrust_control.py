"""Check low-thrust magnitude Jacobians with and without an engine command."""
import csv
import math
from pathlib import Path
import re
import shutil
import sys
import tempfile

from benchmark_low_thrust import case_options
from check_ipopt_feasible_start import ROOT, run
from prepare_test_ephemeris import prepare


def hardware(directory):
    directory.mkdir()
    shutil.copyfile(ROOT / 'testatron/HardwareModels/empty.ThrottleTable', directory / 'empty.ThrottleTable')
    for kind in ('launchvehicle', 'powersystems', 'propulsionsystem'):
        name = f'default.emtg_{kind}opt'
        shutil.copyfile(ROOT / 'testatron/HardwareModels' / name, directory / name)
    library = directory / 'default.emtg_propulsionsystemopt'
    # Fixed-efficiency variable specific impulse, with 1500 to 3500 s range.
    engine = 'TestVSI 2 none 0 1 0.525 2.6 0 3500 1500 0.62 0 1' + ' 0' * 14
    table = ROOT / 'testatron/HardwareModels/NEXT_TT11_NewFrontiers_EOL_1_3_2017.ThrottleTable'
    shutil.copyfile(table, directory / 'next.ThrottleTable')
    stepped = 'TestNEXT 9 ../hw/next.ThrottleTable 0 1 0.525 6.8 0 3500 1500 0.62 0 1' + ' 0' * 14
    text = library.read_text(encoding='utf8')
    library.write_text(text.replace('#EndHardwareBlock', engine + '\n' + stepped + '\n#EndHardwareBlock'), encoding='utf8')


def jacobian(log):
    # IPOPT marks structural Jacobian entries with "v" and prints a forward
    # finite difference after "~". Row numbers omit the objective.
    pattern = r'jac_g\s*\[\s*(\d+),\s*(\d+)\]\s*=\s*(\S+)\s*(v?)\s*~\s*(\S+)'
    return {(int(i), int(j)): (float(a), bool(v), float(fd))
            for i, j, a, v, fd in re.findall(pattern, log)}


def probe(executable, root, phase, vsi):
    source = ROOT / 'testatron/tests/transcription_tests/FBLT_EMintercept.emtgopt'
    case = source.read_text(encoding='utf8')
    case = case.replace('C:/emtg/testatron/universe/', (root / 'u').as_posix() + '/')
    case = case.replace('C:/emtg/testatron/HardwareModels/', (root / 'hw').as_posix() + '/')
    case = case.replace('C:/emtg/testatron/tests/transcription_tests', '.')
    case = case.replace('NLSII_April2017.emtg_launchvehicleopt', 'default.emtg_launchvehicleopt')
    case = ('NLP_solver_type 2\nNLP_solver_mode 1\nenable_NLP_chaperone 0\n'
            'ephemeris_source 1\nnum_timesteps 4\nLaunchVehicleKey Fixed_Initial_Mass\n' + case)
    if vsi:
        case = ('SpacecraftModelInput 0\nElectricPropulsionSystemKey TestVSI\n'
                'ChemicalPropulsionSystemKey DefaultChemicalPropulsionSystem\n'
                'PropulsionSystemsLibraryFile default.emtg_propulsionsystemopt\n'
                'PowerSystemsLibraryFile default.emtg_powersystemsopt\nPowerSystemKey 15kW_basic\n' + case)
    controls = [(0.3, -0.4, 0.), (0., 0., 0.), (-0.2, 0.3, 0.4), (0.6, 0., -0.8)]
    commands = [0.2, 0.4, 0.6, 0.8]
    case, _ = case.split('p0FBLT: step 0 u_x')
    for step, u in enumerate(controls):
        for axis, value in zip('xyz', u):
            case += f'p0FBLT: step {step} u_{axis} ,{value}\n'
        if vsi:
            case += f'p0FBLT: step {step} u_command ,{commands[step]}\n'
    case += 'END_TRIALX\nEND_JOURNEY\n'
    if phase == 'MGALT':
        case = case.replace('FBLT', 'MGALT').replace('phase_type 3', 'phase_type 2')
        case = case.replace('mission_type 3', 'mission_type 2')
    directory = root / (phase + ('-vsi' if vsi else '-standard'))
    log = run(executable, directory, case, 'max_iter 0\nderivative_test first-order\n'
              'point_perturbation_radius 0\nderivative_test_print_all yes\n')
    with (directory / 'XFfile.csv').open(encoding='utf8') as stream:
        rows = [r for r in csv.reader(stream) if r and r[0].isdigit()]
    columns = {r[1].split(': ')[-1]: int(r[0]) for r in rows if len(r) == 6}
    constraints = {r[1].split(': ')[-1]: (int(r[0]) - 1, float(r[-1]))
                   for r in rows if len(r) == 5}
    jac = jacobian(log)
    for step, u in enumerate(controls):
        row, magnitude = constraints[f'step {step} control magnitude']
        expected = math.sqrt(sum(x*x for x in u) + 1e-25)
        if not math.isclose(magnitude, expected, rel_tol=1e-9):
            raise AssertionError((directory, step, magnitude, expected))
        for axis, x in zip('xyz', u):
            col = columns[f'step {step} u_{axis}']
            analytic, present, fd = jac[row, col]
            if not present or not math.isclose(analytic, x / expected, abs_tol=1e-9):
                raise AssertionError((directory, step, axis, analytic, x / expected))
            # A forward step at the origin exceeds the norm's regularization scale.
            if any(u) and not math.isclose(analytic, fd, abs_tol=1e-6):
                raise AssertionError((directory, step, axis, analytic, fd))
        command = columns.get(f'step {step} u_command')
        if (command is not None) != vsi or (vsi and jac[row, command] != (0., False, 0.)):
            raise AssertionError((directory, step, command))

    # The unchecked fourth write can overwrite an unrelated sparse entry.
    row, _ = constraints['V_infinity_in magnitude']
    for axis in 'xyz':
        analytic, present, fd = jac[row, columns[f'V_infinity_{axis}']]
        if not present or not math.isclose(analytic, fd, rel_tol=1e-5, abs_tol=1e-6):
            raise AssertionError((directory, axis, analytic, fd))


def parallel_probe(executable, root, phase, *, explicit_duty=False, points=1, engine='TestVSI'):
    case = case_options(f'mars-{phase.lower()}-mass', root / 'u')
    settings = {
        'HardwarePath': (root / 'hw').as_posix() + '/',
        'SpacecraftModelInput': 0, 'LaunchVehicleKey': 'Fixed_Initial_Mass',
        'ElectricPropulsionSystemKey': engine, 'PowerSystemKey': '15kW_basic',
        'ChemicalPropulsionSystemKey': 'DefaultChemicalPropulsionSystem',
        'PropulsionSystemsLibraryFile': 'default.emtg_propulsionsystemopt',
        'PowerSystemsLibraryFile': 'default.emtg_powersystemsopt',
        'LaunchVehicleLibraryFile': 'default.emtg_launchvehicleopt',
    }
    if explicit_duty:
        settings.update(duty_cycle_type=1, engine_duty_cycle=0.8)
    for key, value in settings.items():
        case = re.sub(rf'^{key} .*\n', '', case, flags=re.M)
        case = f'{key} {value}\n' + case
    if points == 2:
        case = case.replace('BEGIN_JOURNEY', 'BEGIN_JOURNEY\nnum_interior_control_points 2')

    def add_commands(match):
        prefix, step = match.groups()
        xyz = match[0]
        if step in ('0', '1'):
            value = '0' if step == '0' else '1e-9'
            xyz = re.sub(r',.*', ',' + value, xyz)
        if points == 1:
            return xyz + prefix + 'u_command ,0.4\n'
        return (xyz + prefix + 'substep0 u_command ,0.4\n'
                + xyz.replace('substep0', 'substep1') + prefix + 'substep1 u_command ,0.65\n')

    case = re.sub(r'^(p0\w+_Step(\d+): )substep0 u_x.*\n.*\n.*\n', add_commands, case, flags=re.M)
    directory = root / f'{phase}-{points}-{explicit_duty}-{engine}'
    log = run(executable, directory, case, 'max_iter 0\nderivative_test first-order\n'
              'point_perturbation_radius 0\nderivative_test_print_all yes\n'
              'derivative_test_perturbation 1e-7\nbound_push 1e-12\nbound_frac 1e-12\n')
    with (directory / 'XFfile.csv').open(encoding='utf8') as stream:
        rows = [r for r in csv.reader(stream) if r and r[0].isdigit()]
    columns = {r[1]: int(r[0]) for r in rows if len(r) == 6}
    constraints = {r[1]: (int(r[0]) - 1, float(r[-1])) for r in rows if len(r) == 5}
    jac = jacobian(log)

    def check(row, column):
        a, present, fd = jac[constraints[row][0], columns[column]]
        if not present or not math.isclose(a, fd, rel_tol=1e-3, abs_tol=1e-6):
            raise AssertionError((directory, row, column, a, present, fd))
        return a

    # Exercise coast, tiny thrust, ordinary thrust and the separate last-step path.
    for step in range(20):
        prefix = f'j0p0{phase}_Step{step}: '
        boundary = (f'j0p0{phase}_Step{step + 1}: left' if step < 19 else prefix + 'right')
        for point in range(points):
            control = prefix + f'substep{point} '
            command = (prefix if points == 1 else control) + 'u_command'
            row, norm = constraints[prefix + f'substep {point} control magnitude']
            if jac[row, columns[command]] != (0., False, 0.):
                raise AssertionError((directory, step, command))
            if step < 2:
                u = 0. if step == 0 else 1e-9
                if not math.isclose(norm, math.sqrt(3*u*u + 1e-25), rel_tol=5e-7):
                    raise AssertionError((directory, step, norm))
                for axis in 'xyz':
                    a, present, _ = jac[row, columns[control + 'u_' + axis]]
                    if not present or not math.isclose(a, u / norm, abs_tol=5e-7):
                        raise AssertionError((directory, step, axis, a))
            for state in ('xdot', 'ydot', 'zdot', 'mass', 'virtual electric propellant'):
                a = check(boundary + ' match point ' + state, command)
                if state == 'mass' and step in (2, 19) and abs(a) < 1e-8:
                    raise AssertionError((directory, step, command, a))

    # A clipped power supply and a second control point also exercise the
    # radius derivative and the separate propagation-time column.
    check(f'j0p0{phase}_Step3: left match point ydot', f'j0p0{phase}_Step2: left state r')
    check(f'j0p0{phase}_Step3: left match point x', f'j0p0{phase}: phase flight time')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-thrust-') as temp:
        root = Path(temp)
        prepare(root / 'u')
        hardware(root / 'hw')
        for phase in ('FBLT', 'MGALT'):
            for vsi in (False, True):
                probe(Path(sys.argv[1]).resolve(), root, phase, vsi)
        executable = Path(sys.argv[1]).resolve()
        parallel_probe(executable, root, 'PSBI')
        parallel_probe(executable, root, 'PSFB')
        parallel_probe(executable, root, 'PSFB', explicit_duty=True)
        parallel_probe(executable, root, 'PSFB', points=2)
        parallel_probe(executable, root, 'PSFB', engine='TestNEXT')
