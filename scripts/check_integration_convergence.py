"""Replay a fixed EMTG decision vector at progressively smaller integration steps."""
import argparse
import json
import math
from pathlib import Path
import re
import subprocess


def read_report(path):
    lines = path.read_text(encoding='utf8').splitlines()

    def field(key):
        found = [line[len(key):] for line in lines if line.startswith(key)]
        if len(found) != 1:
            raise ValueError(f'Expected one {key} in {path}')
        return found[0]

    def vector(labels, values):
        names = field(labels + ',').split(',')
        numbers = list(map(float, field(values + ',').split(',')))
        if len(names) != len(numbers) or not all(map(math.isfinite, numbers)):
            raise ValueError(f'Invalid {values}')
        return list(zip(names, numbers))

    x = vector('Xdescriptions', 'Decision Vector:')
    f = vector('Fdescriptions', 'Constraint_Vector')
    matches = [(name, value) for name, value in f if ': match point ' in name]
    if not matches or len(dict(matches)) != len(matches) or len(dict(x)) != len(x):
        raise ValueError('Need unique decision names and match-point rows')
    errors = [abs(float(field(key))) for key in ('with violation ', 'with unhappiness ')]
    if not all(map(math.isfinite, errors)):
        raise ValueError('Nonfinite feasibility metrics')
    return x, dict(matches), max(errors)


def setting(text, key, default):
    values = re.findall(rf'^{key}[ \t]+(\S+)', text, re.M)
    if len(values) > 1:
        raise ValueError(f'Duplicate {key}')
    return values[0] if values else default


def put(text, key, value):
    line = f'{key} {value}'
    updated, count = re.subn(rf'^{key}[ \t]+.*$', line, text, flags=re.M)
    return updated if count else line + '\n' + text


def replay_options(source, vector, level):
    global_options, *journeys = source.split('BEGIN_JOURNEY')
    if setting(global_options, 'integratorType', '1') != '1':
        raise ValueError('This comparison requires fixed-step integration')
    if setting(global_options, 'propagatorType', '0') != '1':
        raise ValueError('This comparison requires integrated propagation')
    global_options = put(global_options, 'run_inner_loop', 0)
    global_options = put(global_options, 'generate_forward_integrated_ephemeris', 0)

    def refine(text, key):
        step = float(setting(text, key, '86400')) / (2 ** level)
        if not math.isfinite(step) or step <= 0:
            raise ValueError('Invalid integration step')
        return put(text, key, step), step

    global_options, default = refine(global_options, 'integration_time_step_size')
    trials = [[] for _ in journeys]
    for name, value in vector:
        match = re.fullmatch(r'j(\d+)(.+)', name)
        if not match or int(match[1]) >= len(journeys):
            raise ValueError(f'Cannot map decision {name}')
        trials[int(match[1])].append(f'{match[2]} ,{value:.17g}')
    steps = []
    for i, text in enumerate(journeys):
        if setting(text, 'override_PropagatorType', '0') == '1' and setting(text, 'propagatorType', '0') != '1':
            raise ValueError('A journey overrides integrated propagation')
        step = default
        if setting(text, 'override_integration_step_size', '0') == '1':
            text, step = refine(text, 'integration_step_size')
        steps.append(step)
        block = 'BEGIN_TRIALX\n' + '\n'.join(trials[i]) + '\nEND_TRIALX'
        text, count = re.subn(r'BEGIN_TRIALX.*?END_TRIALX', lambda _: block, text, flags=re.S)
        if count == 0 and 'END_JOURNEY' in text:
            text = text.replace('END_JOURNEY', block + '\nEND_JOURNEY', 1)
        elif count != 1:
            raise ValueError('Invalid journey trial block')
        journeys[i] = text
    return 'BEGIN_JOURNEY'.join([global_options] + journeys), steps


def compare(exe, options, report, output, levels=3, tolerance=None, timeout=300):
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('Require a positive finite timeout')
    source = options.read_text(encoding='utf8')
    vector, previous, original_error = read_report(report)
    if tolerance is None:
        tolerance = float(setting(source, '(?:NLP|snopt)_feasibility_tolerance', '1e-5'))
    if not math.isfinite(tolerance) or tolerance <= 0 or levels < 2:
        raise ValueError('Require at least two levels and a positive finite tolerance')
    output.mkdir(parents=True)
    passed = original_error <= tolerance and not report.name.startswith('FAILURE_')
    rows = []
    for level in range(levels):
        text, steps = replay_options(source, vector, level)
        folder = output / f'level-{level}'
        folder.mkdir()
        path = folder / 'replay.emtgopt'
        path.write_text(text, encoding='utf8')
        # Preserve the same working directory and data paths as the source run.
        with (folder / 'run.log').open('w', encoding='utf8') as log:
            subprocess.run([exe, '--output-dir', folder, path], stdout=log, stderr=subprocess.STDOUT,
                           check=True, timeout=timeout)
        log = (folder / 'run.log').read_text(encoding='utf8', errors='replace')
        if 'EMTG run complete.' not in log or 'SPICE failed' in log or 'Initial guess missing value' in log:
            raise ValueError(f'Incomplete replay in {folder}')
        result, = folder.glob('*.emtg')
        actual, matches, error = read_report(result)
        if (len(actual) != len(vector) or matches.keys() != previous.keys()
                or any(a != b or not math.isclose(x, y, rel_tol=1e-13, abs_tol=1e-13)
                       for (a, x), (b, y) in zip(vector, actual))):
            raise ValueError(f'Replay changed the vector or match rows in {folder}')
        change = {key: abs(value - previous[key]) for key, value in matches.items()}
        worst = max(change, key=change.get)
        residual = max(map(abs, matches.values()))
        ok = (max(error, residual, change[worst]) <= tolerance
              and not result.name.startswith('FAILURE_'))
        rows.append(dict(level=level, journey_steps_seconds=steps, feasibility_error=error,
                         max_match=residual, max_change=change[worst], largest_change_row=worst, passed=ok))
        passed = passed and ok
        previous = matches
    summary = dict(passed=passed, tolerance=tolerance, original_error=original_error, levels=rows)
    (output / 'convergence.json').write_text(json.dumps(summary, indent=2, allow_nan=False) + '\n', encoding='utf8')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    parser.add_argument('options', type=Path)
    parser.add_argument('report', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--levels', type=int, default=3, help='Original step plus successive halvings')
    parser.add_argument('--tolerance', type=float, help='Normalized limit, defaults to mission feasibility tolerance')
    parser.add_argument('--timeout', type=float, default=300, help='Seconds per replay')
    args = parser.parse_args()
    try:
        summary = compare(args.executable.resolve(), args.options, args.report, args.output.resolve(),
                          args.levels, args.tolerance, args.timeout)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps(summary, indent=2))
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
