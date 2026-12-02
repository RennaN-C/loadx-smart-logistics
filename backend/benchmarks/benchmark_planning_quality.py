"""Compare deterministic planning quality and runtime across local checkouts."""

import argparse
import json
import platform
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from types import SimpleNamespace
from uuid import UUID

from benchmarks.benchmark_scalability import _checked_plans, _git_revision


def _cases():
    from app.modules.load_planning.optimizer.capacity import TruckCapacityInput
    from benchmarks.scalability_cases import ScalabilityCase, build_case

    box, other, third = build_case("dense", 3, 1).items
    delivery = ScalabilityCase(
        (replace(box, length_cm=20), replace(other, delivery_sequence=2)),
        (TruckCapacityInput(10, 10, 30, Decimal(10)),) * 2,
    )
    stack = TruckCapacityInput(10, 20, 10, Decimal(10))
    yield (
        "lateral_balance",
        "engine",
        ScalabilityCase(
            (replace(box, weight_kg=Decimal(3)), replace(other, weight_kg=Decimal(1))),
            (TruckCapacityInput(50, 10, 10, Decimal(10)),),
        ),
    )
    yield "delivery_depth", "engine", delivery
    yield (
        "delivery_support",
        "engine",
        ScalabilityCase(
            (replace(box, weight_kg=Decimal(5)), replace(other, delivery_sequence=2)),
            (stack,),
        ),
    )
    yield (
        "fragile_stack",
        "engine",
        ScalabilityCase(
            (replace(box, fragile=True, weight_kg=Decimal(5)), other), (stack,)
        ),
    )
    yield (
        "payload",
        "engine",
        ScalabilityCase(
            (
                replace(box, weight_kg=Decimal(8)),
                replace(other, weight_kg=Decimal(5)),
                replace(third, weight_kg=Decimal(5)),
            ),
            (TruckCapacityInput(30, 10, 10, Decimal(10)),),
        ),
    )
    yield "delivery_fleet", "multi", delivery
    yield (
        "fleet_order_splits",
        "multi",
        ScalabilityCase(
            (
                replace(box, weight_kg=Decimal(8)),
                replace(other, order_id=box.order_id, weight_kg=Decimal(8)),
                replace(third, weight_kg=Decimal(5)),
                replace(third, order_item_id=UUID(int=40_000), weight_kg=Decimal(5)),
            ),
            (
                TruckCapacityInput(30, 10, 10, Decimal(10)),
                TruckCapacityInput(30, 10, 10, Decimal(18)),
            ),
        ),
    )
    for count in (25, 50, 100, 200):
        yield f"dense_{count}", "engine", build_case("dense", count, 1)
    yield "distribution_100", "multi", build_case("distribution", 100, 5)
    yield "distribution_200", "multi", build_case("distribution", 200, 10)
    yield "heterogeneous_100", "engine", build_case("heterogeneous", 100, 1)
    yield "deliveries_100", "engine", build_case("deliveries", 100, 1)
    yield "adversarial_100", "engine", build_case("adversarial", 100, 1)


def _quality(plans):
    from app.modules.load_planning.optimizer.support import (
        analyze_support_configuration,
    )

    lateral_offsets = []
    conflicts = 0
    for plan in plans:
        placed = plan.placed_volumes
        weight = plan.metrics.total_weight_kg
        if weight:
            moment = sum(
                row.volume.weight_kg * (2 * row.position_x_cm + row.used_width_cm)
                for row in placed
            )
            lateral_offsets.append(
                abs(moment / weight - plan.capacity.internal_width_cm) / 2
            )
        delivery = {row.identity: row.volume.delivery_sequence for row in placed}
        conflicts += sum(
            delivery[support] < delivery[assessment.identity]
            for assessment in analyze_support_configuration(
                tuple(row.placement for row in placed)
            )
            for support in assessment.direct_supporter_identities
        )

    payload = sum(plan.capacity.max_weight_kg for plan in plans)
    carried = sum(plan.metrics.total_weight_kg for plan in plans)
    orders_by_truck = [
        {row.volume.order_id for row in plan.placed_volumes} for plan in plans
    ]
    capacity = sum(plan.capacity.internal_volume_cm3 for plan in plans)
    used = sum(plan.metrics.used_volume_cm3 for plan in plans)
    return {
        "trucks": len(plans),
        "placed": sum(plan.metrics.loaded_count for plan in plans),
        "occupancy_percent": round(float(used * 100 / capacity), 2)
        if capacity
        else None,
        "free_volume_cm3": capacity - used,
        "payload_percent": round(float(carried * 100 / payload), 2)
        if payload
        else None,
        "max_lateral_offset_cm": round(float(max(lateral_offsets)), 2)
        if lateral_offsets
        else None,
        "delivery_support_conflicts": conflicts,
        "extra_order_truck_links": sum(map(len, orders_by_truck))
        - len(set().union(*orders_by_truck)),
    }


def _measure(case, operation, iterations):
    from app.modules.load_planning.optimizer.engine import calculate_load_plan
    from app.modules.load_planning.optimizer.multi_truck import (
        MultiTruckCandidate,
        optimize_multi_truck,
    )
    from app.modules.load_planning.optimizer.volumes import expand_order_items

    volumes = expand_order_items(case.items)
    trucks = tuple(
        MultiTruckCandidate(UUID(int=index), capacity)
        for index, capacity in enumerate(case.trucks, start=1)
    )

    def calculate():
        if operation == "multi":
            return optimize_multi_truck(trucks, volumes)
        return calculate_load_plan(case.trucks[0], case.items)

    first = calculate()
    samples = []
    for _ in range(iterations):
        started = perf_counter_ns()
        result = calculate()
        samples.append((perf_counter_ns() - started) / 1_000_000)
        assert result == first

    plans, remaining, attempts = _checked_plans(
        SimpleNamespace(operation=operation), first, volumes
    )
    return {
        "p50_ms": round(median(samples), 3),
        "remaining": len(remaining),
        "packing_cache_misses": attempts,
        **_quality(plans),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-root", type=Path, default=Path.cwd())
    parser.add_argument("--iterations", type=int, default=7)
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("--iterations must be positive")

    backend_root = args.backend_root.resolve()
    sys.path.insert(0, str(backend_root))
    print(
        json.dumps(
            {
                "revision": _git_revision(backend_root),
                "platform": platform.platform(),
                "python": platform.python_version(),
                "iterations": args.iterations,
                "cases": {
                    name: _measure(case, operation, args.iterations)
                    for name, operation, case in _cases()
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
