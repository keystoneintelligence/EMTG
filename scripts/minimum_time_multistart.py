"""Run independent direct minimum-time solves and keep the fastest feasible report."""
import argparse
import json
import math
from pathlib import Path
import re
import subprocess


DURATION = re.compile(r'^([^,\n]*: phase flight time\s*,)[^\n]+$', re.M)


def starts(text, guesses):
    settings = {}
    for line in text.split('BEGIN_JOURNEY', 1)[0].splitlines():
        parts = line.split()
        if len(parts) >= 2:
            settings[parts[0]] = parts[1]
    if (settings.get('objective_type') != '1' or settings.get('run_inner_loop') != '3'
            or settings.get('NLP_solver_mode', '1') != '1'):
        raise ValueError('Expected a direct Optimize mission with objective_type 1')
    count = len(DURATION.findall(text))
    if not count:
        raise ValueError('Supply a trial vector with phase flight times')
    result = [text]
    seen = set()
    for guess in guesses:
        times = tuple(float(v) for v in guess.split(','))
        if len(times) != count or any(not math.isfinite(t) or t <= 0 for t in times):
            raise ValueError(f'Each start needs {count} positive finite durations in days')
        if times not in seen:
            seen.add(times)
            values = iter(times)
            result.append(DURATION.sub(lambda m: m[1] + format(next(values), '.17g'), text))
    return result


def read_result(directory):
    report, = directory.glob('*.emtg')
    text = report.read_text(encoding='utf8')

    def scalar(prefix):
        value = float(next(line[len(prefix):] for line in text.splitlines() if line.startswith(prefix)))
        if not math.isfinite(value):
            raise ValueError(f'Nonfinite {prefix}')
        return value

    days = 365.25 * scalar('Flight time (y): ')
    if days <= 0:
        raise ValueError('Invalid flight time')
    return dict(report=report.name, days=days, objective=scalar('J = '),
                violation=abs(scalar('with violation ')), bound_error=abs(scalar('with unhappiness ')),
                feasible=not report.name.startswith('FAILURE_'))


def solve(executable, source, output, guesses, timeout):
    runs = starts(source.read_text(encoding='utf8'), guesses)
    output.mkdir(parents=True)
    records = []
    for index, options in enumerate(runs):
        directory = output / f'start-{index:03d}'
        directory.mkdir()
        path = directory / 'input.emtgopt'
        path.write_text(options, encoding='utf8')
        row = dict(directory=directory.name, feasible=False)
        try:
            # Preserve relative paths to EMTG data and explicitly selected IPOPT settings.
            result = subprocess.run([executable, '--output-dir', directory, path], timeout=timeout,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
            (directory / 'run.log').write_text(result.stdout, encoding='utf8')
            if result.returncode or 'EMTG run complete.' not in result.stdout or 'SPICE failed' in result.stdout:
                raise ValueError(f'Incomplete EMTG run (exit {result.returncode})')
            row['termination'] = next((line[6:] for line in result.stdout.splitlines()
                                       if line.startswith('EXIT: ')), None)
            row.update(read_result(directory))
        except (ValueError, StopIteration, subprocess.TimeoutExpired, OSError) as error:
            row['error'] = str(error) or 'Incomplete result'
        records.append(row)
    # Feasibility belongs to the published trajectory. Its source may be a
    # retained incumbent even if the last IPOPT call exhausted its budget.
    best = min((r for r in records if r['feasible']), key=lambda r: r['days'], default=None)
    summary = dict(best=best, runs=records)
    (output / 'results.json').write_text(json.dumps(summary, indent=2, allow_nan=False) + '\n', encoding='utf8')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    parser.add_argument('options', type=Path)
    parser.add_argument('--output', required=True, type=Path, help='New directory for this comparison')
    parser.add_argument('--days', action='append', required=True, help='Comma-separated phase days, in trial order')
    parser.add_argument('--timeout', type=float, default=1200, help='Seconds per start')
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error('Timeout must be finite and positive')
    try:
        result = solve(args.executable.resolve(), args.options, args.output.resolve(), args.days, args.timeout)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(result['best']))
    return 0 if result['best'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
