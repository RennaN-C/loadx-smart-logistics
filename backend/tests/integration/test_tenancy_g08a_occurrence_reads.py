"""Read containment by trip ownership without changing occurrence storage."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.modules.deliveries.models import Trip
from app.modules.occurrences.models import Occurrence
from app.modules.occurrences.reference_service import OccurrenceReferenceService
from app.modules.occurrences.repository import OccurrenceRepository
from app.modules.occurrences.service import OccurrenceNotFoundError, OccurrenceService
from app.modules.users.models import User
from tests.integration.test_messages_api import finish_loading
from tests.integration.test_tenancy_g06b import loading_pair
from tests.integration.test_tenancy_g07a import trip_pair

__all__ = ("loading_pair", "trip_pair")


@pytest.fixture
def occurrence_pair(trip_pair, session_factory):
    scenario, local_trip, foreign = trip_pair
    at = datetime(2025, 1, 1, tzinfo=UTC)
    with session_factory() as db:
        local = Occurrence(
            trip_id=uuid.UUID(local_trip["id"]),
            delivery_id=uuid.UUID(local_trip["deliveries"][0]["id"]),
            type="DELAY",
            description="Histórico sintético A",
            photo_url="mock://occurrences/synthetic-a",
            created_at=at,
        )
        other = Occurrence(
            trip_id=foreign["trip"],
            delivery_id=foreign["delivery"],
            type="DELAY",
            description="Histórico sintético B",
            photo_url="mock://occurrences/synthetic-b",
            created_at=at,
        )
        db.add_all([local, other])
        db.flush()
        identifiers = local.id, other.id
        db.commit()
    return scenario, local_trip, foreign, identifiers


def test_known_cached_foreign_occurrence_is_hidden_without_altering_history(
    occurrence_pair, session_factory
):
    _, local_trip, foreign, (local_id, other_id) = occurrence_pair
    with session_factory() as db:
        before = db.execute(
            select(
                Occurrence.id,
                Occurrence.trip_id,
                Occurrence.delivery_id,
                Occurrence.type,
                Occurrence.description,
                Occurrence.photo_url,
                Occurrence.created_at,
            ).order_by(Occurrence.id)
        ).all()
        a = OccurrenceRepository(db)
        b = OccurrenceRepository(db, foreign["organization"])
        assert b.get(other_id).trip_id == foreign["trip"]
        assert db.get(Occurrence, other_id) is b.get(other_id)
        assert a.get(other_id) is None
        assert b.get(local_id) is None
        assert a.get(local_id).trip_id == uuid.UUID(local_trip["id"])
        assert a.get(uuid.uuid4()) is None
        assert a.count_all() == b.count_all() == 1
        assert a.list_by_trip_id(foreign["trip"]) == []
        assert (
            db.scalars(a.ids_for_delivery(foreign["delivery"], foreign["trip"])).all()
            == []
        )
        assert db.scalars(
            a.ids_for_delivery(
                uuid.UUID(local_trip["deliveries"][0]["id"]),
                uuid.UUID(local_trip["id"]),
            )
        ).all() == [local_id]
        after = db.execute(
            select(
                Occurrence.id,
                Occurrence.trip_id,
                Occurrence.delivery_id,
                Occurrence.type,
                Occurrence.description,
                Occurrence.photo_url,
                Occurrence.created_at,
            ).order_by(Occurrence.id)
        ).all()
        assert after == before


def test_public_reference_and_service_cannot_resolve_foreign_uuid(
    occurrence_pair, session_factory
):
    _, _, foreign, (local_id, other_id) = occurrence_pair
    with session_factory() as db:
        references = OccurrenceReferenceService(db)
        assert references.count_occurrences() == 1
        assert references.get_notification_origin(other_id) is None
        assert references.get_notification_origin(local_id) is not None
        assert (
            db.scalars(
                references.ids_for_delivery(foreign["delivery"], foreign["trip"])
            ).all()
            == []
        )
        manager = db.scalar(select(User).where(User.role == "LOGISTICS_MANAGER"))
        with pytest.raises(OccurrenceNotFoundError):
            OccurrenceService(db).get_occurrence_for_access(
                other_id, current_user=manager
            )


def test_http_indicators_and_trip_occurrences_exclude_other_organization(
    occurrence_pair, client
):
    scenario, local_trip, foreign, (local_id, _) = occurrence_pair
    headers = {
        **scenario.manager_headers,
        "X-Organization-ID": str(foreign["organization"]),
    }
    indicators = client.get(
        "/api/v1/operational-indicators",
        headers=headers,
        params={"organization_id": str(foreign["organization"])},
    )
    assert indicators.status_code == 200, indicators.text
    assert indicators.json()["occurrences"] == {"period": "ALL_TIME", "total": 1}
    local = client.get(f"/api/v1/trips/{local_trip['id']}/occurrences", headers=headers)
    assert local.status_code == 200, local.text
    assert [item["id"] for item in local.json()] == [str(local_id)]
    foreign_response = client.get(
        f"/api/v1/trips/{foreign['trip']}/occurrences", headers=headers
    )
    assert foreign_response.status_code == 404, foreign_response.text
    assert "Histórico sintético B" not in foreign_response.text
    assert str(foreign["trip"]) not in foreign_response.text


def test_completed_trip_keeps_historical_occurrence_accessible(
    occurrence_pair, client, session_factory
):
    scenario, local_trip, _, (local_id, _) = occurrence_pair
    finish_loading(client, scenario)
    started = client.patch(
        f"/api/v1/trips/{local_trip['id']}/status",
        headers=scenario.manager_headers,
        json={"status": "IN_ROUTE"},
    )
    assert started.status_code == 200, started.text
    for delivery in local_trip["deliveries"]:
        for status in ("IN_DELIVERY", "DELIVERED"):
            response = client.patch(
                f"/api/v1/deliveries/{delivery['id']}/status",
                headers=scenario.manager_headers,
                json={"status": status},
            )
            assert response.status_code == 200, response.text
    finished = client.patch(
        f"/api/v1/trips/{local_trip['id']}/status",
        headers=scenario.manager_headers,
        json={"status": "FINISHED"},
    )
    assert finished.status_code == 200, finished.text
    with session_factory() as db:
        assert db.get(Trip, uuid.UUID(local_trip["id"])).status == "FINISHED"
        history = OccurrenceRepository(db).list_by_trip_id(uuid.UUID(local_trip["id"]))
        assert [row.id for row in history] == [local_id]
        assert history[0].created_at == datetime(2025, 1, 1, tzinfo=UTC)
        assert history[0].photo_url == "mock://occurrences/synthetic-a"
