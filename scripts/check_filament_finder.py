"""Run the real CLI against a coast and a bounded SPICE Earth�Mars transfer."""
import argparse
import csv
import math
from pathlib import Path
import re
import subprocess
import tempfile

from prepare_test_ephemeris import prepare


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/fixtures'
TOL = 1e-8


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def run(executable, directory, options, *, derivatives=False, exit_code=0):
    directory.mkdir()
    if derivatives:
        options = 'IPOPT_options_file ipopt.opt\n' + options
        # Probe the supplied off-solution state (no randomized displacement).
        (directory / 'ipopt.opt').write_text(
            'derivative_test first-order\nderivative_test_perturbation 2e-9\n'
            'derivative_test_tol 1e-4\npoint_perturbation_radius 0\nderivative_test_print_all yes\n',
            encoding='ascii')
    (directory / 'case.emtgopt').write_text(options, encoding='utf8')
    result = subprocess.run([executable, '--output-dir', directory, 'case.emtgopt'],
                            cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors='replace', timeout=90)
    log = result.stdout
    check(result.returncode == exit_code, log)
    if derivatives:
        check('No errors detected by derivative checker' in log, log)
    return log


def read_functions(path):
    with path.open(encoding='utf8') as stream:
        rows = iter(csv.reader(stream))
        next(row for row in rows if row[0] == 'Findex')
        return [tuple(map(float, row[-3:])) for row in rows if row]


def report_values(report):
    row = next(line for line in report.splitlines() if line.startswith('Constraint_Vector,'))
    return list(map(float, row.split(',')[1:]))


def verify_report(directory, mission, count, expected_objective):
    report = (directory / (mission + '.emtg')).read_text(encoding='utf8')
    values = report_values(report)
    functions = read_functions(directory / 'XFfile.csv')
    check(len(values) == len(functions) == count, 'missing full mission rows')
    check(math.isclose(values[0], expected_objective, rel_tol=1e-3), 'wrong mission objective')
    worst = 0.0
    for i, (value, (lower, upper, recorded)) in enumerate(zip(values, functions)):
        check(math.isfinite(value) and math.isclose(value, recorded, abs_tol=1e-10),
              f'inconsistent F[{i}] in {mission}')
        if i:
            worst = max(worst, lower - value, value - upper)
    check(worst <= TOL, f'{mission} violation {worst}')
    print(f'{directory.name}  J = {values[0]:.10g}  worst violation = {worst:.4g}')
    return report, values[0]


def coast(executable, root):
    source = (FIXTURES / 'exact_coast.emtgopt').read_text(encoding='utf8')
    source = source.replace('91.31422458157758', '90.0')
    options = (f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
               f'universe_folder {(ROOT / "Universe").as_posix()}/\n'
               'NLP_solver_type 2\nNLP_solver_mode 2\nquiet_NLP 0\n'
               'NLP_feasibility_tolerance 1e-8\nNLP_optimality_tolerance 1e-8\n'
               'seed_MBH 1\n' + source)
    for name, mode, attempts in [('direct', 3, 1), ('mbh', 1, 1), ('walker', 4, 2), ('failed', 4, 1)]:
        directory = root / name
        settings = (f'MBH_max_trials {attempts}\nNLP_iteration_limit {1 if name == "failed" else 150}\n'
                    f'enable_NLP_chaperone {int(mode == 3)}\nprint_NLP_movie_frames {int(mode == 3)}\n')
        log = run(executable, directory, settings + options.replace('run_inner_loop 0', f'run_inner_loop {mode}'),
                  exit_code=4 if name == 'failed' else 0)
        if mode == 4:
            archive = directory / 'ExactCoast_filament.emtg_filamentarchive'
            points = [line.split() for line in archive.read_text().splitlines()[1:]]
            if name == 'failed':
                check('no acceptable mission point' in log and not points and not list(directory.glob('*.emtg')), log)
                continue
            check([row[0] for row in points] == ['remedial', 'routine'], log)
            for row in points:
                check(len(row) == 27 and math.isclose(float(row[10]), 149597870.691)
                      and math.isclose(float(row[18]) / 86400, 91.31422458, abs_tol=1e-4),
                      'walker archived scaled or stale coordinates')
                # These free-point components have +/- SMALL physical bounds.
                # A barrier step on that interval used to stall the routine hop.
                check(all(abs(float(row[10 + j])) <= 1e-13 for j in (1, 2, 3, 5, 9, 11, 13, 14)),
                      'walker moved a fixed boundary component')
        report, objective = verify_report(directory, 'ExactCoast', 10, 0.0527384)
        check('Journey flight time (days): 91.314' in report, log)
        if mode == 4:
            check(math.isclose(objective, min(float(row[8]) for row in points), abs_tol=1e-12, rel_tol=0),
                  'report does not match the best archived objective')
        if mode == 3:
            frame = read_functions(directory / 'NLP_frame_0.csv')
            check(len(frame) == 10 and frame[0][2] > 0.05, 'movie lost the physical objective or rows')
            check('Acquired feasible point' in log, log)


def check_mars_derivatives(executable, root, options, log):
    # Compare IPOPT's analytic entries with independent, full-mission trialX
    # evaluations. Include structural zeros and both retained inequalities.
    entries = {}
    for j, value in re.findall(r'grad_f\s*\[\s*(\d+)\]\s*=\s*(\S+)', log):
        entries[0, int(j)] = float(value)
    for i, j, value in re.findall(r'jac_g\s*\[\s*(\d+),\s*(\d+)\]\s*=\s*(\S+)', log):
        entries[1 + int(i), int(j)] = float(value)
    bounds = root / 'derivatives/XFfile.csv'
    functions = read_functions(bounds)
    with bounds.open(encoding='utf8') as stream:
        scales = [float(row[-2]) for row in list(csv.reader(stream))[1:17]]
    head, rest = options.replace('run_inner_loop 3', 'run_inner_loop 0').split('BEGIN_TRIALX\n')
    trial, tail = rest.split('END_TRIALX')
    check(len(entries) == 48 and len(trial.splitlines()) == 16 and len(functions) == 13,
          'expected 16 decision variables, a penalty and two retained constraints')

    def evaluate(j, step):
        lines = trial.splitlines()
        label, value = lines[j].rsplit(',', 1)
        # Trial epochs and durations use days. XFfile records seconds.
        units = 86400 if j in (0, 4) else 1
        lines[j] = f'{label},{float(value) + step * scales[j] / units:.17g}'
        case = head + 'BEGIN_TRIALX\n' + '\n'.join(lines) + '\nEND_TRIALX' + tail
        directory = root / f'fd-{j}-{step > 0}'
        run(executable, directory, case)
        values = report_values((directory / 'FAILURE_FilamentMars.emtg').read_text(encoding='utf8'))
        # Rows 2..11 are the match conditions and burn sum in this fixture.
        penalty = 0.0
        for i in range(2, 12):
            lo, hi, _ = functions[i]
            penalty += max(0.0, lo - values[i], values[i] - hi) ** 2
        return penalty, values[1], values[12]

    errors = []
    for j in range(16):
        h = 1e-6 if j in (0, 4) else 1e-7
        plus, minus = evaluate(j, h), evaluate(j, -h)
        for i in range(3):
            numeric = (plus[i] - minus[i]) / (2 * h)
            analytic = entries[i, j]
            check(math.isclose(analytic, numeric, abs_tol=1e-7, rel_tol=1e-7),
                  f'bad derivative [{i}, {j}]  analytic {analytic}  centered {numeric}')
            errors.append(abs(analytic - numeric))
    print(f'48 Mars derivatives  largest absolute discrepancy = {max(errors):.4g}')


def earth_mars(executable, root):
    universe = root / 'u'
    prepare(universe)
    options = (f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
               f'universe_folder {universe.as_posix()}/\n'
               + (FIXTURES / 'filament_earth_mars.emtgopt').read_text(encoding='utf8'))
    # Exercise both time derivatives and the linear burn-index sum away from
    # the minimum. A forward difference at zero penalty is curvature dominated.
    probe = re.sub(r'(phase flight time ,).*', r'\g<1>998', options)
    # A speed of 0.1 km/s gives both angles a measurable effect on the
    # penalty even with IPOPT's small forward-difference perturbation.
    probe = re.sub(r'(magnitude of outgoing velocity asymptote ,).*', r'\g<1>0.1', probe)
    # Keep both sides of the difference inside the Falcon 9 declination limits.
    # Otherwise IPOPT and the direct evaluations probe different launch states.
    probe = re.sub(r'(DEC of departure asymptote ,).*', r'\g<1>0.4', probe)
    probe = re.sub(r'(BackwardSubPhase0: burn index ,).*', r'\g<1>0.325', probe)
    probe = probe.replace('NLP_iteration_limit 500', 'NLP_iteration_limit 1')
    log = run(executable, root / 'derivatives', probe, derivatives=True)
    check('Acquired infeasible point' in log and not (root / 'derivatives/FilamentMars.emtg').exists(), log)
    check_mars_derivatives(executable, root, probe, log)
    for chaperone in (0, 1):
        directory = root / f'mars-{chaperone}'
        log = run(executable, directory, options.replace('enable_NLP_chaperone 0', f'enable_NLP_chaperone {chaperone}'))
        check('Completed loading SPICE kernels' in log and 'Acquired feasible point' in log
              and 'Decision vector is feasible' in log, log)
        verify_report(directory, 'FilamentMars', 13, 0.577548)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    parser.add_argument('case', choices=['coast', 'earth_mars'])
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='emtg-ff-') as temporary:
        test = coast if args.case == 'coast' else earth_mars
        test(args.executable.resolve(), Path(temporary))
