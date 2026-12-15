# -*- coding: utf-8 -*-
"""Постоянный смоук: все reply-кнопки меню, inline-переходы, админ- и текстовые команды.

Запуск: python -m pytest tests/test_vk_kitchen.py -q
"""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.bot as bot
from app.storage import Storage

UID = 990001


class FakeMessenger:
    def __init__(self):
        self.sent: list[tuple[int, str]] = []

    async def send_message(self, chat_id, text, *, reply_markup=None, **kw):
        self.sent.append((int(chat_id), str(text or "")))
        return 1

    async def send_photo(self, chat_id, photo, *, caption=None, reply_markup=None, **kw):
        self.sent.append((int(chat_id), "📷 " + str(caption or "")))
        return 1


def _ev(text):
    return SimpleNamespace(kind="message", user_id=UID, peer_id=UID, text=text, payload=None, message_id=None, raw=None)


def _ev_cb(payload):
    return SimpleNamespace(kind="callback", user_id=UID, peer_id=UID, text="", payload=payload, message_id=None, raw=None)


@pytest.fixture()
def env():
    old_storage, old_admin = bot._storage, bot._ADMIN_IDS
    bot._storage = None
    tmp = Path(tempfile.mkdtemp())
    st = Storage(str(tmp / "t.db"), snapshot_path=str(tmp / "t.backup.json"))
    st.init_db()
    bot._storage = st
    st.create_character(UID, "Тестовый", "male")
    st.set_faction(UID, "Долг")
    st.change_money(UID, 100_000)
    bot._ADMIN_IDS = (UID,)
    m = FakeMessenger()
    yield st, m
    bot._storage, bot._ADMIN_IDS = old_storage, old_admin


def _run(coro):
    return asyncio.run(coro)


def _merged(sent) -> str:
    return " ".join(t for _, t in sent)


async def _click_texts(st, m, labels):
    for label in labels:
        m.sent.clear()
        await bot._handle_message(m, st, _ev(label))
        assert m.sent, f"кнопка '{label}' молчит"
        assert "Не понял" not in _merged(m.sent), f"кнопка '{label}' -> Не понял"


async def _click_cbs(st, m, flows):
    for payload in flows:
        m.sent.clear()
        await bot._handle_callback(m, st, _ev_cb(payload))
        assert m.sent, f"callback {payload} молчит"
        assert "Не понял" not in _merged(m.sent), f"callback {payload} -> Не понял"


def test_main_menu_moved_sections(env):
    """Барахолка и Задания убраны из главного меню, дуэль/арена/кооп — в «🪖 Рейдах»."""
    import json

    def labels(keyboard):
        data = json.loads(keyboard.get_keyboard())
        return [btn["action"]["label"] for row in data["buttons"] for btn in row]

    st, m = env
    main_labels = labels(bot._menu_keyboard())
    raid_labels = labels(bot._raid_menu_keyboard())

    for gone in ("🏦 Барахолка", "📋 Задания"):
        assert gone not in main_labels, main_labels
    for moved in ("⚔️ Дуэль", "⚔️ Арена", "👥 Кооп"):
        assert moved not in main_labels, main_labels
        assert moved in raid_labels, raid_labels
    assert "🪖 Рейды" in main_labels

    # Разделы не пропали: теми же кнопками (текстом) они по-прежнему открываются.
    async def run():
        for text in ("🏦 Барахолка", "📋 Задания", "⚔️ Дуэль", "⚔️ Арена", "👥 Кооп"):
            m.sent.clear()
            await bot._handle_message(m, st, _ev(text))
            assert m.sent, f"раздел '{text}' молчит"
            assert "Не понял" not in _merged(m.sent), f"раздел '{text}' -> Не понял"

    _run(run())


def test_menu_reply_buttons(env):
    st, m = env
    labels = [
        "📟 КПК", "🎒 Инвентарь", "📡 Статус", "🏕 Вылазка", "🛒 Торговец",
        "🏛 Группировка", "📋 Задания", "🪖 Рейды", "🏆 Рейтинг", "🏦 Барахолка",
        "🚚 Контрабанда", "🛰 События", "⚔️ Дуэль", "⚔️ Арена", "👥 Кооп",
        "📅 Ежедневка", "⭐ Пополнить", "🔔 Уведомления", "☠️ Смерти",
        "🔥 Как не сдохнуть", "ℹ️ Информация",
        "🛒 Купить", "💰 Продать", "🔧 Ремонт", "⚙️ Экипировка", "🛠 Техник", "🧑‍⚕️ Медик",
        "🏛 Обзор", "💰 Казна", "🎖 Звания", "📦 Склад", "🏗 Постройки",
        "🏛 Клановые задачи", "🤝 Союзы", "🚚 Гараж",
        "🧪 Создать лобби", "🔎 Открытые лобби", "🪖 Рейд на локацию",
        "⚠️ Война", "🔥 Захват точки", "🏰 Военное лобби", "☢ Атака Монолита",
    ]
    _run(_click_texts(st, m, labels))


def test_inline_flows(env):
    st, m = env
    flows = [
        "rating:menu", "rating:alltime:page:0", "rating:season:page:0",
        "rating:achievements", "rating:factions", "rating:seasoninfo",
        "daily:menu", "daily:claim", "notify:menu", "death:menu", "tutorial:page:1",
        "quest:menu", "quest:list", "eco:menu", "eco:exchange:list:all", "eco:market:list",
        "eco:smuggle:menu", "events:menu", "monolith:menu", "travel:open", "hunt:open",
        "sthunt:open", "stash:menu", "ref:info", "topup:menu", "topup:pack:1",
        "arena:move:up", "notify:toggle:emission", "eco:smuggle:status",
        "faction:tz:dep:500", "faction:tz:wd:500", "faction:tz:depall", "faction:tz:wdall",
    ]
    _run(_click_cbs(st, m, flows))


def test_admin_commands(env):
    st, m = env

    async def run():
        for line in [
            "give Тестовый 100",
            "top",
            "fixme Тестовый",
            "title Тестовый Хранитель Зоны",
            "titleoff Тестовый",
            "setseason 30.12.2026 12:00",
            "confirm_topup Тестовый",
            "setfaction Тестовый Свобода",
            "leader Долг Тестовый",
            "settravel Тестовый 60",
            "deleteplayer Тестовый",
        ]:
            m.sent.clear()
            await bot._handle_message(m, st, _ev(line))
            assert m.sent, f"команда '{line}' молчит"
            assert "Не понял" not in _merged(m.sent), f"команда '{line}' -> Не понял"
        st.create_character(UID, "Тестовый", "male")
        st.set_faction(UID, "Свобода")
        st.change_money(UID, 100_000)

    _run(run())


def test_text_commands(env):
    st, m = env

    async def run():
        for line in ["/menu", "/info", "/cancel", "/respawn", "pay Тестовый 50", "сбор Привет"]:
            m.sent.clear()
            await bot._handle_message(m, st, _ev(line))
            assert m.sent, f"команда '{line}' молчит"
            assert "Не понял" not in _merged(m.sent), f"команда '{line}' -> Не понял"
        st.create_character(UID + 1, "Соперник", "male")
        st.set_faction(UID + 1, "Свобода")
        m.sent.clear()
        await bot._handle_message(m, st, _ev(f"дуэль {UID + 1}"))
        assert m.sent and "Не понял" not in _merged(m.sent)

    _run(run())


def test_topup_paid_keeps_target(env):
    """Пакетный топ-ап в казну не должен превращаться в «на карман» (регрессия)."""
    import json

    st, m = env
    _run(_handle_cb(bot, m, st, "topup:paid:1:treasury"))
    raw = st.get_meta(f"{bot.TOPUP_ORDER_PREFIX}{UID}")
    assert raw, "заявка на пополнение не создана"
    payload = json.loads(str(raw))
    assert payload["target"] == "treasury", f"цель потеряна: {payload}"
    assert payload["ru_amount"] == 1500
    assert payload["label"] == "🎁 Жетон сталкера"


def test_gender_choice_saved(env):
    """Кнопки пола пишут только валидные male/female и продолжают регистрацию."""
    st, m = env
    new_uid = UID + 111
    st.create_character(new_uid, "Новенький", "unknown")
    _run(_handle_cb(bot, m, st, "reg:gender:female", uid=new_uid))
    char = st.get_character(new_uid, refresh_energy=False)
    assert char is not None and char.gender == "female"
    # Мусорный payload не пишем в БД.
    another_uid = UID + 222
    st.create_character(another_uid, "Второй", "unknown")
    _run(_handle_cb(bot, m, st, "reg:gender:blah", uid=another_uid))
    char2 = st.get_character(another_uid, refresh_energy=False)
    assert char2 is not None and char2.gender == "unknown"


def test_keyboard_button_types(env):
    """Inline-кнопки VK должны быть типа callback, иначе нажатие шлёт текст в чат (регрессия)."""
    import json

    from app.vk_platform import inline_keyboard, reply_keyboard

    inline_kb = json.loads(inline_keyboard([("Жми", "x:1"), ("Ещё", "x:2")]).get_keyboard())
    assert inline_kb["inline"] is True
    for row in inline_kb["buttons"]:
        for btn in row:
            assert btn["action"]["type"] == "callback", f"inline-кнопка не callback: {btn}"
            assert "payload" in btn["action"]

    reply_kb = json.loads(reply_keyboard(["Обычная"]).get_keyboard())
    assert reply_kb["inline"] is False
    assert reply_kb["buttons"][0][0]["action"]["type"] == "text"


def test_message_event_answered(env):
    """Нажатие inline-кнопки закрывается ответом messages.sendMessageEventAnswer."""
    calls = []

    class VkStub:
        def method(self, name, params):
            calls.append((name, params))

    class M:
        vk = VkStub()

        async def send_message(self, *a, **kw):
            return 1

        async def send_photo(self, *a, **kw):
            return 1

    m = M()
    ev = SimpleNamespace(
        kind="callback", user_id=77, peer_id=77, text="", payload="x:1",
        message_id=None, raw={"event_id": "event123", "user_id": 77, "peer_id": 77},
    )
    _run(bot._answer_message_event(m, ev))
    assert calls and calls[0][0] == "messages.sendMessageEventAnswer"
    assert calls[0][1]["event_id"] == "event123"
    assert calls[0][1]["user_id"] == 77
    # Без event_id в raw — тихий пропуск (не ломаем обработку).
    ev2 = SimpleNamespace(kind="callback", user_id=77, peer_id=77, text="", payload="x:1", message_id=None, raw={})
    _run(bot._answer_message_event(m, ev2))
    assert len(calls) == 1


def test_dead_player_auto_respawn(env):
    """Мёртвый игрок при любом сообщении получает экран смерти и респавнится."""
    st, m = env
    with st._connect() as conn:
        conn.execute("UPDATE characters SET health = 0 WHERE telegram_id = ?", (UID,))
    assert not bot._player_in_tactical_session(st, UID), "мёртвый игрок не должен быть «занят»"

    async def run():
        m.sent.clear()
        await bot._handle_message(m, st, _ev("профиль"))
        merged = _merged(m.sent)
        assert "☠️" in merged, merged[:120]
        char = st.get_character(UID, refresh_energy=False)
        assert char is not None and char.health > 0

    _run(run())


def test_cancel_works_during_fsm_input(env):
    """«/cancel» работает даже пока активен FSM-ввод (сумма пополнения)."""
    st, m = env
    from app.vk_platform import VkFSM

    async def run():
        await bot._handle_callback(m, st, _ev_cb("topup:custom"))
        state = await VkFSM(UID).get_state()
        assert state == "topup_custom"
        m.sent.clear()
        await bot._handle_message(m, st, _ev("/cancel"))
        assert "отменён" in _merged(m.sent)
        state = await VkFSM(UID).get_state()
        assert state is None

    _run(run())


async def _handle_cb(mod, m, st, payload, *, uid=UID):
    ev = SimpleNamespace(kind="callback", user_id=uid, peer_id=uid, text="", payload=payload, message_id=None, raw=None)
    await mod._handle_callback(m, st, ev)


def test_market_order_auto_confirm(env):
    """Callback market_order_new с полем amount (копейки) зачисляет RU и удаляет заявку."""
    import json

    st, m = env
    before = st.get_character(UID, refresh_energy=False).money
    st.set_meta(
        f"{bot.TOPUP_ORDER_PREFIX}{UID}",
        json.dumps({"label": "🎁 Жетон сталкера", "price_rub": 149, "ru_amount": 1500, "target": "pocket", "nickname": "Тестовый"}, ensure_ascii=False),
    )
    result = _run(bot.handle_market_order(m, st, {"user_id": UID, "id": 1, "amount": 14900}))
    assert result and "1500" in result
    after = st.get_character(UID, refresh_energy=False).money
    assert after == before + 1500
    assert st.get_meta(f"{bot.TOPUP_ORDER_PREFIX}{UID}") is None
    # Несовпадение цены: заявка остаётся, деньги не начисляются.
    st.set_meta(
        f"{bot.TOPUP_ORDER_PREFIX}{UID}",
        json.dumps({"label": "🎁 Жетон сталкера", "price_rub": 149, "ru_amount": 1500, "target": "pocket", "nickname": "Тестовый"}, ensure_ascii=False),
    )
    result2 = _run(bot.handle_market_order(m, st, {"user_id": UID, "id": 2, "amount": 999900}))
    assert result2 and "не совпала" in result2
    assert st.get_meta(f"{bot.TOPUP_ORDER_PREFIX}{UID}") is not None
    assert st.get_character(UID, refresh_energy=False).money == after


def test_pda_sections_respond(env):
    """Все разделы КПК отвечают (text = как в ТГ pda_keyboard)."""
    st, m = env
    labels = [
        "🧾 Профиль", "💬 Чаты", "✏️ Сменить ник", "🏆 Рейтинг", "📍 Локация",
        "👥 Игроки", "🤝 Обмен", "💎 Находки", "💎 Арты", "📊 Дроп", "☠️ Смерти",
        "📊 Статистика", "📅 Ежедневка", "🔔 Уведомления", "🔥 Как не сдохнуть",
        "ℹ️ Информация", "🔗 Реферальная система", "⬅️ В меню",
    ]
    _run(_click_texts(st, m, labels))
    _run(bot.VkFSM(UID).clear())
    # Инлайн-разделы тоже живы (старые сообщения).
    _run(_click_cbs(st, m, ["pda:stats", "pda:menu"]))


def test_pda_chats_links_like_tg(env):
    """«💬 Чаты» — как _build_pda_chats_text в ТГ: канал, общий чат, чат группировки."""
    st, m = env
    assert set(bot.FACTION_CHATS) == {"Нейтралы", "Бандиты", "Долг", "Свобода"}
    for link in list(bot.FACTION_CHATS.values()) + [bot.COMMON_CHAT]:
        assert link.startswith("https://vk.me/join/"), link
    m.group_id = -123456789  # страница сообщества = «канал обновлений»

    async def run():
        # Долг (как в env) — только свой чат группировки, плюс общий.
        m.sent.clear()
        await bot._pda_chats(m, st, _ev("💬 Чаты"))
        text = _merged(m.sent)
        assert "📟 КПК — связь" in text, text[:200]
        assert "📢 Канал обновлений бота:" in text and "https://vk.com/club123456789" in text, text[:200]
        assert "🌐 Общий чат Зоны:" in text and bot.COMMON_CHAT in text, text[:200]
        assert f"🛡️ Чат группировки «Долг»:" in text and bot.FACTION_CHATS["Долг"] in text, text[:200]
        assert bot.FACTION_CHATS["Свобода"] not in text, "чужой чат группировки не показываем"
        # Свобода.
        st.set_faction(UID, "Свобода")
        m.sent.clear()
        await bot._pda_chats(m, st, _ev("💬 Чаты"))
        assert bot.FACTION_CHATS["Свобода"] in _merged(m.sent), _merged(m.sent)[:200]
        # Монолит — закрытая группировка.
        st.set_faction(UID, "Монолит")
        m.sent.clear()
        await bot._pda_chats(m, st, _ev("💬 Чаты"))
        assert "закрытая группировка" in _merged(m.sent), _merged(m.sent)[:200]
        # Без группировки — подсказка.
        st.create_character(UID + 2, "Одиночка", "male")
        m.sent.clear()
        await bot._pda_chats(m, st, SimpleNamespace(user_id=UID + 2, peer_id=UID + 2))
        assert "появится после выбора группировки" in _merged(m.sent), _merged(m.sent)[:200]

    _run(run())


def test_pda_sbor_button(env):
    """Кнопка «📣 Сбор» (только командир) в reply-меню КПК отвечает, а не «Не понял»."""
    st, m = env
    # Не-лидер — вежливый отказ.
    _run(_click_texts(st, m, ["📣 Сбор"]))
    assert "только лидер" in _merged(m.sent), _merged(m.sent)[:160]
    # Лидер группировки — объявление бойцам.
    st.set_faction_leader("Долг", UID)

    async def run():
        m.sent.clear()
        await bot._handle_message(m, st, _ev("📣 Сбор"))
        merged = _merged(m.sent)
        assert "📣 Сбор" in merged and "Тестовый" in merged, merged[:200]
        assert "Не понял" not in merged, merged[:200]

    _run(run())


def test_pda_players_flow(env):
    """КПК → Игроки: список группировок и страница фракции с кнопками дуэли."""
    st, m = env
    st.create_character(UID + 1, "Соперник", "male")
    st.set_faction(UID + 1, "Долг")

    async def run():
        m.sent.clear()
        await bot._handle_callback(m, st, _ev_cb("pda:players"))
        merged = _merged(m.sent)
        assert "Игроки Зоны" in merged and "Долг" in merged, merged[:200]
        m.sent.clear()
        await bot._handle_callback(m, st, _ev_cb("players:f:Долг:0"))
        merged = _merged(m.sent)
        assert "Соперник" in merged and "Не понял" not in merged, merged[:200]

    _run(run())


def test_kpk_keyboard_has_all_sections(env):
    """Клавиатура КПК без дублей: нет «📟 КПК» (раздел уже открыт), «🗺 Карта»
    живёт в «Вылазке», «🏛 Клановые задачи» — в «Группировке»."""
    import json

    expected = (
        "🧾 Профиль", "💬 Чаты", "✏️ Сменить ник", "🏆 Рейтинг", "📍 Локация",
        "👥 Игроки", "🤝 Обмен", "💎 Находки", "💎 Арты", "📊 Дроп", "☠️ Смерти",
        "📊 Статистика", "📅 Ежедневка", "🔔 Уведомления", "🔥 Как не сдохнуть",
        "ℹ️ Информация", "🔗 Реферальная система", "⬅️ В меню",
    )
    kb = json.loads(bot._pda_keyboard().get_keyboard())
    assert kb["inline"] is False, "КПК-меню должно быть reply-клавиатурой (кнопки видны всегда)"
    labels = tuple(btn["action"]["label"] for row in kb["buttons"] for btn in row)
    assert labels == expected, f"Кнопки КПК не совпадают:\nVK: {labels}\nОжидалось: {expected}"
    for removed in ("📟 КПК", "🗺 Карта", "🏛 Клановые задачи"):
        assert removed not in labels, f"«{removed}» не должен дублироваться в КПК"
    # Командиру «📣 Сбор» встаёт после «ℹ️ Информация», перед рефералкой.
    st, m = env
    st.set_faction_leader("Долг", UID)
    kb2 = json.loads(bot._pda_keyboard_for(st, UID).get_keyboard())
    labels2 = tuple(btn["action"]["label"] for row in kb2["buttons"] for btn in row)
    pos = labels2.index("ℹ️ Информация")
    assert labels2[pos + 1] == "📣 Сбор"
    assert labels2[pos + 2] == "🔗 Реферальная система"
    assert labels2[-1] == "⬅️ В меню"


def test_sortie_and_rating_tg_labels(env):
    """«🏕 Вылазка» — сорти-меню как в ТГ; рейтинг — метки ratings_keyboard как в ТГ."""
    import json

    from app.vk_platform import keyboard_to_json

    st, m = env

    # Сорти-клавиатура — как sortie_keyboard в ТГ.
    kb = json.loads(keyboard_to_json(bot._sortie_keyboard()))
    labels = [b["action"]["label"] for row in kb["buttons"] for b in row]
    assert labels == [
        "⚔️ Война", "🗺 Переход", "⚔️ Арена", "🪖 Рейды",
        "📍 Локация", "🗺 Карта Зоны", "🏠 На базу", "⬅️ В меню",
    ], labels
    # Рейтинг — метки ratings_keyboard в ТГ + «📊 Моя статистика».
    kb = json.loads(keyboard_to_json(bot._rating_keyboard()))
    labels = [b["action"]["label"] for row in kb["buttons"] for b in row]
    for want in (
        "📊 Моя статистика", "🏆 Рейтинг за всё время", "📅 Рейтинг за сезон",
        "🏅 Рейтинг группировок", "🎖 Достижения и медали",
    ):
        assert want in labels, labels
    # «📊 Моя статистика» отвечает текстом статистики.
    _run(_click_cbs(st, m, ["rating:stats"]))
    assert "Статистика" in _merged(m.sent), _merged(m.sent)[:160]


def test_warehouse_deposit_any_item(env):
    """Склад: материалы и «прочая чушь» реально вносятся, ключ не подменяется."""
    st, m = env
    st.add_item(UID, "materials", 7)
    st.add_item(UID, "bread", 3)

    async def run():
        m.sent.clear()
        await bot._handle_callback(m, st, _ev_cb("faction:wh:dep:materials"))
        assert "Сколько" in _merged(m.sent), _merged(m.sent)[:200]
        m.sent.clear()
        await bot._handle_message(m, st, _ev("5"))
        assert "Стройматериалы" in _merged(m.sent), _merged(m.sent)[:200]
        warehouse = st.get_faction_warehouse("Долг")
        assert warehouse.get("materials") == 5, warehouse
        assert st.get_character(UID, refresh_energy=False).inventory.get("materials") == 2

        # Любой другой предмет (не из старого белого списка) тоже сдаётся.
        m.sent.clear()
        await bot._handle_callback(m, st, _ev_cb("faction:wh:dep:bread"))
        m.sent.clear()
        await bot._handle_message(m, st, _ev("3"))
        warehouse = st.get_faction_warehouse("Долг")
        assert warehouse.get("bread") == 3, warehouse
        assert warehouse.get("ammo_pack", 0) == 0, "предмет не должен превращаться в патроны"

    _run(run())


def test_contraband_destination_click_starts_run(env):
    """Клик по точке сдачи контрабанды запускает рейс, а не переоткрывает меню."""
    from app.game_logic import get_active_smuggling, list_smuggling_destinations

    st, m = env
    destinations = [d for d in list_smuggling_destinations(st, UID) if d != "Кордон"]
    assert destinations, "нет доступных точек сдачи"
    _run(_click_cbs(st, m, [f"eco:smuggle:to:{destinations[0]}"]))
    assert get_active_smuggling(st, UID) is not None, "рейс не начался — кнопка снова открыла меню"


def test_duel_weapon_damage_scales(env, monkeypatch):
    """Урон оружия в дуэли зависит от ствола: броня не должна обнулять разницу."""
    from types import SimpleNamespace

    import app.duel_grid as duel

    attacker = SimpleNamespace(equipment={"weapon": "Гаусс-пушка"})
    monkeypatch.setattr(duel, "weapon_shoot_range", lambda _weapon: 4)
    monkeypatch.setattr(duel, "weapon_damage", lambda _weapon: 50)
    assert duel._duel_damage(attacker) == 50, "топ-оружие должно бить сильнее ПМ"

    # Ближний бой по-прежнему считается от силы снаряги.
    monkeypatch.setattr(duel, "weapon_shoot_range", lambda _weapon: 0)
    monkeypatch.setattr(duel, "equipment_power", lambda _char: 10)
    melee = duel._duel_damage(attacker)
    assert 18 <= melee <= 22, melee


def test_duel_real_weapon_tiers_differ(env):
    """На реальных данных: топ-оружие в дуэли бьёт заметно сильнее ПМ."""
    import app.duel_grid as duel

    st, _m = env
    st.set_equipment_item(UID, "weapon", "ПМ")
    pm_player = st.get_character(UID, refresh_energy=False)
    pm_hits = [duel._duel_damage(pm_player) for _ in range(30)]
    st.set_equipment_item(UID, "weapon", "Гаусс-пушка")
    gauss_player = st.get_character(UID, refresh_energy=False)
    gauss_hits = [duel._duel_damage(gauss_player) for _ in range(30)]
    assert min(gauss_hits) > max(pm_hits), (min(gauss_hits), max(pm_hits))


def test_duel_turn_timeout_advances_stuck_turn(env):
    """Если соперник не отвечает, таймаут обязан передать ход, иначе дуэль висит."""
    from datetime import datetime, timedelta, timezone

    from app.duel_grid import (
        DuelGridSession,
        get_duel_session_by_player,
        process_duel_turn_timeouts,
        save_duel_session,
        start_duel_grid,
    )

    st, _m = env
    other = UID + 1
    st.create_character(other, "Соперник", "male")
    st.set_faction(other, "Долг")

    result, session = start_duel_grid(st, UID, other)
    assert result.ok and session is not None, result.text
    session.turn_deadline = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    save_duel_session(st, session)

    outcomes = process_duel_turn_timeouts(st)
    assert outcomes, "таймаут хода не обработан — дуэль останется висеть"
    fresh = get_duel_session_by_player(st, UID)
    assert fresh is not None
    assert fresh.turn_seq == 1, (fresh.turn_seq, fresh.active_index)
    assert fresh.active_player() == other
    # Таймер нового хода снова в будущем — следующий тик не пропустит ход сразу.
    assert fresh.turn_deadline != session.turn_deadline


def test_duel_broken_deadlines_do_not_hang_forever(env):
    """Сессия без валидных дат (старый формат) не должна вечно висеть в active_ids."""
    from app.duel_grid import (
        get_duel_session_by_player,
        process_duel_turn_timeouts,
        save_duel_session,
        start_duel_grid,
    )

    st, _m = env
    other = UID + 1
    st.create_character(other, "Соперник", "male")
    st.set_faction(other, "Долг")
    result, session = start_duel_grid(st, UID, other)
    assert result.ok and session is not None, result.text

    session.turn_deadline = None
    session.match_deadline = None
    save_duel_session(st, session)

    process_duel_turn_timeouts(st)
    fresh = get_duel_session_by_player(st, UID)
    assert fresh is not None and fresh.wave_mode, "битый таймер боя должен включать волну"

    process_duel_turn_timeouts(st)
    fresh = get_duel_session_by_player(st, UID)
    assert fresh is not None and fresh.turn_seq >= 1, "битый таймер хода должен пропускаться"


def test_duel_exit_forfeits_and_releases_player(env):
    """«⬅️ В меню» из дуэли не должен оставлять игрока заблокированным."""
    from app.duel_grid import get_duel_session_by_player, start_duel_grid
    from app.player_busy import player_busy_reason

    st, m = env
    other = UID + 1
    st.create_character(other, "Соперник", "male")
    st.set_faction(other, "Долг")

    result, session = start_duel_grid(st, UID, other)
    assert result.ok and session is not None, result.text

    async def run():
        m.sent.clear()
        await bot._handle_callback(m, st, _ev_cb("duel:exit"))

    _run(run())
    assert get_duel_session_by_player(st, UID) is None
    assert get_duel_session_by_player(st, other) is None
    assert player_busy_reason(st, UID, auto_recover=False) is None
    assert player_busy_reason(st, other, auto_recover=False) is None
    text = _merged(m.sent)
    assert "победил" in text or "проиграл" in text, text[:300]


def test_duel_open_resumes_active_fight(env):
    """«⚔️ Дуэль» во время боя возвращает в него, а не требует новый вызов."""
    from app.duel_grid import start_duel_grid

    st, m = env
    other = UID + 1
    st.create_character(other, "Соперник", "male")
    st.set_faction(other, "Долг")
    result, _session = start_duel_grid(st, UID, other)
    assert result.ok, result.text

    async def run():
        m.sent.clear()
        await bot._handle_message(m, st, _ev("⚔️ Дуэль"))

    _run(run())
    text = _merged(m.sent)
    assert "уже идёт дуэль" in text, text[:300]
    assert any(t.startswith("📷") for _, t in m.sent), m.sent


def test_zonemap_sends_photo(env):
    """Карта Зоны уходит картинкой (а не только подписью)."""
    st, m = env

    async def run():
        m.sent.clear()
        await bot._handle_callback(m, st, _ev_cb("locmap:zonemap"))
        assert any(text.startswith("📷") for _, text in m.sent), m.sent

    _run(run())


def test_travel_home_button(env):
    """«🏠 На базу» ведёт на домашнюю базу фракции, а не в общий список."""
    from app.game_logic import faction_home_base

    st, m = env
    home = faction_home_base("Долг")
    assert home == "Росток"
    st.set_location(UID, "Кордон")  # уводим с базы, иначе кнопка честно скажет «ты уже дома»

    async def run():
        m.sent.clear()
        await bot._handle_callback(m, st, _ev_cb("travel:home"))
        text = _merged(m.sent)
        assert home in text and "Выбери транспорт" in text, text[:200]
        # И текстовая кнопка-алиас работает.
        m.sent.clear()
        await bot._handle_message(m, st, _ev("🏠 На базу"))
        assert home in _merged(m.sent), _merged(m.sent)[:200]

    _run(run())


def test_vehicle_only_northern_routes():
    """Машины доступны, только если хотя бы один конец маршрута — север."""
    from types import SimpleNamespace

    from app.game_logic import (
        list_available_travel_modes,
        vehicle_restriction_text,
        vehicle_route_allowed,
    )

    assert vehicle_route_allowed("Припять", "Кордон")
    assert vehicle_route_allowed("Кордон", "Рыжий лес")
    assert vehicle_route_allowed("Радар", "Радар")
    assert not vehicle_route_allowed("Кордон", "Свалка")
    assert not vehicle_route_allowed("Бар", "Болото")
    assert "Припять" in vehicle_restriction_text()

    player = SimpleNamespace(
        truck_owned=True, truck_durability=100, diesel=10,
        niva_owned=True, niva_durability=100, gasoline=10,
        bicycle_owned=True,
    )
    north = {m for m, *_ in list_available_travel_modes(player, origin="Кордон", destination="Припять")}
    south = {m for m, *_ in list_available_travel_modes(player, origin="Кордон", destination="Свалка")}
    assert {"niva", "truck"} <= north, north
    assert "niva" not in south and "truck" not in south, south
    assert {"foot", "bicycle"} <= south, south


def test_info_text_full(env):
    """«ℹ️ Информация» — полная справка как в ТГ (команды, механики, маркет)."""
    text = bot._build_info_text()
    for part in (
        "/menu", "/info", "/season", "/respawn", "pay [ид|ник]",
        "Переходы", "Выброс", "Контрабанда", "Рейды", "Сезон рейтинга",
        "VK Market", "Реферал",
    ):
        assert part in text, f"в справке нет: {part}"
    # Реальный вывод через кнопку «ℹ️ Информация».
    st, m = env
    flows = ["ℹ️ Информация", "/info"]
    _run(_click_texts(st, m, flows))


def test_send_photo_no_text_fallback(env):
    """Текстового запасного пути больше нет: кадр без картинки не отправляется."""
    import app.vk_platform as platform

    assert not hasattr(platform.VkMessenger, "_photo_fallback")
    sent: list[tuple[int, str]] = []

    class M:
        async def send_message(self, chat_id, text, *, reply_markup=None, attachment=None, **kw):
            sent.append((int(chat_id), str(text or "")))
            return 7

        async def _upload_photo_attachment(self, data, peer_id):
            return None

        async def _upload_photo_document(self, data, peer_id):
            return None

    assert _run(platform.VkMessenger.send_photo(M(), 42, b"png-bytes", caption="подпись")) is None
    assert sent == []


def test_normalize_photo_downscales(env):
    """Пережатие картинки под VK: RGBA → RGB, огромные размеры — в лимит."""
    from io import BytesIO

    from PIL import Image

    from app.vk_platform import _normalize_photo

    img = Image.new("RGBA", (5000, 5000), (10, 20, 30, 255))
    buf = BytesIO()
    img.save(buf, format="PNG")
    out = _normalize_photo(buf.getvalue())
    assert out, "нормализация не дала результат"
    im2 = Image.open(BytesIO(out))
    assert max(im2.size) <= 4000, f"размер не уменьшен: {im2.size}"
    assert im2.mode == "RGB"


def test_players_unknown_payload_safe(env):
    """Мусорный players-payload не роняет диспетчер."""
    st, m = env
    _run(_click_cbs(st, m, ["players:f:НетТаких:999", "players:root"]))


def test_pg_pool_reuses_and_limits(monkeypatch):
    """Пул Postgres: переиспользует живые соединения, держит лимит, выбрасывает закрытые."""
    import app.db as db

    class FakeRaw:
        def __init__(self, n: int):
            self.n = n
            self.closed = False

        def cursor(self):
            return SimpleNamespace(execute=lambda *a, **k: None)

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            self.closed = True

    made: list[int] = []

    def fake_connect(url: str):
        made.append(1)
        return FakeRaw(len(made))

    monkeypatch.setattr(db, "_pg_connect_raw", fake_connect)
    url = "postgresql://fake"
    db._PG_POOL.clear()
    try:
        c1 = db._pg_pool_get(url)
        c2 = db._pg_pool_get(url)
        assert len(made) == 2
        db._pg_pool_put(url, c2)
        db._pg_pool_put(url, c1)
        c3 = db._pg_pool_get(url)
        assert c3 is c1, "пул не переиспользовал живое соединение"
        assert len(made) == 2, "при переиспользовании не должно быть новых connect"
        # DbConnection с pool_key после контекста возвращает соединение в пул.
        db._PG_POOL.clear()
        db._pg_pool_put(url, fake_connect(url))
        raw = db._pg_pool_get(url)
        conn = db.DbConnection(raw, "postgres", pool_key=url)
        with conn:
            pass
        stack = db._PG_POOL[url]
        assert len(stack) == 1 and stack[0][0] is raw, "соединение не вернулось в пул"
        # Лимит: лишние закрываются.
        db._PG_POOL.clear()
        for i in range(db._PG_POOL_MAX + 3):
            db._pg_pool_put(url, FakeRaw(i))
        assert len(db._PG_POOL[url]) == db._PG_POOL_MAX
        # Закрытое соединение из пула не отдаётся.
        db._PG_POOL.clear()
        dead = FakeRaw(1)
        dead.close()
        db._pg_pool_put(url, dead)
        fresh = db._pg_pool_get(url)
        assert fresh is not dead
    finally:
        db._PG_POOL.clear()


def test_handle_event_longpoll_arg_order(env):
    """handle_event(bot, event) — longpoll зовёт с мессенджером ПЕРВЫМ (был баг: порядок
    перепутан, каждое событие падало 'VkMessenger has no attribute kind')."""
    st, m = env
    _run(bot.handle_event(m, _ev("📟 КПК")))
    assert m.sent and "КПК сталкера" in _merged(m.sent), _merged(m.sent)[:160]
    m.sent.clear()
    _run(bot.handle_event(m, _ev_cb("pda:menu")))
    assert m.sent and "Не понял" not in _merged(m.sent), _merged(m.sent)[:160]


def test_profile_text_format(env):
    """Профиль: ник с медалями, ID STK-, фракция, звание (как в примере)."""
    st, m = env
    from app.player_medals import grant_medal, medals_nick_suffix

    grant_medal(st, UID, "season_gold")
    st.set_faction_rank(UID, "r6")
    text = bot._profile_text(st, st.get_character(UID, refresh_energy=False))
    assert text.startswith("Профиль сталкера Тестовый"), text
    assert "🥇" in text, "медали не попали в профиль: " + text
    assert f"ID: STK-{UID}" in text, text
    assert "Фракция: Долг" in text, text
    assert "Звание: Майор" in text, text

    # Через кнопку в меню тоже.
    m.sent.clear()
    _run(bot._handle_message(m, st, _ev("🧾 Профиль")))
    merged = _merged(m.sent)
    assert "ID: STK-" in merged and "Фракция: Долг" in merged, merged[:160]


def test_trader_menu_without_repair_and_equip(env):
    """«Ремонт» убран из меню торговца (он у Техника), «Экипировка» — в инвентаре."""

    class KbMessenger(FakeMessenger):
        def __init__(self):
            super().__init__()
            self.keyboards: list[str] = []

        async def send_message(self, chat_id, text, *, reply_markup=None, attachment=None, **kw):
            self.keyboards.append(str(getattr(reply_markup, "get_keyboard", lambda: reply_markup)()))
            return await super().send_message(chat_id, text, reply_markup=reply_markup, **kw)

    st, _m = env
    kb = KbMessenger()
    _run(bot._trader_menu(kb, st, _ev("Торговец")))
    board = kb.keyboards[0] if kb.keyboards else ""
    assert "Техник" in board and "Медик" in board, board
    assert "Ремонт" not in board, board
    assert "Экипировка" not in board, board
    # Ремонт остался доступен (через Техника).
    kb.sent.clear()
    _run(bot._handle_callback(kb, st, _ev_cb("trade:repair")))
    assert "чиним" in _merged(kb.sent).lower(), _merged(kb.sent)
    # Экипировка живёт в инвентаре: кнопка есть в клавиатуре инвентаря.
    kb.keyboards.clear()
    _run(bot._handle_message(kb, st, _ev("🎒 Инвентарь")))
    assert any("trade:equip" in board for board in kb.keyboards), kb.keyboards
    # И с экрана экипировки можно вернуться в инвентарь.
    kb.keyboards.clear()
    _run(bot._handle_callback(kb, st, _ev_cb("trade:equip")))
    assert any("inventory:root" in board for board in kb.keyboards), kb.keyboards


def test_admin_gameplay_commands(env):
    """Админ-команды: урон НПС по категориям, число НПС в заданиях, выброс."""
    from app.admin_gameplay import (
        CATEGORY_QUESTS,
        lab_damage_multiplier,
        npc_damage_multiplier,
        quest_npc_count,
    )

    st, m = env

    async def run():
        for line in ["уроннпс", "уроннпс задания 1.5", "уроннпс лаба2 0.5", "уроннпс сброс", "нпс", "нпс 3", "нпс сброс", "выброс 10", "выброс стоп"]:
            m.sent.clear()
            await bot._handle_message(m, st, _ev(line))
            assert m.sent, f"команда '{line}' молчит"
            assert "Не понял" not in _merged(m.sent), f"команда '{line}' -> Не понял"
        # Не-админ команд не видит.
        bot._ADMIN_IDS = ()
        m.sent.clear()
        handled = await bot._admin_command(m, st, _ev("уроннпс задания 2"), "уроннпс задания 2", "уроннпс задания 2")
        assert handled is False
        bot._ADMIN_IDS = (UID,)

    _run(run())
    assert npc_damage_multiplier(st, CATEGORY_QUESTS) == 1.0
    assert quest_npc_count(st) is None

    async def apply():
        await bot._handle_message(m, st, _ev("уроннпс задания 2"))
        await bot._handle_message(m, st, _ev("уроннпс лабы 0.5"))
        await bot._handle_message(m, st, _ev("нпс 4"))

    _run(apply())
    assert npc_damage_multiplier(st, CATEGORY_QUESTS) == 2.0
    assert lab_damage_multiplier(st, "limit1") == 0.5
    assert quest_npc_count(st) == 4


def test_quest_npc_count_override(env):
    """Настройка «нпс N» даёт ровно N НПС в вылазке (0 — без НПС)."""
    from app.game_logic import QUEST_CONTRACTS, QUESTS
    from app.quest_mission import _build_session

    st, _m = env
    template = QUEST_CONTRACTS["easy_dump"]
    plain = _build_session(template, QUESTS["easy"])
    forced = _build_session(template, QUESTS["easy"], npc_count_override=4)
    none = _build_session(template, QUESTS["easy"], npc_count_override=0)
    assert len(forced.npcs) == 4, len(forced.npcs)
    assert len(forced.npc_kinds) == len(forced.npcs) == len(forced.npc_weapons)
    assert len(forced.npc_hp) == len(forced.npcs) == len(forced.npc_max_hp)
    assert len(none.npcs) == 0
    assert len(plain.npcs) == len(plain.npc_kinds)


def test_death_log_written_on_any_respawn(env):
    """Журнал «☠️ Смерти» пишется на любом пути респавна (оффлайн-смерть тоже)."""
    from app.game_logic import (
        build_death_log_text,
        remember_death_cause,
        respawn_character,
    )

    st, m = env
    remember_death_cause(st, UID, "hunger")
    st.change_health(UID, -1000)
    assert st.get_character(UID, refresh_energy=False).health <= 0
    respawn_character(st, UID)
    journal = build_death_log_text(st, UID)
    assert "пуст" not in journal, journal
    assert "Тестовый" in journal, journal
    # Вторая смерть добавляет вторую запись, а не дублирует первую.
    remember_death_cause(st, UID, "emission")
    st.change_health(UID, -1000)
    respawn_character(st, UID)
    journal2 = build_death_log_text(st, UID)
    assert journal2.count("1. ") == 1 and journal2.count("2. ") == 1, journal2
    # И через кнопку меню журнал отдаётся.
    m.sent.clear()
    _run(bot._handle_message(m, st, _ev("☠️ Смерти")))
    assert "Журнал смертей" in _merged(m.sent), _merged(m.sent)[:200]


def test_travel_eta_message(env):
    """Во время перехода есть сообщение «сколько ещё ехать», оно правится, а не спамит."""
    from datetime import timedelta

    from app.game_logic import travel_to
    from app.storage import utc_now

    class EditMessenger(FakeMessenger):
        def __init__(self):
            super().__init__()
            self.edited: list[tuple[int, int, str]] = []
            self.deleted: list[tuple[int, int]] = []

        async def edit_message_text(self, text, chat_id, message_id, *, reply_markup=None, **kw):
            self.edited.append((int(chat_id), int(message_id), str(text or "")))
            return True

        async def delete_message(self, chat_id, message_id):
            self.deleted.append((int(chat_id), int(message_id)))
            return True

    st, _m = env
    m = EditMessenger()
    st.set_location(UID, "Свалка")
    result = travel_to(st, UID, "Кордон", transport_mode="foot")
    assert result.ok, result.text
    assert "В пути:" in result.text and "осталось ехать" in result.text, result.text
    _run(bot._travel_eta_tick(m, st))
    assert m.sent and "Осталось ехать" in m.sent[-1][1], m.sent
    assert st.get_meta(f"travel_eta_msg:{UID}"), "id сообщения-таймера не сохранён"
    sent_before = len(m.sent)
    assert _run(bot._travel_eta_tick(m, st)) == 1
    assert len(m.sent) == sent_before, "таймер отправил новое сообщение вместо правки"
    assert m.edited, "сообщение-таймер не обновилось"
    # Пришло время — таймер убирается, игроку уходит уведомление о прибытии.
    st.set_travel_arrives_at(UID, utc_now() - timedelta(seconds=1))
    assert _run(bot._process_travel_arrivals(m, st)) == 1
    assert st.get_meta(f"travel_eta_msg:{UID}") is None
    assert m.deleted and any("прибыл" in text for _, text in m.sent), m.sent[-1:]


def test_travel_timer_loop_updates_every_second(env):
    """Таймер перехода обновляется раз в секунду (а не раз в минуту)."""
    import asyncio

    from app.game_logic import travel_to

    class EditMessenger(FakeMessenger):
        def __init__(self):
            super().__init__()
            self.edited: list[tuple[int, int, str]] = []
            self.deleted: list[tuple[int, int]] = []

        async def edit_message_text(self, text, chat_id, message_id, *, reply_markup=None, **kw):
            self.edited.append((int(chat_id), int(message_id), str(text or "")))
            return True

        async def delete_message(self, chat_id, message_id):
            self.deleted.append((int(chat_id), int(message_id)))
            return True

    st, _m = env
    m = EditMessenger()
    st.set_location(UID, "Свалка")
    assert travel_to(st, UID, "Кордон", transport_mode="foot").ok
    assert bot.TRAVEL_TIMER_INTERVAL_SECONDS <= 1.0
    # Первое сообщение-таймер уже есть: дальше цикл должен именно править его.
    assert _run(bot._travel_eta_tick(m, st)) == 1
    m.edited.clear()

    async def run_loop():
        task = asyncio.create_task(bot._travel_timer_loop(m))
        await asyncio.sleep(2.5)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    _run(run_loop())
    assert len(m.edited) >= 2, f"таймер обновился всего {len(m.edited)} раз за 2,5 сек"
    # Секунды в тексте реально меняются (таймер живой, а не «замер»).
    assert len({text for _, _, text in m.edited}) >= 2, m.edited


def test_frame_replacement_deletes_previous(env):
    """Новый кадр активности удаляет предыдущий — старые кадры не копятся."""
    from app.ephemeral_messages import get_current_message, queue_size

    class FrameMessenger(FakeMessenger):
        def __init__(self):
            super().__init__()
            self.deleted: list[tuple[int, int]] = []
            self._next_id = 100

        async def send_photo(self, chat_id, photo, *, caption=None, reply_markup=None, **kw):
            self._next_id += 1
            self.sent.append((int(chat_id), "📷 " + str(caption or "")))
            return self._next_id

        async def delete_message(self, chat_id, message_id):
            self.deleted.append((int(chat_id), int(message_id)))
            return True

    st, _m = env
    m = FrameMessenger()
    _run(bot._send_frame(m, st, UID, b"png-1", caption="первый", kind="walk"))
    first = get_current_message(st, UID, "walk")
    assert first, "id кадра не запомнен"
    _run(bot._send_frame(m, st, UID, b"png-2", caption="второй", kind="walk"))
    second = get_current_message(st, UID, "walk")
    assert second and second != first
    assert (UID, first) in m.deleted, m.deleted
    assert queue_size(st) == 1, "в очереди на удаление должен остаться только последний кадр"


def test_ephemeral_queue_deletes_expired(env):
    """Очередь удаляет сообщения бота по истечении TTL."""
    import json

    from app import ephemeral_messages as em

    class M:
        def __init__(self):
            self.deleted: list[tuple[int, int]] = []

        async def delete_message(self, chat_id, message_id):
            self.deleted.append((int(chat_id), int(message_id)))
            return True

    st, _m = env
    em.schedule_message_deletion(st, UID, 501, ttl_seconds=3600, kind="notice")
    em.schedule_messages_deletion(st, [(UID, 502)], ttl_seconds=3600, kind="notice")
    assert em.queue_size(st) == 2
    m = M()
    assert _run(em.process_ephemeral_message_queue(m, st)) == 0
    assert m.deleted == []
    queue = json.loads(str(st.get_meta(em.EPHEMERAL_QUEUE_META)))
    queue[0]["delete_at"] = "2020-01-01T00:00:00+00:00"
    st.set_meta(em.EPHEMERAL_QUEUE_META, json.dumps(queue, ensure_ascii=False))
    assert _run(em.process_ephemeral_message_queue(m, st)) == 1
    assert m.deleted == [(UID, 501)], m.deleted
    assert em.queue_size(st) == 1