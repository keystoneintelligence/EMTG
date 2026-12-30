"""Guard against false integration-step passes."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import check_integration_convergence as study  # noqa: E402


OPTIONS = """propagatorType 1
integratorType 1
integration_time_step_size 120
run_inner_loop 3
BEGIN_JOURNEY
BEGIN_TRIALX
p0: duration,99
END_TRIALX
END_JOURNEY
"""


def test_journey_overrides_and_trial_replacement():
    extra = 'BEGIN_JOURNEY\noverride_integration_step_size 1\nintegration_step_size 24\nEND_JOURNEY\n'
    text, steps = study.replay_options(OPTIONS + extra, [('j0p0: duration', 7), ('j1p0: duration', 8)], 2)
    assert steps == [30, 6]
    assert 'run_inner_loop 0' in text and 'integration_step_size 6.0' in text
    assert 'duration ,7' in text and 'duration ,8' in text and '99' not in text
    with pytest.raises(ValueError):
        study.replay_options(OPTIONS, [('j2p0: duration', 7)], 1)
    with pytest.raises(ValueError):
        study.replay_options(OPTIONS.replace('integratorType 1', 'integratorType 0'), [], 1)


def test_reject_drift_or_missing_decisions(tmp_path, monkeypatch):
    source = tmp_path / 'options'
    source.write_text(OPTIONS)
    report = tmp_path / 'report.emtg'
    data = ('Xdescriptions,j0p0: duration\nDecision Vector:,7\n'
            'Fdescriptions,j0p0: match point x\nConstraint_Vector,8e-6\n'
            'with violation 8e-6\nwith unhappiness 0\n')
    report.write_text(data)

    def fake(args, stdout, **kwargs):
        stdout.write('EMTG run complete.')
        folder = args[-2]
        text = data.replace('8e-6', '-8e-6') if folder.name == 'level-1' else data
        if folder.parent.name == 'changed':
            text = text.replace('Vector:,7', 'Vector:,8')
        (folder / 'run.emtg').write_text(text)

    monkeypatch.setattr(study.subprocess, 'run', fake)
    result = study.compare('solver', source, report, tmp_path / 'drift')
    assert not result['passed'] and result['levels'][1]['max_change'] == pytest.approx(1.6e-5)
    with pytest.raises(ValueError, match='changed'):
        study.compare('solver', source, report, tmp_path / 'changed')
    report.write_text(data.replace('8e-6', 'nan'))
    with pytest.raises(ValueError):
        study.read_report(report)
