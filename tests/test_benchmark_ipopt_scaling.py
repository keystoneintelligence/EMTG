"""Controls and report parsing for the optional real-mission scaling comparison."""
from pathlib import Path
import sys

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import benchmark_ipopt_scaling as bench  # noqa: E402


def test_case_inputs(tmp_path):
    cases = {case: bench.case_options(case, tmp_path) for case in (*bench.DEFAULT_CASES, 'asteroid-full')}
    for options in cases.values():
        assert 'run_inner_loop 3\n' in options and 'NLP_solver_type 2\n' in options
        assert 'BEGIN_TRIALX\n' in options and 'enable_NLP_chaperone 0\n' in options
        assert 'IPOPT_scaling_method' not in options
    assert cases['mars'].replace('tolerance 0.002', 'tolerance 1e-8') == cases['mars-tight']
    assert cases['mars'].replace('objective_type 2', 'objective_type 1') == cases['mars-time']
    assert 'epoch ,54444.' in cases['mars-offset'] and 'virtual chemical fuel ,588.' in cases['mars-offset']
    legal = cases['mars-offset-legal']
    assert legal.count('DLA_bounds -28.5 28.5\n') == 1
    assert legal.replace('DLA_bounds -28.5 28.5\n', '') == cases['mars-offset'].replace(
        'DEC of departure asymptote ,0.72559650623924021318',
        'DEC of departure asymptote ,0.3490658503988659')
    assert 'perturb_thirdbody 0\n' in cases['asteroid-reduced']
    assert 'perturb_thirdbody 1\n' in cases['asteroid-full']


LOG = """Completed loading SPICE kernels.
IPOPT scaling method: user-scaling (Scalatron PJRN)
Number of Iterations....: 300
Objective...............: -0.2 -0.674239756
Constraint violation....: 1e-7 1.47289e-5
Dual infeasibility......: 1e-8 0.01
Number of objective function evaluations             = 389
Number of objective gradient evaluations             = 301
Total seconds in IPOPT                               = 33.049
EXIT: Maximum Number of Iterations Exceeded.
EMTG run complete.
"""
REPORT = """Journey: 0
Spacecraft: Final mass including propellant margin (kg): 1685.59939
Flight time (y): 6.33
J = -0.674239756
with violation -1.47289e-5
with unhappiness 0.0
Was first NLP solve feasible: 0
"""


def test_keeps_failed_attempt_separate_from_missing_measurements():
    row = bench.metrics('asteroid-reduced', LOG, REPORT, 'scalatron')
    assert row['feasible'] == 0 and row['ipopt_status'] == 'Maximum Number of Iterations Exceeded.'
    assert row['first_solve_feasible'] == 0 and row['retained_initial_guess'] == 0
    assert row['constraint_violation'] == 1.47289e-5 and row['bound_violation'] == 0
    assert row['ipopt_primal'] == 1.47289e-5 and row['ipopt_dual'] == 0.01
    assert row['ipopt_objective'] == -0.674239756
    assert row['iterations'] == 300 and row['gradient_evals'] == 301
    with pytest.raises(ValueError, match='Nonfinite'):
        bench.metrics('asteroid-reduced', LOG, REPORT.replace('-1.47289e-5', 'nan'), 'scalatron')
    with pytest.raises(ValueError, match='journey'):
        bench.metrics('asteroid-reduced', LOG, '', 'scalatron')
    with pytest.raises(ValueError, match='Expected one'):
        bench.metrics('asteroid-reduced', LOG, REPORT, 'ipopt')


@pytest.mark.parametrize('first, retained', [(0, 1), (1, 1), (1, 0)])
def test_published_feasibility_and_first_solve_are_distinct(first, retained):
    report = REPORT.replace('feasible: 0', f'feasible: {first}').replace('-1.47289e-5', '1e-10')
    if retained:
        report += 'Mission result source: feasible initial guess (before solution attempts)\n'
    row = bench.metrics('asteroid-reduced', LOG, report, 'scalatron')
    assert row['feasible'] == 1
    assert row['first_solve_feasible'] == first
    assert row['retained_initial_guess'] == retained
    assert row['ipopt_status'] == 'Maximum Number of Iterations Exceeded.'


@pytest.mark.parametrize('case', bench.DEFAULT_CASES)
def test_runs_vary_only_the_scaling_method(tmp_path, monkeypatch, case):
    common = bench.case_options(case, tmp_path)
    feasible = case.endswith('-feasible')
    journeys = 2 if case.startswith('earth-return') else 1

    def simulate(command, *, cwd, stdout, **kwargs):
        mode = bench.METHODS[cwd.name]
        assert (cwd / 'case.emtgopt').read_text(encoding='utf8') == f'IPOPT_scaling_method {mode[0]}\n' + common
        assert not (cwd / 'ipopt.opt').exists()
        log = LOG.replace('Iterations....: 300', 'Iterations....: 60') if feasible else LOG
        stdout.write(log.replace('user-scaling (Scalatron PJRN)', mode[1]).encode())
        (cwd / 'FAILURE_FilamentMars.emtg').write_text(REPORT + 'Journey: 1\n' * (journeys - 1), encoding='utf8')

    monkeypatch.setattr(bench.subprocess, 'run', simulate)
    for method in bench.METHODS:
        row = bench.run(Path('EMTGv9'), tmp_path / method, case, common, method)
        assert row['feasible'] == 0
        assert row['mode'] == ('FeasiblePoint' if feasible else 'Optimize')
        assert row['journeys'] == journeys
    with pytest.raises(FileExistsError):
        bench.run(Path('EMTGv9'), tmp_path / 'emtg', case, common, 'emtg')


def test_includes_all_low_thrust_pairs(tmp_path):
    assert len(set(bench.DEFAULT_CASES)) == len(bench.DEFAULT_CASES) == 16
    for case in bench.low_thrust.CASES:
        assert case in bench.DEFAULT_CASES
        assert bench.case_options(case, tmp_path) == bench.low_thrust.case_options(case, tmp_path)
