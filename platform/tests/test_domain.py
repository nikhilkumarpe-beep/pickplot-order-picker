import unittest

from pydantic import ValidationError

from pickplot.domain import RouteRequest, Warehouse, plan


def configuration():
    return {
        "name": "Distribution centre",
        "location_format": {
            "separator": "-",
            "segments": [{"alphabet": "letters", "width": 1}, {"alphabet": "digits", "width": 2}],
        },
        "locations": ["A-01", "A-02", "B-01"],
        "edges": [
            {"source": "A-01", "target": "A-02", "cost": 6, "bidirectional": True},
            {"source": "A-01", "target": "B-01", "cost": 2, "bidirectional": True},
            {"source": "B-01", "target": "A-02", "cost": 2, "bidirectional": False},
        ],
        "strategy": "nearest_next",
        "rules": {"max_stops": 10, "return_to_start": True},
    }


class RoutingTests(unittest.TestCase):
    def test_uses_cost_and_respects_directions(self):
        request = RouteRequest(start="A-01", stops=["A-02", "B-01"])
        result = plan(Warehouse.model_validate(configuration()), request)
        self.assertEqual(result, {
            "path": ["A-01", "B-01", "A-02", "A-01"],
            "pick_order": ["B-01", "A-02"],
            "cost": 10,
        })

    def test_listed_order(self):
        config = configuration()
        config["strategy"] = "listed_order"
        config["rules"]["return_to_start"] = False
        result = plan(Warehouse.model_validate(config), RouteRequest(start="A-01", stops=["A-02", "B-01"]))
        self.assertEqual(result["pick_order"], ["A-02", "B-01"])
        self.assertEqual(result["cost"], 12)

    def test_rejects_unreachable_return(self):
        config = configuration()
        config["edges"] = [config["edges"][2]]
        with self.assertRaisesRegex(ValueError, "No route from A-02 to B-01"):
            plan(Warehouse.model_validate(config), RouteRequest(start="B-01", stops=["A-02"]))

    def test_validates_formats_and_duplicate_edges(self):
        config = configuration()
        config["locations"].append("ABC")
        with self.assertRaisesRegex(ValidationError, "configured format"):
            Warehouse.model_validate(config)
        config = configuration()
        config["edges"].append(config["edges"][0])
        with self.assertRaisesRegex(ValidationError, "Duplicate"):
            Warehouse.model_validate(config)
