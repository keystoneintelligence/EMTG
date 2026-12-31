"""Verify IPOPT option-file isolation and explicit overrides on Earth–Mars."""
from pathlib import Path
import json
import re
import subprocess
import sys
import tempfile

from benchmark_ipopt_scaling import case_options, prepare


def main(executable, root):
    prepare(root / 'u')
    options = case_options('mars', root / 'u')

    def run(name, setting='', *flags, reject=False):
        work = root / name
        work.mkdir()
        (work / 'case.emtgopt').write_text(setting + options, encoding='utf8')
        if name != 'clean':
            (work / 'ipopt.opt').write_text('max_iter 0\n', encoding='ascii')
        result = subprocess.run([executable, '--output-dir', work, *flags, 'case.emtgopt'],
                                cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors='replace', timeout=90)
        log = result.stdout
        if name.startswith('zero-runtime-'):
            if (result.returncode != 2 or 'NLP_max_run_time' not in log
                    or list(work.glob('*.result.json')) or list(work.glob('*.emtg'))):
                raise AssertionError(log)
            return
        if reject:
            if result.returncode == 0 or list(work.glob('*.emtg')) or 'IPOPT' not in log:
                raise AssertionError(log)
            return
        iterations = re.search(r'Number of Iterations\.*:\s*(\d+)', log)
        if result.returncode or not iterations or 'EMTG run complete.' not in log:
            raise AssertionError(log[-1500:])
        report, = work.glob('*.emtg')
        outcome = json.loads((work / 'FilamentMars.result.json').read_text(encoding='utf8'))
        if [a['iteration_count'] for a in outcome['attempts']] != [
                int(n) for n in re.findall(r'Number of Iterations\.*:\s*(\d+)', log)]:
            raise AssertionError(outcome)
        if name == 'clean' and (outcome['termination_reason'] != 'converged'
                                or not outcome['converged'] or outcome['raw_solver_code'] != 0
                                or outcome['attempts'][0]['last_dual_infeasibility'] is None):
            raise AssertionError(outcome)
        print(name, iterations[1], report.name, flush=True)
        return int(iterations[1]), report.read_text(encoding='utf8'), log

    for key in ('NLP_max_run_time', 'snopt_max_run_time'):
        run('zero-runtime-' + key, f'{key} 0\n')
    clean, _, log = run('clean')
    ambient, report, ambient_log = run('ambient')
    if not clean or clean != ambient or any('EXIT: Optimal Solution Found.' not in s for s in (log, ambient_log)):
        raise AssertionError('A working-directory ipopt.opt changed the solve')
    if 'IPOPT options file: none' not in report or 'Ignoring local ipopt.opt' not in ambient_log:
        raise AssertionError('Missing default configuration record')
    if (root / 'clean/XFfile.csv').read_bytes() != (root / 'ambient/XFfile.csv').read_bytes():
        raise AssertionError('Ambient solver options changed the physical trajectory')

    limited, report, log = run('legacy', 'IPOPT_options_file ipopt.opt\n')
    if limited or 'EXIT: Maximum Number of Iterations Exceeded' not in log or 'max_iter 0' not in report:
        raise AssertionError(log[-1500:])
    named = root / 'explicit overrides.opt'
    named.write_text('# local note\nmax_iter 2\n', encoding='ascii')
    for result in (run('named', f'IPOPT_options_file {named}\n'),
                   run('cli', 'IPOPT_options_file ipopt.opt\n', '--ipopt-options-file', named)):
        if (result[0] != 2 or named.name not in result[1] or 'IPOPT file override: max_iter 2' not in result[1]
                or 'local note' in result[1]):
            raise AssertionError('Missing explicit overrides or incorrect precedence')
    if f'IPOPT_options_file {named}\n' not in (root / 'cli/FilamentMars.emtgopt').read_text(encoding='utf8'):
        raise AssertionError('CLI override missing from saved mission options')
    disabled, report, _ = run('disabled', 'IPOPT_options_file ipopt.opt\n', '--ipopt-options-file', 'none')
    if disabled != clean or 'IPOPT options file: none' not in report:
        raise AssertionError('CLI could not disable file overrides')
    _, _, comparison = run('compare', f'IPOPT_options_file {named}\n', '--ipopt-compare-with', 'gradient')
    if re.findall(r'Number of Iterations\.*:\s*(\d+)', comparison) != ['2', '2']:
        raise AssertionError('Independent scaling attempts did not share the override')
    run('missing', 'IPOPT_options_file absent.opt\n', reject=True)
    run('blank', 'IPOPT_options_file\n', reject=True)
    run('directory', 'IPOPT_options_file .\n', reject=True)
    run('missing-compare', 'IPOPT_options_file absent.opt\n', '--ipopt-compare-with', 'gradient', reject=True)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temporary:
        main(Path(sys.argv[1]).resolve(), Path(temporary))
