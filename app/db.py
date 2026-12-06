import os

from sqlalchemy import URL, make_url


def database_url() -> URL:
    url = os.getenv("DATABASE_URL")
    if url:
        return make_url(url).set(drivername="postgresql+asyncpg")
    return URL.create(
        "postgresql+asyncpg",
        username=os.getenv("PGUSER"),
        password=os.getenv("PGPASSWORD"),
        host=os.getenv("PGHOST", "localhost"),
        port=int(os.getenv("PGPORT", "5432")),
        database=os.getenv("PGDATABASE"),
    )
