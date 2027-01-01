import importlib
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock, patch

import pytest

from SolverAvailability import available_solver_choices, discover_solver_types, read_solver_capabilities


def test_solver_environment_preserves_non_contiguous_ids_and_hides_worhp():
    assert discover_solver_types(environ={"EMTG_AVAILABLE_NLP_SOLVERS": "ipopt"}) == [2]
    assert discover_solver_types(environ={"EMTG_AVAILABLE_NLP_SOLVERS": "SNOPT,2,1"}) == [0, 2]


@pytest.fixture
def solver_panel():
    """Exercise the real panel event handlers without a display or wxPython."""
    from MissionOptions import MissionOptions

    class Panel:
        def __init__(self, parent):
            self.GetFont = Mock()
            self.SetSizer = self.SetupScrolling = self.Layout = Mock()

    wx = Mock(NOT_FOUND=-1)
    wx.lib.scrolledpanel.ScrolledPanel = Panel
    wx.ComboBox.side_effect = lambda *args, choices, **kwargs: Mock(choices=choices)
    for widget in (wx.CheckBox, wx.TextCtrl, wx.StaticText, wx.Button):
        widget.side_effect = lambda *args, **kwargs: Mock()
    modules = {"wx": wx, "wx.adv": wx.adv, "wx.lib": wx.lib, "wx.lib.scrolledpanel": wx.lib.scrolledpanel}
    with patch.dict(sys.modules, modules):
        sys.modules.pop("SolverOptionsPanel", None)
        panel_module = importlib.import_module("SolverOptionsPanel")
        options = MissionOptions()
        options.NLP_solver_type = 2
        options.seed_MBH = 1
        with patch.object(panel_module, "available_solver_choices", return_value=[(2, "IPOPT")]):
            panel = panel_module.SolverOptionsPanel(None, options)
        yield panel, options


def test_mission_hardware_panel_uses_current_table_ids_and_persists_file():
    from MissionOptions import MissionOptions

    wx = Mock(Panel=object)
    with patch.dict(sys.modules, {"wx": wx, "wx.adv": wx.adv, "TankPanel": Mock()}):
        module = importlib.import_module("SpacecraftOptionsPanel.ConventionalHardwarePanel")
        panel = Mock()
        panel.missionoptions = MissionOptions()
        panel.missionoptions.mission_type = 3
        panel.missionoptions.HardwarePath = "unused-test-directory"
        handlers = module.ConventionalHardwarePanel
        for engine in (6, 13, 14, 15, 16, 17):
            panel.missionoptions.engine_type = engine
            handlers.update(panel)
            visible = engine in (14, 15, 16)
            panel.txtthrottle_table.Show.assert_called_with(visible)
            panel.txtengine_input_power_bounds_lower.Show.assert_called_with(visible)
        panel.txtthrottle_table.GetValue.return_value = "PPS5000.ThrottleTable"
        handlers.Changethrottle_table(panel, Mock())
        assert panel.missionoptions.ThrottleTableFile == "PPS5000.ThrottleTable"
        panel.parent.parent.Parent.default_thruster_file = "AEPS.ThrottleTable"
        handlers.ClickThrottleTableDefaultButton(panel, Mock())
        assert panel.missionoptions.ThrottleTableFile == "AEPS.ThrottleTable"


def test_runtime_panel_restores_last_valid_seconds(solver_panel):
    panel, options = solver_panel
    control = panel.txtNLP_max_run_time
    control.GetValue.return_value = '1'
    panel.ChangeNLP_max_run_time(Mock())
    assert options.NLP_max_run_time == 1
    for invalid in ('0', '-1', '2.5', '', '1+2', '2147483648'):
        control.GetValue.return_value = invalid
        panel.ChangeNLP_max_run_time(Mock())
        control.ChangeValue.assert_called_with('1')
        assert options.NLP_max_run_time == 1


def test_flight_time_panel(solver_panel):
    panel, options = solver_panel
    options.run_inner_loop, options.NLP_solver_mode = 3, 1
    panel.update()
    panel.txtflight_time_additional_starts.Show.assert_called_with(True)
    panel.txtflight_time_total_days.Show.assert_called_with(False)
    for field, value in [('flight_time_additional_starts', 4), ('flight_time_total_days', 765.125),
                         ('flight_time_start_timeout', 15)]:
        control = getattr(panel, 'txt' + field)
        control.Show.assert_called_with(True)
        control.GetValue.return_value = str(value)
        panel.ChangeFlightTimeOption(Mock(), field)
        assert getattr(options, field) == value
        control.GetValue.return_value = '-1'
        panel.ChangeFlightTimeOption(Mock(), field)
        control.ChangeValue.assert_called_with(str(value))
        assert getattr(options, field) == value
    panel.cmbNLP_solver_mode.GetSelection.return_value = 0
    panel.ChangeNLP_solver_mode(Mock())
    panel.txtflight_time_additional_starts.Show.assert_called_with(False)
    assert options.flight_time_additional_starts == 0


def test_ipopt_options_file_panel(solver_panel):
    panel, options = solver_panel
    options.run_inner_loop = 3
    panel.update()
    control = panel.txtIPOPT_options_file
    control.Show.assert_called_with(True)
    control.ChangeValue.assert_called_with("none")
    for value, expected in [("custom settings.opt", "custom settings.opt"), (" ", "none")]:
        control.GetValue.return_value = value
        panel.ChangeIPOPT_options_file(Mock())
        assert options.IPOPT_options_file == expected
    options.run_inner_loop = 0
    panel.update()
    control.Show.assert_called_with(False)


def test_scaling_policy_panel(solver_panel):
    panel, options = solver_panel
    options.run_inner_loop = 3
    options.NLP_solver_mode = 1
    panel.update()
    policy = panel.cmbIPOPT_scaling_policy
    alternate = panel.cmbIPOPT_alternate_scaling_method
    policy.Show.assert_called_with(True)
    alternate.Show.assert_called_with(False)
    policy.GetSelection.return_value = 2
    panel.ChangeIPOPT_scaling_policy(Mock())
    alternate.Show.assert_called_with(True)
    assert (options.IPOPT_scaling_policy, options.IPOPT_alternate_scaling_method) == (2, 2)
    assert panel.alternate_methods == [1, 2]
    alternate.GetSelection.return_value = 0
    panel.ChangeIPOPT_alternate_scaling_method(Mock())
    assert options.IPOPT_alternate_scaling_method == 1
    panel.cmbIPOPT_scaling_method.GetSelection.return_value = 1
    panel.ChangeIPOPT_scaling_method(Mock())
    assert options.IPOPT_scaling_method == 1 and options.IPOPT_alternate_scaling_method == 0
    policy.GetSelection.return_value = 1
    panel.ChangeIPOPT_scaling_policy(Mock())
    assert options.IPOPT_scaling_policy == 1
    panel.cmbNLP_solver_mode.GetSelection.return_value = 2
    panel.ChangeNLP_solver_mode(Mock())
    policy.Show.assert_called_with(False)
    alternate.Show.assert_called_with(False)
    assert (options.IPOPT_scaling_policy, options.IPOPT_alternate_scaling_method) == (0, -1)


def test_filament_finder_panel_selection_and_walker_controls(solver_panel):
    panel, options = solver_panel
    mode = panel.cmbNLP_solver_mode
    assert mode.choices[2].startswith("FilamentFinder")
    mode.GetSelection.return_value = 2
    panel.ChangeNLP_solver_mode(Mock())
    assert options.NLP_solver_mode == options.NLP_solver_type == 2
    for loop in (1, 3, 4):
        options.run_inner_loop = loop
        mode.reset_mock()
        panel.update()
        mode.Show.assert_called_with(True)
        mode.SetSelection.assert_called_with(2)
        panel.cmbNLP_solver_type.SetSelection.assert_called_with(0)
    panel.txtMBH_max_trials.Show.assert_called_with(True)
    panel.chkseed_MBH.Show.assert_called_with(True)
    panel.btntrialX.Show.assert_called_with(True)


def test_solver_capability_manifest_controls_choices(tmp_path):
    manifest = tmp_path / "solver_capabilities.json"
    manifest.write_text(
        json.dumps({"schema_version": 1, "snopt": False, "ipopt": True}),
        encoding="utf-8",
    )

    assert discover_solver_types(manifest, environ={}) == [2]
    assert available_solver_choices(capability_file=manifest, environ={}) == [(2, "IPOPT")]


def test_no_build_manifest_falls_back_to_supported_backends_without_worhp(tmp_path):
    missing = tmp_path / "missing.json"
    assert discover_solver_types(missing, environ={}) == [0, 2]


def test_executable_capabilities_are_authoritative_over_compatibility_sidecar(tmp_path):
    executable = tmp_path / "EMTGv9.exe"
    executable.write_bytes(b"placeholder")
    manifest = tmp_path / "solver_capabilities.json"
    manifest.write_text(
        json.dumps({"snopt": True, "ipopt": False, "supported_phase_types": [2]}),
        encoding="utf-8",
    )
    completed = Mock(returncode=0, stdout='{"snopt":false,"ipopt":true}\n')
    with patch("SolverAvailability.subprocess.run", return_value=completed):
        capabilities = read_solver_capabilities(manifest, executable, environ={})
        assert capabilities == {"snopt": False, "ipopt": True}
        assert discover_solver_types(manifest, executable, environ={}) == [2]


def test_outerloop_campaign_supports_both_package_layouts():
    top_level = importlib.import_module("OuterLoop.campaign")
    assert callable(top_level.read_solver_capabilities)

    repository_root = Path(__file__).resolve().parents[1]
    command = (
        "import sys; "
        f"sys.path.insert(0, {str(repository_root)!r}); "
        "from PyEMTG.OuterLoop.campaign import read_solver_capabilities; "
        "assert callable(read_solver_capabilities)"
    )
    completed = subprocess.run(
        [sys.executable, "-I", "-c", command],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
