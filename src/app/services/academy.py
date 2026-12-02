from __future__ import annotations

from typing import Any

from app.core import config
from app.core.http import UpstreamHeaderBuilder, request_json
from app.core.security import BasePathProvider, UpstreamProvider
from app.services.source import build_query, post_source
from app.utils.client_ip import get_bound_client_ip
from app.utils.ttl_cache import ttl_cache

# Names looked up in `UpstreamProvider`.
ACADEMY_POSTS = "academy_posts"  # form items: patch notes and community recommendations
ACADEMY_HEROES = "academy_heroes"
ACADEMY_ROLES = "academy_roles"
ACADEMY_EQUIPMENT = "academy_equipment"
ACADEMY_EQUIPMENT_EXPANDED = "academy_equipment_expanded"
ACADEMY_SPELLS = "academy_spells"
ACADEMY_EMBLEMS = "academy_emblems"
ACADEMY_RANKS = "academy_ranks"
ACADEMY_HERO_STATS = "academy_hero_stats"
ACADEMY_WIN_RATE_TIMELINE = "academy_win_rate_timeline"
ACADEMY_BUILDS = "academy_builds"
ACADEMY_MATCHUPS = "academy_matchups"  # counters (camp_type 0) and teammates (camp_type 1)
ACADEMY_TRENDS_BY_DAYS = {days: f"academy_trends_{days}d" for days in ("7", "15", "30")}

# Form and object numbers that scope ACADEMY_POSTS and hero catalog queries.
RECOMMENDED_FORM = "academy_recommended_form"
PATCH_NOTES_FORM = "academy_patch_notes_form"
POSTS_OBJECT = "academy_posts_object"
CATALOG_OBJECT = "academy_catalog_object"


def fetch_academy_post(source: str, payload: dict[str, Any], lang: str) -> Any:
    return post_source(BasePathProvider.get_base_path_academy(), UpstreamProvider.get(source), payload, lang)


@ttl_cache(3600)
def get_equipment_names(lang: str) -> dict[int, str]:
    """Equipment ID to name, for endpoints that only get IDs from upstream.

    The catalog only changes with a patch, so one fetch serves every caller for
    an hour (mirrors the hero-index cache in ``services/heroes.py``).
    """
    response = fetch_academy_post(ACADEMY_EQUIPMENT_EXPANDED, build_query(250, 1, filters=[], sorts=[]), lang)
    data = response.get("data") if isinstance(response, dict) else None
    records = data.get("records") if isinstance(data, dict) else None
    names: dict[int, str] = {}
    for record in records if isinstance(records, list) else []:
        item = record.get("data") if isinstance(record, dict) else None
        if not isinstance(item, dict):
            continue
        equip_id = item.get("equipid")
        name = item.get("equipname")
        if isinstance(equip_id, int) and isinstance(name, str) and name:
            names[equip_id] = name
    return names


@ttl_cache(3600)
def get_talent_index(lang: str) -> dict[int, dict[str, Any]]:
    """Talent ID to name, description and tier (the rune IDs in a build)."""
    response = fetch_academy_post(ACADEMY_EMBLEMS, build_query(50, 1, filters=[], sorts=[]), lang)
    data = response.get("data") if isinstance(response, dict) else None
    records = data.get("records") if isinstance(data, dict) else None
    talents: dict[int, dict[str, Any]] = {}
    for record in records if isinstance(records, list) else []:
        item = record.get("data") if isinstance(record, dict) else None
        if not isinstance(item, dict):
            continue
        talent_id = item.get("giftid")
        skill = item.get("emblemskill")
        if not isinstance(talent_id, int) or not isinstance(skill, dict):
            continue
        talents[talent_id] = {
            "id": talent_id,
            "name": skill.get("skillname"),
            "description": skill.get("skilldesc"),
            "tier": item.get("gifttiers"),
        }
    return talents


def fetch_ratings(lang: str, subject: str | None = None) -> Any:
    """All hero ratings, or one rating subject when ``subject`` is given."""
    base_path = BasePathProvider.get_base_path_ratings()
    suffix = f"/{subject}" if subject is not None else "?offset=0"
    url = f"{config.require_access_key(config.RONE_DEV_ACCESS_KEY_V2, 'RONE_DEV_ACCESS_KEY_V2')}{base_path}{suffix}"
    headers = UpstreamHeaderBuilder.get_academy_header(lang, client_ip=get_bound_client_ip())
    return request_json(method="GET", url=url, headers=headers)
