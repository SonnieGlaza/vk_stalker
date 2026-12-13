"""Поручения торговцев: простое «принеси N штук предмета X» с наградой деньгами и репутацией.

Не путать с контрактами (app.game_logic.QUEST_CONTRACTS): там поездка на локацию и миссия.
Здесь торговец просит принести предмет, который уже можно добыть в Зоне."""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.storage import Storage

ERRAND_ACTIVE_PREFIX = "vendor_errand_active:"
ERRAND_CD_PREFIX = "vendor_errand_cd:"
ERRAND_COOLDOWN_HOURS = 24
# Пул предметов-запросов по торговцам: (item_key, weight, base_need).
ERRAND_POOLS: dict[str, tuple[tuple[str, int, int], ...]] = {
    "barkeep": (
        ("water_bottle", 20, 3),
        ("bread", 20, 2),
        ("sausage", 15, 2),
        ("vodka", 15, 2),
        ("stew", 10, 2),
        ("mineral_water", 10, 3),
        ("energy_drink", 10, 2),
        ("artifact_junk_bolt", 12, 4),
        ("artifact_junk_slime", 10, 3),
        ("mutant_tail", 8, 2),
        ("mutant_hide", 6, 1),
    ),
    "medic": (
        ("medkit", 25, 2),
        ("antirad", 18, 2),
        ("medkit_army", 15, 1),
        ("mutant_eye", 10, 2),
        ("mutant_tendril", 8, 1),
        ("medkit_science", 6, 1),
        ("antibiotic", 4, 1),
    ),
    "tech": (
        ("materials", 22, 4),
        ("artifact_junk_battery", 16, 3),
        ("artifact_junk_flash", 14, 2),
        ("artifact_junk_stone", 12, 2),
        ("artifact_junk_splinter", 12, 3),
        ("mutant_claw", 10, 2),
        ("mutant_fang", 8, 1),
    ),
}

ERRAND_ITEM_VALUE: dict[str, int] = {
    "water_bottle": 40, "bread": 50, "sausage": 90, "vodka": 80, "stew": 140,
    "mineral_water": 60, "energy_drink": 120,
    "medkit": 120, "antirad": 150, "medkit_army": 260, "medkit_science": 600, "antibiotic": 900,
    "materials": 45,
    "artifact_junk_bolt": 30, "artifact_junk_slime": 40, "artifact_junk_battery": 60,
    "artifact_junk_flash": 55, "artifact_junk_stone": 70, "artifact_junk_splinter": 65,
    "mutant_tail": 90, "mutant_hide": 160, "mutant_eye": 130, "mutant_tendril": 220,
    "mutant_claw": 110, "mutant_fang": 200,
}

def _active_key(telegram_id: int) -> str:
    return f"{ERRAND_ACTIVE_PREFIX}{int(telegram_id)}"


def _cd_key(vendor: str, telegram_id: int) -> str:
    return f"{ERRAND_CD_PREFIX}{vendor}:{int(telegram_id)}"


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def get_active_errand(storage: Storage, telegram_id: int) -> dict | None:
    raw = storage.get_meta(_active_key(telegram_id))
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or not data.get("vendor"):
        return None
    return data


def _save_active(storage: Storage, telegram_id: int, data: dict | None) -> None:
    if data is None:
        storage.set_meta(_active_key(telegram_id), "")
        return
    storage.set_meta(_active_key(telegram_id), json.dumps(data, ensure_ascii=False))


def errand_cooldown_ready_at(storage: Storage, telegram_id: int, vendor: str) -> datetime | None:
    ready = _parse_iso(storage.get_meta(_cd_key(vendor, telegram_id)))
    if ready is None:
        return None
    now = datetime.now(timezone.utc)
    if ready > now:
        return ready
    return None

def _item_label(item_key: str) -> str:
    from app.game_logic import ITEM_LABELS
    return ITEM_LABELS.get(item_key, item_key)


def _weighted_pick(pool: tuple[tuple[str, int, int], ...], tier: int, rng: random.Random):
    "Чем выше тир репутации торговца, тем больше вес дорогих предметов (индекс в пуле ближе к концу)."
    weighted: list[tuple[str, int, int, float]] = []
    n = len(pool)
    for idx, (key, weight, need) in enumerate(pool):
        # premium-бонус: предметы в конце пула (дороже) получают вес с ростом тира.
        premium = idx / max(1, n - 1)
        w = float(weight) * (1.0 + premium * 0.35 * max(0, int(tier) - 1))
        weighted.append((key, weight, need, w))
    total = sum(w for *_, w in weighted)
    roll = rng.uniform(0, total)
    acc = 0.0
    for key, weight, need, w in weighted:
        acc += w
        if roll <= acc:
            return key, need
    key, weight, need, w = weighted[-1]
    return key, need


def _reward_for(item_key: str, need: int, tier: int) -> tuple[int, int, int | None]:
    "Вернуть (деньги, репутация, бонусный предмет или None)."
    base_value = int(ERRAND_ITEM_VALUE.get(item_key, 50))
    value = base_value * max(1, int(need))
    # деньга: "1.3x стоимости при тире 1, до "2.2x на высоком тире.
    mult = 1.3 + 0.22 * (max(1, int(tier)) - 1)
    money = int(round(value * mult))
    money = max(50, (money // 5) * 5)
    rep = 5 + 4 * (max(1, int(tier)) - 1)
    bonus = None
    # на тире 4+ иногда дают бонусный предмет.
    if int(tier) >= 4:
        bonus = random.choice(["medkit_army", "antirad", "artifact_junk_battery"])
    elif int(tier) >= 2 and random.random() < 0.3:
        bonus = random.choice(["medkit", "water_bottle", "materials"])
    return money, rep, bonus

def _vendor_title(vendor: str) -> str:
    from app.vendors import VENDOR_TITLES
    return VENDOR_TITLES.get(vendor, vendor)


def build_errand(storage: Storage, telegram_id: int, vendor: str) -> dict:
    from app.vendors import get_vendor_tier
    tier = get_vendor_tier(storage, telegram_id, vendor)
    pool = ERRAND_POOLS.get(vendor) or ERRAND_POOLS["barkeep"]
    rng = random.Random()
    item_key, base_need = _weighted_pick(pool, tier, rng)
    # разброс количества: базовое +-1, но не меньше 1.
    need = max(1, int(base_need) + rng.randint(-1, 1))
    money, rep, bonus = _reward_for(item_key, need, tier)
    return {
        "vendor": vendor,
        "item_key": item_key,
        "need": int(need),
        "reward_money": int(money),
        "reward_rep": int(rep),
        "bonus_item": bonus,
        "taken_at": datetime.now(timezone.utc).isoformat(),
    }


def errand_summary(data: dict) -> str:
    "Короткое описание поручения одной строкой."
    label = _item_label(str(data.get("item_key")))
    need = int(data.get("need") or 1)
    money = int(data.get("reward_money") or 0)
    rep = int(data.get("reward_rep") or 0)
    bonus = data.get("bonus_item")
    tail = f" + {_item_label(str(bonus))}" if bonus else ""
    return f"Принеси {label} ×{need}. Награда: {money} RU, +{rep} авторитета{tail}."


def errand_status_text(storage: Storage, telegram_id: int) -> str:
    "Строка статуса для меню торговца: активное поручение или откат КД."
    active = get_active_errand(storage, telegram_id)
    if active:
        return f"📋 Поручение: {errand_summary(active)}"
    return ""


def take_errand(storage: Storage, telegram_id: int, vendor: str) -> ActionResult:
    from app.game_logic import ActionResult
    from app.vendors import VENDOR_KEYS
    if vendor not in VENDOR_KEYS:
        return ActionResult(False, "Неизвестный торговец.")
    player = storage.get_character(telegram_id, refresh_energy=False)
    if player is None:
        return ActionResult(False, "Сначала создай персонажа через /start.")
    active = get_active_errand(storage, telegram_id)
    if active:
        if str(active.get("vendor")) == vendor:
            return ActionResult(False, "У этого торговца у тебя уже есть поручение. Сначала сдай или откажись.")
        return ActionResult(False, "У тебя уже есть активное поручение у другого торговца. Сначала закрой его.")
    ready = errand_cooldown_ready_at(storage, telegram_id, vendor)
    if ready is not None:
        now = datetime.now(timezone.utc)
        left = max(1, int((ready - now).total_seconds()))
        hrs = left // 3600
        mins = (left % 3600) // 60
        return ActionResult(False, f"Этот торговец выдаст новое поручение через {hrs} ч {mins} мин.")
    data = build_errand(storage, telegram_id, vendor)
    _save_active(storage, telegram_id, data)
    return ActionResult(True, f"📋 {_vendor_title(vendor)} поручает: {errand_summary(data)}")

def _owned_count(player, item_key: str) -> int:
    inv = getattr(player, "inventory", None) or {}
    try:
        return int(inv.get(item_key, 0))
    except (TypeError, ValueError):
        return 0


def turn_in_errand(storage: Storage, telegram_id: int) -> ActionResult:
    from app.game_logic import ActionResult
    from app.vendors import add_vendor_reputation
    active = get_active_errand(storage, telegram_id)
    if not active:
        return ActionResult(False, "У тебя нет активного поручения.")
    vendor = str(active.get("vendor"))
    item_key = str(active.get("item_key"))
    need = int(active.get("need") or 1)
    player = storage.get_character(telegram_id, refresh_energy=False)
    if player is None:
        return ActionResult(False, "Сначала создай персонажа через /start.")
    have = _owned_count(player, item_key)
    label = _item_label(item_key)
    if have < need:
        return ActionResult(False, f"Нужно {label} ×{need}, у тебя {have}. Не хватает ×{need - have}.")
    # списываем предметы
    if not storage.remove_item(telegram_id, item_key, need):
        return ActionResult(False, f"Не удалось списать {label} ×{need}.")
    money = int(active.get("reward_money") or 0)
    rep = int(active.get("reward_rep") or 0)
    bonus = active.get("bonus_item")
    if money > 0:
        storage.change_money(telegram_id, money)
    if rep > 0:
        add_vendor_reputation(storage, telegram_id, vendor, rep)
    parts = [f"+{money} RU", f"+{rep} авторитета у {_vendor_title(vendor)}"]
    if bonus:
        storage.add_item(telegram_id, str(bonus), 1)
        parts.append(f"бонус: {_item_label(str(bonus))}")
    # КД ставим с момента сдачи
    ready = datetime.now(timezone.utc) + timedelta(hours=ERRAND_COOLDOWN_HOURS)
    storage.set_meta(_cd_key(vendor, telegram_id), ready.isoformat())
    _save_active(storage, telegram_id, None)
    return ActionResult(True, f"✅ Поручение сдано: {label} ×{need}. Получено: {", ".join(parts)}.")


def cancel_errand(storage: Storage, telegram_id: int) -> ActionResult:
    from app.game_logic import ActionResult
    active = get_active_errand(storage, telegram_id)
    if not active:
        return ActionResult(False, "Нет активного поручения.")
    vendor = str(active.get("vendor"))
    # при отказе тоже ставим КД, чтобы нельзя было фармить перевыбором.
    ready = datetime.now(timezone.utc) + timedelta(hours=ERRAND_COOLDOWN_HOURS)
    storage.set_meta(_cd_key(vendor, telegram_id), ready.isoformat())
    _save_active(storage, telegram_id, None)
    return ActionResult(True, f"Поручение у {_vendor_title(vendor)} отменено.")