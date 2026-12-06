from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Role
from app.repositories.accounts import WorkerRepository
from app.repositories.layout import LayoutRepository
from app.schemas.auth import Identity
from app.services.auth import AuthService
from app.services.errors import Unauthorized
from app.services.layout import LayoutService

bearer = HTTPBearer(auto_error=False)


async def db(request: Request) -> AsyncIterator[AsyncSession]:
    sessions: async_sessionmaker[AsyncSession] = request.app.state.sessions
    async with sessions.begin() as session:
        yield session


Database = Annotated[AsyncSession, Depends(db, scope="function")]


def auth(request: Request, session: Database) -> AuthService:
    return AuthService(WorkerRepository(session), str(request.app.state.jwt_secret))


Auth = Annotated[AuthService, Depends(auth)]


async def authenticated(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    service: Auth,
) -> Identity:
    if credentials is None:
        raise Unauthorized("Bearer token required.")
    return await service.authenticate(credentials.credentials)


Current = Annotated[Identity, Depends(authenticated)]


def manage_layout(user: Current) -> Identity:
    if user.role not in (Role.ADMIN, Role.SUPERVISOR):
        raise HTTPException(403, "Admin or Supervisor role required.")
    return user


Manager = Annotated[Identity, Depends(manage_layout)]


def layout(user: Current, session: Database) -> LayoutService:
    return LayoutService(LayoutRepository(session, user.tenant_id))


Layout = Annotated[LayoutService, Depends(layout)]
