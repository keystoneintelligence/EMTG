"""Check direct-SPICE Earth-Mars time partials against independent trialX runs."""
import argparse
import csv
import math
from pathlib import Path
import re
import subprocess
import tempfile

from prepare_test_ephemeris import prepare


ROOT = Path(__file__).resolve().parents[1]
DAY = 86400.0
TIME_COLUMNS = {0: 'event left state epoch', 4: 'phase flight time'}


def change_time(options, column, days):
    pattern = rf'({TIME_COLUMNS[column]} ,).*'
    text, count = re.subn(pattern, lambda match: match[1] + format(days, '.17g'), options)
    if count != 1:
        raise AssertionError(f'expected one {TIME_COLUMNS[column]}')
    return text


def run(executable, directory, options, probe=False):
    directory.mkdir()
    if probe:
        # Read the analytical Jacobian at exactly the supplied trialX. IPOPT's
        # own forward difference can be biased for small or zero entries.
        options = 'IPOPT_options_file ipopt.opt\n' + options
        (directory / 'ipopt.opt').write_text(
            'derivative_test first-order\nderivative_test_print_all yes\n'
            'point_perturbation_radius 0\n', encoding='ascii')
    else:
        options = options.replace('run_inner_loop 3', 'run_inner_loop 0')
    (directory / 'case.emtgopt').write_text(options, encoding='utf8')
    result = subprocess.run([executable, '--output-dir', directory, 'case.emtgopt'],
                            cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors='replace', timeout=60)
    if result.returncode or 'SPICE failed' in result.stdout or 'Completed loading SPICE kernels' not in result.stdout:
        raise AssertionError(result.stdout)
    if probe:
        pattern = r'jac_g\s*\[\s*(\d+),\s*(\d+)\]\s*=\s*(\S+)'
        # Compact files must retain the mode when read by builds with
        # different defaults.
        saved = (directory / 'FilamentMars.emtgopt').read_text(encoding='utf8')
        expected = 0 if 'SPICE_high_fidelity_derivatives 0' in options else 1
        if f'SPICE_high_fidelity_derivatives {expected}\n' not in saved:
            raise AssertionError('compact direct-SPICE file lost its derivative mode')
        # IPOPT excludes F[0], the objective.
        entries = {(int(i) + 1, int(j)): float(x) for i, j, x in re.findall(pattern, result.stdout)}
        if not entries:
            raise AssertionError(result.stdout)
        return entries

    report, = directory.glob('*.emtg')
    row = next(line for line in report.read_text(encoding='utf8').splitlines()
               if line.startswith('Constraint_Vector,'))
    return list(map(float, row.split(',')[1:]))


def check_case(executable, root, name, options, launch, duration):
    case = root / name
    case.mkdir()
    for j, value in ((0, launch), (4, duration)):
        options = change_time(options, j, value)
    default = run(executable, case / 'default', options, probe=True)
    fast = run(executable, case / 'fast', 'SPICE_high_fidelity_derivatives 0\n' + options, probe=True)
    with (case / 'default/XFfile.csv').open(encoding='utf8') as stream:
        rows = list(csv.reader(stream))
    functions = next(i for i, row in enumerate(rows) if row[0] == 'Findex') + 1
    # Cartesian launch adds speed and possibly declination inequalities
    # to the solver. The legacy trialX probes retain the original rows.
    solver_rows = {}
    for i, axis in enumerate(('x', 'y', 'z', 'xdot', 'ydot', 'zdot'), start=2):
        solver_rows[i], = (j for j, row in enumerate(rows[functions:])
                           if row and row[1].endswith('match point ' + axis))
    for column, label in TIME_COLUMNS.items():
        if label not in rows[column + 1][1]:
            raise AssertionError(f'missing {label}')
        scale = float(rows[column + 1][-2])
        days = duration if column else launch
        steps = [1, 5, 25, 100] if column == 0 and name == 'interior' else [1]
        for h in steps:
            def sample(sign):
                shifted = change_time(options, column, days + sign * h / DAY)
                return run(executable, case / f'fd-{column}-{h}-{sign}', shifted)

            plus, minus = sample(1), sample(-1)
            # Compare all three position and all three velocity match rows.
            for i in range(2, 8):
                reference = (plus[i] - minus[i]) * scale / (2 * h)
                key = solver_rows[i], column
                # Near MJD 52501 the 10 s and 1 s Mars velocity differences
                # disagree enough to shift local match partials by 3.2 ppm.
                relative = 2e-6 if name == 'interior' else 5e-6
                for mode, value, tolerance in [('default', default[key], 1e-7), ('fast', fast[key], 2e-6)]:
                    if not math.isclose(value, reference, abs_tol=tolerance, rel_tol=relative):
                        raise AssertionError(f'{name} {mode} F[{i}] wrt X[{column}] at {h}s '
                                             f'analytic {value:.12g}, centered {reference:.12g}')
                if i == 3 and column == 0:
                    if name == 'interior' and h >= 5 and not math.isclose(default[key], reference, rel_tol=2e-6):
                        raise AssertionError(f'launch epoch Y partial {default[key]} vs {reference}')
                    print(f'{name} +/-{h}s  Y epoch partial  default {default[key]:.12g}  '
                          f'fast {fast[key]:.12g}  centered {reference:.12g}')


def main(executable, root):
    universe = root / 'u'
    prepare(universe)
    # Reuse the transfer, undo its 1 kg fuel perturbation and request the
    # original maximize-final-mass NLP with the derivative option omitted.
    options = (ROOT / 'tests/fixtures/filament_earth_mars.emtgopt').read_text(encoding='utf8')
    options = options.replace('NLP_solver_mode 2', 'NLP_solver_mode 1').replace('objective_type 1', 'objective_type 2')
    options = options.replace('NLP_iteration_limit 500', 'NLP_iteration_limit 0')
    options = options.replace('SPICE_high_fidelity_derivatives 1\n', '')
    if 'SPICE_high_fidelity_derivatives' in options or 'virtual chemical fuel ,588.' not in options:
        raise AssertionError('unexpected derivative mode or Earth-Mars fuel seed')
    options = options.replace('virtual chemical fuel ,588.', 'virtual chemical fuel ,587.')
    options = ('print_only_non_default_options 1\n'
               f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
               f'universe_folder {universe.as_posix()}/\n' + options)
    check_case(executable, root, 'interior', options, 54443.760947264236, 999.9999726288008)
    # MJD TDB coverage from the bounded fixture. Leave room for +/-1 s
    # trialX probes. Force a forward stencil at Earth and a backward one at Mars.
    for name, launch, duration in [('open', 51502 + 3 / DAY, 999 + 2 / DAY),
                                   ('close', 69807 - 999 - 3 / DAY, 999)]:
        shifted = options.replace('launch_window_open_date 53701', f'launch_window_open_date {int(launch) - 1}')
        check_case(executable, root, name, shifted, launch, duration)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    with tempfile.TemporaryDirectory(prefix='emtg-epoch-') as temporary:
        main(parser.parse_args().executable.resolve(), Path(temporary))
