"""Heuristic "OP score" for a hero build, and a meta score for the hero.

The upstream build list reports one win rate and one pick rate per build. Win
rate alone rewards rare builds (one lucky match reads as 100%), and pick rate
alone rewards whatever is trending. The score blends the two, weighted toward
the win rate, and says how far the pick rate can be trusted:

    win_component         (win_rate - 0.50) / 0.10, clamped to 0..1
    popularity_component  pick_rate / 0.10, clamped to 0..1
    op_score              100 * (0.70 * win_component + 0.30 * popularity_component)
    confidence            pick_rate / 0.03, clamped to 0..1 -> low / medium / high

Both components are absolute rather than normalised per hero, so a score means
the same thing for every hero. The hero meta score adds the ban rate, because
a hero the lobby bans is respected even when its win rate sits near 50%:

    hero win    (win_rate - 0.45) / 0.10
    hero pick   pick_rate / 0.05
    hero ban    ban_rate / 0.30
    meta_score  100 * (0.60 * win + 0.25 * pick + 0.15 * ban)

These are editorial heuristics, not predictions. The endpoint description says
so, and the thresholds stay here so /whats-new, tests and callers read the same
numbers.
"""
from __future__ import annotations

from typing import Any

# Build score, tuned so 50% win with no picks scores 0 and 60% win with 10%
# picks scores 100. A 56.7% build picked 16.5% of the time lands near 77 (A).
WIN_FLOOR = 0.50
WIN_SPAN = 0.10
PICK_TARGET = 0.10
CONFIDENCE_TARGET = 0.03
WIN_WEIGHT = 0.70
POPULARITY_WEIGHT = 0.30

# Hero meta score, wider bands: 45% win / 0% pick / 0% ban scores 0.
HERO_WIN_FLOOR = 0.45
HERO_WIN_SPAN = 0.10
HERO_PICK_TARGET = 0.05
HERO_BAN_TARGET = 0.30
HERO_WIN_WEIGHT = 0.60
HERO_PICK_WEIGHT = 0.25
HERO_BAN_WEIGHT = 0.15

# (minimum score, tier) from the best tier down.
TIERS: tuple[tuple[float, str], ...] = ((80.0, "S"), (65.0, "A"), (50.0, "B"), (35.0, "C"))
LOWEST_TIER = "D"


def _clamp01(value: float) -> float:
    return 0.0 if value < 0 else 1.0 if value > 1 else value


def _number(value: object) -> float:
    """Upstream omits rates on thin samples; a missing rate counts as zero."""
    return float(value) if isinstance(value, (int, float)) else 0.0


def tier_for(score: float) -> str:
    for minimum, tier in TIERS:
        if score >= minimum:
            return tier
    return LOWEST_TIER


def confidence_label(confidence: float) -> str:
    if confidence >= 2 / 3:
        return "high"
    if confidence >= 1 / 3:
        return "medium"
    return "low"


def score_build(win_rate: object, pick_rate: object) -> dict[str, Any]:
    """Score one build. Accepts raw upstream rates (0..1); missing reads as 0."""
    win = _number(win_rate)
    pick = _number(pick_rate)
    win_component = _clamp01((win - WIN_FLOOR) / WIN_SPAN)
    popularity_component = _clamp01(pick / PICK_TARGET)
    op_score = 100 * (WIN_WEIGHT * win_component + POPULARITY_WEIGHT * popularity_component)
    confidence = _clamp01(pick / CONFIDENCE_TARGET)
    return {
        "win_rate": round(win, 4),
        "pick_rate": round(pick, 4),
        "win_component": round(win_component, 4),
        "popularity_component": round(popularity_component, 4),
        "op_score": round(op_score, 1),
        "tier": tier_for(op_score),
        "confidence": round(confidence, 2),
        "confidence_label": confidence_label(confidence),
    }


def score_hero(win_rate: object, pick_rate: object, ban_rate: object) -> dict[str, Any]:
    """Meta score for the hero itself, across every build and lane."""
    win = _number(win_rate)
    pick = _number(pick_rate)
    ban = _number(ban_rate)
    win_component = _clamp01((win - HERO_WIN_FLOOR) / HERO_WIN_SPAN)
    pick_component = _clamp01(pick / HERO_PICK_TARGET)
    ban_component = _clamp01(ban / HERO_BAN_TARGET)
    meta_score = 100 * (
        HERO_WIN_WEIGHT * win_component
        + HERO_PICK_WEIGHT * pick_component
        + HERO_BAN_WEIGHT * ban_component
    )
    return {
        "win_rate": round(win, 4),
        "pick_rate": round(pick, 4),
        "ban_rate": round(ban, 4),
        "win_component": round(win_component, 4),
        "pick_component": round(pick_component, 4),
        "ban_component": round(ban_component, 4),
        "meta_score": round(meta_score, 1),
        "tier": tier_for(meta_score),
    }


def rank_builds(builds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copy every upstream build, add its score, and order best first.

    Ties keep the more played build first; ``is_best`` marks the winner so a
    caller does not have to repeat the ordering.
    """
    scored: list[dict[str, Any]] = []
    for build in builds:
        entry = dict(build)
        entry["score"] = score_build(build.get("build_win_rate"), build.get("build_pick_rate"))
        scored.append(entry)
    scored.sort(
        key=lambda item: (item["score"]["op_score"], item["score"]["pick_rate"]),
        reverse=True,
    )
    for rank, entry in enumerate(scored, start=1):
        entry["rank"] = rank
        entry["is_best"] = rank == 1
    return scored
