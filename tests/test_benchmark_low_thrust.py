"""Guard the common inputs and the distinction between solver and mission results."""
from pathlib import Path
import re
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import benchmark_low_thrust as bench  # noqa: E402


@pytest.mark.parametrize('name,phase,journeys', [
    ('mars-fblt', 'FBLT', 1), ('mars-mgalt', 'MGALT', 1),
    ('mars-psbi', 'PSBI', 1), ('mars-psfb', 'PSFB', 1),
    ('earth-return', 'MGALT', 2),
])
def test_common_start(name, phase, journeys, tmp_path):
    feasible = bench.case_options(name + '-feasible', tmp_path)
    mass = bench.case_options(name + '-mass', tmp_path)
    assert feasible.replace('NLP_solver_mode 0', 'NLP_solver_mode 1').replace(
        'snopt_major_iterations 60', 'snopt_major_iterations 500') == mass
    assert 'NLP_solver_mode 1\n' in mass and 'snopt_major_iterations 500\n' in mass
    for line in ('NLP_solver_type 2', 'run_inner_loop 3', 'enable_NLP_chaperone 0',
                 'objective_type 2', 'NLP_feasibility_tolerance 1e-08',
                 f'universe_folder {tmp_path.as_posix()}/'):
        assert mass.splitlines().count(line) == 1
    assert 'IPOPT_scaling_method' not in mass and 'C:/emtg/' not in mass
    source = (bench.ROOT / 'testatron/tests' / bench.SOURCES[name]).read_text(encoding='utf8')
    trials = re.findall(r'BEGIN_TRIALX\n(.*?)END_TRIALX', mass, re.S)
    assert len(trials) == journeys == mass.count('BEGIN_JOURNEY')
    assert trials == re.findall(r'BEGIN_TRIALX\n(.*?)END_TRIALX', source, re.S)
    assert all(f'p0{phase}:' in trial and trial.count(' u_x ') == 20 for trial in trials)
    if journeys == 2:
        assert 'stage_after_arrival 1\n' in mass and 'destination_list 4 3\n' in mass
        assert 'SpacecraftOptionsFile default_2stage.emtg_spacecraftopt\n' in mass
        assert (bench.ROOT / 'testatron/HardwareModels/default_2stage.emtg_spacecraftopt').is_file()


LOG = """Completed loading SPICE kernels.
Number of Iterations....: 60
Objective...............: 0 0
Constraint violation....: 1e-10 1e-4
Dual infeasibility......: 2e-8 0.02
EXIT: Maximum Number of Iterations Exceeded.
EMTG run complete.
"""
REPORT = """Journey: 0
Spacecraft: Final mass including propellant margin (kg): 1010
Flight time (y): 1.2
J = -0.202
with violation -1e-10
with unhappiness 0
Was first NLP solve feasible: 0
Mission result source: feasible initial guess (before solution attempts)
"""


def test_preserved_start_is_not_solver_recovery(tmp_path):
    path = tmp_path / 'mission.emtg'
    path.write_text(REPORT, encoding='utf8')
    row = bench.metrics('mars-psbi-feasible', LOG, path)
    assert row['feasible'] == row['retained_initial_guess'] == 1
    assert row['first_solve_feasible'] == 0
    assert row['ipopt_primal'] == 1e-4 and row['ipopt_dual'] == 0.02
    assert row['constraint_violation'] == 1e-10
    with pytest.raises(AssertionError):
        bench.check_result(row)


def test_bad_measurements_are_harness_failures(tmp_path):
    path = tmp_path / 'mission.emtg'
    path.write_text(REPORT, encoding='utf8')
    with pytest.raises(ValueError, match='journey'):
        bench.metrics('earth-return-feasible', LOG, path)
    for bad in ('SPICE failed\n' + LOG, LOG.replace('0.02', 'nan'), LOG + LOG,
                LOG.replace('Iterations....: 60', 'Iterations....: 61')):
        with pytest.raises(ValueError):
            bench.metrics('mars-psbi-feasible', bad, path)


def test_no_reuse_of_previous_run(tmp_path):
    with pytest.raises(FileExistsError):
        bench.run(tmp_path / 'unused', tmp_path, check=False)
