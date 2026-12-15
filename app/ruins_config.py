"""Конфиг руин: лут, тайники и мутанты по локациям.

Чем глубже локация (tier 1..4), тем лучше лут и опаснее мутанты.
Профиль задаёт: число тайников, шанс засады, кол-во мутантов,
множитель их урона и таблицу лута (chance в процентах).
"""

from __future__ import annotations

import random
from typing import Any

from app.game_logic import STASH_ARMOR_BY_TIER, STASH_WEAPON_BY_TIER


def _w(tier: int) -> str:
    return f"weapon:{tier}"


def _a(tier: int) -> str:
    return f"armor:{tier}"


RUIN_PROFILES: dict[str, dict[str, Any]] = {
    "Кордон": {
        "tier": 1, "stash": (2, 3), "ambush": (2, 4), "mutants": (0, 1), "dmg": 0.8,
        "loot": [
            {"key": "bread", "chance": 45, "qty": (1, 2)},
            {"key": "sausage", "chance": 30, "qty": (1, 2)},
            {"key": "ammo_pack", "chance": 40, "qty": (1, 2)},
            {"key": "medkit", "chance": 18, "qty": (1, 1)},
            {"pool": "weapon:1", "chance": 8, "qty": (1, 1)},
            {"pool": "armor:1", "chance": 4, "qty": (1, 1)},
        ],
    },
    "Свалка": {
        "tier": 1, "stash": (2, 4), "ambush": (3, 5), "mutants": (0, 2), "dmg": 0.9,
        "loot": [
            {"key": "ammo_pack", "chance": 50, "qty": (1, 3)},
            {"key": "bread", "chance": 30, "qty": (1, 2)},
            {"key": "vodka", "chance": 22, "qty": (1, 1)},
            {"key": "medkit", "chance": 20, "qty": (1, 1)},
            {"pool": "weapon:1", "chance": 12, "qty": (1, 1)},
            {"pool": "armor:2", "chance": 5, "qty": (1, 1)},
        ],
    },
    "Росток": {
        "tier": 1, "stash": (2, 3), "ambush": (2, 4), "mutants": (0, 1), "dmg": 0.8,
        "loot": [
            {"key": "bread", "chance": 40, "qty": (1, 2)},
            {"key": "water_bottle", "chance": 35, "qty": (1, 2)},
            {"key": "ammo_pack", "chance": 35, "qty": (1, 2)},
            {"key": "medkit", "chance": 20, "qty": (1, 1)},
            {"pool": "weapon:1", "chance": 8, "qty": (1, 1)},
        ],
    },
    "Болото": {
        "tier": 1, "stash": (3, 4), "ambush": (3, 5), "mutants": (1, 2), "dmg": 0.9,
        "loot": [
            {"key": "ammo_pack", "chance": 45, "qty": (1, 2)},
            {"key": "bread", "chance": 30, "qty": (1, 2)},
            {"key": "antirad", "chance": 25, "qty": (1, 1)},
            {"key": "medkit", "chance": 22, "qty": (1, 1)},
            {"pool": "weapon:1", "chance": 10, "qty": (1, 1)},
            {"pool": "armor:2", "chance": 5, "qty": (1, 1)},
        ],
    },
    "НИИ Агропром": {
        "tier": 2, "stash": (3, 4), "ambush": (4, 6), "mutants": (1, 2), "dmg": 1.0,
        "loot": [
            {"key": "ammo_pack", "chance": 45, "qty": (1, 3)},
            {"key": "medkit_army", "chance": 22, "qty": (1, 1)},
            {"key": "energy_drink", "chance": 25, "qty": (1, 2)},
            {"key": "antirad", "chance": 20, "qty": (1, 1)},
            {"pool": "weapon:2", "chance": 12, "qty": (1, 1)},
            {"pool": "armor:2", "chance": 8, "qty": (1, 1)},
        ],
    },
    "Темная долина": {
        "tier": 2, "stash": (3, 5), "ambush": (4, 7), "mutants": (1, 2), "dmg": 1.1,
        "loot": [
            {"key": "ammo_pack", "chance": 45, "qty": (1, 3)},
            {"key": "medkit_army", "chance": 22, "qty": (1, 1)},
            {"key": "vodka", "chance": 20, "qty": (1, 1)},
            {"key": "sausage", "chance": 25, "qty": (1, 2)},
            {"pool": "weapon:2", "chance": 14, "qty": (1, 1)},
            {"pool": "armor:2", "chance": 8, "qty": (1, 1)},
        ],
    },
    "Янтарь": {
        "tier": 2, "stash": (3, 4), "ambush": (4, 7), "mutants": (1, 2), "dmg": 1.1,
        "loot": [
            {"key": "ammo_pack", "chance": 45, "qty": (1, 3)},
            {"key": "medkit_army", "chance": 25, "qty": (1, 1)},
            {"key": "antirad", "chance": 30, "qty": (1, 2)},
            {"key": "energy_drink", "chance": 22, "qty": (1, 2)},
            {"pool": "weapon:2", "chance": 12, "qty": (1, 1)},
            {"pool": "armor:3", "chance": 6, "qty": (1, 1)},
        ],
    },
    "Армейские склады": {
        "tier": 3, "stash": (3, 5), "ambush": (5, 8), "mutants": (1, 3), "dmg": 1.2,
        "loot": [
            {"key": "ammo_pack", "chance": 50, "qty": (2, 4)},
            {"key": "medkit_army", "chance": 28, "qty": (1, 2)},
            {"key": "medkit_science", "chance": 12, "qty": (1, 1)},
            {"key": "energy_drink", "chance": 25, "qty": (1, 2)},
            {"pool": "weapon:3", "chance": 16, "qty": (1, 1)},
            {"pool": "armor:3", "chance": 10, "qty": (1, 1)},
        ],
    },
    "Рыжий лес": {
        "tier": 3, "stash": (3, 5), "ambush": (6, 9), "mutants": (2, 3), "dmg": 1.3,
        "loot": [
            {"key": "ammo_pack", "chance": 50, "qty": (2, 4)},
            {"key": "medkit_army", "chance": 30, "qty": (1, 2)},
            {"key": "antirad", "chance": 30, "qty": (1, 2)},
            {"key": "medkit_science", "chance": 15, "qty": (1, 1)},
            {"pool": "weapon:3", "chance": 16, "qty": (1, 1)},
            {"pool": "armor:4", "chance": 8, "qty": (1, 1)},
        ],
    },
    "Радар": {
        "tier": 4, "stash": (3, 5), "ambush": (6, 10), "mutants": (2, 3), "dmg": 1.4,
        "loot": [
            {"key": "ammo_pack", "chance": 50, "qty": (2, 5)},
            {"key": "medkit_science", "chance": 20, "qty": (1, 2)},
            {"key": "medkit_army", "chance": 30, "qty": (1, 2)},
            {"key": "energy_drink", "chance": 25, "qty": (1, 2)},
            {"pool": "weapon:4", "chance": 16, "qty": (1, 1)},
            {"pool": "armor:4", "chance": 12, "qty": (1, 1)},
        ],
    },
    "Припять": {
        "tier": 4, "stash": (4, 5), "ambush": (7, 10), "mutants": (2, 3), "dmg": 1.5,
        "loot": [
            {"key": "ammo_pack", "chance": 50, "qty": (2, 5)},
            {"key": "medkit_science", "chance": 22, "qty": (1, 2)},
            {"key": "medkit_army", "chance": 32, "qty": (1, 2)},
            {"key": "antirad", "chance": 30, "qty": (1, 2)},
            {"pool": "weapon:4", "chance": 18, "qty": (1, 1)},
            {"pool": "armor:4", "chance": 14, "qty": (1, 1)},
        ],
    },
    "Туннель": {
        "tier": 4, "stash": (3, 4), "ambush": (7, 10), "mutants": (2, 4), "dmg": 1.5,
        "loot": [
            {"key": "ammo_pack", "chance": 50, "qty": (2, 5)},
            {"key": "medkit_science", "chance": 20, "qty": (1, 2)},
            {"key": "energy_drink", "chance": 25, "qty": (1, 2)},
            {"key": "medkit_army", "chance": 30, "qty": (1, 2)},
            {"pool": "weapon:4", "chance": 16, "qty": (1, 1)},
            {"pool": "armor:5", "chance": 8, "qty": (1, 1)},
        ],
    },
    "ЧАЭС": {
        "tier": 4, "stash": (4, 5), "ambush": (8, 11), "mutants": (2, 4), "dmg": 1.6,
        "loot": [
            {"key": "ammo_pack", "chance": 55, "qty": (3, 6)},
            {"key": "medkit_science", "chance": 25, "qty": (1, 2)},
            {"key": "medkit_army", "chance": 35, "qty": (1, 3)},
            {"key": "antirad", "chance": 35, "qty": (2, 3)},
            {"pool": "weapon:5", "chance": 15, "qty": (1, 1)},
            {"pool": "armor:5", "chance": 12, "qty": (1, 1)},
        ],
    },
}



DEFAULT_PROFILE: dict[str, Any] = {
    "tier": 1, "stash": (3, 4), "ambush": (2, 5), "mutants": (0, 2), "dmg": 1.0,
    "loot": [
        {"key": "ammo_pack", "chance": 45, "qty": (1, 2)},
        {"key": "medkit", "chance": 20, "qty": (1, 1)},
        {"key": "bread", "chance": 30, "qty": (1, 2)},
    ],
}


def ruin_profile(location: str) -> dict[str, Any]:
    "Возвращает профиль руин для локации (или дефолтный)."
    return RUIN_PROFILES.get(str(location or ""), DEFAULT_PROFILE)


def ruin_stash_count(location: str) -> int:
    lo, hi = ruin_profile(location).get("stash", (3, 4))
    lo = max(1, int(lo)); hi = max(lo, int(hi))
    return random.randint(lo, hi)


def ruin_ambush_range(location: str) -> tuple[int, int]:
    lo, hi = ruin_profile(location).get("ambush", (2, 5))
    lo = max(0, int(lo)); hi = max(lo, int(hi))
    return lo, hi


def ruin_mutant_count(location: str) -> int:
    lo, hi = ruin_profile(location).get("mutants", (0, 2))
    lo = max(0, int(lo)); hi = max(lo, int(hi))
    return random.randint(lo, hi)


def ruin_mutant_damage_mult(location: str) -> float:
    try: return float(ruin_profile(location).get("dmg", 1.0))
    except (TypeError, ValueError): return 1.0




def _resolve_pool(spec: str) -> str | None:
    "Разрешает пул weapon:N или armor:N в конкретный предмет."
    kind, _, tier_raw = str(spec).partition(":")
    try:
        tier = int(tier_raw)
    except ValueError:
        return None
    if kind == "weapon":
        pool = STASH_WEAPON_BY_TIER.get(tier, ())
    elif kind == "armor":
        pool = STASH_ARMOR_BY_TIER.get(tier, ())
    else:
        pool = ()
    return random.choice(pool) if pool else None


def roll_ruin_loot(location: str, loot_bonus_pct: float = 0.0) -> list[tuple[str, int]]:
    "Бросает лут по профилю локации: список (ключ_предмета, количество)."
    profile = ruin_profile(location)
    loot: list[tuple[str, int]] = []
    for entry in profile.get("loot", ()):
        chance = float(entry.get("chance", 0))
        if loot_bonus_pct:
            chance = min(100.0, chance * (1.0 + loot_bonus_pct / 100.0))
        if random.random() * 100 >= chance:
            continue
        qty_min, qty_max = entry.get("qty", (1, 1))
        qty_min = max(1, int(qty_min))
        qty_max = max(qty_min, int(qty_max))
        qty = random.randint(qty_min, qty_max)
        if "pool" in entry:
            key = _resolve_pool(str(entry.get("pool")))
        else:
            key = str(entry.get("key") or "")
        if key:
            loot.append((key, qty))
    return loot


# Лут с обычного мутанта в руинах: только органы/трофеи и изредка еда.
# Оружие, броня и патроны с мутантов НЕ падают.
MUTANT_RUIN_LOOT_TABLE: tuple[tuple[str, int, int], ...] = (
    ("mutant_tail", 30, 1),
    ("mutant_claw", 22, 1),
    ("mutant_fang", 18, 1),
    ("mutant_eye", 14, 1),
    ("mutant_hide", 12, 1),
    ("mutant_tendril", 8, 1),
    ("bread", 10, 1),
)

def roll_ruin_mutant_loot(location: str = "") -> list[tuple[str, int]]:
    """Бросает лут с обычного мутанта в руинах: органы и иногда еда.
    Оружие, броня и патроны с мутантов не выпадают."""
    loot: list[tuple[str, int]] = []
    for key, chance, qty in MUTANT_RUIN_LOOT_TABLE:
        if random.random() * 100 < chance:
            loot.append((key, max(1, int(qty))))
    if not loot:
        # Гарантированный минимальный трофей, чтобы мутант не был пустым.
        loot.append(("mutant_tail", 1))
    return loot

RUIN_MUTANTS_BY_TIER: dict[int, dict[str, Any]] = {
    1: {
        "hp": 30, "visible": True,
        "kinds": [{"kind": "blind_dog", "name": "Слепой пёс", "power": 8, "weight": 3}, {"kind": "tushkano", "name": "Тушкан", "power": 7, "weight": 2}],
    },
    2: {
        "hp": 45, "visible": True,
        "kinds": [{"kind": "pseudodog", "name": "Псевдособака", "power": 10, "weight": 3}, {"kind": "flesh", "name": "Кабан", "power": 9, "weight": 2}, {"kind": "blind_dog", "name": "Слепой пёс", "power": 8, "weight": 2}],
    },
    3: {
        "hp": 70, "visible": True,
        "kinds": [{"kind": "pseudodog", "name": "Псевдособака", "power": 10, "weight": 2}, {"kind": "flesh", "name": "Кабан", "power": 9, "weight": 2}, {"kind": "bloodsucker", "name": "Кровосос", "power": 18, "weight": 1}],
    },
    4: {
        "hp": 100, "visible": False,
        "kinds": [{"kind": "bloodsucker", "name": "Кровосос", "power": 18, "weight": 3}, {"kind": "pseudodog", "name": "Псевдособака", "power": 10, "weight": 2}],
    },
}


def _tier_mutants(location: str) -> dict[str, Any]:
    tier = int(ruin_profile(location).get("tier", 1))
    return RUIN_MUTANTS_BY_TIER.get(tier, RUIN_MUTANTS_BY_TIER[1])


def ruin_mutants_visible(location: str) -> bool:
    return bool(_tier_mutants(location).get("visible", True))


def roll_ruin_mutant(location: str) -> dict[str, Any]:
    "Случайный мутант для локации: kind, name, power, hp, damage."
    cfg = _tier_mutants(location)
    kinds = list(cfg.get("kinds", ()) )
    weights = [int(k.get("weight", 1)) for k in kinds]
    chosen = random.choices(kinds, weights=weights, k=1)[0] if kinds else {"kind": "blind_dog", "name": "Слепой пёс", "power": 8}
    base_hp = int(cfg.get("hp", 30))
    dmg_mult = ruin_mutant_damage_mult(location)
    base_damage = int(chosen.get("power", 8))
    return {
        "kind": str(chosen.get("kind", "blind_dog")),
        "name": str(chosen.get("name", "Мутант")),
        "power": base_damage,
        "hp": max(1, int(round(base_hp))),
        "max_hp": max(1, int(round(base_hp))),
        "damage": max(1, int(round(base_damage * dmg_mult))),
    }
