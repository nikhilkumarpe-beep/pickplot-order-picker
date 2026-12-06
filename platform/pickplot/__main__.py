import argparse
import asyncio

from pickplot.db import engine, sessions
from pickplot.repository import TenantRepository
from pickplot.service import TenantService


async def provision_tenant(name: str) -> str:
    try:
        async with sessions.begin() as database:
            return TenantService(TenantRepository(database)).provision(name)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    new_tenant = commands.add_parser("tenant")
    new_tenant.add_argument("name")
    args = parser.parse_args()
    print(asyncio.run(provision_tenant(str(args.name))))


if __name__ == "__main__":
    main()
