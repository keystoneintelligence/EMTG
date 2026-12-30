"""Exercise independent scaling attempts and compare the published physical trajectory."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from benchmark_ipopt_scaling import case_options, prepare
from check_ipopt_feasible_start import ROOT


def main(executable, root):
    universe = root / 'u'
    prepare(universe)

    def run(name, options, *flags, reject=False, overrides=''):
        work = root / name
        work.mkdir()
        (work / 'case.emtgopt').write_text(options, encoding='utf8')
        if overrides:
            (work / 'ipopt.opt').write_text(overrides, encoding='ascii')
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
        if flags and f"Number of solution attempts: {log.count('IPOPT scaling attempt ')}\n" not in data:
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
        cost, xf, log = run(name + '-retry', case, retry, 'scalatron')
        if log.count('IPOPT scaling attempt ') != 1 or (cost, xf) != first[:2]:
            raise AssertionError(log)

    seed = (f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
            f'universe_folder {universe.as_posix()}/\n'
            + (ROOT / 'tests/fixtures/feasible_earth_mars.emtgopt').read_text(encoding='utf8'))
    for mode in (0, 1):
        options = seed.replace('NLP_solver_mode 1', f'NLP_solver_mode {mode}')
        options = options.replace('NLP_iteration_limit 2000', 'NLP_iteration_limit 0')
        _, _, log = run(f'limit-{mode}', options, retry, 'gradient',
                        overrides='bound_push 0.01\nbound_frac 0.01\n')
        if (log.count('Maximum Number of Iterations Exceeded') != 2
                or 'IPOPT scaling selection: 0 feasible=1 accepted=0' not in log):
            raise AssertionError(log)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(sys.argv[1]).resolve(), Path(tmp))
