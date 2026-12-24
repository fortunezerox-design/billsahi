from app import rules
from conftest import make_bill


def test_real_config_loads_and_is_marked_illustrative():
    cfg = rules.load_config()
    assert cfg["source"].startswith("ILLUSTRATIVE")
    res = cfg["residential"]
    assert res["lifeline"]["max_units"] == 50
    assert res["protected"]["max_units"] == 200
    assert res["normal"]["slabs"][-1]["up_to"] is None


def test_engine_runs_on_real_config():
    results = rules.run_all_checks(make_bill())
    assert len(results) == 9
    assert rules.estimate_overcharge(make_bill())["is_illustrative"] is True
