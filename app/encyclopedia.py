"""Справочник (энциклопедия) Зоны: оружие, броня, артефакты."""
from __future__ import annotations

ENCYCLOPEDIA_SECTIONS: tuple[tuple[str, str], ...] = (
    ("weapons", "🔫 Оружие"),
    ("armor", "🦺 Броня"),
    ("artifacts", "💎 Артефакты"),
)

def encyclopedia_menu_rows() -> list[list[tuple[str, str]]]:
    rows: list[list[tuple[str, str]]] = []
    for key, label in ENCYCLOPEDIA_SECTIONS:
        rows.append([(label, f"encyclopedia:{key}")])
    rows.append([("⬅️ Назад", "pda:menu")])
    return rows


def encyclopedia_weapons_text() -> str:
    from app.game_logic import WEAPON_CATALOG, WEAPON_RATING_BY_NAME, SEASON_REWARD_WEAPONS
    from app.tactical_combat import weapon_shoot_range

    entries: list[tuple[int, int, str, int, int]] = []
    seen: set[str] = set()
    for key, item in WEAPON_CATALOG.items():
        name = str(item.get("name") or key)
        if name in seen:
            continue
        seen.add(name)
        rating = int(WEAPON_RATING_BY_NAME.get(name, 0))
        buy = int(item.get("buy_price", 0))
        sell = int(item.get("sell_price", 0))
        entries.append((rating, buy, name, buy, sell))
    for key, item in SEASON_REWARD_WEAPONS.items():
        name = str(item.get("name") or key)
        if name in seen:
            continue
        seen.add(name)
        rating = int(WEAPON_RATING_BY_NAME.get(name, 0))
        sell = int(item.get("sell_price", 0))
        entries.append((rating, 0, name, 0, sell))
    entries.sort(key=lambda e: (e[0], e[1]))
    lines = ["🔫 Оружие — от слабого к сильному (сила учитывается в боевой мощи; дальность — в клетках):"]
    for rating, _order, name, buy, sell in entries:
        price = f"куп. {buy} RU" if buy > 0 else "сезонная награда"
        rng = int(weapon_shoot_range(name))
        dist = "ближний бой" if rng <= 0 else f"дальность {rng} кл."
        lines.append(f"• {name} — сила {rating}, {dist}, {price}, продажа {sell} RU")
    return "\n".join(lines)



def encyclopedia_armor_text() -> str:
    from app.game_logic import (
        ARMOR_CATALOG, ARMOR_RATING_BY_NAME, ARMOR_BLOCK_CHANCE_BY_NAME,
        ARMOR_MITIGATION_BY_NAME, SEASON_REWARD_ARMOR,
        armor_base_artifact_slots, armor_gear_tier,
    )
    combined = dict(ARMOR_CATALOG)
    combined.update(SEASON_REWARD_ARMOR)
    entries = []
    seen: set[str] = set()
    for key, item in combined.items():
        name = str(item.get("name") or key)
        if name in seen:
            continue
        seen.add(name)
        rating = int(ARMOR_RATING_BY_NAME.get(name, 0))
        block = int(ARMOR_BLOCK_CHANCE_BY_NAME.get(name, 0))
        mitig = int(ARMOR_MITIGATION_BY_NAME.get(name, 0))
        slots = int(armor_base_artifact_slots(name))
        tier = int(armor_gear_tier(name))
        buy = int(item.get("buy_price", 0))
        sell = int(item.get("sell_price", 0))
        entries.append((rating, buy, name, block, mitig, slots, tier, buy, sell))
    entries.sort(key=lambda e: (e[0], e[1]))
    lines = ["🦺 Броня — от слабой к сильной (рейтинг даёт гашение урона и шанс блока):"]
    for rating, _order, name, block, mitig, slots, tier, buy, sell in entries:
        price = f"куп. {buy} RU" if buy > 0 else "сезонная награда"
        lines.append(
            f"• {name} — рейтинг {rating}, блок {block}%, −{mitig} HP к урону, "
            f"слотов под арты: {slots} (тир {tier}), {price}"
        )
    return "\n".join(lines)



def encyclopedia_artifacts_text() -> str:
    from app.game_logic import (
        ARTIFACT_EQUIP_BONUSES, ARTIFACT_INVENTORY_TO_NAME,
        ARTIFACT_JUNK_KEYS, ARTIFACT_RAD_CLEANSE_NAMES,
        ARTIFACT_ENERGY_REGEN_NAMES,
    )
    lines = ["💎 Артефакты — надеваются в слоты брони и дают пассивные бонусы:"]
    seen = set()
    for key, name in ARTIFACT_INVENTORY_TO_NAME.items():
        if key in ARTIFACT_JUNK_KEYS or name in seen:
            continue
        seen.add(name)
        bonus = ARTIFACT_EQUIP_BONUSES.get(name) or {}
        parts = []
        pw = int(bonus.get("power", 0))
        hp = int(bonus.get("hp", 0))
        loot = int(bonus.get("loot_chance", 0))
        income = int(bonus.get("income", 0))
        if pw: parts.append(f"сила +{pw}")
        if hp: parts.append(f"HP +{hp}")
        if loot: parts.append(f"шанс находки +{loot}%")
        if income: parts.append(f"пассивный доход +{income}")
        if name in ARTIFACT_RAD_CLEANSE_NAMES: parts.append("очистка радиации")
        if name in ARTIFACT_ENERGY_REGEN_NAMES: parts.append("восстановление энергии")
        desc = ", ".join(parts) if parts else "без бонусов"
        lines.append(f"• {name} — {desc}")
    if ARTIFACT_JUNK_KEYS:
        junk = ", ".join(ARTIFACT_INVENTORY_TO_NAME.get(k, k) for k in ARTIFACT_JUNK_KEYS)
        lines.append(f"Мусорные арты (без бонусов, продаются): {junk}.")
    return "\n".join(lines)

def encyclopedia_text(section: str) -> str:
    if section == "weapons":
        return encyclopedia_weapons_text()
    if section == "armor":
        return encyclopedia_armor_text()
    if section == "artifacts":
        return encyclopedia_artifacts_text()
    return "Раздел справочника не найден."
