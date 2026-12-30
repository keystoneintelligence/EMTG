"""Check phase allocation, journey mapping and actual EMTG trial screening."""
from pathlib import Path
import math
import sys
import tempfile

from benchmark_low_thrust import case_options
from flight_time_starts import allocations, replace_days, solve, time_bounds, trial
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


def mission(exe, root):
    prepare(root / 'u')
    path = root / 'case.emtgopt'
    case = case_options('earth-return-mass', root / 'u')
    path.write_text(case, encoding='utf8')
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
        mission(Path(sys.argv[1]).resolve(), Path(tmp))
