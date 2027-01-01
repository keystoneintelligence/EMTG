from __future__ import annotations

from collections import deque
from dataclasses import replace
from decimal import Decimal
import math
from pathlib import Path

import pytest

from MissionOptions import MissionOptions
from OuterLoop.atlas import (
    FamilySample,
    ParameterTransform,
    ParameterVector,
    SampleClassification,
)
from OuterLoop.atlas_evaluation import (
    AtlasEvaluationError,
    ContinuationSeed,
    FamilySampleEvaluator,
    HardwareVariantMaterializer,
    PreparedAtlasCase,
    RescuePolicy,
    TrialXSeed,
    _transport_valid,
    transport_trialx,
)
from OuterLoop.canonical import file_sha256
from OuterLoop.evaluator import EMTGCaseBuilder, EMTGResultParser
from OuterLoop.hardware import PowerSystemLibrary, PropulsionSystemLibrary, SpacecraftInspection
from OuterLoop.model import (
    CandidateRecord,
    ComparisonContext,
    EvaluationRequest,
    EvaluationResult,
    EvaluationStatus,
    Genotype,
    JourneyPhenotype,
    MissionPhenotype,
    PhasePhenotype,
)
from OuterLoop.parameters import (
    BOL_POWER,
    CONSTANT_THRUST,
    ELECTRIC_PROPELLANT_CAPACITY,
    ENGINE_DUTY_CYCLE,
    ENGINE_COUNT,
    LAUNCH_C3_INPUT,
    LAUNCH_EPOCH,
    MAXIMUM_MASS,
    THRUST_SCALE,
    AtlasAnchor,
    ParameterApplicationPlan,
    ParameterRegistry,
)
from OuterLoop.storage import ArtifactStore
from OuterLoop.workers import QueueRequest


ROOT = Path(__file__).resolve().parents[1]
HARDWARE = ROOT / "testatron" / "HardwareModels"
UNIVERSE = ROOT / "testatron" / "universe"
SOURCE = ROOT / "testatron" / "tests" / "transcription_tests" / "FBLT_EMintercept.emtgopt"
METRICS = {"mission_events": ({"julian_date_mjd": 60000.25, "c3": 5.0},)}


def _options_file(tmp_path: Path, mode: int) -> tuple[MissionOptions, Path]:
    options = MissionOptions(str(SOURCE))
    options.HardwarePath = str(HARDWARE)
    options.universe_folder = str(UNIVERSE)
    options.SpacecraftModelInput = mode
    if mode == 1:
        options.SpacecraftOptionsFile = "default.emtg_spacecraftopt"
    output = tmp_path / f"mode{mode}.emtgopt"
    options.write_options_file(str(output), True)
    return options, output


def _phenotype(prepared: PreparedAtlasCase, phase_type: int) -> MissionPhenotype:
    return MissionPhenotype(
        {"__atlas_case_v1__": prepared.to_dict()},
        (
            JourneyPhenotype(
                "Earth", "Mars", (), {"phase_type": phase_type},
                (PhasePhenotype("Mars", {"phase_type": phase_type, "dsm_count": 0}),),
            ),
        ),
    )


def _build(tmp_path: Path, options: MissionOptions, source: Path, requested: dict[str, object],
           *, architecture_change_allowed: bool = False, initial_guess=None):
    anchor = AtlasAnchor.from_options(options, HARDWARE, metrics=METRICS)
    plan = ParameterRegistry().plan_mutations(anchor, requested)
    store = ArtifactStore(tmp_path / "artifacts")
    prepared = HardwareVariantMaterializer(HARDWARE, store).prepare(
        options, plan, architecture_id=anchor.architecture.architecture_id,
        architecture_change_allowed=architecture_change_allowed,
    )
    builder = EMTGCaseBuilder(source, universe_folder=UNIVERSE, hardware_path=HARDWARE)
    output = builder.build(
        _phenotype(prepared, int(options.Journeys[0].phase_type)),
        tmp_path / "case", "atlas_case", evaluation_seed=7,
        budget={"inner_loop": "nlp"}, initial_guess=initial_guess,
        atlas_case=prepared.to_dict(), artifact_store_root=store.root,
    )
    return MissionOptions(str(output)), prepared


@pytest.mark.parametrize("engine_type", [14, 15, 16])
def test_mission_options_table_is_staged_for_current_engine_ids(tmp_path, engine_type):
    options, source = _options_file(tmp_path, 2)
    options.engine_type = engine_type
    options.ThrottleTableFile = "NEXT_TT11_NewFrontiers_EOL_1_3_2017.ThrottleTable"
    options.write_options_file(str(source), True)
    built, _ = _build(tmp_path, options, source, {THRUST_SCALE: "0.75"})
    staged = Path(built.HardwarePath) / built.ThrottleTableFile
    assert built.engine_type == engine_type and staged.parent != HARDWARE
    assert file_sha256(staged) == file_sha256(HARDWARE / options.ThrottleTableFile)


def test_result_parser_retains_trialx_bounds_in_external_units():
    result = EMTGResultParser().parse(
        ROOT / "testatron" / "tests" / "global_mission_options"
        / "globalmissionoptions_MGALT_constrDryMass.emtg"
    )
    assert result.complete
    assert len(result.xlowerbounds) == len(result.xdescriptions)
    assert len(result.xupperbounds) == len(result.xdescriptions)
    assert result.xlowerbounds[0] < result.decision_vector[0] < result.xupperbounds[0]


def test_real_mode0_case_builder_materializes_power_and_propulsion_variants(tmp_path):
    options, source = _options_file(tmp_path, 0)
    power_source = HARDWARE / options.PowerSystemsLibraryFile
    propulsion_source = HARDWARE / options.PropulsionSystemsLibraryFile
    before = (file_sha256(power_source), file_sha256(propulsion_source))
    built, prepared = _build(tmp_path, options, source, {BOL_POWER: 6, THRUST_SCALE: "0.75"})

    overlay = Path(built.HardwarePath)
    power = PowerSystemLibrary.from_file(overlay / built.PowerSystemsLibraryFile)
    propulsion = PropulsionSystemLibrary.from_file(overlay / built.PropulsionSystemsLibraryFile)
    assert power.get(built.PowerSystemKey).p0_kw == 6
    assert propulsion.get(built.ElectricPropulsionSystemKey).thrust_scale == Decimal("0.75")
    assert len(prepared.variants) == 2
    assert before == (file_sha256(power_source), file_sha256(propulsion_source))


def test_real_constant_thrust_variant_and_architecture_engine_count_gate(tmp_path):
    options, source = _options_file(tmp_path, 0)
    options.ElectricPropulsionSystemKey = "WarpDrive"
    options.write_options_file(str(source), True)
    built, prepared = _build(tmp_path, options, source, {CONSTANT_THRUST: "12.5"})
    propulsion = PropulsionSystemLibrary.from_file(
        Path(built.HardwarePath) / built.PropulsionSystemsLibraryFile
    )
    assert propulsion.get("WarpDrive").constant_thrust_n == Decimal("12.5")
    assert prepared.variants[0].variant_id != prepared.variants[0].content_sha256

    anchor = AtlasAnchor.from_options(options, HARDWARE, metrics=METRICS)
    changed = ParameterRegistry().plan_mutations(anchor, {ENGINE_COUNT: 2})
    materializer = HardwareVariantMaterializer(HARDWARE, ArtifactStore(tmp_path / "engine-artifacts"))
    with pytest.raises(AtlasEvaluationError, match="architecture stratum"):
        materializer.prepare(options, changed, architecture_id=anchor.architecture.architecture_id)
    allowed = materializer.prepare(
        options, changed, architecture_id="new-architecture",
        architecture_change_allowed=True,
    )
    assert allowed.architecture_change_allowed


def test_real_mode1_case_builder_aggregates_spacecraft_transformations(tmp_path):
    options, source = _options_file(tmp_path, 1)
    baseline = HARDWARE / options.SpacecraftOptionsFile
    before = file_sha256(baseline)
    built, prepared = _build(tmp_path, options, source, {
        ELECTRIC_PROPELLANT_CAPACITY: 800,
        BOL_POWER: 6,
        THRUST_SCALE: "0.8",
    })

    spacecraft = SpacecraftInspection.from_file(Path(built.HardwarePath) / built.SpacecraftOptionsFile)
    assert spacecraft.global_electric_constraint_enabled
    assert spacecraft.global_electric_capacity_kg == 800
    assert spacecraft.effective_power_systems()[0].p0_kw == 6
    assert spacecraft.effective_electric_propulsion_systems()[0].thrust_scale == Decimal("0.8")
    assert len(prepared.variants) == 1
    assert file_sha256(baseline) == before


def test_real_mode2_case_builder_applies_global_and_launch_controls(tmp_path):
    options, source = _options_file(tmp_path, 2)
    options.Journeys[0].bounded_departure_date = 1
    options.write_options_file(str(source), True)
    built, prepared = _build(tmp_path, options, source, {
        LAUNCH_EPOCH: "60001.5",
        LAUNCH_C3_INPUT: 5,
        MAXIMUM_MASS: 1200,
        ELECTRIC_PROPELLANT_CAPACITY: 700,
        ENGINE_DUTY_CYCLE: "0.8",
        BOL_POWER: 6,
        THRUST_SCALE: "0.7",
    })
    assert built.launch_window_open_date == pytest.approx(60001.5)
    assert built.Journeys[0].wait_time_bounds == [0.0, 0.0]
    assert built.Journeys[0].departure_date_bounds == pytest.approx([60001.5, 60001.5])
    assert built.Journeys[0].initial_impulse_bounds == pytest.approx([5**0.5, 5**0.5])
    assert built.maximum_mass == pytest.approx(1200)
    assert built.maximum_electric_propellant == pytest.approx(700)
    assert built.enable_electric_propellant_tank_constraint == 1
    assert built.engine_duty_cycle == pytest.approx(0.8)
    assert built.power_at_1_AU == pytest.approx(6)
    assert built.thrust_scale_factor == pytest.approx(0.7)
    assert prepared.launch_performance["c3_km2_s2"] == "5"


def test_trialx_nearest_secant_adjustment_and_bounds():
    descriptions = (
        "j0p0FBLTEphemerisPeggedLaunchDirectInsertion: event left state epoch",
        "j0p0FBLTEphemerisPeggedLaunchDirectInsertion: magnitude of outgoing velocity asymptote",
        "j0p0FBLT: phase flight time",
    )
    parent = TrialXSeed("eval-parent", descriptions, (60000, 2, 100), (59000, 0, 0), (61000, 10, 500))
    grandparent = TrialXSeed("eval-grand", descriptions, (59999, 1.5, 90), (59000, 0, 0), (61000, 10, 500))
    transported, manifest = transport_trialx(
        parent, {LAUNCH_EPOCH: 60002, LAUNCH_C3_INPUT: 9},
        grandparent=grandparent, axis_values=(3, 2, 1),
        axis_transform=ParameterTransform.LINEAR,
    )
    assert manifest.method == "secant"
    assert manifest.secant_ratio == pytest.approx(1)
    assert transported.decision_vector == pytest.approx((60002, 3, 110))

    with pytest.raises(AtlasEvaluationError, match="above source bounds"):
        transport_trialx(
            TrialXSeed("p", ("j0p0: other",), (1,), (0,), (1.5,)), {},
            grandparent=TrialXSeed("g", ("j0p0: other",), (0,), (0,), (1.5,)),
            axis_values=(2, 1, 0),
        )


_PREFIX = "j0p0FBLTEphemerisPeggedLaunchDirectInsertion: "
_EPOCH = _PREFIX + "event left state epoch"
_SPHERICAL = tuple(_PREFIX + field for field in (
    "magnitude of outgoing velocity asymptote", "RA of departure asymptote",
    "DEC of departure asymptote",
))
_XYZ = tuple(_PREFIX + "V_infinity_out_" + component for component in "xyz")
_SPEED = _PREFIX + "V_infinity_out_speed"
_TIME = "j0p0FBLT: phase flight time"


@pytest.mark.parametrize("extra", [(), (_SPEED,)])
def test_cartesian_replay_and_fixed_c3_preserve_direction_and_nonlaunch_bounds(extra):
    # The optional speed is an independent NLP variable. Its residual may be
    # small but nonzero, and the physical direction comes from x, y, z.
    values = (3, -4, 5) + ((math.sqrt(50) + 1e-10,) if extra else ())
    seed = TrialXSeed(
        "parent", (_EPOCH, *_XYZ, *extra, _TIME), (60000, *values, 100),
        (59999, *([-10] * len(values)), 90), (60001, *([10] * len(values)), 110),
    )
    assert transport_trialx(seed, {})[0] == seed
    fixed, manifest = transport_trialx(seed, {LAUNCH_EPOCH: 60002, LAUNCH_C3_INPUT: 9})
    assert fixed.xdescriptions == (_EPOCH, *_SPHERICAL, _TIME)
    assert fixed.decision_vector == pytest.approx((60002, 3, math.atan2(-4, 3), math.pi / 4, 100))
    assert fixed.lower_bounds == (59999, 3, -math.pi, -math.pi / 2, 90)
    assert fixed.upper_bounds == (60001, 3, math.pi, math.pi / 2, 110)
    assert manifest.adjusted_descriptions == (_EPOCH, *_SPHERICAL)
    assert manifest.source_evaluation_keys == ("parent",)
    with pytest.raises(AtlasEvaluationError, match="above source bounds.*phase flight time"):
        transport_trialx(
            replace(seed, decision_vector=(60000, *values, 111)), {LAUNCH_C3_INPUT: 9},
        )


def test_cartesian_zero_has_no_direction_but_tiny_nonzero_and_poles_do():
    zero = TrialXSeed("zero", _XYZ, (0, 0, 0))
    fixed, _ = transport_trialx(zero, {LAUNCH_C3_INPUT: 0})
    assert fixed.xdescriptions == _SPHERICAL
    assert fixed.decision_vector == (0, 0, 0)
    with pytest.raises(AtlasEvaluationError, match="no direction"):
        transport_trialx(zero, {LAUNCH_C3_INPUT: 1})
    for xyz, angles in (((0, -1e-20, 0), (-math.pi / 2, 0)), ((0, 0, 1), (0, math.pi / 2))):
        fixed, _ = transport_trialx(replace(zero, decision_vector=xyz), {LAUNCH_C3_INPUT: 1})
        assert fixed.decision_vector == pytest.approx((1, *angles))


@pytest.mark.parametrize("target, expected", [(4, (2, 315, 0)), (0, (0, 345, 10))])
def test_fixed_c3_written_in_target_angular_sector(tmp_path, target, expected):
    options, source = _options_file(tmp_path, 2)
    options.RLA_bounds = [300, 390]
    options.DLA_bounds = [0, 20]
    options.write_options_file(str(source), True)
    seed = TrialXSeed("cartesian", _XYZ, (1, -1, 0))
    targets = {LAUNCH_C3_INPUT: target}
    fixed, _ = transport_trialx(seed, targets)
    built, _ = _build(tmp_path, options, source, targets, initial_guess=fixed.initial_guess())
    speed, ra, dec = (float(value) for _, value in built.trialX)
    assert (speed, math.degrees(ra), math.degrees(dec)) == pytest.approx(expected)


def test_hardware_only_step_honors_fixed_c3_in_template(tmp_path):
    options, source = _options_file(tmp_path, 2)
    options.Journeys[0].initial_impulse_bounds = [2, 2]
    options.write_options_file(str(source), True)
    seed = TrialXSeed("parent", (*_XYZ, _SPEED, _TIME), (0, 1, 0, 1, 90))
    built, _ = _build(tmp_path, options, source, {MAXIMUM_MASS: 1200}, initial_guess=seed.initial_guess())
    assert tuple(name for name, _ in built.trialX) == (*_SPHERICAL, _TIME)
    assert tuple(float(value) for _, value in built.trialX) == pytest.approx((2, math.pi / 2, 0, 90))


def test_secant_aligns_launch_velocity_and_recomputes_auxiliary_speed():
    previous = TrialXSeed("g", (*_SPHERICAL, _TIME), (1, 0, 0, 90))
    current = TrialXSeed("p", (*_XYZ, _SPEED, _TIME), (0, 1, 0, 1, 100))
    guess, manifest = transport_trialx(current, {}, grandparent=previous, axis_values=(2, 1, 0))
    assert guess.xdescriptions == current.xdescriptions
    assert guess.decision_vector == pytest.approx((-1, 2, 0, math.sqrt(5), 110))
    assert manifest.method == "secant"
    assert manifest.source_evaluation_keys == ("p", "g")
    fixed, _ = transport_trialx(
        previous, {LAUNCH_C3_INPUT: 9}, grandparent=current, axis_values=(2, 1, 0),
    )
    assert fixed.xdescriptions == previous.xdescriptions
    assert fixed.decision_vector == pytest.approx((3, math.atan2(-1, 2), 0, 80))
    other = replace(previous, xdescriptions=(*_SPHERICAL, "j0p1FBLT: phase flight time"))
    with pytest.raises(AtlasEvaluationError, match="incompatible secant"):
        transport_trialx(current, {}, grandparent=other, axis_values=(2, 1, 0))


def test_mixed_secant_wraps_ra_before_checking_source_bounds():
    previous = TrialXSeed("g", _XYZ, (math.cos(0.03), math.sin(0.03), 0))
    current = TrialXSeed("p", _SPHERICAL, (1, 0.01, 0), (0, 0, -1), (2, math.tau, 1))
    guess, _ = transport_trialx(current, {}, grandparent=previous, axis_values=(2, 1, 0))
    x, y = 2 * math.cos(0.01) - math.cos(0.03), 2 * math.sin(0.01) - math.sin(0.03)
    assert guess.decision_vector == pytest.approx((math.hypot(x, y), math.tau + math.atan2(y, x), 0))


@pytest.mark.parametrize("fields", [
    _XYZ[:2], (_SPEED,), (*_XYZ, _SPHERICAL[0]), (_XYZ[1], _XYZ[0], _XYZ[2]),
    (_XYZ[0], _TIME, *_XYZ[1:]), (*_XYZ[:2], _XYZ[2].replace("FBLT", "MGALT")),
    (*_XYZ, "j0p0PeriapseLaunch: event left state vINFout"),
])
def test_ambiguous_launch_rejected(fields):
    with pytest.raises(AtlasEvaluationError, match="launch"):
        transport_trialx(TrialXSeed("bad", fields, (1,) * len(fields)), {LAUNCH_C3_INPUT: 4})


def test_periapse_transport_ignores_later_launch_and_arrival_components():
    fields = ("j0p0PeriapseLaunch: event left state vINFout", "j0p0Intercept: V_infinity_x",
              *tuple(label.replace("j0p0", "j1p0") for label in _XYZ))
    parent = TrialXSeed("p", fields, (1, 2, 3, 4, 5))
    assert transport_trialx(parent, {LAUNCH_C3_INPUT: 9})[0].decision_vector == (3, 2, 3, 4, 5)


def test_post_run_validation_allows_only_the_native_launch_block_to_change(tmp_path):
    seed = TrialXSeed("p", (_EPOCH, *_SPHERICAL, _TIME), (60000, 0, 0, 0, 90))
    labels = (_EPOCH, *_XYZ, _SPEED, _TIME)
    metrics = {
        "xdescriptions": labels,
        "decision_vector": (60001, 0, -3, 4, 5, 91),
        "decision_vector_lower_bounds": (50000, -5, -5, -5, 0, 10),
        "decision_vector_upper_bounds": (70000, 5, 5, 5, 5, 100),
    }
    result = EvaluationResult("r", "c", EvaluationStatus.FEASIBLE, "full", metrics=metrics)
    assert _transport_valid(result, seed)
    for change in (
        {"xdescriptions": (*labels[:-1], "j0p1FBLT: phase flight time")},
        {"xdescriptions": (*_XYZ, _SPEED, _EPOCH, _TIME)},
        {"xdescriptions": tuple(label.replace("FBLT", "MGALT") for label in labels)},
        {"xdescriptions": (*labels[:3], _SPHERICAL[2], _SPEED, _TIME)},
        {"decision_vector": (60001, 0, -3, 4, 5, 101)},
        {"decision_vector_upper_bounds": (70000, 5, 5, 5, 100)},
        {"decision_vector": (60001, 0, math.nan, 4, 5, 91)},
    ):
        assert not _transport_valid(replace(result, metrics={**metrics, **change}), seed)
    stdout = tmp_path / "stdout.log"
    stdout.write_text("Initial guess missing value for: " + _TIME, encoding="utf-8")
    assert not _transport_valid(replace(result, artifacts={"stdout": str(stdout)}), seed)


def _sample(value: int, *, classification=SampleClassification.UNKNOWN) -> FamilySample:
    return FamilySample(
        "family-test", "architecture-test", ComparisonContext("context", 0, "full"),
        ParameterVector.from_mapping({MAXIMUM_MASS: value}), "full",
        classification=classification,
    )


class _ScriptedEvaluator:
    def __init__(self, statuses):
        self.statuses = deque(statuses)
        self.requests = []

    def context_identity(self):
        return {"type": "scripted-atlas"}

    def evaluate(self, request, cancel_event=None):
        self.requests.append(request)
        status = self.statuses.popleft()
        guess = request.initial_guess
        return EvaluationResult(
            request.evaluation_key, request.candidate.candidate_id, status, request.fidelity,
            solver_violation=None if status is EvaluationStatus.FEASIBLE else 0.1,
            metrics={
                "emtg_objective": 1.0,
                "xdescriptions": tuple(guess["xdescriptions"]),
                "decision_vector": tuple(guess["decision_vector"]),
                "decision_vector_lower_bounds": (0.0,),
                "decision_vector_upper_bounds": (2000.0,),
            },
        )


def _rescue_inputs():
    source_sample = _sample(1000, classification=SampleClassification.FEASIBLE_FOUND)
    source_result = EvaluationResult(
        "eval-source", "candidate-source", EvaluationStatus.FEASIBLE, "full",
        metrics={
            "xdescriptions": ("j0p0FBLT: phase flight time",),
            "decision_vector": (100.0,),
            "decision_vector_lower_bounds": (0.0,),
            "decision_vector_upper_bounds": (2000.0,),
        },
    )
    seed = ContinuationSeed.from_result(source_sample, source_result)
    candidate = CandidateRecord("candidate", Genotype(), MissionPhenotype({}, ()), 0)
    prepared = PreparedAtlasCase(
        "architecture-test", 2,
        ParameterApplicationPlan(ParameterVector(()), ()), (),
    )
    policy = RescuePolicy.balanced({
        "inner_loop": "nlp", "nlp_max_run_time": 10,
        "nlp_major_iterations": 100, "mbh_max_trials": 50,
    })
    return seed, candidate, prepared, policy


def test_rescue_stops_on_first_feasible_and_confirms_only_full_negative_cascade():
    seed, candidate, prepared, policy = _rescue_inputs()
    feasible_evaluator = _ScriptedEvaluator([EvaluationStatus.FEASIBLE])
    feasible = FamilySampleEvaluator(feasible_evaluator, policy).evaluate(
        _sample(1100), candidate, prepared, [seed]
    )
    assert feasible.sample.classification is SampleClassification.FEASIBLE_FOUND
    assert len(feasible.attempts) == 1
    family_context = feasible_evaluator.requests[0].context["family"]
    assert family_context["family_id"] == feasible.sample.family_id
    assert family_context["sample_key"] == feasible.sample.sample_key
    assert family_context["coordinates"] == {
        "spacecraft.maximum_mass_kg": "1100"
    }

    negative_evaluator = _ScriptedEvaluator([EvaluationStatus.EMTG_INFEASIBLE] * 4)
    negative = FamilySampleEvaluator(negative_evaluator, policy).evaluate(
        _sample(1100), candidate, prepared, [seed]
    )
    assert negative.sample.classification is SampleClassification.CONFIRMED_NOT_FOUND
    assert len(negative.attempts) == 4
    assert sum(request.budget["inner_loop"] == "mbh" for request in negative_evaluator.requests) == 2


def test_timeout_or_incomplete_transport_keeps_exhausted_rescue_unknown():
    seed, candidate, prepared, policy = _rescue_inputs()
    evaluator = _ScriptedEvaluator([
        EvaluationStatus.TIMED_OUT,
        EvaluationStatus.EMTG_INFEASIBLE,
        EvaluationStatus.EMTG_INFEASIBLE,
        EvaluationStatus.EMTG_INFEASIBLE,
    ])
    outcome = FamilySampleEvaluator(evaluator, policy).evaluate(
        _sample(1100), candidate, prepared, [seed]
    )
    assert outcome.sample.classification is SampleClassification.UNKNOWN
    assert outcome.sample.confidence is None


def test_global_discovery_then_confirmation_executes_only_missing_stable_rescue_stages():
    seed, candidate, prepared, policy = _rescue_inputs()
    discovery_evaluator = _ScriptedEvaluator([
        EvaluationStatus.EMTG_INFEASIBLE,
        EvaluationStatus.EMTG_INFEASIBLE,
    ])
    discovery = FamilySampleEvaluator(discovery_evaluator, policy).evaluate(
        _sample(1100), candidate, prepared, [seed],
        evaluation_profile="global_discovery",
    )
    assert discovery.sample.classification is SampleClassification.UNKNOWN
    discovery_ordinals = {
        item.rescue_stage_ordinal for item in discovery.attempts
    }
    assert discovery_ordinals == {0, 4}

    confirmation_evaluator = _ScriptedEvaluator([
        EvaluationStatus.EMTG_INFEASIBLE,
        EvaluationStatus.EMTG_INFEASIBLE,
    ])
    confirmation = FamilySampleEvaluator(confirmation_evaluator, policy).evaluate(
        discovery.sample, candidate, prepared, [seed],
        evaluation_profile="confirmation",
        previous_attempts=discovery.attempts,
        previous_results=discovery.results,
    )
    assert confirmation.sample.classification is SampleClassification.CONFIRMED_NOT_FOUND
    confirmation_ordinals = {
        item.rescue_stage_ordinal for item in confirmation.attempts
    }
    assert confirmation_ordinals == {3, 5}
    assert discovery_ordinals.isdisjoint(confirmation_ordinals)


def test_atlas_request_identity_and_queue_round_trip_are_path_independent():
    seed, candidate, prepared, _ = _rescue_inputs()
    physical = replace(candidate, phenotype=replace(
        candidate.phenotype,
        mission={"__atlas_case_v1__": prepared.to_dict()},
    ))
    request = EvaluationRequest(
        physical, "full", 9, {"inner_loop": "nlp"}, seed.trialx.initial_guess(),
        {"atlas_case_v1": prepared.to_dict(), "inner_seed_set": (9,)},
    )
    encoded = QueueRequest.from_evaluation_request(request).to_dict()
    decoded = QueueRequest.from_dict(encoded)
    assert decoded.evaluation_key == request.evaluation_key
    assert decoded.request.context["atlas_case_v1"] == prepared.to_dict()
