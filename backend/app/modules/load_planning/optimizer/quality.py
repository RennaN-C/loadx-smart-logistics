from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext

from app.modules.load_planning.optimizer.geometry import PositionedAABB
from app.modules.load_planning.optimizer.support import support_contact_rectangle

_QUANTUM = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class CargoBox:
    box: PositionedAABB
    weight_kg: Decimal
    delivery_sequence: int


@dataclass(frozen=True, slots=True)
class LoadQuality:
    free_volume_cm3: int
    remaining_payload_kg: Decimal
    payload_utilization_percent: Decimal
    cargo_center_of_gravity_cm: tuple[Decimal, Decimal, Decimal] | None
    lateral_center_offset_cm: Decimal | None
    longitudinal_center_offset_cm: Decimal | None
    delivery_support_conflicts: int


def count_delivery_support_conflicts(cargo: Sequence[CargoBox]) -> int:
    """Count direct supports scheduled for delivery before their supported cargo."""
    if len({item.delivery_sequence for item in cargo}) < 2:
        return 0
    by_top: dict[int, list[CargoBox]] = {}
    for lower in cargo:
        top = lower.box.position_y_cm + lower.box.used_height_cm
        by_top.setdefault(top, []).append(lower)
    return sum(
        1
        for upper in cargo
        for lower in by_top.get(upper.box.position_y_cm, ())
        if lower.delivery_sequence < upper.delivery_sequence
        and support_contact_rectangle(upper.box, lower.box) is not None
    )


def _moment_context(
    cargo: Sequence[CargoBox], max_weight_kg: Decimal, max_coordinate_cm: int
) -> Context:
    weights = (max_weight_kg, *(item.weight_kg for item in cargo))
    min_exponent = min(weight.as_tuple().exponent for weight in weights)
    max_adjusted = max(weight.adjusted() for weight in weights)
    precision = (
        max_adjusted
        - min_exponent
        + len(str(max_coordinate_cm))
        + len(str(len(weights)))
        + 8
    )
    return Context(prec=max(28, precision), rounding=ROUND_HALF_UP)


def _twice_lateral_moment(cargo: Sequence[CargoBox]) -> Decimal:
    return sum(
        (
            item.weight_kg * (2 * item.box.position_x_cm + item.box.used_width_cm)
            for item in cargo
        ),
        start=Decimal(0),
    )


def lateral_centering_shift_cm(
    cargo: Sequence[CargoBox], width_cm: int, total_weight_kg: Decimal
) -> int:
    """Find the nearest integer translation within the free width."""
    if not cargo:
        return 0
    left = min(item.box.position_x_cm for item in cargo)
    right = width_cm - max(
        item.box.position_x_cm + item.box.used_width_cm for item in cargo
    )
    if left == right == 0:
        return 0
    with localcontext(_moment_context(cargo, total_weight_kg, width_cm)):
        twice_weight = 2 * total_weight_kg
        delta = width_cm * total_weight_kg - _twice_lateral_moment(cargo)
        # Integer division gives the two closest options without rounding the moment.
        near = int(delta // twice_weight)
        other = near + (1 if delta > 0 else -1)
        options = (max(-left, min(right, shift)) for shift in (near, other))
        return min(
            options, key=lambda shift: (abs(delta - shift * twice_weight), abs(shift))
        )


def calculate_load_quality(
    cargo: Sequence[CargoBox],
    *,
    width_cm: int,
    length_cm: int,
    max_weight_kg: Decimal,
    total_weight_kg: Decimal,
    free_volume_cm3: int,
) -> LoadQuality:
    max_coordinate = max(
        width_cm,
        length_cm,
        *(entry.box.position_y_cm + entry.box.used_height_cm for entry in cargo),
    )
    with localcontext(_moment_context(cargo, max_weight_kg, max_coordinate)):
        utilization = (total_weight_kg * 100 / max_weight_kg).quantize(_QUANTUM)
        remaining_payload = max_weight_kg - total_weight_kg
        center = lateral_offset = longitudinal_offset = None
        if total_weight_kg:
            twice_weight = 2 * total_weight_kg
            x = _twice_lateral_moment(cargo) / twice_weight
            y = (
                sum(
                    entry.weight_kg
                    * (2 * entry.box.position_y_cm + entry.box.used_height_cm)
                    for entry in cargo
                )
                / twice_weight
            )
            z = (
                sum(
                    entry.weight_kg
                    * (2 * entry.box.position_z_cm + entry.box.used_length_cm)
                    for entry in cargo
                )
                / twice_weight
            )
            center = (x.quantize(_QUANTUM), y.quantize(_QUANTUM), z.quantize(_QUANTUM))
            lateral_offset = abs(x - Decimal(width_cm) / 2).quantize(_QUANTUM)
            longitudinal_offset = abs(z - Decimal(length_cm) / 2).quantize(_QUANTUM)
    return LoadQuality(
        free_volume_cm3=free_volume_cm3,
        remaining_payload_kg=remaining_payload,
        payload_utilization_percent=utilization,
        cargo_center_of_gravity_cm=center,
        lateral_center_offset_cm=lateral_offset,
        longitudinal_center_offset_cm=longitudinal_offset,
        delivery_support_conflicts=count_delivery_support_conflicts(cargo),
    )
