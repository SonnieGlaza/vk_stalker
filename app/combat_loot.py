"""Лут с мутантов и НПС на тактических полях."""

from __future__ import annotations

import random

from app.game_logic import ITEM_LABELS
from app.storage import Storage

# Мутанты роняют части тел / биоматериал — не человеческий хабар.
# Шансы уменьшены в 3 раза относительно таблицы частей (~94% → ~31%).
MUTANT_LOOT_TABLE: tuple[tuple[str, int, int], ...] = (
    ("mutant_tail", 7, 1),
    ("mutant_claw", 7, 1),
    ("mutant_fang", 6, 1),
    ("mutant_eye", 5, 1),
    ("mutant_hide", 4, 1),
    ("mutant_tendril", 3, 1),
)
# Шансы уменьшены в 3 раза относительно старых таблиц (~92% → ~30%).
NPC_LOOT_TABLE: tuple[tuple[str, int, int], ...] = (
    ("medkit", 7, 1),
    ("ammo_pack", 10, 1),
    ("diesel_can", 4, 1),
    ("gasoline_can", 3, 1),
    ("antirad", 3, 1),
    ("bread", 3, 1),
    ("part_barrel", 3, 1),
    ("part_receiver", 3, 1),
    ("part_trigger", 2, 1),
    ("part_stock", 2, 1),
    ("part_frame", 2, 1),
    ("part_plates", 2, 1),
    ("part_filter", 1, 1),
)


def _roll_from_table(table: tuple[tuple[str, int, int], ...], bonus_pct: float = 0.0) -> tuple[str, int] | None:
    roll = random.randint(1, 100)
    acc = 0.0
    mult = 1.0 + max(0.0, bonus_pct) / 100.0
    for item_key, chance, amount in table:
        acc += chance * mult
        if roll <= acc:
            return item_key, amount
    return None


def roll_mutant_loot(bonus_pct: float = 0.0) -> tuple[str, int] | None:
    return _roll_from_table(MUTANT_LOOT_TABLE, bonus_pct)


def roll_npc_loot(bonus_pct: float = 0.0) -> tuple[str, int] | None:
    return _roll_from_table(NPC_LOOT_TABLE, bonus_pct)


def grant_combat_loot(
    storage: Storage,
    telegram_id: int,
    *,
    npc: bool,
    monolith: bool = False,
) -> str | None:
    """Выдаёт лут убийце. Возвращает короткую строку для лога или None.

    monolith=True — «труп монолита»: дополнительно дневник и флешка.
    """
    notes: list[str] = []
    loot_bonus = 0.0
    try:
        from app.artifact_features import scaled_artifact_loot_bonus
        _player = storage.get_character(telegram_id, refresh_energy=False)
        if _player is not None:
            loot_bonus = scaled_artifact_loot_bonus(_player)
    except Exception:
        loot_bonus = 0.0
    drop = roll_npc_loot(loot_bonus) if npc else roll_mutant_loot(loot_bonus)
    if drop is not None:
        item_key, amount = drop
        if item_key == "diesel_can":
            storage.change_diesel(telegram_id, 5 * amount)
            notes.append("дизель +5")
        elif item_key == "gasoline_can":
            storage.change_gasoline(telegram_id, 5 * amount)
            notes.append("бензин +5")
        else:
            storage.add_item(telegram_id, item_key, amount)
            label = ITEM_LABELS.get(item_key, item_key)
            notes.append(f"{label} x{amount}")
    # Информация: обычный человеческий труп / схрон-носитель — дневник (~10%).
    # Труп монолита — дневник и флешка, каждый со своим 10%-роллом.
    if (npc or monolith) and random.random() * 100 < 10:
        storage.add_item(telegram_id, "intel_diary", 1)
        notes.append("Дневник x1")
    if monolith and random.random() * 100 < 10:
        storage.add_item(telegram_id, "intel_flash", 1)
        notes.append("Флешка x1")
    if not notes:
        return None
    return ", ".join(notes)
