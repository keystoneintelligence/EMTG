"""Compare IPOPT scaling on fixed direct-NLP starts from the public SPICE fixtures.

Run with EXECUTABLE --output NEW_DIRECTORY. Repeat --case to select workloads.
The reduced asteroid workload is for solver comparisons only. Select asteroid-full
explicitly to keep the original propagation, third-body forces and solve budget.
"""
from __future__ import annotations

import argparse
import csv
import math
import os
from pathlib import Path
import re
import subprocess
import time

from prepare_test_ephemeris import prepare


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ('mars', 'mars-tight', 'mars-offset', 'mars-offset-legal', 'mars-time', 'asteroid-reduced')
METHODS = {
    'emtg': (0, 'none'),
    'scalatron': (1, 'user-scaling (Scalatron PJRN)'),
    'ipopt': (2, 'gradient-based'),
}


def case_options(case, universe):
    """Generate the common input once per case. Each run changes just the method."""
    if case.startswith('mars'):
        hardware = ROOT / 'HardwareModels'
        source = ROOT / 'tests/fixtures/filament_earth_mars.emtgopt'
        edits = {
            'NLP_solver_mode 2': 'NLP_solver_mode 1',
            'NLP_iteration_limit 500': 'NLP_iteration_limit 2000',
        }
        if case != 'mars-time':
            edits['objective_type 1'] = 'objective_type 2'
        if case != 'mars-tight':
            edits['NLP_optimality_tolerance 1e-8'] = 'NLP_optimality_tolerance 0.002'
        if case in ('mars-offset', 'mars-offset-legal'):
            # Keep the fixture's 1 kg fuel mismatch and launch one day later.
            edits['epoch ,54443.'] = 'epoch ,54444.'
        else:
            edits['virtual chemical fuel ,588.'] = 'virtual chemical fuel ,587.'
        prefix = f'HardwarePath {hardware.as_posix()}/\nuniverse_folder {universe.as_posix()}/\n'
        if case == 'mars-offset-legal':
            # Make the vehicle limits explicit even on builds predating their enforcement.
            prefix += 'DLA_bounds -28.5 28.5\n'
            edits['DEC of departure asymptote ,0.72559650623924021318'] = (
                f'DEC of departure asymptote ,{math.radians(20)}')
    else:
        hardware = ROOT / 'testatron/HardwareModels'
        source = ROOT / 'testatron/tests/integration_asteroid_missions/A20136163_AEPS_IPOPT_FBLT.emtgopt'
        prefix = 'enable_NLP_chaperone 0\n'
        edits = {
            'quiet_NLP 1': 'quiet_NLP 0',
            'universe_folder ../../universe': f'universe_folder {universe.as_posix()}',
            'HardwarePath ../../HardwareModels': f'HardwarePath {hardware.as_posix()}',
            'generate_forward_integrated_ephemeris 1': 'generate_forward_integrated_ephemeris 0',
        }
        if case == 'asteroid-reduced':
            edits.update({
                'perturb_thirdbody 1': 'perturb_thirdbody 0',
                'integration_time_step_size 86400': 'integration_time_step_size 604800',
                'snopt_major_iterations 5000': 'snopt_major_iterations 300',
            })

    text = source.read_text(encoding='utf8')
    for before, after in edits.items():
        if text.count(before) != 1:
            raise ValueError(f'Expected one occurrence of {before!r} in {source}')
        text = text.replace(before, after)
    if re.search(r'^IPOPT_scaling_method\b', text, re.M):
        raise ValueError(f'Unexpected scaling override in {source}')
    return prefix + text


def metrics(log, report, method):
    """Keep IPOPT termination distinct from EMTG's own final feasibility check."""
    actual = re.findall(r'^IPOPT scaling method: (.+)$', log, re.M)
    if actual != [METHODS[method][1]]:
        raise ValueError(f'Expected one {method} solve, got {actual!r}')

    def read(text, pattern, cast=float):
        match = re.search('^' + pattern, text, re.M)
        if not match:
            raise ValueError(f'Missing metric {pattern}')
        value = cast(match[1])
        if cast is float and not math.isfinite(value):
            raise ValueError(f'Nonfinite metric {pattern}')
        return value

    first_feasible = read(report, r'Was first NLP solve feasible: ([01])', int)
    # A failed solver attempt can still publish a feasible input. Older
    # direct-NLP reports have no source marker and publish the attempt itself.
    retained = 'Mission result source: feasible initial guess (before solution attempts)' in report.splitlines()
    return {
        'ipopt_status': read(log, r'EXIT: (.+)', str),
        'iterations': read(log, r'Number of Iterations\.*:\s+(\d+)', int),
        'objective_evals': read(log, r'Number of objective function evaluations\s+=\s+(\d+)', int),
        'gradient_evals': read(log, r'Number of objective gradient evaluations\s+=\s+(\d+)', int),
        'ipopt_s': read(log, r'Total seconds in IPOPT\s+=\s+(\S+)'),
        'feasible': int(first_feasible or retained),
        'first_solve_feasible': first_feasible,
        'retained_initial_guess': int(retained),
        'constraint_violation': abs(read(report, r'with violation (\S+)')),
        'bound_violation': abs(read(report, r'with unhappiness (\S+)')),
        'objective': read(report, r'J = (\S+)'),
        'mass_kg': read(report, r'Spacecraft: Final mass including propellant margin \(kg\): (\S+)'),
        'flight_years': read(report, r'Flight time \(y\): (\S+)'),
    }


def run(executable, directory, options, method):
    # A new cwd prevents inheritance of ipopt.opt and stale solution files.
    directory.mkdir(parents=True)
    (directory / 'case.emtgopt').write_text(
        f'IPOPT_scaling_method {METHODS[method][0]}\n' + options, encoding='utf8')
    log_path = directory / 'run.log'
    start = time.perf_counter()
    with log_path.open('wb') as stream:
        result = subprocess.run(
            [executable, '--output-dir', directory, 'case.emtgopt'], cwd=directory,
            env=dict(os.environ, OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1'),
            stdout=stream, stderr=subprocess.STDOUT, timeout=1200, check=True)
    elapsed = time.perf_counter() - start
    log = log_path.read_text(encoding='utf8', errors='replace')
    if 'SPICE failed' in log or 'Completed loading SPICE kernels' not in log or 'EMTG run complete.' not in log:
        raise ValueError(f'Incomplete mission in {result.args}')
    # FAILURE_ reports count, including valid runs that hit iteration limits.
    report, = directory.glob('*.emtg')
    values = metrics(log, report.read_text(encoding='utf8', errors='replace'), method)
    if report.name.startswith('FAILURE_') == bool(values['feasible']):
        raise ValueError('Report filename disagrees with EMTG feasibility')
    return {**values, 'wall_s': round(elapsed, 4)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    parser.add_argument('--output', type=Path, required=True, help='New directory for raw runs and results.csv')
    parser.add_argument('--case', choices=DEFAULT_CASES + ('asteroid-full',), action='append')
    args = parser.parse_args()
    executable = args.executable.resolve()
    output = args.output.resolve()
    if not executable.is_file() or output.exists():
        parser.error('Choose an existing EMTG executable and a new output directory')
    universe = output / 'u'
    prepare(universe)
    rows = []
    for case in dict.fromkeys(args.case or DEFAULT_CASES):
        options = case_options(case, universe)
        for method in METHODS:
            row = {'case': case, 'method': method, 'error': ''}
            try:
                row.update(run(executable, output / case / method, options, method))
            except (ValueError, subprocess.SubprocessError, OSError) as exc:
                row['error'] = str(exc)
            rows.append(row)
            print(row, flush=True)

    fields = dict.fromkeys(key for row in rows for key in row)
    with (output / 'results.csv').open('w', newline='', encoding='utf8') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    # Nonconvergence is a benchmark result. Missing data is a harness failure.
    return int(any(row['error'] for row in rows))


if __name__ == '__main__':
    raise SystemExit(main())
