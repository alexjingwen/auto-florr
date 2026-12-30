"""Verify a received pointer against observed cards. Never generate or adjust actions here."""

from inspect51 import normalize
from florr_growth import label


def selected(obs, cursor):
    if obs.get("panel") != "inventory" or not cursor:
        return None
    x, y = cursor
    hits = []
    for card in obs.get("bagCards", []):
        if not card.get("box"):
            continue
        u, v, w, h = card["box"]
        if u <= x < u + w and v <= y < v + h:
            hits.append(label(card))
    return hits[0] if len(hits) == 1 else None


def receipt(item, entry, cursor, before, after):
    name = normalize(entry.get("name", ""))
    if not name or name == "未知" or item.split("-", 1)[-1] != name:
        return False
    return selected(before, cursor) == selected(after, cursor) == item
