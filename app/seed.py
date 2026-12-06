import asyncio
import os

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import database_url
from app.services.seed import seed


async def main() -> None:
    engine = create_async_engine(database_url())
    try:
        async with async_sessionmaker(engine).begin() as session:
            created = await seed(session, os.getenv("PICKPLOT_SEED_PASSWORD", ""))
        print(
            "Seeded tenants: " + ", ".join(created)
            if created
            else "Demo tenants already exist."
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
