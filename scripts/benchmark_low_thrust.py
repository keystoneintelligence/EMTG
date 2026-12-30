"""Benchmark direct FeasiblePoint and Optimize on independent low-thrust missions."""
import argparse
import csv
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

from prepare_test_ephemeris import ROOT, prepare


SOURCES = {
    'mars-fblt': 'transcription_tests/FBLT_EMintercept.emtgopt',
    'mars-mgalt': 'transcription_tests/MGALT_EMintercept.emtgopt',
    'mars-psbi': 'transcription_tests/PSBI_EMintercept.emtgopt',
    'mars-psfb': 'transcription_tests/PSFB_EMintercept.emtgopt',
    'earth-return': 'journey_options/EME_stageAfterArrival.emtgopt',
}
# Each pair shares the same starting vector. Only the mode and budget change.
CASES = {name + suffix: (name, mode, budget)
         for name in SOURCES
         for suffix, mode, budget in (('-feasible', 0, 60), ('-mass', 1, 500))}
FEASIBILITY = 1e-8
OPTIMALITY = 0.002


def case_options(case, universe):
    """Return a portable common input before any scaling method is selected."""
    name, mode, budget = CASES[case]
    source = ROOT / 'testatron/tests' / SOURCES[name]
    text = source.read_text(encoding='utf8')
    if re.search(r'^(IPOPT_scaling_method|NLP_iteration_limit|NLP_optimality_tolerance)\b', text, re.M):
        raise ValueError(f'Unexpected solver override in {source}')
    text = text.replace('C:/emtg/testatron/universe/', universe.as_posix() + '/')
    if name == 'earth-return':
        # The historical snapier model is absent from a public checkout.
        text = text.replace('snapier_multistage.emtg_spacecraftopt', 'default_2stage.emtg_spacecraftopt')
    settings = {
        'HardwarePath': (ROOT / 'testatron/HardwareModels').as_posix() + '/',
        'forced_working_directory': '.', 'forced_mission_subfolder': '.',
        'NLP_solver_type': 2, 'NLP_solver_mode': mode, 'ephemeris_source': 1,
        'enable_NLP_chaperone': 0, 'quiet_NLP': 0, 'run_inner_loop': 3,
        'objective_type': 2, 'NLP_feasibility_tolerance': FEASIBILITY,
        'snopt_optimality_tolerance': OPTIMALITY, 'snopt_major_iterations': budget,
        'snopt_max_run_time': 900,
    }
    for key, value in settings.items():
        text, count = re.subn(rf'^{key}[ \t]+.*$', lambda _: f'{key} {value}', text, flags=re.M)
        if count > 1:
            raise ValueError(f'Duplicate {key} in {source}')
        if not count:
            text = f'{key} {value}\n' + text
    return text


def field(source, pattern, cast=float):
    values = re.findall('^' + pattern, source, re.M)
    if len(values) != 1:
        raise ValueError(f'Expected a single {pattern}')
    value = cast(values[0])
    if cast is float and not math.isfinite(value):
        raise ValueError(f'Nonfinite {pattern}')
    return value


def case_spec(case):
    name, mode, budget = CASES[case]
    return mode, budget, 2 if name == 'earth-return' else 1


def metrics(case, log, report):
    mode, budget, journeys = case_spec(case)
    values = mission_metrics(log, report.read_text(encoding='utf8'), mode=mode, budget=budget,
                             journeys=journeys)
    if report.name.startswith('FAILURE_') == bool(values['feasible']):
        raise ValueError('Report filename disagrees with feasibility')
    return {'case': case, **values}


def mission_metrics(log, text, *, mode, budget, journeys):
    """Keep the raw, unscaled IPOPT endpoint separate from the published result."""
    if ('Completed loading SPICE kernels' not in log or 'EMTG run complete.' not in log
            or 'SPICE failed' in log or 'Initial guess missing value' in log):
        raise ValueError('Incomplete mission or trial vector')
    if re.findall(r'^Journey: (\d+)$', text, re.M) != [str(i) for i in range(journeys)]:
        raise ValueError('Unexpected journey count or order')

    def unscaled(label):
        return field(log, re.escape(label) + r'\.*:\s+\S+\s+(\S+)')

    status = field(log, r'EXIT: (.+)', str)
    iterations = field(log, r'Number of Iterations\.+:\s+(\d+)', int)
    if iterations > budget:
        raise ValueError('Iteration budget exceeded')
    retained = 'Mission result source: feasible initial guess' in text
    first = field(text, r'Was first NLP solve feasible: ([01])', int)
    feasible = bool(first or retained)
    return dict(mode='Optimize' if mode else 'FeasiblePoint', journeys=journeys,
                ipopt_status=status, iterations=iterations, budget=budget,
                ipopt_objective=unscaled('Objective'), ipopt_primal=unscaled('Constraint violation'),
                ipopt_dual=unscaled('Dual infeasibility'), first_solve_feasible=first,
                retained_initial_guess=int(retained), feasible=int(feasible),
                constraint_violation=abs(field(text, r'with violation (\S+)')),
                bound_violation=abs(field(text, r'with unhappiness (\S+)')),
                objective=field(text, r'J = (\S+)'),
                mass_kg=field(text, r'Spacecraft: Final mass including propellant margin \(kg\): (\S+)'),
                flight_years=field(text, r'Flight time \(y\): (\S+)'))


def run(executable, output, check):
    output.mkdir(parents=True)
    universe = output / 'u'
    prepare(universe)
    rows = []
    for case, (name, mode, _) in CASES.items():
        # CI exercises all five recoveries and a full two-journey optimization.
        if check and mode and name != 'earth-return':
            continue
        directory = output / case
        directory.mkdir()
        (directory / 'case.emtgopt').write_text(case_options(case, universe), encoding='utf8')
        log = directory / 'run.log'
        with log.open('wb') as stream:
            subprocess.run([executable, '--output-dir', directory, 'case.emtgopt'], cwd=directory,
                           env=dict(os.environ, OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1'),
                           stdout=stream, stderr=subprocess.STDOUT, timeout=1200, check=True)
        report, = directory.glob('*.emtg')
        row = metrics(case, log.read_text(encoding='utf8', errors='replace'), report)
        print(case, row['ipopt_status'], row['iterations'], row['constraint_violation'], flush=True)
        rows.append(row)
        if check:
            check_result(row)
    with (output / 'results.csv').open('w', newline='', encoding='utf8') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def check_result(row):
    if (row['ipopt_status'] not in ('Optimal Solution Found.', 'Solved To Acceptable Level.')
            or not row['first_solve_feasible'] or row['retained_initial_guess']
            or max(row['constraint_violation'], row['bound_violation'], row['ipopt_primal']) > FEASIBILITY
            or (row['mode'] == 'Optimize' and row['ipopt_dual'] > OPTIMALITY)
            or (row['mode'] == 'FeasiblePoint' and row['ipopt_objective'] != 0)):
        raise AssertionError(row)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--output', type=Path, help='New directory for all ten runs and results.csv')
    group.add_argument('--check', action='store_true', help='Run the bounded CI subset in temporary storage')
    args = parser.parse_args()
    if args.check:
        with tempfile.TemporaryDirectory(prefix='emtg-lt-') as temp:
            run(args.executable.resolve(), Path(temp) / 'runs', True)
    else:
        run(args.executable.resolve(), args.output.resolve(), False)
