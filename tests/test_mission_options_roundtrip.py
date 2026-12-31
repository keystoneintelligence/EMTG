from pathlib import Path

import MissionOptions
import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]


def assert_options_match(left, right):
    for attr in [
        'mission_name',
        'objective_type',
        'mission_type',
        'NLP_solver_type',
        'number_of_journeys',
        'universe_folder',
        'launch_window_open_date',
        'total_flight_time_bounds',
    ]:
        assert getattr(right, attr) == getattr(left, attr)

    assert len(right.Journeys) == len(left.Journeys)
    for left_journey, right_journey in zip(left.Journeys, right.Journeys):
        for attr in [
            'journey_name',
            'phase_type',
            'departure_class',
            'arrival_class',
            'destination_list',
        ]:
            assert getattr(right_journey, attr) == getattr(left_journey, attr)


def roundtrip_options(source, tmp_path):
    options = MissionOptions.MissionOptions(str(source))
    output = tmp_path / source.name
    options.write_options_file(str(output), writeAll=True)
    return options, MissionOptions.MissionOptions(str(output))


def test_default_options_roundtrip_preserves_core_schema(tmp_path):
    source = REPO_ROOT / 'PyEMTG' / 'default.emtgopt'

    original, reparsed = roundtrip_options(source, tmp_path)

    assert_options_match(original, reparsed)


def test_regression_options_roundtrip_preserves_core_schema(tmp_path):
    source = (
        REPO_ROOT
        / 'testatron'
        / 'tests'
        / 'global_mission_options'
        / 'globalmissionoptions_MGALT_obj0.emtgopt'
    )

    original, reparsed = roundtrip_options(source, tmp_path)

    assert_options_match(original, reparsed)


def test_ipopt_solver_selection_roundtrips_with_stable_numeric_id(tmp_path):
    options = MissionOptions.MissionOptions()
    options.NLP_solver_type = 2
    output = tmp_path / 'ipopt.emtgopt'

    options.write_options_file(str(output), writeAll=True)
    reparsed = MissionOptions.MissionOptions(str(output))

    assert reparsed.NLP_solver_type == 2
    text = output.read_text(encoding='utf-8')
    assert '#2: IPOPT' in text
    assert '#1: WORHP' not in text


def test_open_source_default_solver_is_ipopt():
    options = MissionOptions.MissionOptions()
    assert options.NLP_solver_type == 2
    assert options.NLP_solver_mode == 1
    assert options.NLP_feasibility_tolerance == 1.0e-5


def test_scaling_is_opt_in_even_for_legacy_files(tmp_path):
    path = tmp_path / 'scaling.emtgopt'
    for legacy in (0, 1):
        path.write_text(f'enable_Scalatron {legacy}\n')
        options = MissionOptions.MissionOptions(str(path))
        assert options.IPOPT_scaling_method == 0
        for mode in (0, 1, 2):
            options.IPOPT_scaling_method = mode
            options.write_options_file(str(path), writeAll=False)
            assert any(line.startswith('IPOPT_scaling_method ') for line in path.read_text().splitlines()) == bool(mode)
            reparsed = MissionOptions.MissionOptions(str(path))
            assert reparsed.IPOPT_scaling_method == mode
            assert reparsed.enable_Scalatron == legacy


@pytest.mark.parametrize('invalid', ('-1', '3', '1.5'))
def test_invalid_scaling_setting(tmp_path, invalid):
    path = tmp_path / 'invalid.emtgopt'
    path.write_text(f'IPOPT_scaling_method {invalid}\n')
    with pytest.raises(ValueError):
        MissionOptions.MissionOptions(str(path))


@pytest.mark.parametrize('write_all', [False, True])
@pytest.mark.parametrize('policy,alternate', [(0, -1), (1, 0), (2, 1), (2, 2)])
def test_scaling_policy_roundtrip(tmp_path, write_all, policy, alternate):
    path = tmp_path / 'policy.emtgopt'
    options = MissionOptions.MissionOptions()
    assert (options.IPOPT_scaling_policy, options.IPOPT_alternate_scaling_method) == (0, -1)
    options.run_inner_loop = 3
    options.IPOPT_scaling_method = 1 if alternate == 0 else 0
    options.IPOPT_scaling_policy = policy
    options.IPOPT_alternate_scaling_method = alternate
    options.write_options_file(str(path), writeAll=write_all)
    lines = path.read_text().splitlines()
    assert (f'IPOPT_scaling_policy {policy}' in lines) == (write_all or policy != 0)
    assert (f'IPOPT_alternate_scaling_method {alternate}' in lines) == (write_all or alternate != -1)
    parsed = MissionOptions.MissionOptions(str(path))
    assert parsed.IPOPT_scaling_method == options.IPOPT_scaling_method
    assert (parsed.IPOPT_scaling_policy, parsed.IPOPT_alternate_scaling_method) == (policy, alternate)


@pytest.mark.parametrize('key', ['IPOPT_scaling_policy', 'IPOPT_alternate_scaling_method'])
@pytest.mark.parametrize('invalid', ['', '-2', '3', '1.5', '1x'])
def test_invalid_scaling_policy_fields(tmp_path, key, invalid):
    path = tmp_path / 'invalid.emtgopt'
    path.write_text(f'{key} {invalid}\n')
    with pytest.raises(ValueError, match=key):
        MissionOptions.MissionOptions(str(path))


@pytest.mark.parametrize('write_all', [False, True])
def test_flight_time_starts_roundtrip(tmp_path, write_all):
    path = tmp_path / 'starts.emtgopt'
    options = MissionOptions.MissionOptions()
    settings = dict(flight_time_additional_starts=4, flight_time_total_days=765.125,
                    flight_time_start_timeout=15)
    options.write_options_file(str(path), writeAll=write_all)
    for key, value in settings.items():
        assert getattr(options, key) == 0
        assert any(line.startswith(key + ' ') for line in path.read_text().splitlines()) == write_all
        setattr(options, key, value)
    options.write_options_file(str(path), writeAll=write_all)
    parsed = MissionOptions.MissionOptions(str(path))
    assert {key: getattr(parsed, key) for key in settings} == settings


@pytest.mark.parametrize('key,invalid', [
    ('flight_time_additional_starts', '1.5'), ('flight_time_additional_starts', '-1'),
    ('flight_time_total_days', 'nan'), ('flight_time_total_days', 'inf'),
    ('flight_time_total_days', '-0.1'), ('flight_time_total_days', '1e31'),
    ('flight_time_start_timeout', ''), ('flight_time_start_timeout', '2_0'),
    ('flight_time_start_timeout', '2147483648')])
def test_invalid_flight_time_settings(tmp_path, key, invalid):
    path = tmp_path / 'invalid.emtgopt'
    path.write_text(f'{key} {invalid}\n')
    with pytest.raises(ValueError):
        MissionOptions.MissionOptions(str(path))


@pytest.mark.parametrize('key', ['NLP_max_run_time', 'snopt_max_run_time'])
def test_nlp_runtime_requires_positive_whole_seconds(tmp_path, key):
    path = tmp_path / 'runtime.emtgopt'
    options = MissionOptions.MissionOptions()
    assert options.NLP_max_run_time == 15
    for value in ('', 0, -1, 1.5, '1_0', 2147483648, True):
        path.write_text(f'{key} {value}\n')
        with pytest.raises(ValueError, match='NLP_max_run_time'):
            MissionOptions.MissionOptions(str(path))
        with pytest.raises(ValueError, match='NLP_max_run_time'):
            setattr(options, key, value)
    setattr(options, key, 1.0)  # Atlas rescue budgets may supply whole-valued floats.
    options.write_options_file(str(path), writeAll=False)
    assert 'NLP_max_run_time 1\n' in path.read_text()
    assert MissionOptions.MissionOptions(str(path)).NLP_max_run_time == 1


def test_spice_derivative_default_and_explicit_override(tmp_path):
    options = MissionOptions.MissionOptions()
    assert options.ephemeris_source == 2
    assert options.SPICE_high_fidelity_derivatives == 1
    options.ephemeris_source = 1
    output = tmp_path / 'spice.emtgopt'
    for mode in (0, 1):
        options.SPICE_high_fidelity_derivatives = mode
        options.write_options_file(str(output), writeAll=False)
        assert f'SPICE_high_fidelity_derivatives {mode}\n' in output.read_text()
        reparsed = MissionOptions.MissionOptions(str(output))
        assert reparsed.SPICE_high_fidelity_derivatives == mode
        assert reparsed.ephemeris_source == 1


def test_filament_finder_roundtrips_without_changing_solver(tmp_path):
    options = MissionOptions.MissionOptions()
    options.NLP_solver_mode = 2
    output = tmp_path / 'filament-finder.emtgopt'
    options.write_options_file(str(output), writeAll=True)
    reparsed = MissionOptions.MissionOptions(str(output))
    assert reparsed.NLP_solver_mode == 2
    assert reparsed.NLP_solver_type == 2
    assert '#2: FilamentFinder' in output.read_text(encoding='utf-8')


def test_legacy_solver_option_attributes_normalize_and_write_canonical_names(tmp_path):
    options = MissionOptions.MissionOptions()
    legacy_values = {
        'snopt_feasibility_tolerance': 1.0e-7,
        'snopt_optimality_tolerance': 2.0e-7,
        'NLP_max_step': 0.25,
        'snopt_major_iterations': 321,
        'snopt_max_run_time': 45,
    }
    canonical_values = {
        'NLP_feasibility_tolerance': 1.0e-7,
        'NLP_optimality_tolerance': 2.0e-7,
        'snopt_major_step_limit': 0.25,
        'NLP_iteration_limit': 321,
        'NLP_max_run_time': 45,
    }

    for legacy_name, value in legacy_values.items():
        setattr(options, legacy_name, value)

    for canonical_name, value in canonical_values.items():
        assert getattr(options, canonical_name) == value
    assert not set(legacy_values).intersection(vars(options))

    output = tmp_path / 'canonical_solver_names.emtgopt'
    options.write_options_file(str(output), writeAll=True)
    option_names = {
        line.split(' ', 1)[0]
        for line in output.read_text(encoding='utf-8').splitlines()
        if line and not line.startswith('#')
    }

    assert set(canonical_values).issubset(option_names)
    assert not set(legacy_values).intersection(option_names)


@pytest.mark.parametrize('write_all', [False, True])
def test_ipopt_options_file(tmp_path, write_all):
    path = tmp_path / 'settings.emtgopt'
    options = MissionOptions.MissionOptions()
    assert options.IPOPT_options_file == 'none'
    for filename in ('none', 'ipopt.opt', 'solver files/custom  overrides.opt'):
        options.IPOPT_options_file = filename
        options.write_options_file(str(path), writeAll=write_all)
        assert ('\nIPOPT_options_file ' in path.read_text()) == (write_all or filename != 'none')
        assert MissionOptions.MissionOptions(str(path)).IPOPT_options_file == filename
    path.write_text('IPOPT_options_file   \n')
    with pytest.raises(ValueError, match='IPOPT_options_file'):
        MissionOptions.MissionOptions(str(path))


def test_legacy_solver_option_file_names_load_into_canonical_attributes():
    options = MissionOptions.MissionOptions(
        str(REPO_ROOT / 'testatron' / 'tests' / 'output_options' / 'outputoptions_frameICRF.emtgopt')
    )

    assert options.NLP_feasibility_tolerance == 1.0e-5
    assert options.NLP_optimality_tolerance == 0.002
    assert options.snopt_major_step_limit == 1
    assert options.NLP_iteration_limit == 500
    assert options.NLP_max_run_time == 59
    assert not {
        'snopt_feasibility_tolerance', 'snopt_optimality_tolerance',
        'NLP_max_step', 'snopt_major_iterations', 'snopt_max_run_time',
    }.intersection(vars(options))


def test_fixed_and_adaptive_integration_options_roundtrip(tmp_path):
    for integrator_type in (0, 1):
        options = MissionOptions.MissionOptions()
        options.integratorType = integrator_type
        options.integrator_error_control_mode = 1
        options.integrator_relative_tolerance = 2.0e-9
        options.integrator_absolute_tolerance_position = 3.0e-6
        options.integrator_absolute_tolerance_velocity = 4.0e-9
        options.integrator_absolute_tolerance_mass = 5.0e-9
        options.integrator_absolute_tolerance_time = 6.0e-6
        options.integrator_stm_error_control = 1
        options.integrator_stm_relative_tolerance = 7.0e-9
        options.integrator_stm_absolute_tolerance = 8.0e-10
        options.integration_time_step_size = 900.0
        options.integrator_initial_step_size = 30.0
        options.integrator_minimum_step_size = 1.0e-8
        options.integrator_rejection_limit = 17
        output = tmp_path / f'integrator_{integrator_type}.emtgopt'

        options.write_options_file(str(output), writeAll=True)
        reparsed = MissionOptions.MissionOptions(str(output))

        for attribute in (
            'integratorType',
            'integrator_error_control_mode',
            'integrator_relative_tolerance',
            'integrator_absolute_tolerance_position',
            'integrator_absolute_tolerance_velocity',
            'integrator_absolute_tolerance_mass',
            'integrator_absolute_tolerance_time',
            'integrator_stm_error_control',
            'integrator_stm_relative_tolerance',
            'integrator_stm_absolute_tolerance',
            'integration_time_step_size',
            'integrator_initial_step_size',
            'integrator_minimum_step_size',
            'integrator_rejection_limit',
        ):
            assert getattr(reparsed, attribute) == getattr(options, attribute)
