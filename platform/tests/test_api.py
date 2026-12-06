import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pickplot.db import connect, digest, provision
from test_domain import configuration

BASE_URL = os.getenv("PICKPLOT_TEST_URL")


@unittest.skipUnless(BASE_URL and os.getenv("DATABASE_URL"), "Requires a running app and a dedicated test database.")
class WarehouseApiTests(unittest.TestCase):
    def setUp(self):
        self.owner = provision("Test warehouse owner")
        self.other = provision("Test warehouse neighbour")
        self.addCleanup(self.remove_tenants)

    def remove_tenants(self):
        for key in (self.owner, self.other):
            with connect() as connection:
                connection.execute(
                    "DELETE FROM warehouses WHERE tenant_id IN (SELECT id FROM tenants WHERE key_digest = %s)",
                    (digest(key),),
                )
                connection.execute("DELETE FROM tenants WHERE key_digest = %s", (digest(key),))

    def request(self, path, method="GET", key=None, body=None):
        headers = {"Content-Type": "application/json"}
        if key is not None:
            headers["Authorization"] = "Bearer " + key
        request = Request(BASE_URL.rstrip("/") + path, method=method, headers=headers,
                          data=json.dumps(body).encode() if body is not None else None)
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.code, json.load(response)

    def test_cross_tenant_isolation_and_revision_conflict(self):
        self.assertEqual(self.request("/warehouses")[0], 401)
        code, row = self.request("/warehouses", "POST", self.owner, configuration())
        self.assertEqual(code, 201)
        path = "/warehouses/" + row["id"]
        revision = {"revision": 1, "config": configuration()}
        route = {"start": "A-01", "stops": ["A-02"]}
        self.assertEqual(self.request("/warehouses", key=self.other), (200, []))
        self.assertEqual(self.request(path, key=self.other)[0], 404)
        self.assertEqual(self.request(path, "PUT", self.other, revision)[0], 404)
        self.assertEqual(self.request(path + "/routes", "POST", self.other, route)[0], 404)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.request(path, "PUT", self.owner, revision)[0], range(2)))
        self.assertCountEqual(results, [200, 409])
        status, plan = self.request(path + "/routes", "POST", self.owner, route)
        self.assertEqual(status, 200)
        self.assertEqual(plan["revision"], 2)
        self.assertEqual(plan["path"], ["A-01", "B-01", "A-02", "A-01"])
