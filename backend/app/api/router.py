from fastapi import APIRouter, Depends

from app.core.responses import openapi_error_responses
from app.modules.access_profiles.router import router as profiles_router
from app.modules.assistant.router import router as assistant_router
from app.modules.attachments.router import router as attachments_router
from app.modules.auth.identity_router import router as identity_router
from app.modules.auth.router import router as auth_router
from app.modules.auth.trusted_device_router import router as trusted_device_router
from app.modules.company_profile.router import router as company_profile_router
from app.modules.customers.address_router import router as customer_addresses_router
from app.modules.customers.router import router as customers_router
from app.modules.deliveries.evidence_router import router as evidence_router
from app.modules.deliveries.exception_router import router as exception_router
from app.modules.deliveries.operational_lists_router import (
    router as operational_lists_router,
)
from app.modules.deliveries.router import router as deliveries_router
from app.modules.drivers.document_router import router as driver_documents_router
from app.modules.drivers.document_router import (
    type_router as driver_document_types_router,
)
from app.modules.drivers.router import router as drivers_router
from app.modules.global_search.router import router as global_search_router
from app.modules.integration_health.router import router as integration_health_router
from app.modules.load_planning.distribution_router import router as distribution_router
from app.modules.load_planning.router import router as load_planning_router
from app.modules.loading.router import router as loading_router
from app.modules.messages.router import router as messages_router
from app.modules.messages.webhook_router import router as inbound_webhook_router
from app.modules.notifications.communication_router import (
    router as delivery_communications_router,
)
from app.modules.notifications.outbox_router import router as outbox_router
from app.modules.notifications.router import router as notifications_router
from app.modules.occurrences.router import router as occurrences_router
from app.modules.operational_agenda.router import router as agenda_router
from app.modules.operational_indicators.router import (
    router as operational_indicators_router,
)
from app.modules.orders.router import router as orders_router
from app.modules.platform.auth import reject_legacy_technical_access
from app.modules.platform.router import invitation_router, support_router
from app.modules.platform.router import router as platform_router
from app.modules.products.router import router as products_router
from app.modules.registration_imports.router import (
    router as registration_imports_router,
)
from app.modules.reports.management_router import router as management_router
from app.modules.reports.router import router as reports_router
from app.modules.status_history.record_router import router as record_history_router
from app.modules.status_history.router import router as audit_router
from app.modules.status_history.timeline_router import router as timeline_router
from app.modules.trucks.document_router import router as truck_documents_router
from app.modules.trucks.maintenance_router import router as maintenance_router
from app.modules.trucks.router import router as trucks_router
from app.modules.users.router import router as users_router

api_router = APIRouter(responses=openapi_error_responses(500))
api_router.include_router(auth_router)
api_router.include_router(identity_router)
api_router.include_router(trusted_device_router)
api_router.include_router(
    integration_health_router, dependencies=[Depends(reject_legacy_technical_access)]
)
api_router.include_router(company_profile_router)
api_router.include_router(
    audit_router, dependencies=[Depends(reject_legacy_technical_access)]
)
api_router.include_router(timeline_router)
api_router.include_router(record_history_router)
api_router.include_router(customers_router)
api_router.include_router(customer_addresses_router)
api_router.include_router(deliveries_router)
api_router.include_router(operational_lists_router)
api_router.include_router(evidence_router)
api_router.include_router(exception_router)
api_router.include_router(drivers_router)
api_router.include_router(driver_documents_router)
api_router.include_router(driver_document_types_router)
api_router.include_router(load_planning_router)
api_router.include_router(loading_router)
api_router.include_router(messages_router)
api_router.include_router(inbound_webhook_router)
api_router.include_router(occurrences_router)
api_router.include_router(operational_indicators_router)
api_router.include_router(agenda_router)
api_router.include_router(orders_router)
api_router.include_router(products_router)
api_router.include_router(reports_router)
api_router.include_router(management_router)
api_router.include_router(trucks_router)
api_router.include_router(maintenance_router)
api_router.include_router(truck_documents_router)
api_router.include_router(users_router)

api_router.include_router(distribution_router)

api_router.include_router(attachments_router)

api_router.include_router(registration_imports_router)

api_router.include_router(global_search_router)

api_router.include_router(profiles_router)

api_router.include_router(notifications_router)
api_router.include_router(
    outbox_router, dependencies=[Depends(reject_legacy_technical_access)]
)

api_router.include_router(delivery_communications_router)

api_router.include_router(assistant_router)

api_router.include_router(platform_router)
api_router.include_router(support_router)
api_router.include_router(invitation_router)
