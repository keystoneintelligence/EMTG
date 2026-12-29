"""Replay coarse and fine 40-segment asteroid solutions without optimizing."""
import csv
from pathlib import Path
import subprocess
import sys
import tempfile

from check_integration_convergence import compare, replay_options
from prepare_test_ephemeris import ROOT, prepare


def check(exe, root):
    prepare(root / 'u')
    source = ROOT / 'testatron/tests/integration_asteroid_missions/A20136163_AEPS_IPOPT_FBLT.emtgopt'
    case = source.read_text(encoding='utf8').replace('perturb_thirdbody 1', 'perturb_thirdbody 0')
    case = case.replace('HardwarePath ../../HardwareModels', f'HardwarePath {(ROOT / "testatron/HardwareModels").as_posix()}')
    case = case.replace('universe_folder ../../universe', f'universe_folder {(root / "u").as_posix()}')
    with (ROOT / 'tests/fixtures/asteroid_refinement.csv').open(encoding='utf8') as stream:
        rows = list(csv.DictReader(stream))
    for key, seconds, expected in [('seven_days', 604800, False), ('six_hours', 21600, True)]:
        vector = [(r['name'], float(r[key])) for r in rows]
        text, _ = replay_options(case.replace('integration_time_step_size 86400',
                                              f'integration_time_step_size {seconds}'), vector, 0)
        folder = root / key
        folder.mkdir()
        path = folder / 'input.emtgopt'
        path.write_text(text, encoding='utf8')
        subprocess.run([exe, '--output-dir', folder, path], check=True, timeout=120)
        report, = folder.glob('*.emtg')
        result = compare(exe, path, report, folder / 'comparison')
        if (not result['levels'][0]['passed'] or result['passed'] != expected
                or result['levels'][-1]['journey_steps_seconds'] != [seconds / 4]):
            raise AssertionError(result)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-refine-') as tmp:
        check(Path(sys.argv[1]).resolve(), Path(tmp))
