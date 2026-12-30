"""Check IPOPT's unscaled stationarity limits on a feasible Earth-Mars transfer."""
from pathlib import Path
import re
import sys
import tempfile

from check_ipopt_feasible_start import ROOT, run
from prepare_test_ephemeris import prepare


def check_limits(log, expected):
    for key, target in zip(('dual_inf_tol', 'acceptable_dual_inf_tol'), expected):
        match = re.search(rf'^\s*{key}\s*=\s*(\S+)', log, re.M)
        actual = float(match[1]) if match else None
        if actual != target:
            raise AssertionError((key, actual, target, log))


def check(executable, root):
    prepare(root / 'u')
    options = (f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
               f'universe_folder {(root / "u").as_posix()}/\n'
               + (ROOT / 'tests/fixtures/feasible_earth_mars.emtgopt').read_text(encoding='utf8'))
    settings = 'max_iter 0\nprint_user_options yes\n'
    tight = options.replace('NLP_optimality_tolerance 0.002', 'NLP_optimality_tolerance 2.5e-7')
    check_limits(run(executable, root / 'tight', tight, settings), (2.5e-7, 2.5e-7))
    feasibility = options.replace('NLP_solver_mode 1', 'NLP_solver_mode 0')
    check_limits(run(executable, root / 'feasibility', feasibility, settings), (None, None))

    # Isolate stationarity at the initial point. Amplify multiplier scaling
    # and relax complementarity so all other convergence tests can pass.
    settings += ('bound_push 1e-12\nbound_frac 1e-12\nslack_bound_push 1e-12\n'
                 'slack_bound_frac 1e-12\ns_max 1e-8\nbound_mult_init_val 1e6\n'
                 'compl_inf_tol 1e10\n')
    strict = run(executable, root / 'strict', options, settings)
    check_limits(strict, (0.002, 0.002))
    overall = re.search(r'^Overall NLP error\.+:\s+(\S+)', strict, re.M)
    dual = re.search(r'^Dual infeasibility\.+:\s+\S+\s+(\S+)', strict, re.M)
    if not (overall and dual and float(overall[1]) < 0.002 < float(dual[1])):
        raise AssertionError(strict)
    if 'EXIT: Maximum Number of Iterations Exceeded' not in strict:
        raise AssertionError(strict)

    # Explicit ipopt.opt settings must still take precedence. With no
    # iterations the solver evaluates exactly the same starting point.
    relaxed = run(executable, root / 'relaxed', options,
                  settings + 'dual_inf_tol 1\nacceptable_dual_inf_tol 1e10\n')
    check_limits(relaxed, (1, 1e10))
    if 'EXIT: Optimal Solution Found.' not in relaxed:
        raise AssertionError(relaxed)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-dual-') as directory:
        check(Path(sys.argv[1]).resolve(), Path(directory))
