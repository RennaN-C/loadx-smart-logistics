import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.pagination import PageResponse, Pagination, to_page_response
from app.core.responses import error_response, openapi_error_responses
from app.core.search import SearchQuery
from app.modules.auth.dependencies import get_organization_db, require_permission
from app.modules.users.models import User
from app.modules.users.schemas import (
    UserCreate,
    UserListRead,
    UserRead,
    UserRole,
    UserUpdate,
)
from app.modules.users.service import (
    UserDriverAlreadyLinkedError,
    UserDriverNotFoundError,
    UserDriverRoleRequiredError,
    UserEmailAlreadyExistsError,
    UserLastActiveAdminRequiredError,
    UserNotFoundError,
    UserService,
)

router = APIRouter(prefix="/users", tags=["users"])
AdminUser = Annotated[User, Depends(require_permission("loadx.users.manage"))]


def get_user_service(
    db: Annotated[Session, Depends(get_organization_db)],
) -> UserService:
    return UserService(db)


@router.get(
    "",
    response_model=PageResponse[UserListRead],
    responses=openapi_error_responses(401, 403, 422),
)
def list_users(
    pagination: Pagination,
    _current_admin: AdminUser,
    service: Annotated[UserService, Depends(get_user_service)],
    search: SearchQuery = None,
    role: Annotated[UserRole | None, Query()] = None,
    active: Annotated[bool | None, Query()] = None,
) -> PageResponse[UserListRead]:
    result = service.list_users(pagination, search=search, role=role, active=active)
    names = service.driver_names(result.items)
    return to_page_response(
        result,
        (
            UserListRead.model_validate(user).model_copy(
                update={"driver_name": names.get(user.driver_id)}
            )
            for user in result.items
        ),
    )


@router.post(
    "",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    responses=openapi_error_responses(401, 403, 409, 422),
)
def create_user(
    data: UserCreate,
    current_admin: AdminUser,
    service: Annotated[UserService, Depends(get_user_service)],
) -> User | JSONResponse:
    try:
        return service.create_user(data, actor_id=current_admin.id)
    except UserEmailAlreadyExistsError:
        return error_response(
            status.HTTP_409_CONFLICT,
            "USER_EMAIL_ALREADY_EXISTS",
            "Já existe um usuário cadastrado com este e-mail.",
            [{"field": "email"}],
        )
    except UserDriverNotFoundError:
        return error_response(
            status.HTTP_404_NOT_FOUND,
            "USER_DRIVER_NOT_FOUND",
            "Motorista vinculado ao usuário não encontrado.",
            [{"field": "driver_id"}],
        )
    except UserDriverAlreadyLinkedError:
        return error_response(
            status.HTTP_409_CONFLICT,
            "USER_DRIVER_ALREADY_LINKED",
            "O motorista já está vinculado a outro usuário.",
            [{"field": "driver_id"}],
        )
    except UserDriverRoleRequiredError:
        return error_response(
            status.HTTP_409_CONFLICT,
            "USER_DRIVER_ROLE_REQUIRED",
            "Somente usuários com perfil DRIVER podem possuir motorista vinculado.",
            [{"field": "role"}, {"field": "driver_id"}],
        )


@router.get(
    "/{user_id}",
    response_model=UserRead,
    responses=openapi_error_responses(401, 403, 404, 422),
)
def get_user(
    user_id: uuid.UUID,
    _current_admin: AdminUser,
    service: Annotated[UserService, Depends(get_user_service)],
) -> User | JSONResponse:
    try:
        return service.get_user(user_id)
    except UserNotFoundError:
        return error_response(
            status.HTTP_404_NOT_FOUND,
            "USER_NOT_FOUND",
            "Usuário não encontrado.",
            [{"field": "id"}],
        )


@router.patch(
    "/{user_id}",
    response_model=UserRead,
    responses=openapi_error_responses(401, 403, 404, 409, 422),
)
def update_user(
    user_id: uuid.UUID,
    data: UserUpdate,
    current_admin: AdminUser,
    service: Annotated[UserService, Depends(get_user_service)],
) -> User | JSONResponse:
    try:
        return service.update_user(user_id, data, actor_id=current_admin.id)
    except UserNotFoundError:
        return error_response(
            status.HTTP_404_NOT_FOUND,
            "USER_NOT_FOUND",
            "Usuário não encontrado.",
            [{"field": "id"}],
        )
    except UserEmailAlreadyExistsError:
        return error_response(
            status.HTTP_409_CONFLICT,
            "USER_EMAIL_ALREADY_EXISTS",
            "Já existe um usuário cadastrado com este e-mail.",
            [{"field": "email"}],
        )
    except UserLastActiveAdminRequiredError:
        return error_response(
            status.HTTP_409_CONFLICT,
            "USER_LAST_ACTIVE_ADMIN_REQUIRED",
            "O último administrador ativo não pode ser desativado ou rebaixado.",
            [{"field": "role"}, {"field": "active"}],
        )
    except UserDriverNotFoundError:
        return error_response(
            status.HTTP_404_NOT_FOUND,
            "USER_DRIVER_NOT_FOUND",
            "Motorista vinculado ao usuário não encontrado.",
            [{"field": "driver_id"}],
        )
    except UserDriverAlreadyLinkedError:
        return error_response(
            status.HTTP_409_CONFLICT,
            "USER_DRIVER_ALREADY_LINKED",
            "O motorista já está vinculado a outro usuário.",
            [{"field": "driver_id"}],
        )
    except UserDriverRoleRequiredError:
        return error_response(
            status.HTTP_409_CONFLICT,
            "USER_DRIVER_ROLE_REQUIRED",
            "Somente usuários com perfil DRIVER podem possuir motorista vinculado.",
            [{"field": "role"}, {"field": "driver_id"}],
        )
