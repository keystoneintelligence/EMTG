"""Check low-thrust magnitude Jacobians with and without an engine command."""
import csv
import math
from pathlib import Path
import re
import shutil
import sys
import tempfile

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
    text = library.read_text(encoding='utf8')
    library.write_text(text.replace('#EndHardwareBlock', engine + '\n#EndHardwareBlock'), encoding='utf8')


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
    # IPOPT marks structural Jacobian entries with "v" and prints a forward
    # finite difference after "~". Row numbers omit the objective.
    pattern = r'jac_g\s*\[\s*(\d+),\s*(\d+)\]\s*=\s*(\S+)\s*(v?)\s*~\s*(\S+)'
    jac = {(int(i), int(j)): (float(a), bool(v), float(fd))
           for i, j, a, v, fd in re.findall(pattern, log)}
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


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-thrust-') as temp:
        root = Path(temp)
        prepare(root / 'u')
        hardware(root / 'hw')
        for phase in ('FBLT', 'MGALT'):
            for vsi in (False, True):
                probe(Path(sys.argv[1]).resolve(), root, phase, vsi)
