"""Diversify direct EMTG Optimize starts using the mission's own phase bounds."""
import argparse
from itertools import chain
import json
import math
from pathlib import Path
import re
import subprocess

from minimum_time_multistart import read_result


DAY = 86400
TIMING_ROWS = ('Mission flight time bounds', 'journey flight time bounds',
               'journey arrival date bounds', 'journey departure date bounds')
TIME = re.compile(r'^(p\d+[^,]*: phase flight time\s*,\s*)(\S+)(.*)$')


def trial(text):
    """Map journey-local trial entries to the exact global X descriptions."""
    settings = {}
    phases = {}
    journey = -1
    inside = False
    for index, line in enumerate(text.splitlines()):
        if line.strip() == 'BEGIN_JOURNEY':
            journey += 1
        elif journey == -1:
            parts = line.split()
            if len(parts) >= 2:
                settings[parts[0]] = parts[1]
        elif line.strip() in ('BEGIN_TRIALX', 'END_TRIALX'):
            inside = line.strip() == 'BEGIN_TRIALX'
        elif inside and (match := TIME.fullmatch(line)):
            name = f'j{journey}' + match[1].split(',')[0].strip()
            days = float(match[2])
            if name in phases or not math.isfinite(days):
                raise ValueError(f'Duplicate or nonfinite trial time for {name}')
            phases[name] = (index, days)
    if (settings.get('run_inner_loop') != '3' or settings.get('NLP_solver_mode', '1') != '1'
            or not phases):
        raise ValueError('Expected a direct Optimize mission with phase flight times in trialX')
    return phases


def replace_days(text, phases, days):
    lines = text.splitlines(keepends=True)
    for (index, _), value in zip(phases.values(), days):
        lines[index] = TIME.sub(lambda m: m[1] + format(value, '.17g') + m[3], lines[index])
    return ''.join(lines)


def time_bounds(path, phases):
    """Use EMTG's physical X and evaluated time rows, including waits and epochs."""
    bounds = {}
    violations = []
    functions = False
    for row in path.read_text(encoding='utf8').splitlines():
        if row.startswith('Xindex,'):
            continue
        if row.startswith('Findex,'):
            functions = True
            continue
        # Some descriptions contain commas. Numeric columns are at the right.
        description, *values = row.split(',', 1)[1].rsplit(',', 3 if functions else 4)
        if functions and not description.endswith(TIMING_ROWS):
            continue
        if not functions and not description.endswith(': phase flight time'):
            continue
        lo, hi, *_, value = map(float, values)
        if not all(map(math.isfinite, (lo, hi, value))) or lo > hi:
            raise ValueError(f'Invalid bounds or evaluation for {description}')
        if functions:
            if value < lo - 1e-12 or value > hi + 1e-12:
                violations.append(description)
        else:
            if (description in bounds or description not in phases or
                    not math.isclose(value / DAY, phases[description][1], rel_tol=1e-11, abs_tol=1e-12)):
                raise ValueError(f'Trial time does not match EMTG for {description}')
            bounds[description] = (lo / DAY, hi / DAY)
            if not lo <= value <= hi:
                violations.append(description)
    if not functions or bounds.keys() != phases.keys():
        raise ValueError('Incomplete or mismatched EMTG phase descriptions')
    return [bounds[name] for name in phases], violations


def allocations(bounds, original, count, total=None):
    """Sample bounded splits without a Cartesian product or changing wait times."""
    free = [i for i, (lo, hi) in enumerate(bounds) if hi > lo]
    if total is None and len(free) > 1:
        total = math.fsum(original)
    if total is not None and not (sum(lo for lo, _ in bounds) <= total <= sum(hi for _, hi in bounds)):
        raise ValueError('Requested phase total is outside the combined phase bounds')
    if not free:
        return
    seen = {tuple(round(v, 10) for v in original)}
    for sample in range(count):
        days = [lo for lo, _ in bounds]
        # Rotate the first sampled phase in higher dimensions. At each step
        # leave enough time and capacity for all remaining phases.
        shift = sample % len(free) if len(free) > 2 else 0
        order = free[shift:] + free[:shift]
        remaining = None if total is None else total - math.fsum(days)
        capacity = math.fsum(bounds[i][1] - bounds[i][0] for i in free)
        for position, i in enumerate(order):
            width = bounds[i][1] - bounds[i][0]
            capacity -= width
            fraction = (sample + 1) / (count + 1)
            if position:
                fraction = (fraction + position * (math.sqrt(5) - 1) / 2) % 1
            if remaining is None:
                days[i] += fraction * width
            else:
                lower = max(0., remaining - max(0., capacity))
                upper = min(width, remaining)
                delta = remaining if position == len(order) - 1 else lower + fraction * (upper - lower)
                days[i] += delta
                remaining -= delta
        key = tuple(round(v, 10) for v in days)
        if key not in seen:
            seen.add(key)
            yield days


def run(executable, directory, text, timeout, probe=False):
    directory.mkdir()
    if probe:
        phases = trial(text)
        text, changed = re.subn(r'^[ \t]*run_inner_loop[ \t]+3\b', 'run_inner_loop 0', text, flags=re.M)
        if changed != 1:
            raise ValueError('Expected exactly one direct solver setting')
    path = directory / 'input.emtgopt'
    path.write_text(text, encoding='utf8')
    with (directory / 'run.log').open('w', encoding='utf8') as log:
        result = subprocess.run([executable, '--output-dir', directory, path], timeout=timeout,
                                stdout=log, stderr=subprocess.STDOUT)
    log = (directory / 'run.log').read_text(encoding='utf8', errors='replace')
    if (result.returncode or 'EMTG run complete.' not in log or 'SPICE failed' in log
            or 'Initial guess missing value' in log):
        raise ValueError(f'Incomplete EMTG run in {directory.name} (exit {result.returncode})')
    row = read_result(directory)
    row['feasible'] = row['feasible'] and 'Acquired feasible point ' in log
    row['directory'] = directory.name
    row['termination'] = next((line[6:] for line in log.splitlines() if line.startswith('EXIT: ')), None)
    row['retained_input'] = 'Retaining feasible initial guess' in log
    if probe:
        return row, time_bounds(directory / 'XFfile.csv', phases)
    return row


def solve(executable, source, output, count, timeout, total=None):
    if (count <= 0 or not math.isfinite(timeout) or timeout <= 0 or
            (total is not None and (not math.isfinite(total) or total <= 0))):
        raise ValueError('Supply positive finite start count, timeout and optional phase total')
    text = source.read_text(encoding='utf8')
    phases = trial(text)
    original = [days for _, days in phases.values()]
    output.mkdir(parents=True)
    seed, (bounds, violations) = run(executable, output / 'input', text, timeout, probe=True)
    seed.update(phase_days=original, timing_violations=violations)
    runs = []
    # Always include the unmodified mission, even if its original guess needs recovery.
    candidates = chain([original], allocations(bounds, original, count, total))
    for i, days in enumerate(candidates):
        row = dict(phase_days=days, feasible=False)
        runs.append(row)
        try:
            options = text if not i else replace_days(text, phases, days)
            if i:
                row['probe'] = f'probe-{i:03d}'
                _, (_, errors) = run(executable, output / f'probe-{i:03d}', options, timeout, probe=True)
                if errors:
                    row['skipped'] = errors
                    continue
            row.update(run(executable, output / f'start-{i:03d}', options, timeout))
        except (ValueError, OSError, StopIteration, subprocess.TimeoutExpired) as error:
            row['error'] = str(error) or 'Incomplete result'
    # A feasible report and a converged solver exit are distinct. Preserve the
    # feasible input even if no solver returned a better feasible trajectory.
    best = min((r for r in [seed, *runs] if r['feasible']), key=lambda r: r['objective'], default=None)
    result = dict(phases=list(phases), bounds_days=bounds, input=seed, runs=runs, best=best)
    (output / 'results.json').write_text(json.dumps(result, indent=2, allow_nan=False) + '\n', encoding='utf8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    parser.add_argument('options', type=Path)
    parser.add_argument('--output', type=Path, required=True, help='New output directory')
    parser.add_argument('--additional-starts', type=int, required=True, help='Maximum extra trial/solve pairs')
    parser.add_argument('--total-days', type=float, help='Sum of phase durations for new starts, excluding waits')
    parser.add_argument('--timeout', type=float, default=1200, help='Wall seconds per EMTG invocation')
    args = parser.parse_args()
    try:
        result = solve(args.executable.resolve(), args.options, args.output.resolve(),
                       args.additional_starts, args.timeout, args.total_days)
    except (ValueError, OSError, StopIteration, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(result['best']))
    return 0 if result['best'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
