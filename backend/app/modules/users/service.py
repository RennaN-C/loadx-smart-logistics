import uuid
from collections.abc import Callable, Sequence

from sqlalchemy import Select, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.core.pagination import PageResult, PaginationParams
from app.core.security import hash_password
from app.core.security_events import SecurityEvent, emit_security_event
from app.database.integrity import get_integrity_constraint_name
from app.database.tenancy import SCOPE_KEY, bind_organization
from app.modules.auth.sessions import AuthSessionService
from app.modules.drivers.service import DriverNotFoundError, DriverService
from app.modules.organizations.models import (
    LEGACY_ORGANIZATION_ID,
    OrganizationMembership,
)
from app.modules.organizations.repository import OrganizationMembershipRepository
from app.modules.organizations.service import (
    OrganizationActor,
    OrganizationContextService,
    ResolvedOrganizationContext,
)
from app.modules.status_history.schemas import AuditEventCreate
from app.modules.status_history.service import AuditService
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import UserCreate, UserUpdate


class UserNotFoundError(Exception):
    pass


class UserEmailAlreadyExistsError(Exception):
    pass


class UserLastActiveAdminRequiredError(Exception):
    pass


class UserDriverNotFoundError(Exception):
    pass


class UserDriverAlreadyLinkedError(Exception):
    pass


class UserDriverRoleRequiredError(Exception):
    pass


class UserService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.organization_id = db.info.get(SCOPE_KEY)
        self.repository = UserRepository(db)
        self.organization_memberships = OrganizationMembershipRepository(db)
        self.auth_sessions = AuthSessionService(db)
        self.driver_service = DriverService(db)
        self.audit_service = AuditService(db)

    def notification_recipient_ids(
        self, codes: tuple[str, ...], driver_id: uuid.UUID
    ) -> Select[tuple[uuid.UUID]]:
        """Public scope: fixed/effective profile permissions or the active DRIVER identity."""
        if self.organization_id is not None:
            from sqlalchemy import and_, or_

            from app.modules.access_profiles.catalog import SYSTEM_PERMISSIONS
            from app.modules.access_profiles.service import ProfileService

            roles = [
                role
                for role, grants in SYSTEM_PERMISSIONS.items()
                if set(codes) <= grants
            ]
            m = OrganizationMembership
            return (
                select(User.id)
                .join(m, m.user_id == User.id)
                .where(
                    m.organization_id == self.organization_id,
                    m.status == "ACTIVE",
                    User.active.is_(True),
                    or_(
                        m.role.in_(roles),
                        and_(
                            m.role == "CUSTOM",
                            m.custom_profile_id.in_(
                                ProfileService(self.db).ids_with_permissions(codes)
                            ),
                        ),
                        and_(m.role == "DRIVER", m.driver_id == driver_id),
                    ),
                )
            )
        from app.modules.access_profiles.catalog import SYSTEM_PERMISSIONS
        from app.modules.access_profiles.service import ProfileService

        roles = [
            role for role, grants in SYSTEM_PERMISSIONS.items() if set(codes) <= grants
        ]
        driver = self.driver_service.get_driver(driver_id)
        return self.repository.notification_recipient_ids(
            roles,
            ProfileService(self.db).ids_with_permissions(codes),
            driver_id if driver.active else None,
        )

    def list_users(
        self,
        pagination: PaginationParams,
        *,
        search: str | None = None,
        role: str | None = None,
        active: bool | None = None,
    ) -> PageResult[User]:
        if self.organization_id is not None:
            return self._list_contextual(
                pagination, search=search, role=role, active=active
            )
        result = self.repository.list(
            pagination, search=search, role=role, active=active
        )
        from app.modules.access_profiles.service import ProfileService

        names = ProfileService(self.db).names(
            [user.custom_profile_id for user in result.items if user.custom_profile_id]
        )
        for user in result.items:
            user._custom_profile_name = names.get(user.custom_profile_id)
        return result

    def driver_names(self, users: Sequence[User]) -> dict[uuid.UUID, str]:
        identities = tuple(
            user.driver_id for user in users if user.driver_id is not None
        )
        return self.driver_service.names_for_ids(identities)

    def has_users(self) -> bool:
        return self.repository.has_any()

    def get_user(self, user_id: uuid.UUID) -> User:
        if self.organization_id is not None:
            return self._contextual_user(user_id)
        user = self.repository.get(user_id)
        if user is None:
            raise UserNotFoundError
        from app.modules.access_profiles.service import ProfileService

        ProfileService(self.db).resolve(user)
        return user

    def get_user_for_authorization(self, user_id: uuid.UUID) -> User:
        """Resolve current security state under a transaction-owned shared lock."""
        if self.organization_id is not None:
            return self._contextual_user(user_id, lock=True)
        user = self.repository.get_for_authorization(user_id)
        if user is None:
            raise UserNotFoundError
        from app.modules.access_profiles.service import ProfileService

        ProfileService(self.db).resolve(user, lock=True)
        return user

    def get_organization_actor_for_authorization(
        self, user_id: uuid.UUID, organization_id: uuid.UUID
    ) -> User:
        context = OrganizationContextService(self.db).resolve(user_id, organization_id)
        if context is None:
            raise UserNotFoundError
        bind_organization(self.db, organization_id)
        user = self.repository.get_for_authorization(user_id)
        if user is None or not user.active:
            raise UserNotFoundError
        return self._actor(user, context)

    def lock_account(self, user_id: uuid.UUID) -> User:
        user = self.repository.get_for_update(user_id)
        if user is None:
            raise UserNotFoundError
        return user

    def get_user_by_email(self, email: str) -> User | None:
        return self.repository.get_by_email(email)

    def upgrade_password_hash(self, user: User, password_hash: str) -> User:
        user.password_hash = password_hash
        return self._persist(lambda: self.repository.update(user))

    def create_user(
        self,
        data: UserCreate,
        *,
        actor_id: uuid.UUID | None = None,
    ) -> User:
        if self.repository.get_by_email(data.email) is not None:
            raise UserEmailAlreadyExistsError
        from app.modules.access_profiles.service import ProfileService

        ProfileService(self.db).validate_assignment(data.role, data.custom_profile_id)
        self._ensure_driver_link_is_valid(data.role, data.driver_id)

        user_data = data.model_dump(exclude={"password"})
        if (
            self.organization_id is not None
            and self.organization_id != LEGACY_ORGANIZATION_ID
        ):
            # Organization suspension must not disable the shared global identity.
            user_data["active"] = True
        user = User(**user_data, password_hash=hash_password(data.password))

        def persist_user_with_audit() -> User:
            created_user = self.repository.add(user)
            if (
                self.organization_id is None
                or self.organization_id == LEGACY_ORGANIZATION_ID
            ):
                self.organization_memberships.sync_legacy_membership(created_user)
            else:
                self.db.add(
                    OrganizationMembership(
                        organization_id=self.organization_id,
                        user_id=created_user.id,
                        role=data.role,
                        custom_profile_id=data.custom_profile_id,
                        driver_id=data.driver_id,
                        status="ACTIVE" if data.active else "SUSPENDED",
                    )
                )
                self.db.flush()
            if actor_id is not None:
                self.audit_service.stage_administrative_event(
                    AuditEventCreate(
                        event_type="USER_CREATED",
                        entity_type="USER",
                        entity_id=created_user.id,
                        actor_id=actor_id,
                        changed_fields=[
                            "active",
                            "driver_id",
                            "email",
                            "name",
                            "role",
                        ],
                    )
                )
            return created_user

        created = self._persist(persist_user_with_audit)
        return (
            self._contextual_user(created.id)
            if self.organization_id is not None
            else created
        )

    def update_user(
        self,
        user_id: uuid.UUID,
        data: UserUpdate,
        *,
        actor_id: uuid.UUID | None = None,
    ) -> User:
        if self.organization_id is not None:
            return self._update_contextual(user_id, data, actor_id)
        user = self._lock_update_target(user_id, data)
        update_data = data.model_dump(exclude_unset=True)
        self._ensure_updated_email_available(user, update_data.get("email"))

        self._ensure_active_admin_remains(user.id, update_data)

        final_role = update_data.get("role", user.role)
        from app.modules.access_profiles.service import ProfileService

        final_profile_id = update_data.get("custom_profile_id", user.custom_profile_id)
        ProfileService(self.db).validate_assignment(str(final_role), final_profile_id)
        profile_changed = final_profile_id != user.custom_profile_id
        final_driver_id = update_data.get("driver_id", user.driver_id)
        self._ensure_driver_link_is_valid(
            str(final_role),
            final_driver_id if isinstance(final_driver_id, uuid.UUID) else None,
            current_user_id=user.id,
        )

        password = update_data.pop("password", None)
        changed_fields = [
            field_name
            for field_name, value in update_data.items()
            if getattr(user, field_name) != value
        ]
        password_changed = password is not None
        if password_changed:
            changed_fields.append("password")
        changed_fields.sort()

        if password is not None:
            user.password_hash = hash_password(password)

        role_changed = "role" in update_data and update_data["role"] != user.role
        user_deactivated = update_data.get("active") is False and user.active
        driver_link_changed = (
            "driver_id" in update_data and update_data["driver_id"] != user.driver_id
        )

        security_changed = any(
            (
                password_changed,
                role_changed,
                user_deactivated,
                driver_link_changed,
                profile_changed,
            )
        )

        for field_name, value in update_data.items():
            setattr(user, field_name, value)

        def persist_user_revoke_sessions_and_audit() -> User:
            updated_user = self.repository.update(user)
            self.organization_memberships.sync_legacy_membership(updated_user)
            if "email" in changed_fields:
                self.auth_sessions.stage_invalidate_access_credentials(user.id)
            if security_changed:
                self.auth_sessions.stage_revoke_all_for_user(user.id)
            if actor_id is not None and changed_fields:
                self.audit_service.stage_administrative_event(
                    AuditEventCreate(
                        event_type="USER_UPDATED",
                        entity_type="USER",
                        entity_id=user.id,
                        actor_id=actor_id,
                        changed_fields=changed_fields,
                    )
                )
            return updated_user

        updated_user = self._persist(persist_user_revoke_sessions_and_audit)
        if security_changed:
            emit_security_event(
                SecurityEvent.USER_SECURITY_STATE_CHANGED,
                alert=role_changed or user_deactivated,
                user_id=str(user.id),
                password_changed=password_changed,
                role_changed=role_changed,
                user_deactivated=user_deactivated,
                driver_link_changed=driver_link_changed,
            )
        return updated_user

    def _lock_update_target(self, user_id: uuid.UUID, data: UserUpdate) -> User:
        user = self.get_user(user_id)
        if (
            user.role == "CUSTOM"
            or data.role == "CUSTOM"
            or "custom_profile_id" in data.model_fields_set
        ):
            from app.modules.access_profiles.service import ProfileService

            ProfileService(self.db).serialize_mutations()
            self._ensure_active_admin_remains(
                user.id, data.model_dump(exclude_unset=True)
            )
            user = self.repository.get_for_update(user_id)
        return user

    def _ensure_updated_email_available(self, user: User, email: str | None) -> None:
        if email is None or email == user.email:
            return
        existing = self.repository.get_by_email(email)
        if existing is not None and existing.id != user.id:
            raise UserEmailAlreadyExistsError

    def _ensure_driver_link_is_valid(
        self,
        role: str,
        driver_id: uuid.UUID | None,
        *,
        current_user_id: uuid.UUID | None = None,
    ) -> None:
        if driver_id is None:
            return
        if role != "DRIVER":
            raise UserDriverRoleRequiredError
        try:
            self.driver_service.get_driver(driver_id)
        except DriverNotFoundError as exc:
            raise UserDriverNotFoundError from exc
        linked_user = self.repository.get_by_driver_id(driver_id)
        if linked_user is not None and linked_user.id != current_user_id:
            raise UserDriverAlreadyLinkedError

    def _ensure_active_admin_remains(
        self,
        user_id: uuid.UUID,
        update_data: dict[str, object],
    ) -> None:
        deactivates_user = update_data.get("active") is False
        removes_admin_role = "role" in update_data and update_data["role"] != "ADMIN"
        if not deactivates_user and not removes_admin_role:
            return

        active_admin_ids = set(self.repository.lock_active_admin_ids())
        if user_id in active_admin_ids and len(active_admin_ids) == 1:
            self.db.rollback()
            raise UserLastActiveAdminRequiredError

    def _persist(self, operation: Callable[[], User]) -> User:
        try:
            user = operation()
            self.db.commit()
            self.db.refresh(user)
        except IntegrityError as exc:
            self.db.rollback()
            constraint_name = get_integrity_constraint_name(exc)
            if constraint_name == "uq_users__email":
                raise UserEmailAlreadyExistsError from exc
            if constraint_name in {
                "uq_users__driver_id",
                "uq_organization_memberships__organization_driver",
            }:
                raise UserDriverAlreadyLinkedError from exc
            if constraint_name == "fk_users__drivers":
                raise UserDriverNotFoundError from exc
            raise
        except Exception:
            self.db.rollback()
            raise
        from app.modules.access_profiles.service import ProfileService

        ProfileService(self.db).resolve(user)
        return user

    def profile_counts(self):
        if self.organization_id is not None:
            m = OrganizationMembership
            return {
                profile or role: count
                for profile, role, count in self.db.execute(
                    select(m.custom_profile_id, m.role, func.count())
                    .where(
                        m.organization_id == self.organization_id, m.status != "REMOVED"
                    )
                    .group_by(m.custom_profile_id, m.role)
                )
            }
        return self.repository.profile_counts()

    def lock_profile_members(self, identity):
        if self.organization_id is not None:
            rows = self.db.scalars(
                select(OrganizationMembership)
                .where(
                    OrganizationMembership.organization_id == self.organization_id,
                    OrganizationMembership.custom_profile_id == identity,
                )
                .with_for_update()
            ).all()
            return [self._contextual_user(row.user_id) for row in rows]
        return self.repository.lock_profile_members(identity)

    def revoke_profile_members(self, members):
        self.auth_sessions.stage_revoke_all_for_users([member.id for member in members])

    def _actor(self, user, context):
        from app.modules.access_profiles.service import ProfileService

        actor = OrganizationActor(user, context)
        ProfileService(self.db).resolve(actor, lock=True)
        return actor

    def _contextual_user(self, user_id, *, lock=False):
        m = self.db.scalar(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.organization_id == self.organization_id,
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status != "REMOVED",
            )
            .with_for_update(read=not lock)
        )
        if m is None:
            raise UserNotFoundError
        user = self.repository.get_for_authorization(user_id)
        if user is None:
            raise UserNotFoundError
        actor = self._actor(
            user,
            ResolvedOrganizationContext(
                m.organization_id,
                m.id,
                m.user_id,
                m.role,
                m.custom_profile_id,
                m.driver_id,
            ),
        )
        actor.membership_active = m.status == "ACTIVE"
        return actor

    def _list_contextual(self, pagination, *, search, role, active):
        m = OrganizationMembership
        filters = [m.organization_id == self.organization_id, m.status != "REMOVED"]
        if search:
            from app.shared.search import search_pattern

            filters.append(User.name.ilike(search_pattern(search), escape="\\"))
        if role is not None:
            filters.append(m.role == role)
        if active is True:
            filters.extend([m.status == "ACTIVE", User.active.is_(True)])
        elif active is False:
            from sqlalchemy import or_

            filters.append(or_(m.status != "ACTIVE", User.active.is_(False)))
        query = select(User.id).join(m, m.user_id == User.id).where(*filters)
        total = self.db.scalar(select(func.count()).select_from(query.subquery()))
        direction = (
            User.created_at.asc()
            if pagination.sort_order == "asc"
            else User.created_at.desc()
        )
        ids = self.db.scalars(
            query.order_by(
                direction,
                User.id.asc() if pagination.sort_order == "asc" else User.id.desc(),
            )
            .offset(pagination.offset)
            .limit(pagination.page_size)
        ).all()
        return PageResult.create(
            [self._contextual_user(identity) for identity in ids], pagination, total
        )

    def _update_contextual(self, user_id, data, actor_id):
        from app.modules.access_profiles.service import ProfileService

        ProfileService(self.db).serialize_mutations()
        actor = self._contextual_user(user_id, lock=True)
        user = actor.identity
        m = self.db.scalar(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.organization_id == self.organization_id,
                OrganizationMembership.user_id == user_id,
            )
            .with_for_update()
        )
        values = data.model_dump(exclude_unset=True)
        count = self.db.scalar(
            select(func.count())
            .select_from(OrganizationMembership)
            .where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status != "REMOVED",
            )
        )
        identity_fields = {
            key
            for key in ("name", "email", "password")
            if key in values and values[key] != getattr(user, key, None)
        }
        if count > 1 and actor_id != user_id and identity_fields:
            raise ApiError(
                403,
                "AUTH_FORBIDDEN",
                "A identidade compartilhada só pode ser alterada pelo titular.",
            )
        role = values.get("role", m.role)
        profile = values.get("custom_profile_id", m.custom_profile_id)
        driver = values.get("driver_id", m.driver_id)
        self._ensure_driver_link_is_valid(role, driver, current_user_id=user_id)
        removes_admin = role != "ADMIN" or values.get("active") is False
        if m.role == "ADMIN" and m.status == "ACTIVE" and removes_admin:
            admins = self.db.scalars(
                select(OrganizationMembership.user_id)
                .join(User, User.id == OrganizationMembership.user_id)
                .where(
                    OrganizationMembership.organization_id == self.organization_id,
                    OrganizationMembership.role == "ADMIN",
                    OrganizationMembership.status == "ACTIVE",
                    User.active.is_(True),
                )
                .with_for_update()
            ).all()
            if len(admins) == 1:
                raise UserLastActiveAdminRequiredError
        ProfileService(self.db).validate_assignment(role, profile)
        self._ensure_updated_email_available(user, values.get("email"))
        changed = [
            key
            for key, value in values.items()
            if key == "password" or value != getattr(actor, key)
        ]
        for key in ("name", "email"):
            if key in values:
                setattr(user, key, values[key])
        if values.get("password") is not None:
            user.password_hash = hash_password(values["password"])
        m.role, m.custom_profile_id, m.driver_id = role, profile, driver
        if "active" in values:
            m.status = "ACTIVE" if values["active"] else "SUSPENDED"
        if self.organization_id == LEGACY_ORGANIZATION_ID:
            user.role, user.custom_profile_id, user.driver_id = role, profile, driver
            if count == 1 and "active" in values:
                user.active = values["active"]
        try:
            self.db.flush()
            if set(changed) & {
                "role",
                "custom_profile_id",
                "driver_id",
                "active",
                "password",
            }:
                self.auth_sessions.stage_revoke_all_for_user(user_id)
            if "email" in changed:
                self.auth_sessions.stage_invalidate_access_credentials(user_id)
            if actor_id is not None and changed:
                self.audit_service.stage_administrative_event(
                    AuditEventCreate(
                        event_type="USER_UPDATED",
                        entity_type="USER",
                        entity_id=user_id,
                        actor_id=actor_id,
                        changed_fields=sorted(changed),
                    )
                )
            self.db.commit()
        except IntegrityError as error:
            self.db.rollback()
            constraint = get_integrity_constraint_name(error)
            if constraint == "uq_users__email":
                raise UserEmailAlreadyExistsError from error
            if constraint in {
                "uq_users__driver_id",
                "uq_organization_memberships__organization_driver",
            }:
                raise UserDriverAlreadyLinkedError from error
            raise
        except Exception:
            self.db.rollback()
            raise
        if set(changed) & {
            "role",
            "custom_profile_id",
            "driver_id",
            "active",
            "password",
        }:
            emit_security_event(
                SecurityEvent.USER_SECURITY_STATE_CHANGED,
                user_id=str(user_id),
                alert="role" in changed or values.get("active") is False,
                password_changed="password" in changed,
                role_changed="role" in changed,
                user_deactivated=values.get("active") is False,
                driver_link_changed="driver_id" in changed,
            )
        return self._contextual_user(user_id)

    def stage_invited_identity(self, name: str, email: str, password: str) -> User:
        """Stage a global identity only. Invitation service owns membership and commit."""
        data = UserCreate(
            name=name, email=email, password=password, role="CHECKER", active=True
        )
        user = User(
            **data.model_dump(exclude={"password"}),
            password_hash=hash_password(password),
        )
        return self.repository.add(user)
