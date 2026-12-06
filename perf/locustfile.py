import os

from locust import HttpUser, between, task
from locust.exception import StopUser


class SupervisorReadback(HttpUser):
    wait_time = between(0.7, 2)

    def on_start(self):
        password = os.environ.get("PICKPLOT_SEED_PASSWORD")
        if not password:
            raise StopUser(
                "Set PICKPLOT_SEED_PASSWORD for the disposable seeded environment."
            )
        response = self.client.post(
            "/api/v1/auth/token",
            json={
                "tenant": "ecom",
                "email": "supervisor@example.com",
                "password": password,
            },
            name="/api/v1/auth/token",
        )
        if not response.ok:
            raise StopUser(f"Login returned {response.status_code}")
        self.client.headers.update(
            {"Authorization": "Bearer " + response.json()["access_token"]}
        )
        warehouses = self.client.get("/api/v1/warehouses", name="/api/v1/warehouses")
        if not warehouses.ok or not warehouses.json():
            raise StopUser("The demo tenant has no readable warehouses.")
        self.warehouse = f"/api/v1/warehouses/{warehouses.json()[0]['id']}"

    @task(5)
    def inventory(self):
        self.client.get(self.warehouse + "/inventory", name="/warehouse/inventory")

    @task(3)
    def layout(self):
        self.client.get(self.warehouse + "/layout", name="/warehouse/layout")

    @task(1)
    def ready(self):
        self.client.get("/health/ready")
