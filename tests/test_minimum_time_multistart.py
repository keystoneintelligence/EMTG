"""Test preservation, selection and failure handling of minimum-time starts."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import minimum_time_multistart as multi  # noqa: E402


MISSION = """objective_type 1
run_inner_loop 3
total_flight_time_bounds 1 1000
BEGIN_JOURNEY
BEGIN_TRIALX
p0FBLT: phase flight time ,999
p0FBLT: step 0 u_x,0.6
END_TRIALX
END_JOURNEY
"""


def test_times():
    source = MISSION + MISSION[MISSION.index('BEGIN_JOURNEY'):]
    original, changed = multi.starts(source, ['90,180', '90.0,180'])
    assert original == source
    assert changed == source.replace(',999', ',90', 1).replace(',999', ',180')
    for invalid in ['1', '0,1', '1,nan', '-1,2', '1,inf']:
        with pytest.raises(ValueError):
            multi.starts(source, [invalid])
    with pytest.raises(ValueError):
        multi.starts(source.replace('objective_type 1', 'objective_type 2'), ['1,1'])


def test_best_feasible(tmp_path, monkeypatch):
    source = tmp_path / 'mission.emtgopt'
    source.write_text(MISSION, encoding='utf8')

    def fake(args, **kwargs):
        directory = args[-2]
        day = float(multi.DURATION.search(args[-1].read_text())[0].split(',')[1])
        if day == 2:
            raise subprocess.TimeoutExpired('solver', 3)
        name = 'FAILURE_bad.emtg' if day == 3 else 'ok.emtg'
        (directory / name).write_text(f'Flight time (y): {day / 365.25}\nJ = {day}\n'
                                      'with violation 0\nwith unhappiness 0\n', encoding='utf8')
        return subprocess.CompletedProcess(args, 0, 'EMTG run complete.')

    monkeypatch.setattr(subprocess, 'run', fake)
    directory = tmp_path / 'comparison'
    results = multi.solve('emtg', source, directory, ['2', '3', '85', '500'], 3)
    assert results['best']['days'] == pytest.approx(85)
    assert 'error' in results['runs'][1]
    assert json.loads((directory / 'results.json').read_text()) == results
    assert source.read_text() == MISSION
    with pytest.raises(FileExistsError):
        multi.solve('emtg', source, directory, ['1'], 3)
    source.write_text(MISSION.replace(',999', ',3'), encoding='utf8')
    assert multi.solve('emtg', source, tmp_path / 'failed', ['2'], 3)['best'] is None
    source.write_text(MISSION.replace(',999', ',5'), encoding='utf8')
    assert multi.solve('emtg', source, tmp_path / 'preserve', ['7'], 3)['best']['directory'] == 'start-000'
