import hashlib
import os
import secrets
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from pickplot.domain import Label
from pydantic import TypeAdapter


def connect():
    return psycopg.connect(
        os.getenv("DATABASE_URL", ""),
        row_factory=dict_row,
        connect_timeout=4,
    )


def digest(key: str) -> bytes:
    return hashlib.sha256(key.encode("utf-8")).digest()


def initialize():
    with connect() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(919071)")
        connection.execute(Path(__file__).with_name("schema.sql").read_text())


def provision(name: str) -> str:
    name = TypeAdapter(Label).validate_python(name)
    key = secrets.token_urlsafe(32)
    with connect() as connection:
        connection.execute(
            "INSERT INTO tenants (id, name, key_digest) VALUES (%s, %s, %s)",
            (uuid4(), name, digest(key)),
        )
    return key
