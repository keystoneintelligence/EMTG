"""Exercise IPOPT's own scaling diagnostics on a real linear time objective."""
from pathlib import Path
import math
import re
import subprocess
import sys
import tempfile

from benchmark_ipopt_scaling import METHODS, case_options, prepare, run
from benchmark_low_thrust import check_result


def check(executable, directory, options, expected):
    directory.mkdir()
    (directory / 'case.emtgopt').write_text('IPOPT_options_file ipopt.opt\n' + options, encoding='utf8')
    (directory / 'ipopt.opt').write_text(
        'print_user_options yes\nderivative_test first-order\nderivative_test_print_all yes\n'
        'point_perturbation_radius 0\n', encoding='ascii')
    result = subprocess.run([executable, '--output-dir', directory, 'case.emtgopt'],
                            cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors='replace', timeout=60)
    log = result.stdout
    if result.returncode or 'SPICE failed' in log or 'EMTG run complete.' not in log:
        raise AssertionError(log)
    # Read the option echoed by IPOPT, independent of the EMTG status line.
    if not re.search(r'^\s*nlp_scaling_method\s*=\s*' + expected + r'\s+yes\b', log, re.M):
        raise AssertionError(log)
    summary = re.search(r'^Objective\.+:\s+(\S+)\s+(\S+)', log, re.M)
    gradient = re.search(r'grad_f\[\s*4\]\s*=\s*(\S+)\s*~\s*(\S+)', log)
    if not summary or not gradient:
        raise AssertionError(log)
    derivative, difference = map(float, gradient.groups())
    scaled, raw = map(float, summary.groups())
    if not (0 < derivative < 0.1 and math.isclose(derivative, difference, rel_tol=1.e-5)):
        raise AssertionError(f'Unexpected time derivative {gradient.groups()}')
    # The only nonzero objective entry is linear in the scaled flight time.
    # Losing A, inverting twice or dropping SetIpoptProblemScaling fails here.
    multiplier = 1 / derivative if expected == 'user-scaling' else 1.
    if not raw or not math.isclose(scaled, multiplier * raw, rel_tol=1.e-10):
        raise AssertionError(f'{expected} objective {scaled} vs {multiplier} * {raw}')
    report, = directory.glob('*.emtg')
    # A zero-iteration solve may publish the original feasible trajectory.
    # In that case compare the actual solver endpoint to its own statistic.
    text = report.read_text(encoding='utf8')
    label = (r'^Objective function value from first NLP solve: ' if
             'Mission result source: feasible initial guess' in text else r'^J = ')
    mission_j = float(re.search(label + r'(\S+)', text, re.M)[1])
    if not math.isclose(mission_j, raw, rel_tol=1.e-10):
        raise AssertionError('IPOPT scaling leaked into the mission objective')


def main():
    executable = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        prepare(root / 'u')
        # Measure a single iterate, independent of the eventual local solution.
        options = case_options('mars-time', root / 'u').replace(
            'NLP_iteration_limit 2000', 'NLP_iteration_limit 0')
        for name, setting, expected in (
            ('legacy', 'enable_Scalatron 1', 'none'),
            ('off', 'IPOPT_scaling_method 0', 'none'),
            ('pjrn', 'enable_Scalatron 0\nIPOPT_scaling_method 1', 'user-scaling'),
            ('native', 'IPOPT_scaling_method 2', 'gradient-based'),
        ):
            check(executable, root / name, setting + '\n' + options, expected)

        # Exercise each scaling method on both parallel shooting and a staged
        # transfer. Check physical recovery independently of retained seeds.
        for case in ('mars-psbi-mass', 'earth-return-feasible'):
            common = case_options(case, root / 'u')
            for method in METHODS:
                check_result(run(executable, root / case / method, case, common, method))


if __name__ == '__main__':
    main()
