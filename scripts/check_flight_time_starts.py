"""Check phase allocation, journey mapping and actual EMTG trial screening."""
from pathlib import Path
import json
import math
import subprocess
import sys
import tempfile

from benchmark_low_thrust import case_options
from flight_time_starts import (allocations, probe_options, replace_days, scaling_options,
                                solve, solver_result, time_bounds, trial)
from prepare_test_ephemeris import prepare


def check(value, detail):
    if not value:
        raise AssertionError(detail)


def unit(root):
    bounds = [(1., 10.), (4., 4.), (1., 9.), (3., 14.)]
    seed = [4., 4., 2., 10.]
    guesses = list(allocations(bounds, seed, 13))
    check(guesses == list(allocations(bounds, seed, 13)), guesses)
    check(len(set(map(tuple, guesses))) == 13 and seed not in guesses, guesses)
    for guess in guesses:
        check(math.isclose(sum(guess), sum(seed)), guess)
        check(all(lo <= x <= hi for x, (lo, hi) in zip(guess, bounds)), guess)
    check(list(allocations([(2, 8)], [5], 3)) == [[3.5], [6.5]], 'single phase or duplicate')
    check(not list(allocations([(2, 2)], [2], 3)), 'fixed phase moved')
    try:
        list(allocations(bounds, seed, 3, 100))
    except ValueError:
        pass
    else:
        raise AssertionError('impossible phase total accepted')

    text = ('run_inner_loop 3\nBEGIN_JOURNEY\nBEGIN_TRIALX\n'
            'p0A: phase flight time ,1\np0A: wait time ,20\np1B: phase flight time ,2\n'
            'END_TRIALX\nEND_JOURNEY\nBEGIN_JOURNEY\nBEGIN_TRIALX\n'
            'p0A: phase flight time ,3\nEND_TRIALX\nEND_JOURNEY\n')
    phases = trial(text)
    edited = replace_days(text, phases, [3, 2, 1])
    check('wait time ,20' in edited and replace_days(edited, phases, [1, 2, 3]) == text, edited)
    check(list(phases) == [p + ': phase flight time' for p in ('j0p0A', 'j0p1B', 'j1p0A')], phases)
    path = root / 'bounds.csv'
    path.write_text('Xindex,description,L,U,S,V\n' + ''.join(
        f'{i},{name},86400,259200,1,{(i+1)*86400}\n' for i, name in enumerate(phases)) +
        'Findex,description,L,U,V\n0,j0: journey arrival date bounds,-1,0,0.01\n'
        '1,j0: journey flight time bounds,-1,0,-0.5\n2,other constraint,0,1,2\n', encoding='utf8')
    limits, errors = time_bounds(path, phases)
    check(limits == [(1., 3.)] * 3 and errors == ['j0: journey arrival date bounds'], errors)


def scaling_unit():
    text = ('# Before BEGIN_JOURNEY\n# IPOPT_scaling_policy 1\nIPOPT_scaling_method 1\nIPOPT_scaling_policy 2\n'
            'IPOPT_alternate_scaling_method 0\nrun_inner_loop 3\nBEGIN_JOURNEY\n')
    check(probe_options(text) == text.replace('run_inner_loop 3', 'run_inner_loop 0').replace(
          'IPOPT_scaling_policy 2', 'IPOPT_scaling_policy 0'), text)
    check(scaling_options(text, 'gradient', None) == (('--ipopt-retry-with', 'gradient'), 1), text)
    for invalid in ('IPOPT_scaling_policy 1', 'IPOPT_scaling_policy 2\nIPOPT_alternate_scaling_method 0'):
        try:
            scaling_options(invalid, None, None)
        except ValueError:
            pass
        else:
            raise AssertionError('missing or duplicate alternate accepted')

    # The winner may be either attempt. Never borrow another attempt's EXIT
    # when IPOPT is quiet, an exception occurs or EMTG restores the input.
    good = 'EXIT: success\nIPOPT scaling attempt 1 method=1 code=0 feasible=1 accepted=1 J=-1\n'
    bad = 'EXIT: limit\nIPOPT scaling attempt 2 method=0 code=-1 feasible=0 accepted=0 J=-2\n'
    first = solver_result(good + bad + 'IPOPT scaling selection: 1 feasible=1 accepted=1\n', 2)
    check(first['termination'] == 'success' and first['attempts'][1]['code'] == -1, first)
    second = solver_result('IPOPT scaling attempt 1 method=0 failed: evaluation failed\n'
                           + good.replace('attempt 1', 'attempt 2')
                           + 'IPOPT scaling selection: 2 feasible=1 accepted=1\n', 1)
    check(second['termination'] == 'success' and 'error' in second['attempts'][0], second)
    retained = solver_result(good + bad + 'Retaining feasible initial guess with J = -3\n'
                             'IPOPT scaling selection: 0 feasible=1 accepted=0\n', 2)
    check(retained['retained_input'] and not retained['accepted'] and retained['termination'] is None, retained)
    quiet = solver_result(bad.replace('attempt 2', 'attempt 1') +
                          good.replace('EXIT: success\n', '').replace('attempt 1', 'attempt 2') +
                          'IPOPT scaling selection: 2 feasible=1 accepted=1\n', 2)
    check(quiet['termination'] is None and quiet['accepted'], quiet)


def scaling_mission(exe, root, case):
    # Use the driver CLI to exercise both a file policy and an explicit override.
    path = root / 'policy.emtgopt'
    options = ('IPOPT_scaling_policy 1\nIPOPT_scaling_method 1\n'
               'IPOPT_alternate_scaling_method 0\n' + case)
    path.write_text(options, encoding='utf8')
    for label, flags, alternate in [('retry', [], 0), ('compare', ['--ipopt-compare-with', 'gradient'], 2)]:
        work = root / label
        subprocess.run([sys.executable, '-B', Path(__file__).with_name('flight_time_starts.py'),
                        exe, path, '--output', work, '--additional-starts', '1', '--timeout', '90', *flags],
                       check=True, timeout=180)
        result = json.loads((work / 'results.json').read_text(encoding='utf8'))
        check(len(result['runs']) == 2 and result['scaling_policy'] == (2 if flags else 1), result)
        for probe in (work / 'input', work / 'probe-001'):
            log = (probe / 'run.log').read_text(encoding='utf8', errors='replace')
            check('IPOPT scaling attempt' not in log and 'EXIT: ' not in log, log)
            check('IPOPT_scaling_policy 0\n' in (probe / 'input.emtgopt').read_text(encoding='utf8'), probe)
        for index, row in enumerate(result['runs']):
            attempts = row['attempts']
            start = work / row['directory']
            original = (start / 'input.emtgopt').read_text(encoding='utf8')
            expected_input = replace_days(options, trial(options), row['phase_days']) if index else options
            check(original == expected_input, row)
            methods = [a['method'] for a in attempts]
            expected = [1] if not flags and attempts[0]['accepted'] else [1, alternate]
            check(methods == expected, row)
            if row['selected_attempt']:
                selected = attempts[row['selected_attempt'] - 1]
                check(row['termination'] == selected['termination'] and row['accepted'] == selected['accepted'], row)
            if row['feasible']:
                report = (start / row['report']).read_text(encoding='utf8')
                check(f"Number of solution attempts: {len(attempts)}\n" in report, row)
        check(result['best']['objective'] == min(r['objective'] for r in result['runs'] if r['feasible']), result)
    check(path.read_text(encoding='utf8') == options, 'source options modified')


def native_mission(exe, root, source):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'PyEMTG'))
    from MissionOptions import MissionOptions

    options = MissionOptions(str(source))
    options.flight_time_additional_starts = 1
    options.flight_time_total_days = 1000.0
    options.flight_time_start_timeout = 90
    options.IPOPT_scaling_method = 1
    options.IPOPT_scaling_policy = 2
    options.IPOPT_alternate_scaling_method = 0
    path = root / 'native.emtgopt'

    def run(label, error=None):
        work = root / label
        work.mkdir()
        options.write_options_file(str(path), writeAll=False)
        process = subprocess.run([exe, '--output-dir', work, path], stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, errors='replace', timeout=180)
        if error:
            check(process.returncode and error in process.stdout, process.stdout)
            return
        check(process.returncode == 0, process.stdout)
        return next(work.glob('*.emtg')).read_text(encoding='utf8'), process.stdout

    report, log = run('native')
    saved = MissionOptions(str(root / 'native' / (options.mission_name + '.emtgopt')))
    check((saved.flight_time_additional_starts, saved.flight_time_total_days,
           saved.flight_time_start_timeout, saved.IPOPT_scaling_policy) == (1, 1000, 90, 2), log)
    # The independent driver must inherit all three settings without nesting
    # a second search inside either its probes or its optimization processes.
    driver = root / 'driver'
    result = solve(exe, path, driver)
    check(len(result['runs']) == 2 and result['best'], result)
    check(math.isclose(sum(result['runs'][1]['phase_days']), 1000), result)
    for child in ('input', 'probe-001', 'start-000', 'start-001'):
        check('flight_time_additional_starts 0\n' in (driver / child / 'input.emtgopt').read_text(), child)
    check('Number of solution attempts: 4\n' in report and log.count('IPOPT scaling attempt ') == 4, log)
    winner = result['best']['directory']
    index = int(winner.split('-')[-1]) if winner != 'input' else 0
    outcome = json.loads(next((root / 'native').glob('*.result.json')).read_text(encoding='utf8'))
    check(outcome['selected_flight_time_start'] == index and len(outcome['attempts']) == 4, outcome)
    if outcome['selected_attempt']:
        selected = outcome['attempts'][outcome['selected_attempt'] - 1]
        check(selected['flight_time_start'] == index and selected['raw_solver_code'] == outcome['raw_solver_code'],
              outcome)
    check(f'Selected flight-time start (0 for original): {index}\n' in report, winner)
    check((root / 'native/XFfile.csv').read_bytes() == (driver / winner / 'XFfile.csv').read_bytes(), winner)

    # A rejected timing probe must neither spend an attempt nor overwrite the winner.
    options.flight_time_total_days = 1001.0
    report, log = run('skipped')
    check('Skipping flight-time start 1' in log and 'Number of solution attempts: 2\n' in report, log)
    check((root / 'skipped/XFfile.csv').read_bytes() == (driver / 'start-000/XFfile.csv').read_bytes(), log)
    options.flight_time_total_days = 1.e8
    run('impossible', 'outside the combined phase bounds')
    options.NLP_solver_mode = 0
    run('unsupported', 'requires direct NLP Optimize')


def mission(exe, root):
    prepare(root / 'u')
    path = root / 'case.emtgopt'
    case = case_options('earth-return-mass', root / 'u')
    scaling_mission(exe, root, case)
    path.write_text(case, encoding='utf8')
    native_mission(exe, root, path)
    result = solve(exe, path, root / 'search', 2, 90, 1000)
    runs = result['runs']
    check(len(runs) == 3 and all('objective' in row for row in runs), result)
    check(result['best'] and result['best']['objective'] ==
          min(row['objective'] for row in runs if row['feasible']), result)
    check((root / 'search/start-000/input.emtgopt').read_text(encoding='utf8') == case, runs[0])
    for i, row in enumerate(runs[1:], 1):
        check(math.isclose(sum(row['phase_days']), 1000), row)
        start = root / f'search/start-{i:03d}/input.emtgopt'
        check(start.read_text(encoding='utf8') == replace_days(case, trial(case), row['phase_days']), row)

    # Both phase times fit the X box but their sum violates the mission row.
    result = solve(exe, path, root / 'outside', 1, 90, 1001)
    check(result['runs'][1].get('skipped') == ['Mission flight time bounds'], result)
    check(not (root / 'outside/start-001').exists(), result)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        unit(Path(tmp))
        scaling_unit()
        mission(Path(sys.argv[1]).resolve(), Path(tmp))
