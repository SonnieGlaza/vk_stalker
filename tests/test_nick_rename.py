# -*- coding: utf-8 -*-
from __future__ import annotations

from types import SimpleNamespace

from app.game_logic import NICK_RENAME_COST, change_nickname
from app.player_busy import player_busy_reason
from app.storage import NicknameTakenError


class FakeStorage:
    def __init__(self, *, money=50000, nickname="OldNick", taken=()):
        self.player = SimpleNamespace(nickname=nickname, money=money, telegram_id=1)
        self._taken = {n.casefold() for n in taken}
        self.nick = nickname
        self.money = money
        self.meta = {}
        self.updates = []

    def get_character(self, tid, refresh_energy=False):
        return SimpleNamespace(nickname=self.nick, money=self.money, telegram_id=tid)

    def is_nickname_taken(self, nickname, exclude_telegram_id=None):
        return nickname.strip().casefold() in self._taken

    def change_money(self, tid, delta, *, skip_debt_collect=False):
        if self.money + delta < 0:
            return False
        self.money += delta
        return True

    def update_nickname(self, tid, nickname):
        if self.is_nickname_taken(nickname, exclude_telegram_id=tid):
            raise NicknameTakenError(nickname)
        self.nick = nickname
        return nickname

    def get_meta(self, key):
        return self.meta.get(key)

    def set_meta(self, key, value):
        self.meta[key] = value


def test_first_rename_is_free():
    st = FakeStorage(money=100)
    res = change_nickname(st, 1, "NewNick")
    assert res.ok
    assert st.nick == "NewNick"
    assert st.money == 100


def test_second_rename_costs_only_coins_after_first():
    st = FakeStorage(money=100)
    assert change_nickname(st, 1, "First").ok
    assert st.money == 100
    st2 = FakeStorage(money=NICK_RENAME_COST)
    st2.meta["nick_rename_used:1"] = "1"
    res = change_nickname(st2, 1, "Second")
    assert res.ok
    assert st2.money == 0


def test_rename_without_money_after_using_free():
    st = FakeStorage(money=50)
    st.meta["nick_rename_used:1"] = "1"
    res = change_nickname(st, 1, "Paid")
    assert not res.ok
    assert "30000" in res.text
    assert st.nick == "OldNick"


def test_rename_rejects_taken_and_same_and_bad():
    st = FakeStorage(taken={"busy"})
    assert not change_nickname(st, 1, "busy").ok
    assert not change_nickname(st, 1, "OldNick").ok
    assert not change_nickname(st, 1, "x").ok  # слишком короткий
    assert st.nick == "OldNick"

# ---------------------------------------------------------------------------
# Интеграционный smoke VK-бота: кнопка «✏️ Сменить ник» → FSM → смена.
# ---------------------------------------------------------------------------
import asyncio
import tempfile
from pathlib import Path as _PathP

import pytest

from app import bot
from app.storage import Storage

_UID = 990101


class _FakeMessenger:
    def __init__(self):
        self.sent: list[tuple[int, str]] = []

    async def send_message(self, chat_id, text, *, reply_markup=None, **kw):
        self.sent.append((int(chat_id), str(text or "")))
        return 1

    async def send_photo(self, chat_id, photo, *, caption=None, reply_markup=None, **kw):
        self.sent.append((int(chat_id), "📷 " + str(caption or "")))
        return 1


def _ev(text, uid=_UID):
    return SimpleNamespace(kind="message", user_id=uid, peer_id=uid, text=text, payload=None, message_id=None, raw=None)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def vk_env():
    old_storage, old_admin = bot._storage, bot._ADMIN_IDS
    bot._storage = None
    tmp = _PathP(tempfile.mkdtemp())
    st = Storage(str(tmp / "n.db"), snapshot_path=str(tmp / "n.backup.json"))
    st.init_db()
    bot._storage = st
    st.create_character(_UID, "OldNick", "male")
    st.set_faction(_UID, "Долг")
    st.change_money(_UID, 100_000)
    m = _FakeMessenger()
    yield st, m
    bot._storage, bot._ADMIN_IDS = old_storage, old_admin


def test_vk_rename_button_then_input(vk_env):
    st, m = vk_env

    async def run():
        m.sent.clear()
        await bot._handle_message(m, st, _ev("✏️ Сменить ник"))
        assert any("бесплатно" in t.lower() for _, t in m.sent), m.sent
        # вводим новый ник
        m.sent.clear()
        await bot._handle_message(m, st, _ev("FreshNick"))
        assert st.get_character(_UID, refresh_energy=False).nickname == "FreshNick"
        assert any("FreshNick" in t for _, t in m.sent), m.sent

    _run(run())


def test_vk_rename_second_time_charges(vk_env):
    st, m = vk_env
    import app.game_logic as gl

    async def run():
        # отметим, что бесплатная смена уже использована
        st.set_meta(f"nick_rename_used:{_UID}", "1")
        before = st.get_character(_UID, refresh_energy=False).money
        await bot._handle_message(m, st, _ev("✏️ Сменить ник"))
        assert any(str(gl.NICK_RENAME_COST) in t for _, t in m.sent), m.sent
        m.sent.clear()
        await bot._handle_message(m, st, _ev("SecondNick"))
        ch = st.get_character(_UID, refresh_energy=False)
        assert ch.nickname == "SecondNick"
        assert ch.money == before - gl.NICK_RENAME_COST

    _run(run())

