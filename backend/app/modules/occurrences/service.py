import uuid

from sqlalchemy.orm import Session

from app.database.tenancy import organization_id_for
from app.modules.access_profiles.catalog import Permission, has_permission
from app.modules.deliveries.reference_service import DeliveryReferenceService
from app.modules.deliveries.service import (
    TripAccessForbiddenError,
    TripNotFoundError,
    TripService,
)
from app.modules.drivers.service import DriverService
from app.modules.notifications.service import OperationalNotificationService
from app.modules.occurrences.models import Occurrence
from app.modules.occurrences.repository import OccurrenceRepository
from app.modules.occurrences.schemas import OccurrenceCreate
from app.modules.users.models import User


class OccurrenceNotFoundError(Exception):
    pass


class OccurrenceTripNotFoundError(Exception):
    pass


class OccurrenceDeliveryNotFoundError(Exception):
    pass


class OccurrenceDeliveryTripMismatchError(Exception):
    pass


class OccurrenceAccessForbiddenError(Exception):
    pass


class OccurrenceService:
    def __init__(
        self,
        db: Session,
        *,
        organization_id: uuid.UUID | None = None,
        notification_service: OperationalNotificationService | None = None,
    ) -> None:
        organization_id = organization_id_for(db, organization_id)
        self.db = db
        self.repository = OccurrenceRepository(db, organization_id)
        self.trip_service = TripService(db, organization_id=organization_id)
        self.delivery_reference_service = DeliveryReferenceService(db, organization_id)
        self.driver_service = DriverService(db)
        self.notification_service = (
            notification_service or OperationalNotificationService()
        )

    def search_occurrences(
        self, term: str, limit: int, *, current_user: User
    ) -> list[Occurrence]:
        if has_permission(current_user, Permission.OCCURRENCES_READ) and has_permission(
            current_user, Permission.TRIPS_READ
        ):
            return self.repository.search(term, limit)
        if not has_permission(current_user, Permission.TRIPS_OWN):
            return []
        driver_id = self.trip_service.require_active_driver(current_user)
        return self.repository.search(
            term,
            limit,
            trip_ids=self.delivery_reference_service.trip_ids_for_driver(driver_id),
        )

    def get_occurrence_for_access(
        self, occurrence_id: uuid.UUID, *, current_user: User
    ) -> Occurrence:
        occurrence = self.repository.get(occurrence_id)
        if occurrence is None:
            raise OccurrenceNotFoundError
        self.trip_service.get_trip(occurrence.trip_id, current_user=current_user)
        return occurrence

    def register_occurrence(
        self, data: OccurrenceCreate, *, current_user: User
    ) -> Occurrence:
        try:
            trip = self.trip_service.get_trip(
                data.trip_id, current_user=current_user, for_update=True
            )
        except TripNotFoundError as exc:
            raise OccurrenceTripNotFoundError from exc
        except TripAccessForbiddenError as exc:
            raise OccurrenceAccessForbiddenError from exc

        if data.delivery_id is not None:
            delivery = self.delivery_reference_service.get_delivery(data.delivery_id)
            if delivery is None:
                raise OccurrenceDeliveryNotFoundError
            if delivery.trip_id != data.trip_id:
                raise OccurrenceDeliveryTripMismatchError

        occurrence = Occurrence(
            organization_id=trip.organization_id, **data.model_dump()
        )
        try:
            occurrence = self.repository.add(occurrence)
            self.notification_service.stage(
                self.db,
                event_type="OCCURRENCE_REGISTERED",
                trip_id=trip.id,
                recipient_driver_id=trip.driver_id,
                occurrence_id=occurrence.id,
            )
            self.db.commit()
            OperationalNotificationService.dispatch_after_commit(self.db)
            self.db.refresh(occurrence)
            return occurrence
        except Exception:
            self.db.rollback()
            raise

    def list_trip_occurrences(
        self,
        trip_id: uuid.UUID,
        *,
        current_user: User,
    ) -> list[Occurrence]:
        try:
            self.trip_service.get_trip(trip_id, current_user=current_user)
        except TripNotFoundError as exc:
            raise OccurrenceTripNotFoundError from exc
        except TripAccessForbiddenError as exc:
            raise OccurrenceAccessForbiddenError from exc
        return self.repository.list_by_trip_id(trip_id)
