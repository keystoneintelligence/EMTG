"""Exercise independent scaling attempts and compare the published physical trajectory."""
from pathlib import Path
import json
import math
import re
import subprocess
import sys
import tempfile

from benchmark_ipopt_scaling import case_options, prepare
from check_ipopt_feasible_start import ROOT

sys.path.insert(0, str(ROOT / 'PyEMTG'))
from MissionOptions import MissionOptions


def main(executable, root):
    universe = root / 'u'
    prepare(universe)

    def run(name, options, *flags, reject=False, overrides=''):
        work = root / name
        work.mkdir()
        if overrides:
            options = 'IPOPT_options_file ipopt.opt\n' + options
            (work / 'ipopt.opt').write_text(overrides, encoding='ascii')
        (work / 'case.emtgopt').write_text(options, encoding='utf8')
        proc = subprocess.run([executable, '--output-dir', work, *flags, 'case.emtgopt'],
                              cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors='replace', timeout=90)
        log = proc.stdout
        if reject:
            if not proc.returncode or 'IPOPT scaling attempt ' in log:
                raise AssertionError(log)
            return
        if proc.returncode or 'EMTG run complete.' not in log or 'SPICE failed' in log:
            raise AssertionError(log)
        report, = work.glob('*.emtg')
        data = report.read_text(encoding='utf8')
        count = log.count('IPOPT scaling attempt ') or 1
        if f"Number of solution attempts: {count}\n" not in data:
            raise AssertionError(log)
        return (float(re.search(r'^J = (\S+)', data, re.M)[1]),
                (work / 'XFfile.csv').read_bytes(), log)

    retry = '--ipopt-retry-with'
    compare = '--ipopt-compare-with'
    case = case_options('mars', universe)
    run('duplicate', case, retry, 'emtg', reject=True)
    run('both', case, retry, 'gradient', compare, 'scalatron', reject=True)
    run('wrong-mode', case.replace('NLP_solver_mode 1', 'NLP_solver_mode 2'), compare, 'gradient', reject=True)
    run('fatal', case, retry, 'gradient', overrides='unrecognized_option yes\n', reject=True)

    def result(name):
        path, = (root / name).glob('*.result.json')
        return json.loads(path.read_text(encoding='utf8'))

    failure = result('fatal')
    if (failure['run_completed'] or failure['selected_attempt'] is not None
            or failure['termination_reason'] != 'invalid_option' or failure['raw_solver_code'] != -12
            or failure['feasible'] is not None or failure['iteration_count'] is not None
            or failure['converged'] or len(failure['attempts']) != 1):
        raise AssertionError(failure)

    run('missing-alternate', 'IPOPT_scaling_policy 1\n' + case, reject=True)
    run('duplicate-file', 'IPOPT_scaling_policy 2\nIPOPT_alternate_scaling_method 0\n' + case, reject=True)
    run('invalid-policy', 'IPOPT_scaling_policy 1.5\nIPOPT_alternate_scaling_method 2\n' + case, reject=True)
    configured = 'IPOPT_scaling_policy 2\nIPOPT_alternate_scaling_method 1\n' + case
    run('mbh', configured.replace('run_inner_loop 3', 'run_inner_loop 1'), reject=True)
    run('filament', configured.replace('NLP_solver_mode 1', 'NLP_solver_mode 2'), reject=True)

    # Exercise PyEMTG -> compact file -> C++ -> saved effective options -> PyEMTG.
    path = root / 'configured.emtgopt'
    path.write_text(case, encoding='utf8')
    options = MissionOptions(str(path))
    options.IPOPT_scaling_policy = 2
    options.IPOPT_alternate_scaling_method = 1
    options.write_options_file(str(path), writeAll=False)
    from_file = path.read_text(encoding='utf8')
    for label, flags, expected, attempts in (
            ('file-compare', [], (2, 1), 2),
            ('override', [retry, 'gradient'], (1, 2), 1)):
        _, _, log = run(label, from_file, *flags)
        saved = MissionOptions(str(root / label / (options.mission_name + '.emtgopt')))
        if ((saved.IPOPT_scaling_policy, saved.IPOPT_alternate_scaling_method) != expected
                or log.count('IPOPT scaling attempt ') != attempts
                or (attempts == 2 and 'attempt 2 method=1' not in log)):
            raise AssertionError(log)

    # Compare actual signed objectives, covering both signs. Reversing the
    # order exercises restoration when the last solver did not win.
    for name in ('mars', 'mars-time'):
        case = case_options(name, universe)
        pjrn = 'IPOPT_scaling_method 1\n' + case
        first = run(name + '-first', case)
        second = run(name + '-second', pjrn)
        if 'IPOPT scaling attempt ' in first[2] or 'Acquired feasible point' not in first[2]:
            raise AssertionError(first[2])
        for label, options, method, a, b in [('ab', case, 'scalatron', first, second),
                                              ('ba', pjrn, 'emtg', second, first)]:
            cost, xf, log = run(name + label, options, compare, method)
            winner = a if a[0] <= b[0] else b
            if log.count('accepted=1 J=') != 2 or (cost, xf) != winner[:2]:
                raise AssertionError(log)
            outcome = result(name + label)
            selected = 1 if winner is a else 2
            attempt = outcome['attempts'][selected - 1]
            if (outcome['selected_attempt'] != selected or outcome['solver'] != 'IPOPT'
                    or not outcome['converged'] or outcome['optimality'] not in ('converged', 'acceptable')
                    or outcome['raw_solver_code'] != attempt['raw_solver_code']
                    or outcome['iteration_count'] != attempt['iteration_count']
                    or not 0 < attempt['runtime_seconds'] <= outcome['runtime_seconds']
                    or not math.isclose(outcome['objective'], cost)
                    or not math.isclose(outcome['objective'], attempt['objective'])):
                raise AssertionError(outcome)
        cost, xf, log = run(name + '-retry', case, retry, 'scalatron')
        if log.count('IPOPT scaling attempt ') != 1 or (cost, xf) != first[:2]:
            raise AssertionError(log)

    seed = (f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
            f'universe_folder {universe.as_posix()}/\n'
            + (ROOT / 'tests/fixtures/feasible_earth_mars.emtgopt').read_text(encoding='utf8'))
    # Preserve the feasible input across starts, even after later failures
    # overwrite the most recently evaluated mission state.
    limited = seed.replace('NLP_iteration_limit 2000', 'NLP_iteration_limit 0').replace('quiet_NLP 0', 'quiet_NLP 1')
    limited = 'IPOPT_scaling_policy 2\nIPOPT_alternate_scaling_method 1\n' + limited
    push = 'bound_push 0.01\nbound_frac 0.01\n'
    baseline = run('limit-original', limited, overrides=push)
    search = run('limit-search', 'flight_time_additional_starts 2\n' + limited, overrides=push)
    outcome = result('limit-search')
    if (outcome['selected_attempt'] != 0 or outcome['raw_solver_code'] is not None
            or [(a['flight_time_start'], a['scaling_method']) for a in outcome['attempts']]
            != [(i, j) for i in range(3) for j in (0, 1)]):
        raise AssertionError(outcome)
    if (baseline[:2] != search[:2] or 'Selected flight-time start 0 after 6 solver attempts' not in search[2]
            or 'Retaining feasible initial guess' not in search[2]):
        raise AssertionError(search[2])
    run('fatal-search', 'flight_time_additional_starts 2\n' + limited,
        overrides='unrecognized_option yes\n', reject=True)

    for mode in (0, 1):
        options = seed.replace('NLP_solver_mode 1', f'NLP_solver_mode {mode}')
        options = options.replace('NLP_iteration_limit 2000', 'NLP_iteration_limit 0')
        options = 'IPOPT_scaling_policy 1\nIPOPT_alternate_scaling_method 2\n' + options
        _, _, log = run(f'limit-{mode}', options,
                        overrides='bound_push 0.01\nbound_frac 0.01\n')
        if (log.count('Maximum Number of Iterations Exceeded') != 2
                or 'IPOPT scaling selection: 0 feasible=1 accepted=0' not in log):
            raise AssertionError(log)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(sys.argv[1]).resolve(), Path(tmp))
