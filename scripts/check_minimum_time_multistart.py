"""Exercise an original plus a shorter seed on a real SPICE transfer."""
from pathlib import Path
import sys
import tempfile

from minimum_time_multistart import solve
from prepare_test_ephemeris import ROOT, prepare


def check(exe, root):
    prepare(root / 'u')
    fixture = ROOT / 'tests/fixtures/filament_earth_mars.emtgopt'
    case = fixture.read_text(encoding='utf8').replace('NLP_solver_mode 2', 'NLP_solver_mode 1')
    case = case.replace('virtual chemical fuel ,588.', 'virtual chemical fuel ,587.')
    case = case.replace('NLP_optimality_tolerance 1e-8', 'NLP_optimality_tolerance 0.002')
    path = root / 'case.emtgopt'
    path.write_text(f'HardwarePath {(ROOT / "HardwareModels").as_posix()}/\n'
                    f'universe_folder {(root / "u").as_posix()}/\n' + case, encoding='utf8')
    results = solve(exe, path, root / 'results', ['90', '365'], 90)
    if len(results['runs']) != 3 or any('error' in r for r in results['runs']):
        raise AssertionError(results)
    best = results['best']
    if not best or max(best['violation'], best['bound_error']) > 1e-8 or best['days'] >= 100:
        raise AssertionError(results)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='emtg-time-') as tmp:
        check(Path(sys.argv[1]).resolve(), Path(tmp))
