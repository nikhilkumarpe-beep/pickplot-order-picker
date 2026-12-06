from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from starlette.concurrency import run_in_threadpool

from app.models import Worker
from app.repositories.accounts import WorkerRepository
from app.schemas.auth import Identity, Login
from app.services.errors import Unauthorized

ISSUER = "pickplot"
AUDIENCE = "pickplot-api"
PASSWORDS = PasswordHasher()
DUMMY_HASH = PASSWORDS.hash(token_urlsafe())


def hash_password(password: str) -> str:
    return PASSWORDS.hash(password)


def password_matches(hashed: str, password: str) -> bool:
    try:
        return PASSWORDS.verify(hashed, password)
    except VerificationError:
        return False


def identity(worker: Worker) -> Identity:
    return Identity(
        id=worker.id,
        tenant_id=worker.tenant_id,
        role=worker.role,
        display_name=worker.display_name,
    )


class AuthService:
    def __init__(self, workers: WorkerRepository, secret: str) -> None:
        self.workers = workers
        self.secret = secret

    async def login(self, data: Login) -> str:
        worker = await self.workers.authenticate_record(
            data.tenant, data.email.casefold()
        )
        matched = await run_in_threadpool(
            password_matches,
            worker.password_hash if worker else DUMMY_HASH,
            data.password,
        )
        if worker is None or not matched:
            raise Unauthorized("Invalid credentials.")
        now = datetime.now(UTC)
        return jwt.encode(
            {
                "sub": str(worker.id),
                "tid": str(worker.tenant_id),
                "iat": now,
                "nbf": now,
                "exp": now + timedelta(minutes=15),
                "iss": ISSUER,
                "aud": AUDIENCE,
            },
            self.secret,
            algorithm="HS256",
        )

    async def authenticate(self, token: str) -> Identity:
        try:
            claims = jwt.decode(
                token,
                self.secret,
                algorithms=["HS256"],
                issuer=ISSUER,
                audience=AUDIENCE,
                options={"require": ["exp", "iat", "nbf", "sub", "tid", "iss", "aud"]},
            )
            tenant_id = UUID(claims["tid"])
            worker_id = UUID(claims["sub"])
        except (jwt.InvalidTokenError, TypeError, ValueError, AttributeError):
            raise Unauthorized("Invalid or expired access token.") from None
        worker = await self.workers.active_identity(tenant_id, worker_id)
        if worker is None:
            raise Unauthorized("Invalid or expired access token.")
        return identity(worker)
