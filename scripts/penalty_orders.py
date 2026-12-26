"""The penalty orders the site publishes, for the goalscorer model and its board.

The league files hold the orders filed in the summer. Every order saved in the admin since then replaces the file's
entry for that club and season, exactly as on the club's public page. The league files are never written here.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import penalty_alert_reviews as ADMIN
from football_team_names import football_form_team_key

LEAGUES = ("epl", "serie-a", "la-liga", "bundesliga", "ligue-1")
SLOTS = ("primary", "secondary", "tertiary")
# The admin's orders as last read, so a run that cannot reach it does not fall back to the summer's orders.
SAVED_FILE = "data/goalscorer/penalty-orders-live.json"


def _read(path):
    try:
        return json.loads(Path(path).read_text("utf-8-sig"))
    except (OSError, ValueError):
        return {}


def _league_file(root, league):
    return _read(Path(root) / "data/goalscorer" / f"{league}-penalty-takers.json")


def file_orders(root, league):
    """{club key: entry} from the league file alone."""
    return {football_form_team_key(club): entry for club, entry in _league_file(root, league).items()
            if not club.startswith("_") and isinstance(entry, dict)}


def _admin_orders(root):
    """{league: {club: {primary, secondary, tertiary, at}}} for this season. Raises when the admin cannot be read."""
    state = ADMIN.load_reviews(Path(root))
    out = {}
    for league in LEAGUES:
        listed = _league_file(root, league)
        season = ((listed.get("_meta") or {}).get("season") or {}).get("label")
        for club in listed:
            found = None if club.startswith("_") else ADMIN.editorial_hierarchy(state, league, club, season)
            if found:
                out.setdefault(league, {})[club] = {**{slot: found[slot].strip() for slot in SLOTS}, "at": found["_generated_at"]}
    return out


def _saved_orders(root):
    path = Path(root) / SAVED_FILE
    try:
        orders = _admin_orders(root)
    except RuntimeError:
        saved = _read(path).get("orders") or {}
        print("::warning::Penalty orders: the admin could not be read. " +
              ("Using the orders from the last successful read." if saved else "Using the league files."))
        return saved
    if _read(path).get("orders") != orders:
        path.write_text(json.dumps({"orders": orders}, ensure_ascii=False, indent=1, sort_keys=True) + "\n", "utf-8")
    return orders


@lru_cache(maxsize=None)
def _load(root):
    saved = _saved_orders(root)
    return {league: {**file_orders(root, league),
                     **{football_form_team_key(club): dict(order) for club, order in (saved.get(league) or {}).items()}}
            for league in LEAGUES}


def load_orders(root):
    """{league: {club key: order}}. The admin is read once per run."""
    return _load(str(root))


def forget():
    _load.cache_clear()


def club_order(orders, club):
    """The order of one club under any of the names our feeds use, or {}."""
    return (orders or {}).get(football_form_team_key(club)) or {}
