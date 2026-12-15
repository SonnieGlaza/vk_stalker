# -*- coding: utf-8 -*-
from __future__ import annotations

import random
from unittest.mock import patch

import pytest

from app import ruins_config
from app.ruins_config import MUTANT_RUIN_LOOT_TABLE, roll_ruin_mutant_loot

WEAPON_ARMOR_AMMO_PREFIXES = ("weapon_", "armor_", "ammo_")


def _is_weapon_armor_ammo(key):
    return key.startswith(WEAPON_ARMOR_AMMO_PREFIXES)


def test_mutant_loot_table_has_no_weapons_armor_ammo():
    keys = [key for key, _chance, _qty in MUTANT_RUIN_LOOT_TABLE]
    assert keys, "таблица лута мутантов не должна быть пустой"
    bad = [k for k in keys if _is_weapon_armor_ammo(k)]
    assert not bad, f"с мутантов не должно падать оружие/броня/патроны: {bad}"


@pytest.mark.parametrize("seed", range(20))
def test_roll_ruin_mutant_loot_never_returns_gear(seed):
    random.seed(seed)
    for _ in range(50):
        loot = roll_ruin_mutant_loot("ruins")
        assert loot, "лут с мутанта не может быть пустым (есть фолбэк)"
        for key, qty in loot:
            assert qty >= 1
            assert not _is_weapon_armor_ammo(key), f"выпало запрещённое: {key}"


def test_roll_ruin_mutant_loot_fallback():
    with patch.object(ruins_config.random, "random", return_value=0.999999):
        loot = roll_ruin_mutant_loot("ruins")
    assert loot == [("mutant_tail", 1)]


def test_player_busy_reason_medkit_skips_combat_modes():
    from app.player_busy import player_busy_reason

    class FakePlayer:
        health = 50
        active_contract_json = ''
        travel_destination = None
        travel_arrives_at = None

    class FakeStorage:
        def get_character(self, telegram_id, refresh_energy=False):
            return FakePlayer()

    storage = FakeStorage()
    with patch("app.duel_grid.get_duel_session_by_player", return_value=object()):
        assert player_busy_reason(storage, 1) is not None
        assert player_busy_reason(storage, 1, skip="medkit") is None


def test_encyclopedia_text_sections_nonempty():
    from app.encyclopedia import encyclopedia_text

    for section in ("weapons", "armor", "artifacts"):
        text = encyclopedia_text(section)
        assert text.strip(), f"раздел {section} пуст"


def test_encyclopedia_menu_rows_structure():
    from app.encyclopedia import encyclopedia_menu_rows

    rows = encyclopedia_menu_rows()
    assert rows, "меню справочника не должно быть пустым"
    for row in rows:
        assert isinstance(row, list)
        for pair in row:
            assert len(pair) == 2
            assert all(isinstance(x, str) and x for x in pair)
