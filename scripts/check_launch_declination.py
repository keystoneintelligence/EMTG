"""Check physical launch-declination bounds with the native EMTG CLI."""
import argparse
import csv
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from prepare_test_ephemeris import prepare

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/fixtures'
FALCON = 'Falcon_9_FT_(RTLS)'


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def periapse_case():
    # Replace just the departure of the coast fixture. This tests the B-plane
    # coordinate bounds, not the match conditions of the resulting coast.
    source = (FIXTURES / 'exact_coast.emtgopt').read_text(encoding='utf8')
    source = source.replace('departure_class 1', 'departure_class 3').replace('departure_type 2', 'departure_type 0')
    source = source.replace('journey_central_body Sun', 'journey_central_body Earth')
    source = source.replace('ephemeris_source 0', 'ephemeris_source 1')
    state = dict(epoch=54000, mass=500, VINFout=2.5, RHAout=2.1, DHAout=0.1,
                 BRADIUSout=12279, BTHETAout=-0.469, TAout=0)
    trial = ''.join(f'p0CoastPhasePeriapseLaunch: event left state {key},{value}\n'
                    for key, value in state.items())
    return re.sub(r'^p0CoastPhaseFreePointFreeDirectDeparture:.*\n', '', source,
                  flags=re.M).replace('BEGIN_TRIALX\n', 'BEGIN_TRIALX\n' + trial)


def main(executable, root):
    prepare(root / 'u')
    hardware = root / 'hardware'
    shutil.copytree(ROOT / 'HardwareModels', hardware)
    (hardware / 'custom.emtg_launchvehicleopt').write_text(
        'Asymmetric 0 -32 12 0 10 0 1772.5 -89.5\n'
        'Reversed 0 20 10 0 10 0 1772.5 -89.5\n'
        'Nonfinite 0 nan 10 0 10 0 1772.5 -89.5\n'
        'Fixed_Initial_Mass 0 -1 1 0 999 0 0\n'
        'Depart_With_Spacecraft_Thrusters 0 -1 1 0 999 0 0\n'
        '#EndHardwareBlock\n', encoding='ascii')
    prefix = f'HardwarePath {hardware.as_posix()}/\nuniverse_folder {(root / "u").as_posix()}/\n'

    def run(name, options, expected=None, *, error=None, optimize=False):
        directory = root / name
        directory.mkdir()
        if optimize:
            options = 'IPOPT_options_file ipopt.opt\n' + options
            # Keep this near-bound restart local, independent of solver defaults.
            (directory / 'ipopt.opt').write_text('bound_push 1e-6\nbound_frac 1e-6\n', encoding='ascii')
        (directory / 'case.emtgopt').write_text(prefix + options, encoding='utf8')
        result = subprocess.run([executable, '--output-dir', directory, 'case.emtgopt'], cwd=directory,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace', timeout=60)
        log = result.stdout
        if error:
            check(result.returncode == 4 and error in log and not list(directory.glob('*.emtg')), log)
            return
        check(result.returncode == 0 and 'EMTG run complete.' in log and 'SPICE failed' not in log
              and 'Initial guess missing value' not in log, log)
        with (directory / 'XFfile.csv').open(encoding='utf8') as stream:
            row, = [r for r in csv.reader(stream) if r and r[1].endswith(('DEC of departure asymptote', 'DHAout'))]
        lower, upper, _, angle = map(float, row[2:])
        for actual, degrees in zip((lower, upper), expected):
            check(math.isclose(actual, math.radians(degrees), abs_tol=1e-11, rel_tol=0), f'{name} {row}')
        if optimize:
            check('Optimal Solution Found.' in log and 'Acquired feasible point' in log
                  and (directory / 'FeasibleMars.emtg').is_file() and lower <= angle <= upper, log)
        return log

    # Remove the explicit mission restriction so the hardware is the only
    # source of the Falcon's +/-28.5 degree limits.
    mission = (FIXTURES / 'feasible_earth_mars.emtgopt').read_text(encoding='utf8')
    mission = mission.replace('DLA_bounds -28.5 28.5\n', '')
    check('DLA_bounds' not in mission, 'Expected the broad mission default')
    trial = mission.replace('run_inner_loop 3', 'run_inner_loop 0')
    log = run('falcon', trial, (-28.5, 28.5))
    check('Acquired feasible point' in log, log)
    run('solve', mission, (-28.5, 28.5), optimize=True)
    run('narrow', 'DLA_bounds -17 11\n' + trial, (-17, 11))
    run('touch', 'DLA_bounds -40 -28.5\n' + trial, (-28.5, -28.5))
    run('periapse', 'DLA_bounds -50 17\n' + periapse_case(), (-28.5, 17))
    run('disjoint', 'DLA_bounds 30 60\n' + trial, error='do not overlap ' + FALCON)
    run('mission-reversed', 'DLA_bounds 5 -5\n' + trial, error='DLA_bounds must contain')
    custom = 'LaunchVehicleLibraryFile custom.emtg_launchvehicleopt\nDLA_bounds -17 24\n' + trial
    run('partial', custom.replace(FALCON, 'Asymmetric'), (-17, 12))
    for name in ('Nonfinite', 'Reversed'):
        run(name, custom.replace(FALCON, name), error='Invalid DLA bounds for launch vehicle ' + name)
    run('fixed', custom.replace(FALCON, 'Fixed_Initial_Mass'), (-17, 24))
    thrusters = custom.replace(FALCON, 'Depart_With_Spacecraft_Thrusters')
    extras = ''.join(f'p0MGAnDSMsEphemerisPeggedLaunchDirectInsertion: {label} ,{value}\n'
                     for label, value in [('event left state mass', 5000), ('virtual chemical fuel', 1000),
                                          ('virtual chemical oxidizer', 925)])
    run('thrusters', thrusters.replace('END_TRIALX', extras + 'END_TRIALX'), (-17, 24))

    # With the fuel mismatch removed the original Filament seed satisfies
    # the dynamics but its 41.57 degree launch is outside the vehicle limits.
    original = (FIXTURES / 'filament_earth_mars.emtgopt').read_text(encoding='utf8')
    original = original.replace('virtual chemical fuel ,588.', 'virtual chemical fuel ,587.')
    original = original.replace('run_inner_loop 3', 'run_inner_loop 0')
    log = run('invalid', original, (-28.5, 28.5))
    check('Decision vector is infeasible.' in log and 'DEC of departure asymptote' in log, log)

    def freeze(case):
        return case.replace('BEGIN_JOURNEY\n', 'BEGIN_JOURNEY\nfreeze_decision_variables 1\n')

    run('frozen-invalid', freeze(original), error='Cannot freeze')
    # Swap epoch and DLA in the input to catch accidental indexing by trial order.
    lines = freeze(trial).splitlines()
    epoch = lines.index('BEGIN_TRIALX') + 1
    lines[epoch], lines[epoch + 3] = lines[epoch + 3], lines[epoch]
    angle = math.degrees(float(lines[epoch].split(',')[-1]))
    log = run('frozen', '\n'.join(lines) + '\n', (angle, angle))
    check('Acquired feasible point' in log, log)
    lines[epoch] = lines[epoch].split(',')[0] + ',' + str(math.radians(-28.5) - 1e-10)
    run('frozen-roundoff', '\n'.join(lines) + '\n', (-28.5, -28.5))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('executable', type=Path)
    with tempfile.TemporaryDirectory(prefix='emtg-dla-') as temp:
        main(parser.parse_args().executable.resolve(), Path(temp))
