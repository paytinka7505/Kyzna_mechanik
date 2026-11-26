from collections import Counter


def test_fleet_has_50_vehicles_and_valid_history(vehicles):
    assert len(vehicles.vehicles) == 50
    assert len({v["vehicle_id"] for v in vehicles.vehicles}) == 50
    for vehicle in vehicles.vehicles:
        assert 3 <= len(vehicle["sessions"]) <= 5
        sessions = vehicles.sessions(vehicle["vehicle_id"])
        assert len(sessions) == len(set(sessions))
        vehicles.public_vehicle(vehicle)


def test_engine_distribution(vehicles):
    counts = Counter(v["engine_model"] for v in vehicles.vehicles)
    assert counts == {
        "ЯМЗ-236М2": 13, "ЯМЗ-536": 12, "ЗМЗ-5234.10": 13,
        "ЗМЗ-40905.10": 8, "ЗМЗ-40904.10": 4,
    }


def test_zmz_409_uses_common_manual(vehicles):
    first = next(v for v in vehicles.vehicles if v["engine_model"] == "ЗМЗ-40904.10")
    second = next(v for v in vehicles.vehicles if v["engine_model"] == "ЗМЗ-40905.10")
    assert vehicles.public_vehicle(first)["engine_group"] == "ZMZ_409_COMMON"
    assert vehicles.public_vehicle(first)["manuals"] == vehicles.public_vehicle(second)["manuals"]
