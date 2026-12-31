"""Check retained feasible starts in Optimize and FeasiblePoint on a SPICE Earth-Mars transfer."""
import argparse
import json
import math
from pathlib import Path
import tempfile

from check_ipopt_feasible_start import ROOT, run as run_case
from prepare_test_ephemeris import prepare


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def run(executable, root, name, options):
    work = root / name
    # Force the same nontrivial bound adjustment across solver modes.
    log = run_case(executable, work, options, 'bound_push 0.01\nbound_frac 0.01\n')
    report = work / 'FeasibleMars.emtg'
    check(report.is_file(), log)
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
    result = json.loads((work / 'FeasibleMars.result.json').read_text(encoding='utf8'))
    check(result['schema_version'] == 1 and result['run_completed'] and result['feasible'], result)
    check(math.isclose(-5000 * result['objective'], mass, abs_tol=1e-8), result)
    check(max(result['constraint_violation'], result['bound_violation'])
          <= result['requested']['feasibility_tolerance'] == 1e-8, result)
    if name == 'input' or data['retained']:
        check(result['raw_solver_code'] is None and result['iteration_count'] is None
              and not result['converged'] and not result['solver_accepted'], result)
        if name == 'input':
            check(result['termination_reason'] == 'evaluation_only' and not result['attempts']
                  and result['selected_attempt'] is None and result['solver'] is None
                  and result['optimality'] == 'not_applicable', result)
        else:
            check(result['termination_reason'] == 'retained_initial_guess'
                  and result['selected_attempt'] == 0 and result['attempts']
                  and all(a['raw_solver_code'] == -1 and a['iteration_count'] == 0
                          and a['termination_reason'] == 'iteration_limit' and not a['converged']
                          for a in result['attempts']), result)
    elif name == 'feasible-endpoint':
        check(result['optimality'] == 'not_applicable' and not result['converged'], result)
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
        case = settings + case.replace('NLP_iteration_limit 2000', 'NLP_iteration_limit 0')
        for solver_mode in (1, 0):
            label = f'{name}-mode-{solver_mode}'
            report, log = run(executable, root, label, case.replace(
                'NLP_solver_mode 1', f'NLP_solver_mode {solver_mode}'))
            check('Maximum Number of Iterations Exceeded' in log, log)
            check(report['retained'] and report['Was first NLP solve feasible: '] == '0', log)
            for key in ('Decision Vector:,', 'Constraint_Vector,', 'mass', 'xf'):
                check(report[key] == seed[key], f'{label} did not restore {key}')

    # FeasiblePoint may return a different feasible trajectory even if it
    # carries less mass. Comparing mission costs here would hide the solve.
    feasible = options.replace('NLP_solver_mode 1', 'NLP_solver_mode 0')
    report, log = run(executable, root, 'feasible-endpoint', feasible)
    check(report['Was first NLP solve feasible: '] == '1' and not report['retained'], log)
    check(report['Decision Vector:,'] != seed['Decision Vector:,'], log)

    # A one-kilogram tank mismatch disqualifies the seed. With no recovery
    # iterations available, the only output should be a failure report.
    invalid = feasible.replace('321.6036261713054', '322.6036261713054')
    check(invalid != feasible, 'missing virtual chemical fuel seed')
    work = root / 'infeasible-start'
    log = run_case(executable, work, invalid, 'max_iter 0\n')
    check('Maximum Number of Iterations Exceeded' in log, log)
    check((work / 'FAILURE_FeasibleMars.emtg').is_file() and not (work / 'FeasibleMars.emtg').exists(), log)
    result = json.loads((work / 'FeasibleMars.result.json').read_text(encoding='utf8'))
    check(result['run_completed'] and result['feasible'] is False and not result['converged']
          and result['termination_reason'] == 'iteration_limit' and result['selected_attempt'] == 1, result)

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
