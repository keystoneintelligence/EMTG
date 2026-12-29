"""Check retained feasible starts on a SPICE Earth-Mars mass optimization."""
import argparse
import math
from pathlib import Path
import subprocess
import tempfile

from prepare_test_ephemeris import prepare

ROOT = Path(__file__).resolve().parents[1]


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def run(executable, root, name, options):
    work = root / name
    work.mkdir()
    (work / 'case.emtgopt').write_text(options, encoding='utf8')
    # Force a nontrivial push even when the backend defaults are tuned to
    # limit it. The result-selection policy must be independent of IPOPT.
    (work / 'ipopt.opt').write_text('bound_push 0.01\nbound_frac 0.01\n', encoding='ascii')
    result = subprocess.run([executable, '--output-dir', work, 'case.emtgopt'], cwd=work,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors='replace', timeout=90)
    log = result.stdout
    report = work / 'FeasibleMars.emtg'
    check(result.returncode == 0 and report.is_file(), log)
    lines = report.read_text(encoding='utf8').splitlines()
    data = {key: next(line[len(key):] for line in lines if line.startswith(key)) for key in (
        'Decision Vector:,', 'Constraint_Vector,',
        'Spacecraft: Final mass including propellant margin (kg): ',
        'with violation ', 'with unhappiness ', 'Was first NLP solve feasible: ',
        'Objective function value from first NLP solve: ')}
    mass = float(data['Spacecraft: Final mass including propellant margin (kg): '])
    check(math.isclose(mass, -5000 * float(data['Constraint_Vector,'].split(',')[0]),
                       abs_tol=1e-8), 'stale mass accounting')
    check(max(abs(float(data[k])) for k in ('with violation ', 'with unhappiness ')) <= 1e-8,
          'result failed the physical feasibility check')
    print(f"{name}: {mass:.9f} kg, first solve J={data['Objective function value from first NLP solve: ']}")
    data['mass'] = mass
    data['retained'] = any(line.startswith('Mission result source: feasible initial guess') for line in lines)
    data['xf'] = (work / 'XFfile.csv').read_bytes()
    return data, log


def main(executable, root, full_solve):
    universe = root / 'u'
    prepare(universe)
    options = (f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
               f'universe_folder {universe.as_posix()}/\n'
               + (ROOT / 'tests/fixtures/feasible_earth_mars.emtgopt').read_text(encoding='utf8'))
    seed, _ = run(executable, root, 'input', options.replace('run_inner_loop 3', 'run_inner_loop 0'))
    check(math.isclose(seed['mass'], 941.714856039, abs_tol=1e-6), 'unexpected starting trajectory')
    # Trial evaluation retains the legacy bands. Expect exactly ten
    # model equations to acquire IPOPT bounds, with every other byte
    # (including the recomputed state and residuals) unchanged.
    band = b',-1e-13,1e-13,'
    check(seed['xf'].count(band) == 10, 'unexpected trial equation bounds')
    seed['xf'] = seed['xf'].replace(band, b',0,0,')
    for name, mode, skip in [('direct', 3, 0), ('seeded', 1, 0), ('skip-first', 1, 1)]:
        # Force an infeasible solver return without depending on the local
        # optimum chosen on a particular platform.
        settings = ('seed_MBH 1\nMBH_max_trials 1\nMBH_RNG_seed 7\n'
                    'MBH_hop_distribution 0\nMBH_max_step_size 1e-10\n'
                    f'skip_first_nlp_run {skip}\n')
        case = options.replace('run_inner_loop 3', f'run_inner_loop {mode}')
        report, log = run(executable, root, name, settings + case.replace(
            'NLP_iteration_limit 2000', 'NLP_iteration_limit 0'))
        check('Maximum Number of Iterations Exceeded' in log, log)
        check(report['retained'] and report['Was first NLP solve feasible: '] == '0', log)
        for key in ('Decision Vector:,', 'Constraint_Vector,', 'mass', 'xf'):
            check(report[key] == seed[key], f'{name} did not restore {key}')
    if full_solve:
        report, log = run(executable, root, 'full', options)
        check(report['mass'] >= seed['mass'], log)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    parser.add_argument('--full-solve', action='store_true', help='also run the 2000-iteration case')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='emtg-start-') as temp:
        main(args.executable.resolve(), Path(temp), args.full_solve)
