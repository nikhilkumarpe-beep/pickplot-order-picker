from app.schemas.graph import GraphLayout


def parcel_cage_v1() -> GraphLayout:
    # Keep this version stable for the migration that installs the sample route.
    return GraphLayout.model_validate(
        {
            "grid": 20,
            "entry": "entrance",
            "nodes": [
                {"id": "entrance", "x": 45, "y": 159, "floor": 0},
                {"id": "junction", "x": 150, "y": 159, "floor": 0},
                {
                    "id": "packing",
                    "x": 150,
                    "y": 80,
                    "floor": 0,
                    "location_code": "C-A-01",
                },
                {
                    "id": "dispatch",
                    "x": 265,
                    "y": 159,
                    "floor": 0,
                    "location_code": "C-A-02",
                },
                {"id": "lift-lower", "x": 343, "y": 159, "floor": 0},
                {"id": "lift-upper", "x": 343, "y": 159, "floor": 1},
                {
                    "id": "shelf-west",
                    "x": 112,
                    "y": 159,
                    "floor": 1,
                    "location_code": "C-B-01",
                },
                {
                    "id": "shelf-east",
                    "x": 225,
                    "y": 159,
                    "floor": 1,
                    "location_code": "C-B-02",
                },
            ],
            "edges": [
                {
                    "source": a,
                    "target": b,
                    "cost": cost,
                    "kind": kind,
                    "bidirectional": True,
                }
                for a, b, cost, kind in (
                    ("entrance", "junction", 10.5, "aisle"),
                    ("junction", "packing", 7.9, "aisle"),
                    ("junction", "dispatch", 11.5, "aisle"),
                    ("dispatch", "lift-lower", 7.8, "aisle"),
                    ("lift-lower", "lift-upper", 7.0, "lift"),
                    ("lift-upper", "shelf-east", 11.8, "aisle"),
                    ("shelf-east", "shelf-west", 11.3, "aisle"),
                )
            ],
            "areas": [
                {
                    "id": label_id,
                    "kind": kind,
                    "label": label,
                    "floor": floor,
                    "x": x,
                    "y": y,
                    "width": width,
                    "height": height,
                }
                for label_id, kind, label, floor, x, y, width, height in (
                    ("pack-area", "zone", "Packing area", 0, 102, 30, 118, 72),
                    ("dispatch-area", "zone", "Dispatch", 0, 220, 133, 90, 54),
                    ("racks", "rack", "Storage shelves", 1, 70, 74, 200, 65),
                )
            ],
        }
    )
