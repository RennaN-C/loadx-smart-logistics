from dataclasses import replace
from decimal import Decimal

import pytest

from app.modules.load_planning.optimizer.comparison import compare_trucks
from app.modules.load_planning.optimizer.engine import IMPROVED_ALGORITHM_VERSION
from app.modules.load_planning.optimizer.metrics import ALGORITHM_VERSION
from benchmarks.benchmark_truck_comparison import (
    TRUCK_COUNTS,
    VOLUME_COUNTS,
    build_benchmark_case,
    run_benchmark_case,
    validate_comparison_result,
)


@pytest.mark.parametrize("truck_count", TRUCK_COUNTS)
@pytest.mark.parametrize("volume_count", VOLUME_COUNTS)
def test_benchmark_case_generator_builds_the_required_matrix(
    truck_count: int,
    volume_count: int,
) -> None:
    case = build_benchmark_case(truck_count, volume_count)

    assert case.truck_count == truck_count
    assert case.volume_count == volume_count
    assert len(case.candidates) == truck_count
    assert len({candidate.truck_id for candidate in case.candidates}) == truck_count
    assert sum(item.quantity for item in case.order_items) == volume_count
    assert all(
        candidate.capacity.max_weight_kg == Decimal("10.00")
        for candidate in case.candidates
    )


@pytest.mark.parametrize("truck_count", [0, 1, 3, 11])
def test_benchmark_case_generator_rejects_truck_counts_outside_matrix(
    truck_count: int,
) -> None:
    with pytest.raises(ValueError, match="truck_count"):
        build_benchmark_case(truck_count, 10)


@pytest.mark.parametrize("volume_count", [0, 1, 201])
def test_benchmark_case_generator_rejects_volume_counts_outside_matrix(
    volume_count: int,
) -> None:
    with pytest.raises(ValueError, match="volume_count"):
        build_benchmark_case(2, volume_count)


def test_benchmark_result_validation_rejects_missing_trucks() -> None:
    case = build_benchmark_case(2, 10)

    with pytest.raises(RuntimeError, match="number of trucks"):
        validate_comparison_result(case, ())


@pytest.mark.parametrize("version", [ALGORITHM_VERSION, IMPROVED_ALGORITHM_VERSION])
def test_benchmark_accepts_supported_versions(version: str) -> None:
    case = build_benchmark_case(2, 10)
    actual = compare_trucks(case.candidates, case.order_items)
    results = tuple(
        replace(
            result,
            load_plan=replace(
                result.load_plan,
                metrics=replace(result.load_plan.metrics, algorithm_version=version),
            ),
        )
        for result in actual
    )
    validate_comparison_result(case, results)


def test_benchmark_rejects_unknown_version() -> None:
    case = build_benchmark_case(2, 10)
    actual = compare_trucks(case.candidates, case.order_items)
    first = actual[0]
    invalid = replace(
        first,
        load_plan=replace(
            first.load_plan,
            metrics=replace(first.load_plan.metrics, algorithm_version="unknown"),
        ),
    )
    with pytest.raises(RuntimeError, match="unexpected algorithm version"):
        validate_comparison_result(case, (invalid, *actual[1:]))


def test_benchmark_records_actual_algorithm_versions() -> None:
    case = build_benchmark_case(2, 10)
    actual = compare_trucks(case.candidates, case.order_items)
    expected = tuple(
        sorted({item.load_plan.metrics.algorithm_version for item in actual})
    )
    result = run_benchmark_case(case, warmup_iterations=0, measured_iterations=1)
    assert result.algorithm_versions == expected
