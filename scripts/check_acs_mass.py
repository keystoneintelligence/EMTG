"""Check mass conservation and ACS derivatives on integrated Earth–Mars arcs."""
import csv
import math
from pathlib import Path
import re
import sys
import tempfile

from benchmark_low_thrust import case_options
from check_ipopt_feasible_start import ROOT, run
from prepare_test_ephemeris import prepare


def mission(phase, universe):
    if phase in ('fblt', 'psfb'):
        return case_options(f'mars-{phase}-mass', universe)
    source = ROOT / 'testatron/tests/transcription_tests' / f'{phase}_EMintercept.emtgopt'
    text = source.read_text(encoding='utf8')
    text = text.replace('C:/emtg/testatron/universe/', universe.as_posix() + '/')
    text = text.replace('C:/emtg/testatron/HardwareModels/', (ROOT / 'testatron/HardwareModels').as_posix() + '/')
    text = text.replace('C:/emtg/testatron/tests/transcription_tests', '.')
    text = re.sub(r'^propagatorType .*\n', '', text, flags=re.M)
    return ('NLP_solver_type 2\nquiet_NLP 0\nNLP_solver_mode 1\nenable_NLP_chaperone 0\n'
            'ephemeris_source 1\npropagatorType 1\n' + text)


def evaluate(exe, directory, case, track, sundman):
    case = f'trackACS {int(track)}\nACS_kg_per_day 0.1\n' + case
    options = 'max_iter 0\nbound_push 1e-12\nbound_frac 1e-12\n'
    if track:
        options += ('derivative_test first-order\npoint_perturbation_radius 0\n'
                    'derivative_test_print_all yes\nderivative_test_perturbation 1e-7\n')
    log = run(exe, directory, case, options)
    with (directory / 'XFfile.csv').open(encoding='utf8') as stream:
        rows = [r for r in csv.reader(stream) if r and r[0].isdigit()]
    columns = {r[1].split(': ')[-1]: int(r[0]) for r in rows if len(r) == 6}
    defects = {r[1].split('match point ')[-1]: (int(r[0]) - 1, float(r[-1]))
               for r in rows if len(r) == 5 and 'match point ' in r[1]
               and ('Step' not in r[1] or 'Step1: left' in r[1])}
    if track:
        pattern = r'jac_g\s*\[\s*(\d+),\s*(\d+)\]\s*=\s*(\S+)\s*v\s*~\s*(\S+)'
        partials = {(int(i), int(j)): (float(a), float(fd))
                    for i, j, a, fd in re.findall(pattern, log)}
        # In Sundman coordinates, even the arrival velocity changes elapsed time.
        variable = 'V_infinity_x' if sundman else 'phase flight time'
        for state in ('mass', 'virtual chemical fuel'):
            a, fd = partials[defects[state][0], columns[variable]]
            if abs(a) < 1e-7 or not math.isclose(a, fd, rel_tol=1e-4, abs_tol=1e-7):
                raise AssertionError((directory, state, variable, a, fd))
    return {key: value for key, (_, value) in defects.items()}


def check(exe, root, phase):
    case = mission(phase, root / 'u')
    before, after = [evaluate(exe, root / f'{phase}-{i}', case, i, phase == 'SundmanCoastPhase')
                     for i in (0, 1)]
    # These match residuals share the same mass scale. At fixed end states
    # the change in spacecraft mass must cancel BOTH tank changes, even
    # when the altered trajectory changes electric propulsion consumption.
    fuel = 'virtual chemical fuel'
    electric = 'virtual electric propellant'
    if abs(before[fuel]) > 1e-9 or after[fuel] >= -1e-5:
        raise AssertionError((phase, before[fuel], after[fuel]))
    states = ['mass', fuel] + ([electric] if phase in ('fblt', 'psfb') else [])
    error = sum(after[key] - before[key] for key in states)
    if not math.isclose(error, 0., abs_tol=1e-9):
        raise AssertionError((phase, error, before, after))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-acs-') as temp:
        root = Path(temp)
        prepare(root / 'u')
        for phase in ('fblt', 'psfb', 'CoastPhase', 'SundmanCoastPhase'):
            check(Path(sys.argv[1]).resolve(), root, phase)
