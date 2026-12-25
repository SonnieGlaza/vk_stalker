# -*- coding: utf-8 -*-
"""Регрессионные тесты: продажа копии из инвентаря, блок брони в лабе и схроне."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import game_logic as gl
from app import lab_mission as lm
from app import stash_hunt as sh
from app.storage import Storage


def _new_storage() -> Storage:
    tmp = tempfile.mkdtemp()
    storage = Storage(str(Path(tmp) / "test.db"), snapshot_path=str(Path(tmp) / "test.json"))
    storage.init_db()
    storage.create_character(5001, "Regression", "male")
    storage.set_faction(5001, "Долг")
    return storage


def test_sell_item_prefers_inventory_copy_over_equipped_weapon() -> None:
    storage = _new_storage()
    storage.set_equipment_item(5001, "weapon", "ПМ")
    storage.add_item(5001, "weapon_pm", 1)
    money_before = storage.get_character(5001, refresh_energy=False).money

    result = gl.sell_item(storage, 5001, "weapon_pm")

    player = storage.get_character(5001, refresh_energy=False)
    assert result.ok, result.text
    assert player.equipment.get("weapon") == "ПМ"
    assert int(player.inventory.get("weapon_pm", 0)) == 0
    assert player.money == money_before + int(gl.SHOP_ITEMS["weapon_pm"]["sell_price"])

    result2 = gl.sell_item(storage, 5001, "weapon_pm")
    player2 = storage.get_character(5001, refresh_energy=False)
    assert result2.ok, result2.text
    assert player2.equipment.get("weapon") == "Нож"


def test_sell_item_prefers_inventory_copy_over_equipped_armor() -> None:
    storage = _new_storage()
    storage.set_equipment_item(5001, "armor", "Кожаная куртка")
    storage.add_item(5001, "armor_leather", 1)
    money_before = storage.get_character(5001, refresh_energy=False).money

    result = gl.sell_item(storage, 5001, "armor_leather")

    player = storage.get_character(5001, refresh_energy=False)
    assert result.ok, result.text
    assert player.equipment.get("armor") == "Кожаная куртка"
    assert int(player.inventory.get("armor_leather", 0)) == 0
    assert player.money == money_before + int(gl.SHOP_ITEMS["armor_leather"]["sell_price"])

    result2 = gl.sell_item(storage, 5001, "armor_leather")
    player2 = storage.get_character(5001, refresh_energy=False)
    assert result2.ok, result2.text
    assert player2.equipment.get("armor") == "Куртка новичка"


def test_lab_blocked_attack_deals_zero_damage() -> None:
    storage = _new_storage()
    character = storage.get_character(5001, refresh_energy=False)
    session = lm.LabSession(
        session_id="s1",
        telegram_id=5001,
        positions={"5001": [5, 5]},
        hp={"5001": 80},
    )
    session.player_facing = "down"
    session.enemies = [[5, 4]]
    session.enemy_types = ["npc"]
    session.enemy_kinds = ["bandit"]
    session.enemy_weapons = ["ПМ"]
    session.enemy_damage_mults = [1.0]
    session.enemy_params = [{}]

    with patch.object(lm, "apply_incoming_damage", return_value=0):
        mg, _side = lm._mutant_attack_damage(
            session, character, kind="blind_dog", pos=(5, 5), mult=1.0
        )
        assert mg == 0

        melee_msg = lm._npc_melee_attack(session, character, kind="bandit", weapon="ПМ", mult=1.0)
        assert "броня сбила удар" in melee_msg
        assert session.hp["5001"] == 80

        with patch.object(lm.random, "random", return_value=0.0):
            notes = lm._npc_shots(storage, session)
        assert notes and "броня сбила удар" in notes[0]
        assert session.hp["5001"] == 80

        mutant_msg = lm._mutant_attack(storage, session, character, kind="blind_dog", pos=(5, 5), mult=1.0)
        assert "броня сбила удар" in mutant_msg
        assert session.hp["5001"] == 80


def test_stash_counterattack_uses_armor() -> None:
    storage = _new_storage()
    session = sh.StashSession(
        location="ruins",
        player=(3, 3),
        stashes=[(7, 7)],
        collected=[],
        moves=0,
        steps=0,
        rad_gained=0,
        combat={"key": "5,5", "name": "Слепой пёс", "hp": 100, "damage": 8},
        mutant_data={"5,5": {"hp": 100}},
        mutants=[(5, 5)],
    )
    sh.save_stash_session(storage, 5001, session)
    hp_before = storage.get_character(5001, refresh_energy=False).health

    with patch.object(sh, "apply_incoming_damage", return_value=0):
        result = sh.stash_combat_action(storage, 5001, "strong")

    assert result.ok
    assert "броня сбила удар" in result.text
    assert storage.get_character(5001, refresh_energy=False).health == hp_before
