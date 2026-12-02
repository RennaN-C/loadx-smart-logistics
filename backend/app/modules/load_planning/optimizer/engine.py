from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from functools import partial

from app.modules.load_planning.optimizer.capacity import (
    TruckCapacityInput,
    TruckCapacityResult,
    calculate_truck_capacity,
)
from app.modules.load_planning.optimizer.contracts import (
    IndividualVolume,
    OrderItemInput,
    VolumeIdentity,
)
from app.modules.load_planning.optimizer.geometry import (
    InternalDimensions,
    PositionedAABB,
    _CollisionIndex,
    fits_within_bounds,
    is_collision_free,
)
from app.modules.load_planning.optimizer.loading_sequence import (
    LoadingSequenceDomainError,
    SequencedPlacement,
    assign_loading_sequences,
    is_candidate_delivery_depth_valid,
    is_delivery_depth_configuration_valid,
)
from app.modules.load_planning.optimizer.metrics import (
    ALGORITHM_VERSION,
    LoadMetrics,
    calculate_load_metrics,
)
from app.modules.load_planning.optimizer.ordering import order_volumes
from app.modules.load_planning.optimizer.placement import (
    NoValidPositionError,
    PlacementCandidate,
    TruckDimensionsExceededError,
    select_first_valid_candidate,
)
from app.modules.load_planning.optimizer.quality import (
    CargoBox,
    count_delivery_support_conflicts,
    lateral_centering_shift_cm,
)
from app.modules.load_planning.optimizer.rejections import (
    REJECTION_REASON_PRECEDENCE,
    RejectionReason,
    select_rejection_reason,
)
from app.modules.load_planning.optimizer.rotations import generate_rotations
from app.modules.load_planning.optimizer.support import (
    analyze_support_configuration,
    candidate_direct_support_rejections,
    is_support_configuration_valid,
)
from app.modules.load_planning.optimizer.volumes import (
    expand_order_items,
    validate_individual_volumes,
)
from app.modules.load_planning.optimizer.weight import (
    WeightLimitExceededError,
    calculate_next_weight,
)

MAX_VOLUMES = 200
IMPROVED_ALGORITHM_VERSION = "heuristic-v2"
_MIN_RETRY_CANDIDATE_CHECKS = 64
_MAX_RETRY_CANDIDATE_CHECKS = 2048


class EngineDomainError(ValueError):
    code: str


class InvalidEngineInputError(EngineDomainError):
    code = "INVALID_ENGINE_INPUT"

    def __init__(self, field_name: str, reason: str) -> None:
        self.field_name = field_name
        self.reason = reason
        super().__init__(f"{field_name} {reason}")


class LoadPlanVolumeLimitExceededError(EngineDomainError):
    code = "LOAD_PLAN_VOLUME_LIMIT_EXCEEDED"

    def __init__(self, volume_count: int, max_volumes: int = MAX_VOLUMES) -> None:
        self.volume_count = volume_count
        self.max_volumes = max_volumes
        super().__init__(
            f"expanded load contains {volume_count} volumes; maximum is {max_volumes}"
        )


class EngineInvariantError(RuntimeError):
    code = "LOAD_PLAN_INVARIANT_VIOLATION"

    def __init__(self, field_name: str, reason: str) -> None:
        self.field_name = field_name
        self.reason = reason
        super().__init__(f"{field_name} {reason}")


@dataclass(frozen=True)
class RejectedVolume:
    volume: IndividualVolume
    rejection_reason: RejectionReason

    def __post_init__(self) -> None:
        if not isinstance(self.volume, IndividualVolume):
            raise InvalidEngineInputError("volume", "must be an IndividualVolume")
        if not isinstance(self.rejection_reason, RejectionReason):
            raise InvalidEngineInputError(
                "rejection_reason", "must be a RejectionReason"
            )

    @property
    def identity(self) -> VolumeIdentity:
        return self.volume.identity


@dataclass(frozen=True)
class LoadPlanResult:
    capacity: TruckCapacityResult
    placed_volumes: tuple[SequencedPlacement, ...]
    rejected_volumes: tuple[RejectedVolume, ...]
    metrics: LoadMetrics


@dataclass(frozen=True)
class _Packing:
    placements: tuple[PlacementCandidate, ...]
    rejected: tuple[RejectedVolume, ...]
    weight: Decimal
    candidate_checks: int


class _RetryBudgetExceeded(Exception):
    pass


@dataclass
class _CandidateSearchFrontier:
    candidate_checks: int = 0
    candidate_check_limit: int | None = None
    saw_collision_free: bool = False
    saw_support_valid: bool = False
    support_reasons: set[RejectionReason] = field(default_factory=set)

    def rejection_reason(self) -> RejectionReason:
        if self.saw_support_valid or not self.candidate_checks:
            return RejectionReason.NO_VALID_POSITION
        if self.saw_collision_free:
            ordered_reasons = tuple(
                reason
                for reason in REJECTION_REASON_PRECEDENCE
                if reason in self.support_reasons
            )
            if not ordered_reasons:
                raise EngineInvariantError(
                    "candidate_frontier",
                    "support rejection must have a structural reason",
                )
            return select_rejection_reason(ordered_reasons)
        return RejectionReason.COLLISION


def _has_dimensionally_viable_rotation(
    volume: IndividualVolume,
    bounds: InternalDimensions,
) -> bool:
    return any(
        rotation.used_width_cm <= bounds.internal_width_cm
        and rotation.used_height_cm <= bounds.internal_height_cm
        and rotation.used_length_cm <= bounds.internal_length_cm
        for rotation in generate_rotations(volume)
    )


def _preflight_volume_count(order_items: object) -> None:
    if not isinstance(order_items, Sequence) or isinstance(
        order_items, (str, bytes, bytearray)
    ):
        raise InvalidEngineInputError(
            "order_items", "must be an ordered sequence of OrderItemInput"
        )
    if not order_items:
        raise InvalidEngineInputError("order_items", "must not be empty")

    volume_count = 0
    for position, item in enumerate(order_items):
        if not isinstance(item, OrderItemInput):
            raise InvalidEngineInputError(
                f"order_items[{position}]", "must be an OrderItemInput"
            )
        if (
            not isinstance(item.quantity, int)
            or isinstance(item.quantity, bool)
            or item.quantity <= 0
        ):
            raise InvalidEngineInputError(
                f"order_items[{position}].quantity",
                "must be a positive integer",
            )
        volume_count += item.quantity
        if volume_count > MAX_VOLUMES:
            raise LoadPlanVolumeLimitExceededError(volume_count)


def _weight_context(*weights: Decimal) -> Context:
    minimum_exponent = min(weight.as_tuple().exponent for weight in weights)
    highest_adjusted = max(weight.adjusted() for weight in weights)
    required_precision = highest_adjusted - minimum_exponent + len(str(MAX_VOLUMES)) + 2
    return Context(prec=max(28, required_precision), rounding=ROUND_HALF_UP)


def _calculate_next_weight_deterministically(
    current_weight_kg: Decimal,
    candidate_weight_kg: Decimal,
    max_weight_kg: Decimal,
) -> Decimal:
    with localcontext(
        _weight_context(
            current_weight_kg,
            candidate_weight_kg,
            max_weight_kg,
        )
    ):
        return calculate_next_weight(
            current_weight_kg,
            candidate_weight_kg,
            max_weight_kg,
        )


def _support_rejection_reasons(
    candidate: PlacementCandidate,
    placed_candidates: tuple[PlacementCandidate, ...],
) -> tuple[RejectionReason, ...]:
    direct_reasons = candidate_direct_support_rejections(candidate, placed_candidates)
    if direct_reasons:
        return direct_reasons

    configuration = (*placed_candidates, candidate)
    placements_by_identity = {
        placement.identity: placement for placement in configuration
    }
    detected: set[RejectionReason] = set()
    for assessment in analyze_support_configuration(configuration):
        if any(
            not placements_by_identity[identity].volume.stackable
            for identity in assessment.direct_supporter_identities
        ):
            detected.add(RejectionReason.NON_STACKABLE_SUPPORT)
        if any(
            placements_by_identity[identity].volume.fragile
            for identity in assessment.load_bearing_supporter_identities
        ):
            detected.add(RejectionReason.FRAGILE_SUPPORT_WEIGHT_EXCEEDED)
        if not assessment.is_fully_supported:
            detected.add(RejectionReason.INSUFFICIENT_SUPPORT)

    reasons = tuple(
        reason for reason in REJECTION_REASON_PRECEDENCE if reason in detected
    )
    return reasons


def _make_rejection(
    volume: IndividualVolume,
    reason: RejectionReason,
) -> RejectedVolume:
    return RejectedVolume(volume=volume, rejection_reason=reason)


def _validate_candidate_for_engine(
    candidate: PlacementCandidate,
    *,
    frontier: _CandidateSearchFrontier,
    placed_candidates: tuple[PlacementCandidate, ...],
    placed_boxes: tuple[PositionedAABB, ...],
    bounds: InternalDimensions,
    collision_index: _CollisionIndex | None = None,
) -> bool:
    frontier.candidate_checks += 1
    if (
        frontier.candidate_check_limit is not None
        and frontier.candidate_checks > frontier.candidate_check_limit
    ):
        raise _RetryBudgetExceeded
    collision_free = (
        collision_index.is_collision_free(candidate.box)
        if collision_index is not None
        else is_collision_free(candidate.box, placed_boxes)
    )
    if not collision_free:
        return False
    frontier.saw_collision_free = True

    support_reasons = _support_rejection_reasons(candidate, placed_candidates)
    if support_reasons:
        frontier.support_reasons.update(support_reasons)
        return False
    frontier.saw_support_valid = True
    return is_candidate_delivery_depth_valid(
        candidate,
        placed_candidates,
        bounds,
    )


def _require_invariant(condition: bool, field_name: str, reason: str) -> None:
    if not condition:
        raise EngineInvariantError(field_name, reason)


def _revalidate_final_result(
    result: LoadPlanResult,
    expanded_volumes: tuple[IndividualVolume, ...],
    bounds: InternalDimensions,
    accepted_weight_kg: Decimal,
    algorithm_version: str,
) -> None:
    placements = tuple(item.placement for item in result.placed_volumes)
    placed_volumes = tuple(item.volume for item in result.placed_volumes)
    rejected_volumes = tuple(item.volume for item in result.rejected_volumes)

    source_by_identity = {volume.identity: volume for volume in expanded_volumes}
    output_volumes = (*placed_volumes, *rejected_volumes)
    output_identities = tuple(volume.identity for volume in output_volumes)
    _require_invariant(
        len(output_identities) == len(set(output_identities)),
        "volumes",
        "must contain unique identities",
    )
    _require_invariant(
        set(output_identities) == set(source_by_identity),
        "volumes",
        "must be a complete partition of expanded input",
    )
    _require_invariant(
        all(volume == source_by_identity[volume.identity] for volume in output_volumes),
        "volumes",
        "must preserve every expanded input volume",
    )

    for position, placement in enumerate(placements):
        _require_invariant(
            fits_within_bounds(placement.box, bounds),
            f"placed_volumes[{position}].box",
            "must fit within bounds",
        )
        _require_invariant(
            placement.rotation in generate_rotations(placement.volume),
            f"placed_volumes[{position}].rotation",
            "must be allowed for the volume",
        )
        _require_invariant(
            is_collision_free(
                placement.box,
                tuple(other.box for other in placements[position + 1 :]),
            ),
            f"placed_volumes[{position}].box",
            "must be collision free",
        )

    _require_invariant(
        is_support_configuration_valid(placements),
        "placed_volumes",
        "must form a valid support configuration",
    )
    _require_invariant(
        is_delivery_depth_configuration_valid(placements, bounds),
        "placed_volumes",
        "must follow delivery depth monotonicity",
    )
    _require_invariant(
        assign_loading_sequences(placements, bounds) == result.placed_volumes,
        "placed_volumes",
        "must use the deterministic loading sequence",
    )

    revalidated_weight = Decimal(0)
    for volume in placed_volumes:
        revalidated_weight = _calculate_next_weight_deterministically(
            revalidated_weight,
            volume.weight_kg,
            result.capacity.max_weight_kg,
        )
    _require_invariant(
        revalidated_weight == accepted_weight_kg,
        "metrics.total_weight_kg",
        "must match accepted incremental weight",
    )

    expected_metrics = calculate_load_metrics(
        internal_volume_cm3=result.capacity.internal_volume_cm3,
        placed_volumes=placed_volumes,
        rejected_volumes=rejected_volumes,
        algorithm_version=algorithm_version,
    )
    _require_invariant(
        result.metrics == expected_metrics,
        "metrics",
        "must match a fresh deterministic calculation",
    )
    _require_invariant(
        result.metrics.total_weight_kg == accepted_weight_kg,
        "metrics.total_weight_kg",
        "must match accepted incremental weight",
    )
    _require_invariant(
        all(
            isinstance(item.rejection_reason, RejectionReason)
            for item in result.rejected_volumes
        ),
        "rejected_volumes",
        "must use only catalog rejection reasons",
    )


def calculate_load_plan(
    truck: TruckCapacityInput,
    order_items: Sequence[OrderItemInput],
) -> LoadPlanResult:
    """Run the complete deterministic heuristic without database or HTTP access."""

    if not isinstance(truck, TruckCapacityInput):
        raise InvalidEngineInputError("truck", "must be a TruckCapacityInput")

    _preflight_volume_count(order_items)
    return calculate_volume_load_plan(truck, expand_order_items(order_items))


def calculate_volume_load_plan(
    truck: TruckCapacityInput, volumes: Sequence[IndividualVolume]
) -> LoadPlanResult:
    """Calculate a selected subset without renumbering physical identities."""
    return _calculate_volume_load_plans(truck, volumes, include_original=False)[0]


def calculate_fleet_load_plans(
    truck: TruckCapacityInput, volumes: Sequence[IndividualVolume]
) -> tuple[LoadPlanResult, ...]:
    """Keep distinct partial allocations available to the bounded fleet search."""
    return _calculate_volume_load_plans(truck, volumes, include_original=True)


def _calculate_volume_load_plans(
    truck: TruckCapacityInput,
    volumes: Sequence[IndividualVolume],
    *,
    include_original: bool,
) -> tuple[LoadPlanResult, ...]:
    capacity = calculate_truck_capacity(truck)
    expanded_volumes = tuple(volumes)
    if not expanded_volumes or any(
        not isinstance(v, IndividualVolume) for v in expanded_volumes
    ):
        raise InvalidEngineInputError("volumes", "must contain IndividualVolume")
    if len(expanded_volumes) > MAX_VOLUMES:
        raise LoadPlanVolumeLimitExceededError(len(expanded_volumes))
    if len({v.identity for v in expanded_volumes}) != len(expanded_volumes):
        raise InvalidEngineInputError("volumes", "must preserve unique identities")

    validate_individual_volumes(expanded_volumes)
    ordering_weights = tuple(volume.weight_kg for volume in expanded_volumes)
    with localcontext(_weight_context(*(ordering_weights + (capacity.max_weight_kg,)))):
        ordered_volumes = order_volumes(expanded_volumes)
    bounds = InternalDimensions(
        capacity.internal_width_cm,
        capacity.internal_height_cm,
        capacity.internal_length_cm,
    )
    original = _pack_volumes(ordered_volumes, bounds, capacity)
    alternative = _try_alternative(ordered_volumes, original, bounds, capacity)
    if alternative is None:
        return (
            _finalize_plan(
                original, expanded_volumes, bounds, capacity, ALGORITHM_VERSION
            ),
        )

    preferred = _finalize_plan(
        alternative, expanded_volumes, bounds, capacity, IMPROVED_ALGORITHM_VERSION
    )
    if (
        include_original
        and original.placements
        and alternative.rejected
        and {item.identity for item in original.rejected}
        != {item.identity for item in alternative.rejected}
    ):
        return preferred, _finalize_plan(
            original, expanded_volumes, bounds, capacity, ALGORITHM_VERSION
        )
    return (preferred,)


def _try_alternative(
    volumes: tuple[IndividualVolume, ...],
    original: _Packing,
    bounds: InternalDimensions,
    capacity: TruckCapacityResult,
) -> _Packing | None:
    retry_order = _retry_order(volumes, original.placements, original.rejected, bounds)
    if retry_order == volumes:
        return None
    # Keep the extra work bounded by checks, so the output is independent of CPU speed.
    budget = max(
        _MIN_RETRY_CANDIDATE_CHECKS,
        min(_MAX_RETRY_CANDIDATE_CHECKS, original.candidate_checks // 5),
    )
    try:
        alternative = _pack_volumes(
            retry_order, bounds, capacity, candidate_check_limit=budget
        )
    except _RetryBudgetExceeded:
        return None
    if _packing_key(alternative.placements) > _packing_key(original.placements):
        return alternative
    return None


def _finalize_plan(
    packing: _Packing,
    expanded_volumes: tuple[IndividualVolume, ...],
    bounds: InternalDimensions,
    capacity: TruckCapacityResult,
    algorithm_version: str,
) -> LoadPlanResult:
    placements = packing.placements
    shift = lateral_centering_shift_cm(
        _cargo_boxes(placements), bounds.internal_width_cm, packing.weight
    )
    if shift:
        placements = tuple(
            replace(
                placement,
                box=replace(
                    placement.box, position_x_cm=placement.position_x_cm + shift
                ),
            )
            for placement in placements
        )
        algorithm_version = IMPROVED_ALGORITHM_VERSION

    try:
        sequenced_placements = assign_loading_sequences(placements, bounds)
    except LoadingSequenceDomainError as exc:
        raise EngineInvariantError(
            "placed_volumes", "failed final loading sequence validation"
        ) from exc

    result = LoadPlanResult(
        capacity=capacity,
        placed_volumes=sequenced_placements,
        rejected_volumes=packing.rejected,
        metrics=calculate_load_metrics(
            internal_volume_cm3=capacity.internal_volume_cm3,
            placed_volumes=tuple(item.volume for item in sequenced_placements),
            rejected_volumes=tuple(item.volume for item in packing.rejected),
            algorithm_version=algorithm_version,
        ),
    )
    _revalidate_final_result(
        result, expanded_volumes, bounds, packing.weight, algorithm_version
    )
    return result


def _cargo_boxes(placements: Sequence[PlacementCandidate]) -> tuple[CargoBox, ...]:
    return tuple(
        CargoBox(item.box, item.volume.weight_kg, item.volume.delivery_sequence)
        for item in placements
    )


def _packing_key(placements: Sequence[PlacementCandidate]) -> tuple[int, int, int]:
    return (
        len(placements),
        sum(item.volume.volume_cm3 for item in placements),
        -count_delivery_support_conflicts(_cargo_boxes(placements)),
    )


def _retry_order(
    volumes: tuple[IndividualVolume, ...],
    placements: tuple[PlacementCandidate, ...],
    rejected: tuple[RejectedVolume, ...],
    bounds: InternalDimensions,
) -> tuple[IndividualVolume, ...]:
    reasons = {item.rejection_reason for item in rejected}
    if RejectionReason.NO_VALID_POSITION in reasons or (
        any(item.position_y_cm for item in placements)
        and count_delivery_support_conflicts(_cargo_boxes(placements))
    ):
        return tuple(sorted(volumes, key=lambda volume: -volume.delivery_sequence))
    if RejectionReason.TRUCK_WEIGHT_EXCEEDED in reasons:
        return tuple(sorted(volumes, key=lambda volume: volume.weight_kg))
    if reasons.intersection(
        {
            RejectionReason.COLLISION,
            RejectionReason.NON_STACKABLE_SUPPORT,
            RejectionReason.FRAGILE_SUPPORT_WEIGHT_EXCEEDED,
            RejectionReason.INSUFFICIENT_SUPPORT,
        }
    ):
        return tuple(sorted(volumes, key=lambda volume: _support_order(volume, bounds)))
    return volumes


def _support_order(
    volume: IndividualVolume, bounds: InternalDimensions
) -> tuple[bool, int]:
    footprint = max(
        (
            rotation.used_width_cm * rotation.used_length_cm
            for rotation in generate_rotations(volume)
            if rotation.used_width_cm <= bounds.internal_width_cm
            and rotation.used_height_cm <= bounds.internal_height_cm
            and rotation.used_length_cm <= bounds.internal_length_cm
        ),
        default=0,
    )
    return (volume.fragile or not volume.stackable, -footprint)


def _pack_volumes(
    ordered_volumes: tuple[IndividualVolume, ...],
    bounds: InternalDimensions,
    capacity: TruckCapacityResult,
    *,
    candidate_check_limit: int | None = None,
) -> _Packing:
    placed_candidates: list[PlacementCandidate] = []
    collision_index = _CollisionIndex(bounds)
    rejected_volumes: list[RejectedVolume] = []
    current_weight_kg = Decimal(0)
    candidate_checks = 0

    for volume in ordered_volumes:
        if not _has_dimensionally_viable_rotation(volume, bounds):
            rejected_volumes.append(
                _make_rejection(
                    volume,
                    RejectionReason.TRUCK_DIMENSIONS_EXCEEDED,
                )
            )
            continue

        try:
            next_weight_kg = _calculate_next_weight_deterministically(
                current_weight_kg,
                volume.weight_kg,
                capacity.max_weight_kg,
            )
        except WeightLimitExceededError:
            rejected_volumes.append(
                _make_rejection(volume, RejectionReason.TRUCK_WEIGHT_EXCEEDED)
            )
            continue

        placed_snapshot = tuple(placed_candidates)
        placed_boxes = tuple(placement.box for placement in placed_snapshot)
        frontier = _CandidateSearchFrontier(
            candidate_check_limit=(
                candidate_check_limit - candidate_checks
                if candidate_check_limit is not None
                else None
            )
        )
        validate_candidate = partial(
            _validate_candidate_for_engine,
            frontier=frontier,
            placed_candidates=placed_snapshot,
            placed_boxes=placed_boxes,
            bounds=bounds,
            collision_index=collision_index,
        )

        try:
            candidate = select_first_valid_candidate(
                volume,
                bounds,
                placed_boxes,
                validate_candidate=validate_candidate,
            )
        except TruckDimensionsExceededError:
            rejected_volumes.append(
                _make_rejection(
                    volume,
                    RejectionReason.TRUCK_DIMENSIONS_EXCEEDED,
                )
            )
        except NoValidPositionError:
            rejected_volumes.append(
                _make_rejection(volume, frontier.rejection_reason())
            )
        else:
            placed_candidates.append(candidate)
            collision_index.add(candidate.box)
            current_weight_kg = next_weight_kg
        candidate_checks += frontier.candidate_checks

    return _Packing(
        tuple(placed_candidates),
        tuple(rejected_volumes),
        current_weight_kg,
        candidate_checks,
    )
