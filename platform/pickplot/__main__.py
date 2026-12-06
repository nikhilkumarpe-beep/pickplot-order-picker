import argparse

from pickplot.db import initialize, provision

parser = argparse.ArgumentParser()
commands = parser.add_subparsers(dest="command", required=True)
new_tenant = commands.add_parser("tenant")
new_tenant.add_argument("name")
args = parser.parse_args()
initialize()
print(provision(args.name))
