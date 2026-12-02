from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.academy import ACADEMY_BUILDS, ACADEMY_HERO_STATS
from app.services.op_score import confidence_label, rank_builds, score_build, score_hero, tier_for

client = TestClient(app)


# ---- the formula

def test_a_win_rate_below_the_floor_scores_zero() -> None:
    assert score_build(0.48, 0.5)["win_component"] == 0
    assert score_build(0.48, 0.5)["op_score"] == 30.0  # popularity still counts


def test_win_and_pick_components_clamp_at_their_targets() -> None:
    top = score_build(0.75, 0.4)
    assert top["win_component"] == 1
    assert top["popularity_component"] == 1
    assert top["op_score"] == 100.0
    assert top["tier"] == "S"


def test_a_missing_rate_counts_as_zero() -> None:
    missing = score_build(None, None)
    assert missing["win_rate"] == 0
    assert missing["op_score"] == 0
    assert missing["confidence_label"] == "low"


def test_thin_samples_are_flagged_even_with_a_high_win_rate() -> None:
    lucky = score_build(0.62, 0.005)  # 0.5% pick: one good day
    assert lucky["confidence_label"] == "low"
    assert lucky["confidence"] < 1 / 3
    assert score_build(0.62, 0.03)["confidence_label"] == "high"


def test_confidence_labels_split_at_the_terciles() -> None:
    assert confidence_label(0.0) == "low"
    assert confidence_label(0.33) == "low"
    assert confidence_label(0.5) == "medium"
    assert confidence_label(0.67) == "high"


def test_tiers_follow_the_score_bands() -> None:
    assert tier_for(80) == "S"
    assert tier_for(79.9) == "A"
    assert tier_for(65) == "A"
    assert tier_for(50) == "B"
    assert tier_for(35) == "C"
    assert tier_for(34.9) == "D"


def test_the_hero_score_rewards_bans_as_well_as_wins() -> None:
    ignored = score_hero(0.50, 0.01, 0.0)
    banned = score_hero(0.50, 0.01, 0.30)
    assert banned["meta_score"] > ignored["meta_score"]
    assert banned["ban_component"] == 1


def test_rank_builds_orders_by_score_and_marks_the_winner() -> None:
    builds = [
        {"build_win_rate": 0.55, "build_pick_rate": 0.02, "name": "rare"},
        {"build_win_rate": 0.57, "build_pick_rate": 0.16, "name": "meta"},
        {"build_win_rate": 0.51, "build_pick_rate": 0.01, "name": "off-meta"},
    ]

    ranked = rank_builds(builds)

    assert [entry["name"] for entry in ranked] == ["meta", "rare", "off-meta"]
    assert [entry["rank"] for entry in ranked] == [1, 2, 3]
    assert [entry["is_best"] for entry in ranked] == [True, False, False]
    # The caller's list is left untouched.
    assert "score" not in builds[0]


# ---- the endpoint

def _build(win_rate: float, pick_rate: float, item: int = 3112) -> dict[str, Any]:
    return {
        "build_win_rate": win_rate,
        "build_pick_rate": pick_rate,
        "equipid": [item, 3105, 2106],
        "new_rune_skill": [611, 621, 831],
        "runeid": 20008,
        "skillid": 20100,
        "emblem": {
            "data": {
                "emblemid": 20008,
                "emblemname": "Support",
                "emblemattr": {"emblemattr": "+12% Healing Effect\n+10% Cooldown Reduction\n+6% Movement Speed\n"},
            }
        },
        "battleskill": {
            "data": {"__data": {"skillid": 20100, "skillname": "Flicker", "skilldesc": "Blink a fixed distance."}}
        },
    }


def _stats() -> dict[str, Any]:
    return {
        "main_hero": {"data": {"hero": {"data": {"name": "Angela"}}}},
        "main_hero_win_rate": 0.499,
        "main_hero_appearance_rate": 0.0176,
        "main_hero_ban_rate": 0.1342,
    }


@pytest.fixture
def upstream(monkeypatch):
    captured: dict[str, Any] = {}
    payloads: dict[str, Any] = {}

    def fake_fetch(source: str, payload: dict[str, Any], lang: str) -> dict[str, Any]:
        payloads[source] = payload
        if source == ACADEMY_BUILDS:
            return {
                "code": 0,
                "message": "OK",
                "data": {"records": [{"data": {"heroid": 55, "hero_name": "安卓拉", "build": captured["builds"]}}], "total": 1},
            }
        if source == ACADEMY_HERO_STATS:
            return {"code": 0, "message": "OK", "data": {"records": [{"data": _stats()}], "total": 1}}
        raise AssertionError(f"unexpected source: {source}")

    monkeypatch.setattr("app.api.routers.academy.require_hero_id", lambda identifier, lang: 55)
    monkeypatch.setattr("app.api.routers.academy.fetch_academy_post", fake_fetch)
    monkeypatch.setattr(
        "app.api.routers.academy.get_equipment_names",
        lambda lang: {3112: "Flask of the Oasis", 3105: "Glowing Wand", 2106: "Enchanted Talisman"},
    )
    monkeypatch.setattr(
        "app.api.routers.academy.get_talent_index",
        lambda lang: {
            611: {"id": 611, "name": "Inspire", "description": "Gain 5% extra Cooldown Reduction.", "tier": 1},
            621: {"id": 621, "name": "Bargain Hunter", "description": "Equipment costs 5% less.", "tier": 2},
            831: {"id": 831, "name": "Focusing Mark", "description": "Allies deal 6% more damage.", "tier": 3},
        },
    )
    captured["builds"] = [_build(0.5671, 0.1647), _build(0.5604, 0.042)]
    captured["payloads"] = payloads
    return captured


def test_op_score_resolves_names_and_ranks_the_best_build(upstream) -> None:
    response = client.get("/api/academy/heroes/Angela/op-score", params={"lane": "roam"})

    assert response.status_code == 200
    record = response.json()["data"]["records"][0]
    best = record["builds"][0]

    assert record["hero_name"] == "Angela"
    assert record["lane"] == "roam"
    assert record["rank"] == "all"
    assert best["is_best"] is True
    assert best["rank"] == 1
    assert best["equip_names"] == ["Flask of the Oasis", "Glowing Wand", "Enchanted Talisman"]
    assert best["emblem"]["name"] == "Support"
    assert best["emblem"]["attributes"] == ["+12% Healing Effect", "+10% Cooldown Reduction", "+6% Movement Speed"]
    assert [talent["name"] for talent in best["talents"]] == ["Inspire", "Bargain Hunter", "Focusing Mark"]
    assert best["battle_spell"]["name"] == "Flicker"
    assert best["confidence_label"] == "high"
    assert record["best_op_score"] == best["op_score"]
    assert record["builds"][0]["op_score"] > record["builds"][1]["op_score"]
    assert record["hero_meta"]["tier"] in {"S", "A", "B", "C", "D"}


def test_op_score_asks_upstream_for_this_hero_lane_and_rank(upstream) -> None:
    client.get("/api/academy/heroes/Angela/op-score", params={"lane": "roam", "rank": "glory"})

    filters = upstream["payloads"][ACADEMY_BUILDS]["filters"]
    assert {"field": "heroid", "operator": "eq", "value": 55} in filters
    assert {"field": "real_road", "operator": "eq", "value": 3} in filters
    assert {"field": "big_rank", "operator": "eq", "value": "9"} in filters


def test_op_score_returns_an_empty_ranking_instead_of_failing(upstream) -> None:
    upstream["builds"] = []

    response = client.get("/api/academy/heroes/Angela/op-score", params={"lane": "roam"})

    assert response.status_code == 200
    record = response.json()["data"]["records"][0]
    assert record["builds"] == []
    assert record["best_op_score"] is None
    assert record["hero_meta"]["meta_score"] > 0


def test_op_score_rejects_an_unknown_lane(upstream) -> None:
    response = client.get("/api/academy/heroes/Angela/op-score", params={"lane": "top"})

    assert response.status_code == 422
