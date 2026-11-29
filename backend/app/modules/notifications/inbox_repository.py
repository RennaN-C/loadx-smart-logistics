import uuid
from collections.abc import Sequence

from sqlalchemy import asc, desc, func, literal, select, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.pagination import PaginationParams
from app.modules.notifications.models import (
    NotificationPreference as Preference,
)
from app.modules.notifications.models import (
    NotificationRecipient as Recipient,
)
from app.modules.notifications.models import (
    OperationalNotification as Notification,
)
from app.modules.notifications.models import (
    OrganizationNotificationPreference as OrgPreference,
)
from app.modules.organizations.models import OrganizationMembership


class InboxRepository:
    def __init__(self, db: Session):
        self.db = db

    def stage_recipients(
        self,
        notification_id: uuid.UUID,
        organization_id: uuid.UUID,
        category: str,
        eligible,
    ) -> None:
        accounts = eligible.subquery()
        disabled = (
            select(OrgPreference.user_id)
            .where(
                OrgPreference.user_id == accounts.c.id,
                OrgPreference.organization_id == organization_id,
                OrgPreference.category == category,
                OrgPreference.enabled.is_(False),
            )
            .exists()
        )
        self.db.execute(
            insert(Recipient)
            .from_select(
                ["notification_id", "user_id", "organization_id"],
                select(
                    literal(notification_id), accounts.c.id, literal(organization_id)
                )
                .join(
                    OrganizationMembership,
                    OrganizationMembership.user_id == accounts.c.id,
                )
                .where(
                    ~disabled,
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.status == "ACTIVE",
                ),
            )
            .on_conflict_do_nothing()
        )

    def visible(
        self,
        user_id: uuid.UUID,
        events: Sequence[str],
        *,
        organization_id: uuid.UUID,
        driver_id=None,
        trip_ids=None,
    ):
        query = (
            select(
                Notification.id,
                Notification.event_type,
                Notification.trip_id,
                Notification.occurrence_id,
                Notification.created_at,
                Recipient.created_at.label("received_at"),
                Recipient.read_at,
            )
            .join(Recipient, Recipient.notification_id == Notification.id)
            .where(
                Recipient.user_id == user_id,
                Recipient.organization_id == organization_id,
                Notification.organization_id == organization_id,
                Notification.event_type.in_(events),
            )
        )
        if driver_id is not None:
            query = query.where(
                Notification.recipient_driver_id == driver_id,
                Notification.trip_id.in_(trip_ids),
            )
        return query

    def page(
        self, visible, pagination: PaginationParams, *, event_type=None, read=None
    ):
        scope = visible.cte("inbox")
        statistics = select(
            func.count().filter(scope.c.read_at.is_(None)).label("unread_count")
        ).cte("stats")
        filtered = select(scope)
        if event_type is not None:
            filtered = filtered.where(scope.c.event_type == event_type)
        if read is not None:
            filtered = filtered.where(
                scope.c.read_at.is_not(None) if read else scope.c.read_at.is_(None)
            )
        filtered = filtered.cte("filtered")
        totals = select(func.count().label("total")).select_from(filtered).cte("totals")
        direction = asc if pagination.sort_order == "asc" else desc
        page = (
            select(filtered)
            .order_by(direction(filtered.c.created_at), direction(filtered.c.id))
            .offset(pagination.offset)
            .limit(pagination.page_size)
            .subquery()
        )
        rows = (
            self.db.execute(
                select(page, statistics.c.unread_count, totals.c.total)
                .select_from(statistics.join(totals, true()).outerjoin(page, true()))
                .order_by(direction(page.c.created_at), direction(page.c.id))
            )
            .mappings()
            .all()
        )
        return (
            [row for row in rows if row["id"] is not None],
            rows[0]["total"],
            rows[0]["unread_count"],
        )

    def unread_count(self, visible) -> int:
        scope = visible.subquery()
        return (
            self.db.scalar(
                select(func.count()).select_from(scope).where(scope.c.read_at.is_(None))
            )
            or 0
        )

    def get(self, visible, identifier):
        scope = visible.subquery()
        return (
            self.db.execute(select(scope).where(scope.c.id == identifier))
            .mappings()
            .first()
        )

    def mark_read(self, visible, user_id, identifier=None) -> int:
        scope = visible.subquery()
        statement = update(Recipient).where(
            Recipient.user_id == user_id,
            Recipient.notification_id.in_(select(scope.c.id)),
            Recipient.read_at.is_(None),
        )
        if identifier is not None:
            statement = statement.where(Recipient.notification_id == identifier)
        return self.db.execute(statement.values(read_at=func.now())).rowcount

    def preferences(self, user_id, organization_id):
        operational = dict(
            self.db.execute(
                select(OrgPreference.category, OrgPreference.enabled).where(
                    OrgPreference.user_id == user_id,
                    OrgPreference.organization_id == organization_id,
                )
            ).all()
        )
        security = self.db.scalar(
            select(Preference.enabled).where(
                Preference.user_id == user_id, Preference.category == "SECURITY"
            )
        )
        operational["SECURITY"] = True if security is None else security
        return operational

    def save_preferences(self, user_id, organization_id, items) -> list[str]:
        changed = []
        for item in items:
            if item.category == "SECURITY":
                continue
            statement = insert(OrgPreference).values(
                id=uuid.uuid4(),
                organization_id=organization_id,
                user_id=user_id,
                category=item.category,
                enabled=item.enabled,
            )
            result = self.db.scalar(
                statement.on_conflict_do_update(
                    index_elements=[
                        OrgPreference.organization_id,
                        OrgPreference.user_id,
                        OrgPreference.category,
                    ],
                    set_={
                        "enabled": statement.excluded.enabled,
                        "updated_at": func.now(),
                    },
                    where=OrgPreference.enabled != statement.excluded.enabled,
                ).returning(OrgPreference.category)
            )
            if result is not None:
                changed.append(result)
        return changed
