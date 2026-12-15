"Конструктор снаряжения: сборка оружия и брони из деталей."

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.game_logic import ActionResult, Character, Storage

WEAPON_PART_KEYS = ("part_barrel", "part_receiver", "part_stock", "part_trigger")
ARMOR_PART_KEYS = ("part_frame", "part_plates", "part_filter")
GEAR_PART_KEYS = WEAPON_PART_KEYS + ARMOR_PART_KEYS

WEAPON_BLUEPRINTS = {
    "bp_aks74u": {"output": "weapon_aks74u", "parts": ("part_barrel", "part_receiver", "part_trigger"), "cost": 3000},
    "bp_ak74": {"output": "weapon_ak74", "parts": ("part_barrel", "part_receiver", "part_stock"), "cost": 6000},
    "bp_lr300": {"output": "weapon_lr300", "parts": ("part_barrel", "part_receiver", "part_trigger"), "cost": 12000},
    "bp_vintar": {"output": "weapon_vintar", "parts": ("part_barrel", "part_receiver", "part_stock"), "cost": 20000},
}

ARMOR_BLUEPRINTS = {
    "bp_bulat": {"output": "armor_bulat", "parts": ("part_frame", "part_plates"), "cost": 5000},
    "bp_seva": {"output": "armor_seva", "parts": ("part_frame", "part_plates", "part_filter"), "cost": 9000},
    "bp_scientific": {"output": "armor_scientific", "parts": ("part_frame", "part_plates", "part_filter"), "cost": 15000},
    "bp_exo": {"output": "armor_exo", "parts": ("part_frame", "part_plates"), "cost": 28000},
}

GEAR_BLUEPRINTS = {}
GEAR_BLUEPRINTS.update(WEAPON_BLUEPRINTS)
GEAR_BLUEPRINTS.update(ARMOR_BLUEPRINTS)

def _gl():
    from app import game_logic as gl
    return gl


def blueprint_label(bp_key: str) -> str:
    gl = _gl()
    bp = GEAR_BLUEPRINTS.get(bp_key)
    if not bp:
        return bp_key
    item = gl.WEAPON_CATALOG.get(bp["output"]) or gl.ARMOR_CATALOG.get(bp["output"]) or {}
    return str(item.get("name", bp["output"]))


def blueprint_part_labels(bp_key: str) -> list[str]:
    gl = _gl()
    bp = GEAR_BLUEPRINTS.get(bp_key)
    if not bp:
        return []
    return [gl.ITEM_LABELS.get(k, k) for k in bp["parts"]]


def blueprint_missing_parts(character: Character, bp_key: str) -> list[str]:
    bp = GEAR_BLUEPRINTS.get(bp_key)
    if not bp:
        return []
    inv = character.inventory
    missing = []
    for key in bp["parts"]:
        if int(inv.get(key, 0)) < 1:
            missing.append(key)
    return missing


def can_assemble_blueprint(character: Character, bp_key: str) -> bool:
    return bp_key in GEAR_BLUEPRINTS and not blueprint_missing_parts(character, bp_key)


def blueprint_cost(bp_key: str) -> int:
    bp = GEAR_BLUEPRINTS.get(bp_key)
    return int(bp.get("cost", 0)) if bp else 0


def assemble_gear(storage: Storage, telegram_id: int, bp_key: str) -> ActionResult:
    gl = _gl()
    player = storage.get_character(telegram_id, refresh_energy=False)
    if player is None:
        return gl.ActionResult(False, "Сначала создай персонажа.")
    bp = GEAR_BLUEPRINTS.get(bp_key)
    if not bp:
        return gl.ActionResult(False, "Неизвестный чертёж.")
    missing = blueprint_missing_parts(player, bp_key)
    if missing:
        labels = [gl.ITEM_LABELS.get(k, k) for k in missing]
        return gl.ActionResult(False, "Не хватает деталей: " + ", ".join(labels) + ".")
    cost = blueprint_cost(bp_key)
    if cost > 0 and not storage.change_money(telegram_id, -cost):
        return gl.ActionResult(False, f"Нужно {cost} RU для сборки.")
    for key in bp["parts"]:
        if not storage.remove_item(telegram_id, key, 1):
            storage.change_money(telegram_id, cost)
            return gl.ActionResult(False, "Детали не нашлись в инвентаре.")
    output = bp["output"]
    storage.add_item(telegram_id, output, 1)
    label = blueprint_label(bp_key)
    return gl.ActionResult(True, f"🧩 Готово: собран «{label}». Он в инвентаре — экипируй через ⚙️ Экипировка.")


def gear_constructor_hint(character: Character) -> str:
    gl = _gl()
    ready = [k for k in GEAR_BLUEPRINTS if can_assemble_blueprint(character, k)]
    have_any = any(int(character.inventory.get(k, 0)) > 0 for k in GEAR_PART_KEYS)
    if not ready and not have_any:
        return ""
    lines = []
    if ready:
        names = [blueprint_label(k) for k in ready]
        lines.append("🧩 Можно собрать: " + ", ".join(names) + ".")
    else:
        lines.append("🧩 Детали конструктора есть — открой сборку в технике.")
    lines.append("")
    return nl_join(lines)


def blueprint_requirements_lines() -> list[str]:
    """Строки справочника чертежей: какие детали (по одной) и сколько RU нужно."""
    gl = _gl()
    lines: list[str] = []
    for bp_key, bp in GEAR_BLUEPRINTS.items():
        label = blueprint_label(bp_key)
        parts = [gl.ITEM_LABELS.get(k, k) for k in bp["parts"]]
        cost = blueprint_cost(bp_key)
        price = f" — {cost} RU" if cost > 0 else ""
        lines.append("• " + label + ": " + ", ".join(parts) + price)
    return lines


def nl_join(parts: list[str]) -> str:
    return chr(10).join(parts)