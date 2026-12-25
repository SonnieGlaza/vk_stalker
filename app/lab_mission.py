"""Лаборатории «Предел-1/2/3» — многоуровневая тактическая мини-игра.

Одна персистентная сессия на игрока (meta `lab:session:<telegram_id>`),
3 уровня внутри одной сессии + эпилог-засада на поверхности. Поле 9×9
(засада — арена 7×7), у врагов «живое» HP. Вся параметризация лабы
(ростер, записки, боссы, геометрия) живёт в LAB_DEFS — общие
тактические модули (tactical_combat / mutant_abilities / enemy_hud /
tactical_hp / tactical_turn / raid_grid) не изменяются.
"""

from __future__ import annotations

import copy
import json
import logging
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.artifact_hunt import _load_location_thumb, _paste_circle, _paste_rounded
from app.combat_loot import grant_combat_loot
from app.death_flavor import encounter_phrase_for_kind, killer_label_for_kind
from app.enemy_hud import EnemyHudSlot, default_hp_for_kind, draw_enemy_hud
from app.lab_notes_data import NOTES_L2, NOTES_L3
from app.game_logic import (
    ITEM_LABELS,
    ActionResult,
    _dead_block_text,
    _is_dead,
    apply_incoming_damage,
    effective_max_health,
    h,
    is_traveling,
)
from app.mutant_abilities import (
    apply_mutant_turn_effects,
    mutant_can_melee_attack,
    mutant_extra_move_step,
    mutant_field_ability_warnings,
    mutant_can_ranged_attack,
    mutant_chase_target,
    mutant_damage_multiplier,
    mutant_extra_radiation,
    mutant_hostile_move_candidates,
    mutant_pick_move_step,
    mutant_should_move_when_chasing,
    relative_attack_side,
)
from app.mutant_assets import (
    MISSION_MUTANT_GRID_DIAMETER,
    apply_controller_aura_to_hp_map,
    mutant_grid_diameter,
)
from app.npc_assets import MISSION_NPC_GRID_DIAMETER, npc_sprite_image
from app.storage import Character, Storage
from app.tactical_combat import (
    MOVE_DELTAS,
    STALE_TURN_MESSAGE,
    apply_armor_bonus,
    best_step_toward,
    collect_player_shot_hits,
    consume_shot_ammo,
    cover_blocks_shot,
    extra_armor_from_cell,
    manhattan_distance,
    npc_weapon_damage,
    ray_cast_first_hit,
    spawn_edge_positions,
    weapon_damage,
    weapon_shoot_range,
)
from app.tactical_hp import (
    apply_tactical_medkit_spend,
    finalize_group_tactical_hp,
    plan_tactical_medkit,
)
from app.tactical_render import (
    load_tactical_font,
    paste_location_field_photo,
    paste_mutant_sprite,
    paste_npc_sprite,
    paste_player_avatar,
)

LAB_SESSION_PREFIX = "lab:session:"
LAB_ACTIVE_IDS_META = "lab:active_ids"
LAB_DONE_PREFIX = "lab:done:"
LAB_GRID_SIZE = 9
LAB_AMBUSH_GRID_SIZE = 7
LAB_ENERGY_COST = 10
LAB_TURN_SECONDS = 20
LAB_NPC_MOVE_CHANCE = 0.45
LAB_NPC_SHOOT_CHANCE = 0.6
LAB_HAZARD_DAMAGE = 110
# Базовый урон мутанта в ближнем бою — как в quest_mission для «Темной долины» (danger=3):
# base_lo = 6 + danger*4 = 18, base_hi = 12 + danger*7 = 33.
LAB_MUTANT_BASE_DAMAGE = (18, 33)

NOTE_LEVEL2_TEXT = (
    "Я, Бунзов Роман, главный учёный комплекса «Предел-1», вынужден сообщить о провале "
    "эксперимента по созданию модифицированных солдат. Люди ведут себя неуправляемо, и "
    "из-за побочных эффектов в области рта у них начали отрастать щупальца. Вынужден "
    "пройти к своим коллегам на уровень 3. Пароль, чтобы не забыть: 040826."
)
NOTE_FINAL_TEXT = (
    "Артефакт готов. Один из трёх готов! Осталось дождаться коллег с «Предел-2» и "
    "«Предел-3» — и тогда мы соберём самый сильный артефакт в Зоне."
)
# Свои записки у «Предел-2» и «Предел-3» (жалоба игроков: «записка одна и та же»).
# «Предел-2»: архив доктора Ильи Воронцова (текст владельца) — шесть документов.
NOTE_LIMIT2_LEVEL2_TEXT = (
    "Документ 1. Журнал исследований (14 марта)\n\n"
    "Сегодня завершили сборку первого фрагмента артефакта «Предел». Уточняю для отчёта: "
    "«Предел» — не найденный в Зоне объект, а наша разработка. Он состоит из трёх частей, "
    "каждая отвечает за отдельное свойство, но здесь, в «Предел-2», мы изучаем только первую. "
    "О свойствах двух остальных частей пока ничего утверждать нельзя.\n\n"
    "Подтверждено одно: первый фрагмент защищает человека от пси-воздействия. Испытуемый "
    "рядом с образцом сохраняет сознание там, где без защиты быстро теряет способность "
    "мыслить и сопротивляться чужому влиянию. Мы назвали это «пси-барьером».\n\n"
    "Сам фрагмент выглядит невзрачно: тёмный, неровный, с тонкими прожилками внутри. "
    "Приборы не могут определить, из чего он состоит. Но рядом с ним стрелки компаса "
    "иногда поворачиваются к образцу, а звук в наушниках становится похож на далёкий шёпот.\n\n"
    "Лебедев говорит, что главное — результат. Я согласен. Почти."
)
NOTE_LIMIT2_FINAL_TEXT = (
    "Документ 6. Личная запись (13 апреля)\n\n"
    "Света нет. Связи нет. Я заперся в архиве.\n\n"
    "За дверью кто-то ходит. Шаги медленные, неровные. Потом они прекращаются — и я слышу "
    "голос Климова: «Илья, открой. Мы нашли выход». Климов погиб во время инцидента. "
    "Я видел его тело.\n\n"
    "Первый фрагмент «Предела» лежит на столе. Я принёс его сюда, хотя не помню, зачем. "
    "Пока образец рядом, в голове тише. Не спокойно — просто тише. Будто за стеной стоит "
    "толпа и ждёт, когда я перестану держать дверь.\n\n"
    "Теперь понятно, что означает его защита. «Предел» не делает человека сильнее и не "
    "останавливает того, кто стоит снаружи. Он лишь не позволяет пси-воздействию войти внутрь.\n\n"
    "Но дверь архива обычная. Я слышу, как поворачивается ручка.\n\n"
    "Если кто-нибудь найдёт эти записи, запомните: мы создали «Предел» из трёх частей, "
    "но в этой лаборатории изучали только первую. Она защищает от пси-воздействия. "
    "О назначении остальных частей я ничего не знаю.\n\n"
    "Бюрера создали мы. Не артефакт. Не Зона. Мы."
)
#: Документы «Предел-2», которые лежат по уровням (ключ → текст).
NOTE_LIMIT2_DOCS: dict[str, str] = {
    "doc2": (
        "Документ 2. Протокол испытаний № 6 (22 марта)\n\n"
        "Испытуемый № 41. Мужчина, около сорока лет. До поступления в комплекс — заключённый. "
        "Имя в документах отсутствует.\n\n"
        "Цель: проверить защитные свойства первого фрагмента «Предела». Образец поместили "
        "в защитный контейнер рядом с испытуемым, в камере включили установку, имитирующую "
        "пси-воздействие.\n\n"
        "Без защиты человек обычно теряет ориентацию через несколько минут. № 41 оставался "
        "в сознании и отвечал на вопросы. Он правильно назвал время начала и окончания "
        "каждого этапа. После испытания сказал: «Оно не пускает это внутрь».\n\n"
        "Когда я спросил, что именно он почувствовал, № 41 ответил: «Будто кто-то стоит "
        "за дверью. Но дверь закрыта». Лебедев считает это остаточным эффектом. "
        "Я тоже хотел бы так думать."
    ),
    "doc3": (
        "Документ 3. Запись о продолжении исследований (2 апреля)\n\n"
        "Руководство распорядилось провести серию испытаний на людях: выяснить, как долго "
        "фрагмент «Предела» защищает мозг и что будет при росте мощности установки.\n\n"
        "№ 41 снова в камере. Фрагмент за стеклом, рядом с ним. Пси-нагрузку увеличивали "
        "постепенно. На третьем этапе испытуемый перестал отвечать на вопросы, но приборы "
        "показывали, что воздействие не проникает в его сознание. Он оставался защищён — "
        "и начал говорить с кем-то, кого больше никто не слышал: «Не кричи. Я тебя вижу».\n\n"
        "Затем он назвал фамилию техника Климова. Климов находился в соседнем секторе.\n\n"
        "Мы остановили испытание. № 41 долго смотрел на нас, а потом спросил: «Почему вы "
        "решили, что защищённый — это только я?»"
    ),
    "doc4": (
        "Документ 4. Инцидент в секторе С-4 (9 апреля)\n\n"
        "В 02:17 отключилось питание. Через сорок секунд включилось аварийное освещение. "
        "Дверь камеры № 3 оказалась открыта, замок не повреждён. Испытуемый № 41 был в коридоре.\n\n"
        "Охрана приказала ему лечь на пол. Он не подчинился и не пытался бежать. Один "
        "из охранников развернулся и выстрелил в напарника. Другой бросил оружие и стал "
        "повторять: «Я не один. Я не один».\n\n"
        "Когда к нему приблизились, приборы зафиксировали вокруг него мощное пси-поле. "
        "Оно не походило на действие установки и не совпадало с защитным эффектом первого "
        "фрагмента «Предела». Поле окружало самого испытуемого, не пропуская внутрь ни "
        "пси-импульсы, ни попытки воздействия извне. При этом люди рядом теряли контроль.\n\n"
        "Лебедев распорядился присвоить испытуемому обозначение — «Бюрер»."
    ),
    "doc5": (
        "Документ 5. Служебная записка (12 апреля)\n\n"
        "Прошу немедленно эвакуировать нижние секторы.\n\n"
        "Бюрер перемещается по лаборатории. Он не ломает двери и не нападает на всех подряд. "
        "Он ждёт, пока кто-нибудь сам откроет ему путь. Сегодня двое охранников покинули "
        "пост без приказа. Позже их нашли у запертого шлюза: оба утверждали, что слышали "
        "голос начальника смены. Начальник смены в это время был в медблоке.\n\n"
        "Первый фрагмент «Предела» хранится в лаборатории С-2. Его защитное свойство "
        "подтверждено, но оно не помогло остановить бюрера: образец защищает от "
        "пси-воздействия, а не подавляет чужие способности.\n\n"
        "Лебедев отказывается от эвакуации. Я больше не уверен, что он говорит это "
        "по собственной воле."
    ),
}
NOTE_LIMIT3_LEVEL2_TEXT = (
    "Я, Гордеев Матвей, куратор комплекса «Предел-3». Из зомбированных у антенного "
    "поля вывели бюреров: телекинез вместо рук и полное послушание. Один из них теперь "
    "держит контур сборки на уровне 3. Пароль лаборатории, чтобы не забыть: 090964."
)
NOTE_LIMIT3_FINAL_TEXT = (
    "Все три фрагмента собраны! Сердце — из «Предел-1», пси-ядро — из «Предел-2», "
    "бронированная оболочка — отсюда. В контуре сборки они сливаются в один артефакт, "
    "самый сильный артефакт в Зоне. Выноси его на поверхность — и берегись засады: "
    "за ним уже охотятся."
)
AMBUSH_INTRO_TEXT = (
    "При выходе на поверхность тебя встречает засада — 6 Хай сталкеров в хорошей "
    "броне и с оружием."
)

# ---------------------------------------------------------------------------
# Карты лабораторий владельца: своя картинка поля на каждый уровень.
# Файлы лежат в assets/labs (вертикальные карты вписываются по центру поля).
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]
logger = logging.getLogger(__name__)
LAB_LEVEL_FIELD_IMAGES: dict[tuple[str, int], Path] = {
    ("limit1", 1): PROJECT_ROOT / "assets" / "labs" / "limit1_level1.jpg",
    ("limit1", 2): PROJECT_ROOT / "assets" / "labs" / "limit1_level2.jpg",
    ("limit2", 1): PROJECT_ROOT / "assets" / "labs" / "limit2_level1.jpg",
    ("limit2", 2): PROJECT_ROOT / "assets" / "labs" / "limit2_level2.jpg",
    ("limit3", 1): PROJECT_ROOT / "assets" / "labs" / "limit3_level1.jpg",
    ("limit3", 2): PROJECT_ROOT / "assets" / "labs" / "limit3_level2.jpg",
}


def _paste_lab_field_background(
    canvas: Image.Image,
    session: "LabSession",
    *,
    margin: int,
    grid_px: int,
    alpha: int = 210,
) -> bool:
    """Фон поля уровня: своя карта лаборатории, иначе фото локации.

    Карту растягиваем ровно на всё поле (``grid_px × grid_px``), а не вписываем
    с полосами: маска ходьбы размечена по этой же квадратной сетке 9×9, поэтому
    клетки пола совпадают с картой. Карта светлее, чем раньше, — поле читается.
    """
    path = LAB_LEVEL_FIELD_IMAGES.get((str(session.lab_id), int(session.level)))
    if path is not None and path.is_file():
        try:
            img = Image.open(path).convert("RGBA")
            img = img.resize((grid_px, grid_px), Image.Resampling.LANCZOS)
            img.putalpha(alpha)
            canvas.paste(img, (margin, margin), img)
            return True
        except Exception:
            logger.debug("lab field image failed: %s", path, exc_info=True)
    return paste_location_field_photo(
        canvas, session.location, margin=margin, grid_px=grid_px, alpha=150
    )

# Общие вступления (Предел-1); у Предел-2/3 свои — LEVEL_INTROS_LIMIT2/3 в LAB_DEFS.
LEVEL_INTROS: dict[int, str] = {
    2: (
        "Уровень 2 — большой зал «колб». Среди пустых капсул прячутся кровососы: "
        "их цепкие твари, но и они смертны. Дверь дальше открыта — нужно просто зачистить зал."
    ),
    3: (
        "Уровень 3 — сердце комплекса. Здесь держали образец: Псевдогигант, "
        "«продукт» экспериментов Бунзова. Убей его — дверь к награде откроется сама."
    ),
}
LEVEL_INTROS_LIMIT2: dict[int, str] = {
    1: (
        "Уровень 1 — вход в комплекс «Предел-2». В зале у стены сбились кучкой "
        "зомбированные технари: они уже не люди, но ещё опасны. Ключ-карта "
        "от второго уровня — у кого-то из них."
    ),
    2: (
        "Уровень 2 — круглый зал с колбами. В центре держит контур бюрер: телекинез "
        "бьёт по прямой, рядом бродят пара зомбированных. Убей образец — дверь "
        "к награде откроется сама."
    ),
    3: (
        "Уровень 3 — бункер образца: Псевдогигант на пси-цепи, рядом псевдособаки-"
        "охранники. Убей образец — дверь к награде откроется сама."
    ),
}
LEVEL_INTROS_LIMIT3: dict[int, str] = {
    2: (
        "Уровень 2 — зал антенных колб. Контролёр давит на разум из глубины зала, "
        "зомбированные идут на шум, кровососы заходят с флангов. Зачисти зал — и держись "
        "подальше от контролёра."
    ),
    3: (
        "Уровень 3 — сердце комплекса: контур сборки держит бюрер. Телекинез бьёт по "
        "прямой, зомбированные прикрывают его. Убей бюрера — дверь к награде откроется сама."
    ),
}

# Атака со спины/боков — подписи для лога (как в quest_mission).
ATTACK_SIDE_LABEL = {
    "front": "⬆️ в лоб",
    "back": "⬇️ со спины",
    "left": "⬅️ слева",
    "right": "➡️ справа",
}

MUTANT_KIND_LABELS: dict[str, str] = {
    "bloodsucker": "Кровосос",
    "giant": "Псевдогигант",
    "blind_dog": "Слепой пёс",
    "pseudodog": "Псевдособака",
    "tushkano": "Тушкан",
    "flesh": "Плоть",
    "controller": "Контролёр",
    "burer": "Бюрер",
    "zombie": "Зомбированный",
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _deadline_iso(seconds: int) -> str:
    return (_utc_now() + timedelta(seconds=seconds)).isoformat()


def _parse_deadline(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


# ---------------------------------------------------------------------------
# LAB_DEFS — вся параметризация «Предел-1» данными.
# ---------------------------------------------------------------------------

def _corridor() -> list[tuple[int, int]]:
    return [(4, y) for y in range(1, 8)]


def _room(x0: int, x1: int, y0: int, y1: int) -> list[tuple[int, int]]:
    return [(x, y) for x in range(x0, x1) for y in range(y0, y1)]


LAB_DEFS: dict[str, dict[str, Any]] = {
    "limit1": {
        "lab_id": "limit1",
        "label": "Предел-1",
        "location": "НИИ Агропром",
        "note_author": "Бунзова",
        "note_level2_text": NOTE_LEVEL2_TEXT,
        "note_final_text": NOTE_FINAL_TEXT,
        "grid": LAB_GRID_SIZE,
        "levels": {
            # --- Уровень 1: коридор + комнаты, бойцы Монолита с ключ-картой ---
            1: {
                "spawn": (4, 8),
                "exit_door": (4, 0),
                "door_lock": {"type": "key_item", "item": "keycard"},
                # Ключ-карта лежит в левой комнате с бойцами, а не выдаётся за всю зачистку.
                "key_room": "left_hostile",
                "keycard_log": "🗝 Ты забрал ключ-карту у бойцов в левой комнате.",
                # Остальные комнаты заперты, пока не зачищена комната с бойцами.
                "locked_rooms": {
                    "left_loot": "keycard",
                    "right_loot": "keycard",
                    "right_empty": "keycard",
                },
                "locked_room_hint": "🚪 Дверь заперта: сначала зачисти левую комнату — у бойцов ключ-карта.",
                "rooms": {
                    "left_loot": "loot",
                    "right_loot": "loot",
                    "left_hostile": "hostile",
                    "right_empty": "cleared",
                },
                "room_cells": {
                    "left_loot": _room(1, 4, 1, 4),
                    "right_loot": _room(5, 8, 1, 4),
                    "left_hostile": _room(1, 4, 5, 8),
                    "right_empty": _room(5, 8, 5, 8),
                },
                "walkable": (
                    _room(1, 4, 1, 4)
                    + _room(5, 8, 1, 4)
                    + _room(1, 4, 5, 8)
                    + _room(5, 8, 5, 8)
                    + _corridor()
                    + [(4, 8), (4, 0)]
                ),
                "loot_cells": {
                    "2,2": "medkit",
                    "1,3": "ammo_pack",
                    "3,3": "ammo_rifle",
                    "6,2": "medkit",
                    "5,3": "ammo_pack",
                    "7,3": "ammo_pistol",
                },
                "note_cells": {},
                "cover": [(2, 5), (2, 7)],
                # Жёлтые метки растяжек убраны по жалобе игроков («иконки не к месту»):
                # на поле остаются только зелёный лут и синяя рамка двери.
                "fog": True,
                "enemies": [
                    {
                        "pos": (1, 6),
                        "type": "npc",
                        "kind": "monolith",
                        "weapon": "АК-74",
                        "armor": "Экзоскелет Монолита",
                        "hp": 35,
                        "damage_mult": 1.0,
                    },
                    {
                        "pos": (3, 6),
                        "type": "npc",
                        "kind": "monolith",
                        "weapon": "АК-74",
                        "armor": "Экзоскелет Монолита",
                        "hp": 35,
                        "damage_mult": 1.0,
                    },
                ],
            },
            # --- Уровень 2: коридор + большой зал «колб» с кровососами ---
            2: {
                "spawn": (4, 8),
                "exit_door": (4, 0),
                "door_lock": {"type": "none"},
                "rooms": {"colony_hall": "hostile"},
                "room_cells": {"colony_hall": _room(1, 8, 2, 7)},
                "walkable": (_room(1, 8, 2, 7) + _corridor() + [(4, 8), (4, 0)]),
                "loot_cells": {
                    "1,5": "medkit",
                    "2,5": "ammo_rifle",
                    "7,5": "ammo_pack",
                },
                "note_cells": {"4,4": "note_level2"},
                "cover": [],
                "enemies": [
                    # hp = round(28 * 1.8) = 50 относительно обычного кровососа (28).
                    {
                        "pos": (2, 3),
                        "type": "mutant",
                        "kind": "bloodsucker",
                        "hp_mult": 1.8,
                        "hp": 50,
                        "damage_mult": 1.6,
                    },
                    {
                        "pos": (6, 3),
                        "type": "mutant",
                        "kind": "bloodsucker",
                        "hp_mult": 1.8,
                        "hp": 50,
                        "damage_mult": 1.6,
                    },
                    {
                        "pos": (4, 5),
                        "type": "mutant",
                        "kind": "bloodsucker",
                        "hp_mult": 1.8,
                        "hp": 50,
                        "damage_mult": 1.6,
                    },
                ],
            },
            # --- Уровень 3: босс — Псевдогигант, за ним комната с наградой ---
            3: {
                "spawn": (4, 8),
                "exit_door": (4, 0),
                "door_lock": {"type": "boss_kill"},
                "rooms": {"boss_hall": "hostile"},
                "room_cells": {"boss_hall": _room(1, 8, 1, 5)},
                "walkable": (_room(1, 8, 1, 5) + [(4, y) for y in range(4, 9)] + [(4, 0)]),
                "loot_cells": {
                    "1,3": "medkit",
                    "7,3": "ammo_pack",
                    "4,7": "ammo_rifle",
                },
                "note_cells": {},
                "cover": [],
                "enemies": [
                    # hp = round(100 * 2.5) = 250 относительно обычного гиганта (100).
                    {
                        "pos": (4, 2),
                        "type": "mutant",
                        "kind": "giant",
                        "hp_mult": 2.5,
                        "hp": 250,
                        "damage_mult": 1.8,
                    },
                    # Прислужники образца — слепые псы в углах зала.
                    {
                        "pos": (2, 4),
                        "type": "mutant",
                        "kind": "blind_dog",
                        "hp": 12,
                        "damage_mult": 0.8,
                    },
                    {
                        "pos": (7, 4),
                        "type": "mutant",
                        "kind": "blind_dog",
                        "hp": 12,
                        "damage_mult": 0.8,
                    },
                ],
            },
        },
        "ambush": {
            "grid": LAB_AMBUSH_GRID_SIZE,
            "spawn": (3, 6),
            "intro": AMBUSH_INTRO_TEXT,
            "count": 6,
            "weapons": ("СВДм-2", "Гаусс-пушка"),
            "armors": ("Костюм СЕВА", "Научный костюм"),
            "enemy_build": {
                "type": "npc",
                "kind": "dark_stalker",
                "hp": 40,
                "damage_mult": 1.4,
            },
        },
    },
}


def _lab_variant(
    lab_id: str,
    label: str,
    location: str,
    *,
    guard_weapon: str = "АК-74",
    guard_hp: int = 35,
    level1_extra: list[dict[str, Any]] | None = None,
    level2_enemies: list[dict[str, Any]] | None = None,
    boss_kind: str = "giant",
    boss_hp: int = 250,
    boss_escort: list[dict[str, Any]] | None = None,
    ambush_weapons: tuple[str, str] = ("СВДм-2", "Гаусс-пушка"),
    note_author: str = "Бунзова",
    note_level2_text: str = NOTE_LEVEL2_TEXT,
    note_final_text: str = NOTE_FINAL_TEXT,
    level_intros: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Вариант «Предел-1» со своим именем, локацией, ростером и записками.

    Охрана у всех лаб — бойцы Монолита (kind 'monolith' — иконка/лейбл из
    npc_assets), меняются оружие, HP и состав. Засада на поверхности
    везде одна — хай-сталкеры (kind 'dark_stalker'), отличаются только
    стволы.
    """
    cfg = copy.deepcopy(LAB_DEFS["limit1"])
    cfg["lab_id"] = lab_id
    cfg["label"] = label
    cfg["location"] = location
    for enemy in cfg["levels"][1]["enemies"]:
        enemy["weapon"] = guard_weapon
        enemy["hp"] = guard_hp
    if level1_extra:
        cfg["levels"][1]["enemies"].extend(copy.deepcopy(level1_extra))
    if level2_enemies is not None:
        cfg["levels"][2]["enemies"] = copy.deepcopy(level2_enemies)
    boss = cfg["levels"][3]["enemies"][0]
    boss["kind"] = boss_kind
    boss["hp"] = boss_hp
    if boss_escort is not None:
        cfg["levels"][3]["enemies"] = [boss] + copy.deepcopy(boss_escort)
    cfg["ambush"]["weapons"] = list(ambush_weapons)
    cfg["note_author"] = note_author
    cfg["note_level2_text"] = note_level2_text
    cfg["note_final_text"] = note_final_text
    if level_intros:
        cfg["level_intros"] = dict(level_intros)
    return cfg


# Предел-2 (Янтарь): пси-лаборатория — зомбированный техперсонал + кровососы,
# охрана Монолита усилена наёмником СБ, у босса псевдособаки вместо псов.
LAB_DEFS["limit2"] = _lab_variant(
    "limit2",
    "Предел-2",
    "Янтарь",
    guard_weapon="АКС-74У",
    guard_hp=40,
    level1_extra=[
        {
            "pos": (2, 5),
            "type": "npc",
            "kind": "mercenary",
            "weapon": "СПАС-12",
            "armor": "Бронежилет СБ комплекса",
            "hp": 30,
            "damage_mult": 1.1,
        }
    ],
    level2_enemies=[
        # Кровососы из экспериментов Ветровой (hp = round(28 * 1.8) = 50 → 60 с усилением).
        {"pos": (2, 3), "type": "mutant", "kind": "bloodsucker", "hp_mult": 1.8, "hp": 60, "damage_mult": 1.6},
        {"pos": (6, 3), "type": "mutant", "kind": "bloodsucker", "hp_mult": 1.8, "hp": 60, "damage_mult": 1.6},
        # Зомбированный техперсонал из записки — идут в лоб и накладывают рад.
        {"pos": (3, 5), "type": "mutant", "kind": "zombie", "hp": 24, "damage_mult": 1.0},
        {"pos": (5, 5), "type": "mutant", "kind": "zombie", "hp": 24, "damage_mult": 1.0},
    ],
    boss_hp=300,
    boss_escort=[
        {"pos": (2, 4), "type": "mutant", "kind": "pseudodog", "hp": 24, "damage_mult": 0.9},
        {"pos": (7, 4), "type": "mutant", "kind": "pseudodog", "hp": 24, "damage_mult": 0.9},
    ],
    ambush_weapons=("Винтарь ВС", "Гаусс-пушка"),
    note_author="Ветровой",
    note_level2_text=NOTE_LIMIT2_LEVEL2_TEXT,
    note_final_text=NOTE_LIMIT2_FINAL_TEXT,
    level_intros=LEVEL_INTROS_LIMIT2,
)

# --- «Предел-2» переделан на карты владельца ---------------------------------
# Тёмная карта (assets/labs/limit2_level1.jpg) — уровень 1: вход сверху,
# ключ-карта внизу, переход на второй уровень слева.
# Зелёная карта (limit2_level2.jpg) — уровень 2: круглый зал с колбами,
# босс-бюрер, лут и артефакт «Предел» (пометка «Арт» на карте).
_l2 = LAB_DEFS["limit2"]
_l2["notes"] = dict(NOTES_L2)
_l2["note_author"] = "Воронцов"
_l2["levels"][1]["note_cells"] = {"2,1": "doc_l2_1", "7,1": "doc_l2_2", "5,2": "doc_l2_3"}
_l2["levels"][2]["note_cells"] = {"2,4": "doc_l2_4", "6,4": "doc_l2_5", "4,6": "doc_l2_6"}


# Уровень 1: вместо охраны Монолита — семь зомбированных (HP 70), сбились кучкой
# в круглом зале слева. Ходьба размечена по реальному полу карты (сетка 9×9,
# карта растянута в квадрат поля): центральный коридор X=5, верхние комнаты,
# круглый зал слева и комнаты справа. Чёрный фон карты в проходимые клетки
# больше не попадает.
_l2["levels"][1]["walkable"] = [
    (3, 0), (4, 0), (5, 0),
    (2, 1), (3, 1), (4, 1), (5, 1), (6, 1), (7, 1),
    (4, 2), (5, 2), (6, 2),
    (4, 3), (5, 3), (6, 3),
    (4, 4), (5, 4), (6, 4), (7, 4),
    (0, 5), (1, 5), (2, 5), (3, 5), (4, 5), (5, 5), (6, 5), (7, 5), (8, 5),
    (0, 6), (1, 6), (2, 6), (3, 6), (4, 6), (5, 6), (6, 6), (7, 6), (8, 6),
    (1, 7), (4, 7), (5, 7), (6, 7), (7, 7),
    (5, 8),
]
_l2["levels"][1]["room_cells"] = {
    # Круглый зал слева — комната с зомби и ключ-картой.
    "left_hostile": [
        (0, 5), (1, 5), (2, 5), (3, 5),
        (0, 6), (1, 6), (2, 6), (3, 6),
        (1, 7),
    ],
    # Верхняя левая комната со стеллажами (заперта до ключ-карты).
    "left_loot": [(2, 1), (3, 1), (3, 0)],
    # Верхняя правая комната с синими контейнерами (заперта до ключ-карты).
    "right_loot": [(6, 1), (7, 1), (6, 2)],
    # Правые комнаты с кроватями (заперты до ключ-карты).
    "right_empty": [
        (7, 4), (6, 5), (7, 5), (8, 5),
        (6, 6), (7, 6), (8, 6), (7, 7),
    ],
}
_l2["levels"][1]["spawn"] = (5, 8)
_l2["levels"][1]["exit_door"] = (5, 0)
_l2["levels"][1]["cover"] = [(3, 6), (7, 5)]
_l2["levels"][1]["enemies"] = [
    {"pos": (0, 5), "type": "mutant", "kind": "zombie", "hp": 70, "damage_mult": 1.1},
    {"pos": (1, 5), "type": "mutant", "kind": "zombie", "hp": 70, "damage_mult": 1.1},
    {"pos": (2, 5), "type": "mutant", "kind": "zombie", "hp": 70, "damage_mult": 1.1},
    {"pos": (0, 6), "type": "mutant", "kind": "zombie", "hp": 70, "damage_mult": 1.1},
    {"pos": (1, 6), "type": "mutant", "kind": "zombie", "hp": 70, "damage_mult": 1.1},
    {"pos": (2, 6), "type": "mutant", "kind": "zombie", "hp": 70, "damage_mult": 1.1},
    {"pos": (1, 7), "type": "mutant", "kind": "zombie", "hp": 70, "damage_mult": 1.1},
]
_l2["levels"][1]["keycard_log"] = (
    "🗝 Ты снял ключ-карту с трупа зомбированного у стены — проход на второй уровень открыт."
)
_l2["levels"][1]["loot_cells"] = {
    "3,1": "medkit",
    "6,1": "ammo_pack",
    "6,3": "ammo_rifle",
    "5,3": "ammo_pack",
    "7,4": "medkit",
    "8,6": "ammo_pistol",
}

# Уровень 2: круглый зал — бюрер 500 HP держит центр, рядом пара зомбированных,
# по залу разбросан лут, в центре — первый фрагмент «Предела».
# Ходьба — только внутри овала зала: тёмные углы карты закрыты. Вход снизу
# (4,8), дверь наверх (4,0) — через центральный подъём и площадку реактора.
_l2_oval_rows = {
    0: range(2, 7),
    1: range(1, 8),
    2: range(0, 9),
    3: range(0, 9),
    4: range(0, 9),
    5: range(0, 9),
    6: range(0, 9),
    7: range(1, 8),
    8: range(2, 7),
}
_l2["levels"][2]["walkable"] = [
    (x, y) for y, xs in _l2_oval_rows.items() for x in xs
]
_l2["levels"][2]["room_cells"] = {
    "colony_hall": [(x, y) for y in range(1, 8) for x in range(1, 8)],
}
_l2["levels"][2]["spawn"] = (4, 8)
_l2["levels"][2]["exit_door"] = (4, 0)
_l2["levels"][2]["cover"] = []
_l2["levels"][2]["enemies"] = [
    {"pos": (4, 2), "type": "mutant", "kind": "burer", "hp": 500, "damage_mult": 1.0},
    {"pos": (2, 5), "type": "mutant", "kind": "zombie", "hp": 70, "damage_mult": 0.7},
    {"pos": (6, 5), "type": "mutant", "kind": "zombie", "hp": 70, "damage_mult": 0.7},
]
_l2["levels"][2]["loot_cells"] = {
    "1,3": "medkit",
    "2,3": "ammo_rifle",
    "6,3": "ammo_pack",
    "7,5": "medkit",
    "3,6": "ammo_pistol",
    "5,6": "ammo_rifle",
    "4,4": "artifact_predel2",  # «Арт» на карте — сам «Предел»
}
# У Предела-2 только два уровня (финал — босс на 2-м, засада). Третий от limit1 убираем.
_l2["levels"].pop(3, None)

# Предел-3 (Радар): самый жёсткий — контролёр давит разум (аура + сбой взгляда),
# зомбированные идут в лоб, босс-бюрер держит контур сборки. Охрана — Монолит с гауссами.
LAB_DEFS["limit3"] = _lab_variant(
    "limit3",
    "Предел-3",
    "Темная долина",
    guard_weapon="Гаусс-пушка",
    guard_hp=45,
    level1_extra=[
        {
            "pos": (2, 7),
            "type": "npc",
            "kind": "monolith",
            "weapon": "Гаусс-пушка",
            "armor": "Экзоскелет Монолита",
            "hp": 35,
            "damage_mult": 1.15,
        }
    ],
    level2_enemies=[
        # Контролёр не атакует сам, но каждый ход давит разум (−HP, сбой взгляда).
        {"pos": (4, 2), "type": "mutant", "kind": "controller", "hp": 36, "damage_mult": 1.0},
        {"pos": (2, 3), "type": "mutant", "kind": "bloodsucker", "hp_mult": 1.8, "hp": 70, "damage_mult": 1.6},
        {"pos": (6, 3), "type": "mutant", "kind": "bloodsucker", "hp_mult": 1.8, "hp": 70, "damage_mult": 1.6},
        {"pos": (3, 5), "type": "mutant", "kind": "zombie", "hp": 26, "damage_mult": 1.1},
        {"pos": (5, 5), "type": "mutant", "kind": "zombie", "hp": 26, "damage_mult": 1.1},
    ],
    boss_kind="burer",
    boss_hp=350,
    boss_escort=[
        {"pos": (2, 4), "type": "mutant", "kind": "zombie", "hp": 26, "damage_mult": 0.9},
        {"pos": (7, 4), "type": "mutant", "kind": "zombie", "hp": 26, "damage_mult": 0.9},
    ],
    ambush_weapons=("ВСС «Серебряный сталкер»", "Гаусс-пушка"),
    note_author="Гордеева",
    note_level2_text=NOTE_LIMIT3_LEVEL2_TEXT,
    note_final_text=NOTE_LIMIT3_FINAL_TEXT,
    level_intros=LEVEL_INTROS_LIMIT3,
)


_l3 = LAB_DEFS["limit3"]
# --- Предел-3: поле 14x14, точки по фото (координаты 0-based) ---
_L3_GRID = 14
_l3["grid"] = _L3_GRID
_L3_FULL = [(x, y) for x in range(_L3_GRID) for y in range(_L3_GRID)]

# Этаж 1 (3-1): вход слева (1-2,5-6), ключ (13,12), переход (14,5)
_l3["levels"][1]["grid"] = _L3_GRID
_L3_L1 = set()
def _l3_l1_add(x0, y0, x1, y1):
    for _x in range(x0, x1 + 1):
        for _y in range(y0, y1 + 1):
            _L3_L1.add((_x, _y))
_l3_l1_add(0, 4, 7, 5)
_l3_l1_add(2, 1, 7, 2)
_l3_l1_add(2, 1, 3, 6)
_l3_l1_add(4, 5, 7, 6)
_L3_L1.add((3, 7)); _L3_L1.add((3, 8))
_l3_l1_add(2, 9, 6, 12)
_L3_L1.add((7, 9)); _L3_L1.add((7, 10))
_l3_l1_add(8, 7, 8, 11)
_L3_L1.add((9, 11))
_l3_l1_add(10, 10, 13, 12)
_L3_L1.add((10, 13)); _L3_L1.add((12, 13))
_l3_l1_add(9, 0, 12, 2)
_L3_L1.add((13, 0)); _L3_L1.add((13, 1))
_l3_l1_add(9, 4, 11, 6)
_L3_L1.add((10, 7))
_l3_l1_add(8, 7, 13, 8)
_l3_l1_add(13, 3, 13, 8)
_l3["levels"][1]["walkable"] = sorted(_L3_L1)
_l3["levels"][1]["spawn"] = (1, 5)
_l3["levels"][1]["exit_door"] = (13, 4)
_l3["levels"][1]["door_lock"] = {"type": "none"}
_l3["levels"][1]["rooms"] = {}
_l3["levels"][1]["room_cells"] = {}
_l3["levels"][1]["cover"] = []
_l3["levels"][1]["enemies"] = []
_l3["levels"][1]["loot_cells"] = {}
_l3["levels"][1]["note_cells"] = {}

# Этаж 2 (3-2): вход слева (1,5), артефакт (3,8)
_l3["levels"][2]["grid"] = _L3_GRID
_L3_L2 = set()
def _l3_l2_add(x0, y0, x1, y1):
    for _x in range(x0, x1 + 1):
        for _y in range(y0, y1 + 1):
            _L3_L2.add((_x, _y))
_l3_l2_add(0, 4, 13, 9)
_l3_l2_add(3, 3, 10, 3)
_l3_l2_add(4, 2, 9, 2)
for _x in range(4, 9):
    _L3_L2.add((_x, 1))
_L3_L2.add((3, 10))
_L3_L2.add((5, 10)); _L3_L2.add((5, 11))
_l3_l2_add(4, 10, 5, 12)
_l3_l2_add(6, 10, 7, 13)
_l3_l2_add(8, 10, 8, 13)
_l3_l2_add(9, 10, 9, 11)
_l3_l2_add(10, 10, 11, 11)
for _c in [(3, 6), (3, 7), (10, 6), (10, 7)]:
    _L3_L2.discard(_c)
_l3["levels"][2]["walkable"] = sorted(_L3_L2)
_l3["levels"][2]["spawn"] = (6, 4)
_l3["levels"][2]["exit_door"] = [(13, 5), (13, 8)]
_l3["levels"][2]["door_lock"] = {"type": "boss_kill"}
_l3["levels"][2]["enemies"] = [
    {"pos": (6, 7), "type": "mutant", "kind": "poltergeist", "hp": 600, "damage_mult": 1.0},
]
_l3["levels"][2]["loot_cells"] = {"6,13": "artifact_predel3"}
_l3["levels"][2]["note_cells"] = {}

# У лабы Предел-3 только два уровня: босс на втором, третий не используется.
_l3["levels"].pop(3, None)
_l3["notes"] = dict(NOTES_L3)
_l3["note_author"] = "Воронцов"


# ===========================================================================
# «Предел-1» переделан (ТЗ): два этажа, полтергейсты.
# Этаж 1 — 6 полтергейстов (200 HP, урон 9, дальность 3, AoE 3), документы
#          (история про полтергейста), вход на этаж 2, 3 зоны лута.
# Этаж 2 — босс-полтергейст (600 HP, урон 15, дальность 4, AoE 4),
#          артефакт «Предел-1», выход.
# Карты: assets/labs/limit1_level1.jpg и limit1_level2.jpg.
# ВАЖНО: координаты ниже — временная раскладка (заглушка) на сетке 9x9,
# владелец поправит числа позже.
# ===========================================================================
_L1_GRID = 9
_L1_FULL = [(x, y) for x in range(_L1_GRID) for y in range(_L1_GRID)]

# Полтергейст: параметры по умолчанию (kind='poltergeist'),
# attack_range/attack_damage/aoe_radius читаются движком из enemy_params.
_POLTER_DEFAULT = {"attack_range": 3, "attack_damage": 9, "aoe_radius": 3}
_POLTER_BOSS = {"attack_range": 4, "attack_damage": 15, "aoe_radius": 4}

_L1_L2_INTRO = (
    "Уровень 2 — сердце комплекса. Здесь держат того, кто породил всех полтергейстов: "
    "огромный сгусток энергии бьёт по площади на 4 клетки и не подпускает вплотную. "
    "Уничтожь его — дверь к награде откроется сама."
)
_L1_L1_INTRO = (
    "Уровень 1 — коридоры «Предел-1». По залам бродят полтергейсты: они бьют по площади "
    "вокруг себя и не подпускают вплотную. Осмотрись, собери лут и найди переход на второй этаж."
)
_L1_FINAL_TEXT = (
    "Фрагмент «Предела-1» извлечён из установки. Один из трёх готов. "
    "Осталось дождаться коллег с «Предел-2» и «Предел-3» — и тогда мы соберём "
    "самый сильный артефакт в Зоне."
)

_L1_DOC_ALL = 'Запись 1. 14 октября\n\nНаконец-то доставили фрагмент. Первая треть «Придела» — так его назвали в полевых отчётах. Небольшой, почти прозрачный осколок, внутри которого будто дрожит тонкая золотистая нить.\n\nПоказатели удивительные. Вблизи объекта разряды теряют силу, а фон радиации заметно снижается. Если расчёты подтвердятся, мы сможем создать защиту для исследовательских групп. Возможно, впервые люди смогут работать в самых опасных районах Зоны без тяжёлых костюмов.\n\nДиректор требует результатов к концу месяца. Я попросил не торопиться. Он ответил, что времени у нас нет.\n\nЗапись 2. 19 октября\n\nПервый опыт прошёл успешно. Разряд в триста вольт почти полностью рассеялся возле образца. Дозиметры тоже показали снижение радиационного фона.\n\nНо есть странность. Камера наблюдения зафиксировала движение внутри защитного контейнера. Сам осколок лежал неподвижно. Значит, двигалось что-то другое — или нам показалось.\n\nТехник Серов сказал, что ночью слышал стук из лабораторного блока. Я проверил записи: звука нет. Всё же сегодня запру дверь в секторе Б. На всякий случай.\n\nЗапись 3. 22 октября\n\nМы увеличили мощность установки. Именно тогда всё и случилось. Сначала погас свет. Потом включилось аварийное питание, и в камере возникло свечение — бесформенное, рваное, словно сгусток энергии, который не мог решить, чем ему быть.\n\nОсколок «Придела» исчез. Не раскололся, не расплавился — просто пропал. Изоляционную камеру смяло изнутри. Охрана открыла огонь. Пули прошли сквозь свечение и выбили стекло за ним.\n\nПосле этого оно подняло в воздух стол, два шкафа и одного из охранников. Человек ударился о потолок так сильно, что я не сразу понял, что он уже мёртв.\n\nМы назвали его полтергейстом. Название глупое, но другого у нас пока нет.\n\nЗапись 4. 23 октября\n\nПолтергейст реагирует на движение и звук. Он поднимает предметы телекинезом — иногда аккуратно, иногда так, будто пытается разорвать их на части. Электрические разряды его не останавливают. Наоборот, кажется, он становится ярче.\n\nОхрана попыталась загнать его в отсек и обрушить на него металлические стеллажи. Полтергейст швырнул их обратно. Мы потеряли ещё троих.\n\nДиректор приказал готовить эвакуацию. Вертолёт должен прилететь на рассвете. Я не могу бросить лабораторию. Здесь всё, над чем мы работали. И ещё — я хочу понять, что стало с образцом. Неужели он действительно породил это существо?\n\nЗапись 5. 24 октября, 05:40\n\nВертолёт уже на площадке. Охрана уходит первой, учёные — следом. Я задержался, чтобы скопировать журналы и забрать результаты измерений. Полтергейст в соседнем корпусе. Он не выходит из сектора, но двери гнутся. Иногда из-за стены доносится глухой удар — будто он проверяет, где слабее.\n\nНа экране камеры он похож на бурю, запертую в комнате. Внутри света мелькают обломки: кресло, куски кабеля, чья-то каска.\n\nВозможно, «Придел» не защищал от радиации. Возможно, он собирал её. Или удерживал внутри себя нечто, что теперь освободилось.\n\nЗапись 6. 06:12\n\nВертолёт поднялся. Я видел его через окно. Они улетели. Я остался один. Дверь лаборатории уже не удержать. Полтергейст рядом. Свет в коридоре мигает, а мои записи поднимаются со стола и кружатся вокруг меня. Странно — он не трогает меня. Пока.\n\nЕсли кто-нибудь найдёт эти документы, не пытайтесь вернуть фрагмент «Придела». Не включайте установку. И не верьте показаниям приборов: рядом с ним они лгут.\n\nКажется, он понял, что я здесь. Свет гаснет. Что-то стучит по стеклу. Я больше не буду писать.\n\nНа последней странице, уже неразборчиво: «Если это защита, то от чего?...»'

LAB_DEFS["limit1"] = {
    "lab_id": "limit1",
    "label": "Предел-1",
    "location": "НИИ Агропром",
    "note_author": "Бунзова",
    "note_level2_text": _L1_FINAL_TEXT,
    "note_final_text": _L1_FINAL_TEXT,
    "notes": {**NOTES_L3, "doc_l3_all": _L1_DOC_ALL},  # история про полтергейста (документы этажа 1, один общий документ)
    "grid": _L1_GRID,
    "level_intros": {1: _L1_L1_INTRO, 2: _L1_L2_INTRO},
    "levels": {
        1: {
            "grid": _L1_GRID,
            "spawn": (2, 0),
            "exit_door": (2, 0),
            "door_lock": {"type": "none"},
            "rooms": {},
            "room_cells": {},
            "walkable": [(2, 0), (3, 0), (0, 1), (1, 1), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1), (7, 1), (0, 2), (1, 2), (2, 2), (3, 2), (4, 2), (5, 2), (6, 2), (7, 2), (0, 3), (1, 3), (2, 3), (3, 3), (4, 3), (5, 3), (6, 3), (7, 3), (8, 3), (0, 4), (1, 4), (2, 4), (3, 4), (4, 4), (5, 4), (6, 4), (7, 4), (8, 4), (2, 5), (3, 5), (4, 5), (5, 5), (6, 5), (7, 5), (8, 5), (1, 6), (2, 6), (3, 6), (4, 6), (5, 6), (6, 6), (7, 6), (1, 7), (2, 7), (3, 7), (4, 7), (5, 7), (6, 7), (7, 7), (2, 8), (3, 8), (4, 8), (5, 8), (6, 8), (7, 8), (8, 8)],
            "loot_cells": {},
            # 3 зоны лута (дроп по шансам тайника: патроны/аптечки/еда/вода).
            "loot_zones": {"3,2": "common", "6,2": "common", "1,7": "common"},
            # Документы-история (ничего не дают). Координаты — заглушка.
            "note_cells": {"5,2": "doc_l3_all"},
            "cover": [],
            "fog": True,
            "enemies": [
                {"pos": (1, 1), "type": "mutant", "kind": "poltergeist", "hp": 200, "damage_mult": 1.0, **_POLTER_DEFAULT},
                {"pos": (7, 1), "type": "mutant", "kind": "poltergeist", "hp": 200, "damage_mult": 1.0, **_POLTER_DEFAULT},
                {"pos": (4, 2), "type": "mutant", "kind": "poltergeist", "hp": 200, "damage_mult": 1.0, **_POLTER_DEFAULT},
                {"pos": (2, 3), "type": "mutant", "kind": "poltergeist", "hp": 200, "damage_mult": 1.0, **_POLTER_DEFAULT},
                {"pos": (6, 3), "type": "mutant", "kind": "poltergeist", "hp": 200, "damage_mult": 1.0, **_POLTER_DEFAULT},
                {"pos": (4, 6), "type": "mutant", "kind": "poltergeist", "hp": 200, "damage_mult": 1.0, **_POLTER_DEFAULT},
            ],
        },
        2: {
            "grid": _L1_GRID,
            "spawn": (8, 2),
            "exit_door": (4, 1),
            "door_lock": {"type": "boss_kill"},
            "rooms": {"boss_hall": "hostile"},
            "room_cells": {"boss_hall": _L1_FULL},
            "walkable": [(3, 0), (4, 0), (3, 1), (4, 1), (5, 1), (0, 2), (1, 2), (2, 2), (3, 2), (4, 2), (5, 2), (6, 2), (7, 2), (8, 2), (0, 3), (1, 3), (2, 3), (3, 3), (4, 3), (5, 3), (6, 3), (7, 3), (8, 3), (0, 4), (1, 4), (2, 4), (3, 4), (4, 4), (5, 4), (6, 4), (7, 4), (8, 4), (0, 5), (1, 5), (2, 5), (3, 5), (4, 5), (5, 5), (6, 5), (7, 5), (8, 5), (0, 6), (1, 6), (2, 6), (3, 6), (4, 6), (5, 6), (6, 6), (7, 6), (8, 6), (0, 7), (1, 7), (2, 7), (3, 7), (4, 7), (5, 7), (6, 7), (7, 7), (8, 7), (3, 8), (4, 8)],
            "loot_cells": {
                "4,1": "artifact_predel1",  # артефакт «Предел-1»
            },
            "loot_zones": {},
            "note_cells": {},
            "cover": [],
            "enemies": [
                {"pos": (4, 5), "type": "mutant", "kind": "poltergeist", "hp": 600, "damage_mult": 1.0, **_POLTER_BOSS},
            ],
        },
    },
    "ambush": {
        "grid": LAB_AMBUSH_GRID_SIZE,
        "spawn": (3, 6),
        "intro": AMBUSH_INTRO_TEXT,
        "count": 6,
        "weapons": ("СВДм-2", "Гаусс-пушка"),
        "armors": ("Костюм СЕВА", "Научный костюм"),
        "enemy_build": {
            "type": "npc",
            "kind": "dark_stalker",
            "hp": 40,
            "damage_mult": 1.4,
        },
    },
}
def _lab_def(lab_id: str = "limit1") -> dict[str, Any]:
    return LAB_DEFS[lab_id]


def _lab_level_cfg(lab_id: str, level: int) -> dict[str, Any]:
    return LAB_DEFS[lab_id]["levels"][int(level)]


def _ambush_cfg(lab_id: str = "limit1") -> dict[str, Any]:
    return LAB_DEFS[lab_id]["ambush"]


def _level_intro(lab_id: str, level: int) -> str:
    """Вступление к уровню: у каждой лабы свой текст, иначе общий LEVEL_INTROS."""
    lab_cfg = LAB_DEFS.get(str(lab_id)) or {}
    intro = (lab_cfg.get("level_intros") or {}).get(int(level))
    return str(intro or LEVEL_INTROS.get(int(level), ""))


# ---------------------------------------------------------------------------
# LabSession — dataclass, raid-совместимые поля + свойства для способностей мутантов.
# ---------------------------------------------------------------------------

@dataclass
class LabSession:
    session_id: str
    telegram_id: int
    lab_id: str = "limit1"
    label: str = "Предел-1"
    location: str = "Темная долина"
    player_ids: list[int] = field(default_factory=list)
    level: int = 1
    # "combat" | "transition" | "ambush_choice" | "ambush_combat" | "done"
    stage: str = "combat"
    finished: bool = False
    success: bool = False
    started_at: str | None = None
    turn_deadline: str | None = None
    turn_seq: int = 0
    positions: dict[str, list[int]] = field(default_factory=dict)
    hp: dict[str, int] = field(default_factory=dict)
    death_causes: dict[str, str] = field(default_factory=dict)
    death_killers: dict[str, str] = field(default_factory=dict)
    log: list[str] = field(default_factory=list)
    player_facing: str = "down"
    enemies: list[list[int]] = field(default_factory=list)
    enemy_types: list[str] = field(default_factory=list)
    enemy_kinds: list[str] = field(default_factory=list)
    enemy_weapons: list[str | None] = field(default_factory=list)
    enemy_hp: list[int] = field(default_factory=list)
    enemy_max_hp: list[int] = field(default_factory=list)
    enemy_damage_mults: list[float] = field(default_factory=list)
    enemy_params: list[dict[str, Any]] = field(default_factory=list)
    cover: list[list[int]] = field(default_factory=list)
    grid: int = LAB_GRID_SIZE
    rooms: dict[str, str] = field(default_factory=dict)
    collected: dict[str, bool] = field(default_factory=dict)
    opened_doors: list[str] = field(default_factory=list)
    boss_killed: bool = False
    ambush_state: str = "pending"
    message_ids: dict[str, int] = field(default_factory=dict)
    # Статистика прохождения вылазки (для итоговой плашки).
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def player(self) -> tuple[int, int]:
        return self.pos(self.telegram_id)

    def pos(self, player_id: int) -> tuple[int, int]:
        raw = self.positions.get(str(player_id), [0, 0])
        return int(raw[0]), int(raw[1])

    def set_pos(self, player_id: int, pos: tuple[int, int]) -> None:
        self.positions[str(player_id)] = [int(pos[0]), int(pos[1])]

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "telegram_id": int(self.telegram_id),
            "lab_id": self.lab_id,
            "label": self.label,
            "location": self.location,
            "player_ids": [int(x) for x in self.player_ids],
            "level": int(self.level),
            "stage": self.stage,
            "finished": bool(self.finished),
            "success": bool(self.success),
            "started_at": self.started_at,
            "turn_deadline": self.turn_deadline,
            "turn_seq": int(self.turn_seq),
            "positions": {str(k): [int(v[0]), int(v[1])] for k, v in self.positions.items()},
            "hp": {str(k): int(v) for k, v in self.hp.items()},
            "death_causes": dict(self.death_causes),
            "death_killers": dict(self.death_killers),
            "log": list(self.log),
            "player_facing": self.player_facing,
            "enemies": [list(p) for p in self.enemies],
            "enemy_types": list(self.enemy_types),
            "enemy_kinds": list(self.enemy_kinds),
            "enemy_weapons": list(self.enemy_weapons),
            "enemy_hp": [int(x) for x in self.enemy_hp],
            "enemy_max_hp": [int(x) for x in self.enemy_max_hp],
            "enemy_damage_mults": [float(x) for x in self.enemy_damage_mults],
            "enemy_params": [dict(p) for p in self.enemy_params],
            "cover": [list(p) for p in self.cover],
            "grid": int(self.grid),
            "rooms": dict(self.rooms),
            "collected": {str(k): bool(v) for k, v in self.collected.items()},
            "opened_doors": list(self.opened_doors),
            "boss_killed": bool(self.boss_killed),
            "ambush_state": self.ambush_state,
            "message_ids": {str(k): int(v) for k, v in self.message_ids.items()},
            "stats": dict(self.stats),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> LabSession:
        session = cls(
            session_id=str(raw.get("session_id") or ""),
            telegram_id=int(raw.get("telegram_id") or 0),
            lab_id=str(raw.get("lab_id") or "limit1"),
            label=str(raw.get("label") or "Предел-1"),
            location=str(raw.get("location") or "Темная долина"),
            player_ids=[int(x) for x in (raw.get("player_ids") or [])],
            level=int(raw.get("level") or 1),
            stage=str(raw.get("stage") or "combat"),
            finished=bool(raw.get("finished")),
            success=bool(raw.get("success")),
            started_at=raw.get("started_at"),
            turn_deadline=raw.get("turn_deadline"),
            turn_seq=int(raw.get("turn_seq") or 0),
            positions={str(k): [int(v[0]), int(v[1])] for k, v in (raw.get("positions") or {}).items()},
            hp={str(k): int(v) for k, v in (raw.get("hp") or {}).items()},
            death_causes={str(k): str(v) for k, v in (raw.get("death_causes") or {}).items()},
            death_killers={str(k): str(v) for k, v in (raw.get("death_killers") or {}).items()},
            log=[str(x) for x in (raw.get("log") or [])],
            player_facing=str(raw.get("player_facing") or "down"),
            enemies=[[int(p[0]), int(p[1])] for p in (raw.get("enemies") or [])],
            enemy_types=[str(x) for x in (raw.get("enemy_types") or [])],
            enemy_kinds=[str(x) for x in (raw.get("enemy_kinds") or [])],
            enemy_weapons=[(str(x) if x else None) for x in (raw.get("enemy_weapons") or [])],
            enemy_hp=[int(x) for x in (raw.get("enemy_hp") or [])],
            enemy_max_hp=[int(x) for x in (raw.get("enemy_max_hp") or [])],
            enemy_damage_mults=[float(x) for x in (raw.get("enemy_damage_mults") or [])],
            enemy_params=[dict(x) for x in (raw.get("enemy_params") or []) if isinstance(x, dict)],
            cover=[[int(p[0]), int(p[1])] for p in (raw.get("cover") or [])],
            grid=int(raw.get("grid") or LAB_GRID_SIZE),
            rooms={str(k): str(v) for k, v in (raw.get("rooms") or {}).items()},
            collected={str(k): bool(v) for k, v in (raw.get("collected") or {}).items()},
            opened_doors=[str(x) for x in (raw.get("opened_doors") or [])],
            boss_killed=bool(raw.get("boss_killed")),
            ambush_state=str(raw.get("ambush_state") or "pending"),
            message_ids={str(k): int(v) for k, v in (raw.get("message_ids") or {}).items()},
            stats=dict(raw.get("stats") or {}) if isinstance(raw.get("stats"), dict) else {},
        )
        if not session.player_ids and session.telegram_id:
            session.player_ids = [session.telegram_id]
        # Миграция: локация/название лабы всегда берутся из актуального LAB_DEFS,
        # чтобы старые сохранённые сессии (напр. Предел-1 на «Темной долине») рисовали
        # фон актуальной локации (НИИ Агропром).
        _lab_cfg = LAB_DEFS.get(session.lab_id) or {}
        if _lab_cfg.get("location"):
            session.location = str(_lab_cfg["location"])
        if _lab_cfg.get("label"):
            session.label = str(_lab_cfg["label"])
        return session


# ---------------------------------------------------------------------------
# Хранение: meta JSON + реестр активных.
# ---------------------------------------------------------------------------

def _session_key(telegram_id: int) -> str:
    return f"{LAB_SESSION_PREFIX}{int(telegram_id)}"


def _done_key(lab_id: str, telegram_id: int) -> str:
    return f"{LAB_DONE_PREFIX}{lab_id}:{int(telegram_id)}"


def get_lab_session(storage: Storage, telegram_id: int) -> LabSession | None:
    raw = storage.get_meta(_session_key(telegram_id))
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    try:
        return LabSession.from_dict(data)
    except Exception:
        storage.delete_meta(_session_key(telegram_id))
        return None


def save_lab_session(storage: Storage, session: LabSession) -> None:
    storage.set_meta(_session_key(session.telegram_id), json.dumps(session.to_dict(), ensure_ascii=False))
    _register_active(storage, session.telegram_id)


def clear_lab_session(storage: Storage, telegram_id: int) -> None:
    storage.delete_meta(_session_key(telegram_id))
    _unregister_active(storage, telegram_id)


def _register_active(storage: Storage, telegram_id: int) -> None:
    raw = storage.get_meta(LAB_ACTIVE_IDS_META)
    ids: list[int] = []
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                ids = [int(x) for x in parsed]
        except json.JSONDecodeError:
            ids = []
    tid = int(telegram_id)
    if tid not in ids:
        ids.append(tid)
    storage.set_meta(LAB_ACTIVE_IDS_META, json.dumps(ids, ensure_ascii=False))


def _unregister_active(storage: Storage, telegram_id: int) -> None:
    raw = storage.get_meta(LAB_ACTIVE_IDS_META)
    if not raw:
        return
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, list):
            return
        ids = [int(x) for x in parsed if int(x) != int(telegram_id)]
    except json.JSONDecodeError:
        return
    if ids:
        storage.set_meta(LAB_ACTIVE_IDS_META, json.dumps(ids, ensure_ascii=False))
    else:
        storage.delete_meta(LAB_ACTIVE_IDS_META)


def _mark_lab_done(storage: Storage, lab_id: str, telegram_id: int) -> None:
    storage.set_meta(_done_key(lab_id, telegram_id), "1")


def _save_turn(storage: Storage, session: LabSession, expected_seq: int) -> bool:
    from app.tactical_turn import save_turn_if_seq_ok

    return save_turn_if_seq_ok(
        storage,
        meta_key=_session_key(session.telegram_id),
        session=session,
        from_dict=LabSession.from_dict,
        save_fn=lambda st, sess: save_lab_session(st, sess),
        expected_seq=expected_seq,
    )


def _advance(session: LabSession) -> None:
    session.turn_seq += 1
    session.turn_deadline = _deadline_iso(LAB_TURN_SECONDS)


LAB_LOOT_KEYS_PREFIX = "lab:lootkeys:"


def mark_lab_found_items(storage: Storage, telegram_id: int, item_keys: list[str]) -> None:
    """Запомнить ключи предметов, добытых в лаборатории (для плашки в инвентаре)."""
    keys = [str(k) for k in item_keys if k]
    if not keys:
        return
    meta_key = f"{LAB_LOOT_KEYS_PREFIX}{int(telegram_id)}"
    raw = storage.get_meta(meta_key)
    current: list[str] = []
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                current = [str(x) for x in parsed if x]
        except (ValueError, TypeError):
            current = []
    changed = False
    for k in keys:
        if k not in current:
            current.append(k)
            changed = True
    if changed:
        storage.set_meta(meta_key, json.dumps(current, ensure_ascii=False))


def get_lab_found_item_keys(storage: Storage, telegram_id: int) -> set[str]:
    meta_key = f"{LAB_LOOT_KEYS_PREFIX}{int(telegram_id)}"
    raw = storage.get_meta(meta_key)
    if not raw:
        return set()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return {str(x) for x in parsed if x}
    except (ValueError, TypeError):
        pass
    return set()


def _lab_stat_bump(session: LabSession, key: str, delta: int = 1) -> None:
    """Инкремент числовой статистики вылазки (moves, shots, damage_dealt, ...)."""
    if delta == 0:
        return
    raw = session.stats.get(key, 0)
    try:
        cur = int(raw)
    except (TypeError, ValueError):
        cur = 0
    session.stats[key] = cur + int(delta)


def _lab_stat_add_loot(
    session: LabSession, item_key: str, qty: int = 1, *, pending: bool = False
) -> None:
    """Запомнить полученный лут (обычный или ожидающий выдачи после выхода)."""
    if qty <= 0:
        return
    field_key = "pending_loot" if pending else "loot_gained"
    bucket = session.stats.get(field_key)
    if not isinstance(bucket, list):
        bucket = []
        session.stats[field_key] = bucket
    for entry in bucket:
        if isinstance(entry, dict) and entry.get("key") == item_key:
            entry["qty"] = int(entry.get("qty", 0)) + int(qty)
            return
    bucket.append({"key": str(item_key), "qty": int(qty)})


def _lab_stat_add_ammo_spent(session: LabSession, ammo_key: str) -> None:
    if not ammo_key:
        return
    bucket = session.stats.get("ammo_spent")
    if not isinstance(bucket, dict):
        bucket = {}
        session.stats["ammo_spent"] = bucket
    bucket[ammo_key] = int(bucket.get(ammo_key, 0)) + 1


# ---------------------------------------------------------------------------
# Построение уровней / засады.
# ---------------------------------------------------------------------------

def _reset_enemies(session: LabSession) -> None:
    session.enemies = []
    session.enemy_types = []
    session.enemy_kinds = []
    session.enemy_weapons = []
    session.enemy_hp = []
    session.enemy_max_hp = []
    session.enemy_damage_mults = []
    session.enemy_params = []


def _load_level(session: LabSession, telegram_id: int, level: int, *, new_floor: bool = True) -> None:
    """Пересобрать поле под уровень level (вызов из старта/переходов)."""
    cfg = _lab_level_cfg(session.lab_id, level)
    session.level = int(level)
    session.grid = int(cfg.get("grid") or LAB_GRID_SIZE)
    session.stage = "transition" if new_floor else "combat"
    spawn = tuple(cfg.get("spawn") or (4, 8))
    session.positions = {str(telegram_id): [int(spawn[0]), int(spawn[1])]}
    session.player_facing = "down"
    _reset_enemies(session)
    session.cover = [list(c) for c in (cfg.get("cover") or [])]
    session.rooms = dict(cfg.get("rooms") or {})
    for edef in cfg.get("enemies") or []:
        pos = tuple(edef["pos"])
        session.enemies.append([int(pos[0]), int(pos[1])])
        session.enemy_types.append(str(edef.get("type") or "mutant"))
        session.enemy_kinds.append(str(edef.get("kind") or "blind_dog"))
        session.enemy_weapons.append(str(edef["weapon"]) if edef.get("weapon") else None)
        hp = int(edef.get("hp") or 0) or default_hp_for_kind(str(edef.get("kind") or "blind_dog"))
        session.enemy_hp.append(hp)
        session.enemy_max_hp.append(hp)
        session.enemy_damage_mults.append(float(edef.get("damage_mult") or 1.0))
        session.enemy_params.append({
            k: edef.get(k)
            for k in ("attack_range", "attack_damage", "aoe_radius")
            if edef.get(k) is not None
        })
    session.log = []


def _spawn_ambush(session: LabSession, telegram_id: int) -> None:
    cfg = _ambush_cfg(session.lab_id)
    session.grid = int(cfg.get("grid") or LAB_AMBUSH_GRID_SIZE)
    session.stage = "ambush_combat"
    session.ambush_state = "fought"
    spawn = tuple(cfg.get("spawn") or (3, 6))
    session.positions = {str(telegram_id): [int(spawn[0]), int(spawn[1])]}
    session.player_facing = "down"
    _reset_enemies(session)
    session.cover = []
    session.rooms = {}
    build = dict(cfg.get("enemy_build") or {})
    weapons = tuple(cfg.get("weapons") or ("СВДм-2", "Гаусс-пушка"))
    count = int(cfg.get("count") or 6)
    forbidden: set[tuple[int, int]] = {spawn}
    cells = spawn_edge_positions(session.grid, count, forbidden)
    for i, cell in enumerate(cells):
        session.enemies.append([int(cell[0]), int(cell[1])])
        session.enemy_types.append(str(build.get("type") or "npc"))
        session.enemy_kinds.append(str(build.get("kind") or "dark_stalker"))
        session.enemy_weapons.append(weapons[i % len(weapons)])
        hp = int(build.get("hp") or 40)
        session.enemy_hp.append(hp)
        session.enemy_max_hp.append(hp)
        session.enemy_damage_mults.append(float(build.get("damage_mult") or 1.4))
        session.enemy_params.append({})
    session.log = []


# ---------------------------------------------------------------------------
# Утилиты поля.
# ---------------------------------------------------------------------------

def _cover_set(session: LabSession) -> set[tuple[int, int]]:
    return {(int(c[0]), int(c[1])) for c in session.cover}


def _enemy_cells(session: LabSession) -> set[tuple[int, int]]:
    return {(int(e[0]), int(e[1])) for e in session.enemies}


def _level_walkable(session: LabSession) -> set[tuple[int, int]]:
    if session.stage == "ambush_combat":
        return set()
    cfg = _lab_level_cfg(session.lab_id, session.level)
    return {(int(c[0]), int(c[1])) for c in (cfg.get("walkable") or [])}


def _is_walkable(session: LabSession, cell: tuple[int, int]) -> bool:
    if session.stage == "ambush_combat":
        return 0 <= cell[0] < session.grid and 0 <= cell[1] < session.grid
    if cell not in _level_walkable(session):
        return False
    # Запертые комнаты недоступны и игроку, и врагам: иначе мутанты
    # разбредались бы по закрытым комнатам и ломали триггер ключ-карты.
    if session.stage == "combat":
        cfg = _lab_level_cfg(session.lab_id, session.level)
        if _locked_room_at(session, cfg, cell):
            return False
    return True


def _blocked_field_cells(session: LabSession) -> set[tuple[int, int]]:
    """Клетки вне проходимого поля (стены/фон карты) — враги туда не ходят."""
    if session.stage == "ambush_combat":
        return set()
    return {
        (x, y)
        for x in range(session.grid)
        for y in range(session.grid)
        if not _is_walkable(session, (x, y))
    }


def _locked_room_at(
    session: LabSession, cfg: dict[str, Any], cell: tuple[int, int]
) -> str | None:
    """Ключ комнаты, в которую вход ещё закрыт условием locked_rooms.

    cfg["locked_rooms"] = {"docs_room": "keycard", ...} — пока условие
    (session.collected["keycard"], session.boss_killed) не выполнено, клетка
    такой комнаты считается закрытой дверью.
    """
    locked = cfg.get("locked_rooms") or {}
    if not locked:
        return None
    room_cells = cfg.get("room_cells") or {}
    for room_key, condition in locked.items():
        cells = {
            (int(c[0]), int(c[1])) for c in (room_cells.get(str(room_key)) or [])
        }
        if cell not in cells:
            continue
        if str(condition) == "keycard" and session.collected.get("keycard"):
            return None
        if str(condition) == "boss_killed" and session.boss_killed:
            return None
        return str(room_key)
    return None


def _enemy_mult(session: LabSession, index: int) -> float:
    if index < len(session.enemy_damage_mults):
        return float(session.enemy_damage_mults[index])
    return 1.0


def _enemy_index_at(session: LabSession, cell: tuple[int, int]) -> int | None:
    for i, pos in enumerate(session.enemies):
        if int(pos[0]) == cell[0] and int(pos[1]) == cell[1]:
            return i
    return None


def _enemy_label(kind: str, *, npc: bool) -> str:
    if npc:
        return killer_label_for_kind(kind, npc=True)
    return MUTANT_KIND_LABELS.get(kind, killer_label_for_kind(kind, npc=False))


def _remove_enemy_at_index(session: LabSession, idx: int) -> str:
    kind = session.enemy_kinds[idx] if idx < len(session.enemy_kinds) else "mutant"
    etype = session.enemy_types[idx] if idx < len(session.enemy_types) else "mutant"
    session.enemies.pop(idx)
    if idx < len(session.enemy_types):
        session.enemy_types.pop(idx)
    if idx < len(session.enemy_kinds):
        session.enemy_kinds.pop(idx)
    if idx < len(session.enemy_weapons):
        session.enemy_weapons.pop(idx)
    if idx < len(session.enemy_hp):
        session.enemy_hp.pop(idx)
    if idx < len(session.enemy_max_hp):
        session.enemy_max_hp.pop(idx)
    if idx < len(session.enemy_damage_mults):
        session.enemy_damage_mults.pop(idx)
    if idx < len(session.enemy_params):
        session.enemy_params.pop(idx)
    # Босс уровня: победа → дверь открывается сама.
    # Первый враг в конфиге уровня с дверью boss_kill — всегда босс
    # (гигант/бюрер/полтер-босс и т.п.).
    _lvl_cfg = _lab_level_cfg(session.lab_id, session.level)
    _lock_type = str((_lvl_cfg.get("door_lock") or {}).get("type") or "none")
    if kind in ("giant", "burer") or (
        int(idx) == 0 and (_lock_type == "boss_kill" or int(session.level) == 3)
    ):
        session.boss_killed = True
    return _enemy_label(kind, npc=etype == "npc")


def _update_triggers(storage: Storage, session: LabSession) -> None:
    """Флаги прогресса по зачистке (ключ-карта уровня 1)."""
    if session.stage != "combat":
        return
    cfg = _lab_level_cfg(session.lab_id, session.level)
    if session.level == 1 and not session.collected.get("keycard"):
        key_room = str(cfg.get("key_room") or "")
        if key_room:
            # Ключ-карта лежит в конкретной комнате: достаточно зачистить её.
            room_cells = {
                (int(c[0]), int(c[1]))
                for c in ((cfg.get("room_cells") or {}).get(key_room) or [])
            }
            room_cleared = not any(
                (int(e[0]), int(e[1])) in room_cells for e in session.enemies
            )
        else:
            room_cleared = not session.enemies
        if room_cleared:
            session.collected["keycard"] = True
            cleared_room = key_room or "left_hostile"
            if cleared_room in session.rooms:
                session.rooms[cleared_room] = "cleared"
            session.log.append(
                str(
                    cfg.get("keycard_log")
                    or "🗝 Ты нашёл ключ-карту у усиленных бойцов Монолита."
                )
            )
    _lock_type_u = str((cfg.get("door_lock") or {}).get("type") or "none")
    if (
        (session.level == 3 or _lock_type_u == "boss_kill")
        and session.boss_killed
        and not session.collected.get("boss_cleared")
    ):
        session.collected["boss_cleared"] = True
        if "boss_hall" in session.rooms:
            session.rooms["boss_hall"] = "cleared"
        session.log.append("👹 Образец уничтожен — дверь к награде открылась.")


def _apply_damage_to_player(
    session: LabSession,
    dmg: int,
    *,
    cause: str,
    killer_name: str,
    player_id: int | None = None,
) -> None:
    key = str(session.telegram_id if player_id is None else player_id)
    if int(dmg) > 0 and key == str(session.telegram_id):
        _lab_stat_bump(session, "damage_taken", int(dmg))
    new_hp = max(0, session.hp.get(key, 0) - dmg)
    session.hp[key] = new_hp
    if new_hp <= 0 and not session.death_killers.get(key):
        session.death_causes[key] = cause
        session.death_killers[key] = killer_name


# ---------------------------------------------------------------------------
# Урон: лаб-слой поверх существующих функций (tactical_combat / mutant_abilities).
# ---------------------------------------------------------------------------

def _enemy_attack_param(session: LabSession, pos: tuple[int, int], key: str, default):
    """Параметр конкретного врага (по позиции) из session.enemy_params."""
    params = getattr(session, "enemy_params", None) or []
    for i, raw in enumerate(session.enemies):
        if (int(raw[0]), int(raw[1])) != (int(pos[0]), int(pos[1])):
            continue
        if i < len(params) and isinstance(params[i], dict) and params[i].get(key) is not None:
            return params[i][key]
    return default


def _mutant_attack_damage(
    session: LabSession,
    character: Character | None,
    *,
    kind: str,
    pos: tuple[int, int],
    mult: float,
    ranged: bool = False,
) -> tuple[int, str]:
    """Урон мутанта: база → mutant_damage_multiplier → apply_incoming_damage → × damage_mult."""
    side = relative_attack_side(session.player_facing, session.player, pos)
    if kind == "poltergeist":
        # Урон полтера задаётся параметром врага (обычный — 9, босс — 15),
        # по умолчанию 9. Бьёт по площади вокруг себя, а не по дистанции.
        mg = int(_enemy_attack_param(session, pos, "attack_damage", 9))
        if character is not None:
            mg = apply_incoming_damage(mg, character, min_damage=1)
        mg = max(1, int(round(mg * mult))) if mg > 0 and mult > 0 else 0
        return mg, side
    base_lo, base_hi = LAB_MUTANT_BASE_DAMAGE
    raw = random.randint(base_lo, base_hi)
    raw = max(1, int(raw * mutant_damage_multiplier(kind, side, session.enemy_kinds)))
    if ranged:
        raw = max(1, int(raw * 0.72))
    dmg = apply_incoming_damage(raw, character, min_damage=1) if character is not None else raw
    dmg = max(8, int(round(dmg * mult))) if dmg > 0 and mult > 0 else 0
    return dmg, side


def _mutant_attack(
    storage: Storage,
    session: LabSession,
    character: Character | None,
    *,
    kind: str,
    pos: tuple[int, int],
    mult: float,
    ranged: bool = False,
) -> str:
    tid = session.telegram_id
    # Полтергейст бьёт по площади вокруг себя (AoE): задевает всех игроков
    # в радиусе aoe_radius (по умолчанию 3 клетки) от своей позиции.
    if kind == "poltergeist":
        aoe = int(_enemy_attack_param(session, pos, "aoe_radius", 3))
        hit_ids: list[int] = []
        for pid_raw, ppos in session.positions.items():
            try:
                pid = int(pid_raw)
            except (TypeError, ValueError):
                continue
            if max(abs(int(ppos[0]) - int(pos[0])), abs(int(ppos[1]) - int(pos[1]))) <= aoe:
                hit_ids.append(pid)
        if not hit_ids:
            hit_ids = [tid]
        parts: list[str] = []
        for pid in hit_ids:
            dmg, side = _mutant_attack_damage(
                session,
                character,
                kind=kind,
                pos=pos,
                mult=mult,
                ranged=ranged,
            )
            rad = mutant_extra_radiation(kind, side)
            if rad > 0:
                try:
                    storage.adjust_survival(pid, radiation_delta=rad)
                except Exception:
                    rad = 0
            _apply_damage_to_player(
                session,
                dmg,
                cause="mutant",
                killer_name=_enemy_label(kind, npc=False),
                player_id=pid,
            )
            side_txt = ATTACK_SIDE_LABEL.get(side, side)
            rad_txt = f" ☢+{rad}" if rad else ""
            phrase = encounter_phrase_for_kind(kind, npc=False)
            ranged_txt = "Удар" if ranged else "Бой"
            if dmg <= 0:
                parts.append(f"{ranged_txt} {phrase} ({side_txt}): броня сбила удар.{rad_txt}")
            else:
                parts.append(f"{ranged_txt} {phrase} ({side_txt}): −{dmg} HP.{rad_txt}")
        return (" ".join(parts)) if len(parts) == 1 else ("По площади: " + "; ".join(parts))
    dmg, side = _mutant_attack_damage(
        session,
        character,
        kind=kind,
        pos=pos,
        mult=mult,
        ranged=ranged,
    )
    rad = mutant_extra_radiation(kind, side)
    if rad > 0:
        try:
            storage.adjust_survival(tid, radiation_delta=rad)
        except Exception:
            rad = 0
    _apply_damage_to_player(session, dmg, cause="mutant", killer_name=_enemy_label(kind, npc=False))
    side_txt = ATTACK_SIDE_LABEL.get(side, side)
    rad_txt = f" ☢+{rad}" if rad else ""
    phrase = encounter_phrase_for_kind(kind, npc=False)
    ranged_txt = "Удар" if ranged else "Бой"
    if dmg <= 0:
        return f"{ranged_txt} {phrase} ({side_txt}): броня сбила удар.{rad_txt}"
    return f"{ranged_txt} {phrase} ({side_txt}): −{dmg} HP.{rad_txt}"


def _npc_melee_attack(
    session: LabSession,
    character: Character | None,
    *,
    kind: str,
    weapon: str | None,
    mult: float,
) -> str:
    raw = npc_weapon_damage(weapon or "ПМ")
    dmg = apply_incoming_damage(raw, character, min_damage=1) if character is not None else raw
    dmg = max(20, int(round(dmg * mult))) if dmg > 0 and mult > 0 else 0
    _apply_damage_to_player(session, dmg, cause="npc", killer_name=_enemy_label(kind, npc=True))
    phrase = encounter_phrase_for_kind(kind, npc=True)
    if dmg <= 0:
        return f"Бой {phrase}: броня сбила удар."
    return f"Бой {phrase}: −{dmg} HP."


def _direction_to(origin: tuple[int, int], target: tuple[int, int]) -> str | None:
    ox, oy = origin
    tx, ty = target
    if ox == tx:
        return "down" if ty > oy else "up"
    if oy == ty:
        return "right" if tx > ox else "left"
    return None


def _npc_shots(storage: Storage, session: LabSession) -> list[str]:
    """Огонь НПС: npc_weapon_damage → apply_incoming_damage → × damage_mult лабы.

    Дополнительно умножается на админ-множитель урона НПС («уроннпс лабы 0.5»).
    """
    from app.admin_gameplay import lab_damage_multiplier

    admin_mult = lab_damage_multiplier(storage, session.lab_id)
    notes: list[str] = []
    tid = session.telegram_id
    player_pos = session.pos(tid)
    cover = _cover_set(session)
    character = storage.get_character(tid, refresh_energy=False)
    for i, pos_raw in enumerate(session.enemies):
        if i >= len(session.enemy_types) or session.enemy_types[i] != "npc":
            continue
        if random.random() > LAB_NPC_SHOOT_CHANCE:
            continue
        pos = (int(pos_raw[0]), int(pos_raw[1]))
        weapon = session.enemy_weapons[i] if i < len(session.enemy_weapons) else "ПМ"
        weapon = weapon or "ПМ"
        direction = _direction_to(pos, player_pos)
        if direction is None:
            continue
        hit_cell, _kind = ray_cast_first_hit(
            pos,
            direction,
            grid=session.grid,
            max_range=weapon_shoot_range(weapon),
            blockers=cover,
            targets={player_pos: str(tid)},
        )
        if hit_cell is None or hit_cell != player_pos:
            continue
        if cover_blocks_shot(player_pos, cover):
            continue
        raw = npc_weapon_damage(weapon)
        extra = extra_armor_from_cell(player_pos, set())
        pre = apply_armor_bonus(raw, extra)
        if character is not None:
            dmg = apply_incoming_damage(pre, character, min_damage=1)
        else:
            dmg = pre
        mult = _enemy_mult(session, i) * admin_mult
        dmg = max(10, int(round(dmg * mult))) if dmg > 0 and mult > 0 else 0
        _apply_damage_to_player(session, dmg, cause="npc", killer_name=_enemy_label(
            session.enemy_kinds[i] if i < len(session.enemy_kinds) else "dark_stalker", npc=True
        ))
        if dmg <= 0:
            notes.append(f"Вражеский огонь ({weapon}): броня сбила удар.")
        else:
            notes.append(f"Вражеский огонь ({weapon}): −{dmg} HP.")
    return notes


def _controller_passives(storage: Storage, session: LabSession) -> list[str]:
    """Пассив контролёра в лабе (как в квестовых вылазках): аура −HP и сбой взгляда."""
    if "controller" not in session.enemy_kinds:
        return []
    notes = apply_controller_aura_to_hp_map(
        session.hp,
        session.player_ids,
        session.enemy_kinds,
        death_causes=session.death_causes,
        death_killers=session.death_killers,
    )
    notes.extend(apply_mutant_turn_effects(storage, session.telegram_id, session))
    return notes


def _mutant_step(
    storage: Storage,
    session: LabSession,
    character: Character | None,
    *,
    kind: str,
    pos: tuple[int, int],
    player_pos: tuple[int, int],
    occupied: set[tuple[int, int]],
    player_cells: set[tuple[int, int]],
    notes: list[str],
    mult: float,
) -> tuple[int, int]:
    if mutant_can_melee_attack(session, kind, pos):
        notes.append(_mutant_attack(storage, session, character, kind=kind, pos=pos, mult=mult))
        return pos
    if mutant_can_ranged_attack(session, kind, pos):
        notes.append(_mutant_attack(storage, session, character, kind=kind, pos=pos, mult=mult, ranged=True))
        return pos
    if not mutant_should_move_when_chasing(session, kind, pos):
        return pos
    target = mutant_chase_target(session, kind)
    candidates = [
        cell
        for cell in mutant_hostile_move_candidates(kind, pos, session.grid)
        if cell not in occupied and cell not in player_cells and _is_walkable(session, cell)
    ]
    step = mutant_pick_move_step(session, kind, pos, target, candidates)
    if step is None or step == pos:
        return pos
    # Псевдособака: второй рывок по той же прямой (как в квестовых вылазках).
    extra = mutant_extra_move_step(
        kind,
        pos,
        step,
        target,
        grid=session.grid,
        occupied=occupied,
        player_pos=player_pos,
    )
    return extra or step


def _npc_step(
    session: LabSession,
    character: Character | None,
    *,
    kind: str,
    pos: tuple[int, int],
    weapon: str | None,
    player_pos: tuple[int, int],
    occupied: set[tuple[int, int]],
    player_cells: set[tuple[int, int]],
    notes: list[str],
    mult: float,
) -> tuple[int, int]:
    if manhattan_distance(pos, player_pos) == 1:
        notes.append(_npc_melee_attack(session, character, kind=kind, weapon=weapon, mult=mult))
        return pos
    if random.random() > LAB_NPC_MOVE_CHANCE:
        return pos
    return best_step_toward(
        pos,
        player_pos,
        grid=session.grid,
        blocked=set(occupied) | _blocked_field_cells(session),
        forbidden=player_cells,
    )


def _hostile_turn(storage: Storage, session: LabSession) -> list[str]:
    """Ход врагов: мутанты (свои способности) + НПС (движение и стрельба)."""
    from app.admin_gameplay import lab_damage_multiplier

    notes: list[str] = []
    tid = session.telegram_id
    player_pos = session.pos(tid)
    player_cells: set[tuple[int, int]] = {player_pos}
    character = storage.get_character(tid, refresh_energy=False)
    occupied = _enemy_cells(session)
    admin_npc_mult = lab_damage_multiplier(storage, session.lab_id)

    moved: list[list[int]] = []
    for i, pos_raw in enumerate(session.enemies):
        pos = (int(pos_raw[0]), int(pos_raw[1]))
        etype = session.enemy_types[i] if i < len(session.enemy_types) else "mutant"
        kind = session.enemy_kinds[i] if i < len(session.enemy_kinds) else "blind_dog"
        weapon = session.enemy_weapons[i] if i < len(session.enemy_weapons) else None
        mult = _enemy_mult(session, i)
        if etype != "mutant":
            # НПС: админ-множитель урона («уроннпс лабы X», «уроннпс лаба2 Y»).
            mult *= admin_npc_mult
        occupied.discard(pos)
        if etype == "mutant":
            nxt = _mutant_step(
                storage,
                session,
                character,
                kind=kind,
                pos=pos,
                player_pos=player_pos,
                occupied=occupied,
                player_cells=player_cells,
                notes=notes,
                mult=mult,
            )
        else:
            nxt = _npc_step(
                session,
                character,
                kind=kind,
                pos=pos,
                weapon=weapon,
                player_pos=player_pos,
                occupied=occupied,
                player_cells=player_cells,
                notes=notes,
                mult=mult,
            )
        moved.append([int(nxt[0]), int(nxt[1])])
        occupied.add(nxt)
    session.enemies = moved
    notes.extend(_npc_shots(storage, session))
    notes.extend(_controller_passives(storage, session))
    return notes


# ---------------------------------------------------------------------------
# Финализация.
# ---------------------------------------------------------------------------

def _lab_stat_mark_lost_pending(session: LabSession) -> None:
    """Отложенная награда потеряна (игрок сдал артефакт)."""
    pending = session.stats.get("pending_loot")
    if isinstance(pending, list) and pending:
        session.stats["lost_loot"] = [dict(e) for e in pending if isinstance(e, dict)]
        session.stats["pending_loot"] = []


def _apply_lab_pending_rewards(storage: Storage, session: LabSession) -> list[str]:
    """Выдать отложенную награду в инвентарь. Возвращает строки для итога."""
    tid = session.telegram_id
    pending = session.stats.get("pending_loot")
    if not isinstance(pending, list) or not pending:
        return []
    notes: list[str] = []
    for entry in pending:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "")
        qty = int(entry.get("qty") or 0)
        if not key or qty <= 0:
            continue
        storage.add_item(tid, key, qty)
        _lab_stat_add_loot(session, key, qty)
        mark_lab_found_items(storage, tid, [key])
        label = ITEM_LABELS.get(key, key)
        notes.append(f"{label} x{qty}")
    session.stats["pending_loot"] = []
    return notes


def _apply_lab_wear(storage: Storage, session: LabSession) -> list[str]:
    """Износ снаряжения и артефактов по итогам вылазки."""
    tid = session.telegram_id
    moves = int(session.stats.get("moves") or 0)
    shots = int(session.stats.get("shots") or 0)
    weapon_loss = min(12, 1 + moves // 12 + shots // 10)
    armor_loss = min(9, moves // 15)
    notes: list[str] = []
    try:
        from app.game_logic import _apply_durability_decay
        decay_text = _apply_durability_decay(storage, tid, weapon_loss=weapon_loss, armor_loss=armor_loss)
        if decay_text:
            cleaned = decay_text.strip().lstrip("\n")
            if cleaned.startswith("Износ: "):
                cleaned = cleaned[len("Износ: "):]
            notes.append(cleaned)
    except Exception:
        pass
    try:
        from app.artifact_features import apply_quest_artifact_wear
        art_notes = apply_quest_artifact_wear(storage, tid)
        notes.extend(art_notes)
    except Exception:
        pass
    return notes


def format_lab_summary(
    session: LabSession,
    *,
    success: bool,
    rewards: list[str] | None = None,
    wear_notes: list[str] | None = None,
) -> str:
    """Итоговая статистика вылазки для сообщения о завершении."""
    st = session.stats or {}
    moves = int(st.get("moves") or 0)
    shots = int(st.get("shots") or 0)
    hits = int(st.get("hits") or 0)
    melee = int(st.get("melee_hits") or 0)
    dealt = int(st.get("damage_dealt") or 0)
    taken = int(st.get("damage_taken") or 0)
    medkits = int(st.get("medkits_used") or 0)
    ticks = int(session.turn_seq or 0)
    ammo = st.get("ammo_spent") if isinstance(st.get("ammo_spent"), dict) else {}
    ammo_total = sum(int(v) for v in ammo.values())
    lines = ["📊 Итоги вылазки:"]
    lines.append(f"• Ходов: {ticks} · шагов: {moves}")
    lines.append(f"• Выстрелов: {shots} (попаданий: {hits}) · ближний бой: {melee}")
    lines.append(f"• Нанесено урона: {dealt} · получено: {taken}")
    lines.append(f"• Потрачено патронов: {ammo_total}")
    lines.append(f"• Использовано аптечек: {medkits}")
    loot = st.get("loot_gained") if isinstance(st.get("loot_gained"), list) else []
    if loot:
        parts = []
        for e in loot:
            if not isinstance(e, dict):
                continue
            k = str(e.get("key") or "")
            q = int(e.get("qty") or 0)
            if k and q > 0:
                parts.append(f"{ITEM_LABELS.get(k, k)} x{q}")
        if parts:
            lines.append("• Забрано из лабы: " + ", ".join(parts))
    lost = st.get("lost_loot") if isinstance(st.get("lost_loot"), list) else []
    if lost:
        parts = []
        for e in lost:
            if not isinstance(e, dict):
                continue
            k = str(e.get("key") or "")
            q = int(e.get("qty") or 0)
            if k and q > 0:
                parts.append(f"{ITEM_LABELS.get(k, k)} x{q}")
        if parts:
            lines.append("• Потеряно: " + ", ".join(parts))
    if wear_notes:
        lines.append("• Износ:")
        for note in wear_notes:
            lines.append(f"  {note}")
    if not success:
        lines.append("• Вылазка провалена — награды не получены.")
    return "\n".join(lines)


def _finalize_lab_success(
    storage: Storage,
    session: LabSession,
    *,
    text: str,
    grant_pending: bool = True,
) -> ActionResult:
    tid = session.telegram_id
    finalize_group_tactical_hp(
        storage,
        session,
        cause_default="lab",
        commit_field_deaths=False,
    )
    rewards: list[str] = []
    if grant_pending:
        rewards = _apply_lab_pending_rewards(storage, session)
    wear_notes = _apply_lab_wear(storage, session)
    _mark_lab_done(storage, session.lab_id, tid)
    session.finished = True
    session.success = True
    session.stage = "done"
    summary = format_lab_summary(session, success=True, rewards=rewards, wear_notes=wear_notes)
    body = f"{text}\n\n{summary}"
    save_lab_session(storage, session)
    clear_lab_session(storage, tid)
    return ActionResult(True, body, payload={"lab_done": True, "lab_active": False})


def _finalize_lab_fail(
    storage: Storage,
    session: LabSession,
    *,
    reason: str,
    cause: str = "lab",
    killer_name: str | None = None,
) -> ActionResult:
    tid = session.telegram_id
    if session.stage == "ambush_combat":
        session.ambush_state = "lost"
    session.finished = True
    session.success = False
    session.stage = "done"
    save_lab_session(storage, session)
    clear_lab_session(storage, tid)
    finalize_group_tactical_hp(
        storage,
        session,
        cause_default=cause,
        commit_field_deaths=True,
    )
    _ = killer_name
    _lab_stat_mark_lost_pending(session)
    summary = format_lab_summary(session, success=False)
    body = f"{reason}\n\n{summary}"
    return ActionResult(
        False,
        body,
        payload={
            "lab_dead": True,
            "lab_active": False,
            "death_location": session.location,
            "death_cause": cause,
        },
    )


def _check_end(storage: Storage, session: LabSession) -> ActionResult | None:
    tid = session.telegram_id
    if session.hp.get(str(tid), 0) <= 0:
        cause = session.death_causes.get(str(tid), "lab")
        return _finalize_lab_fail(
            storage,
            session,
            reason=(
                f"Ты пал в «{session.label}» на уровне {session.level}.\n"
                "Медики заберут тебя на базу — артефакт придётся доставать заново."
            ),
            cause=cause,
            killer_name=session.death_killers.get(str(tid)),
        )
    if session.stage == "ambush_combat" and not session.enemies:
        return _finalize_ambush_win(storage, session)
    return None


def _finalize_ambush_win(storage: Storage, session: LabSession) -> ActionResult:
    session.ambush_state = "won"
    text = (
        "🏆 Засада отбита! Шесть хай-сталкеров лежат в пыли.\n"
        f"Ты выходишь из «{session.label}» с наградой (лут с трупов — уже в инвентаре).\n"
        f"✅ Лаборатория «{session.label}» пройдена."
    )
    return _finalize_lab_success(storage, session, text=text)


# ---------------------------------------------------------------------------
# Старт / переходы / интеракции.
# ---------------------------------------------------------------------------

def start_lab(storage: Storage, telegram_id: int, lab_id: str = "limit1") -> ActionResult:
    player = storage.get_character(telegram_id, refresh_energy=False)
    if player is None:
        return ActionResult(False, "Сначала создай персонажа через /start.")
    if _is_dead(player):
        return ActionResult(False, _dead_block_text())
    if is_traveling(player):
        return ActionResult(False, "Нельзя идти в лабораторию в пути.")

    session = get_lab_session(storage, telegram_id)
    if session is not None:
        player = storage.get_character(telegram_id, refresh_energy=False) or player
        image = render_lab_for_player(storage, telegram_id, session, player)
        return ActionResult(
            True,
            f"Продолжай вылазку в «{session.label}».",
            payload={
                "lab_image": image,
                "lab_active": True,
                "lab_stage": session.stage,
                "caption": lab_status_caption(session, player),
            },
        )

    lab_cfg = _lab_def(lab_id)
    if player.location != lab_cfg["location"]:
        return ActionResult(False, f"Лаборатория доступна только из «{lab_cfg['location']}».")
    if lab_id == "limit3":
        _have_key = int(player.inventory.get("predel3_key", 0))
        if _have_key <= 0:
            return ActionResult(False, "Вход в «Предел-3» закрыт. Нужен «Ключ-карта Предела-3» — его изредка выбрасывает из обломков упавшего вертолёта.")

    from app.player_busy import player_busy_reason

    busy = player_busy_reason(storage, telegram_id, skip="lab", auto_recover=False)
    if busy:
        return ActionResult(False, busy)

    if not storage.spend_energy(telegram_id, LAB_ENERGY_COST):
        return ActionResult(False, f"Не хватает энергии для входа в лабораторию (нужно {LAB_ENERGY_COST}).")

    if lab_id == "limit3":
        storage.remove_item(telegram_id, "predel3_key", 1)
    session = LabSession(
        session_id=uuid.uuid4().hex[:12],
        telegram_id=int(telegram_id),
        player_ids=[int(telegram_id)],
        lab_id=lab_id,
        label=str(lab_cfg.get("label") or "Предел-1"),
        location=str(lab_cfg.get("location") or "Темная долина"),
        started_at=_utc_now().isoformat(),
    )
    session.hp[str(telegram_id)] = int(player.health)
    _load_level(session, telegram_id, 1, new_floor=False)
    session.log.append(
        str(
            lab_cfg.get("start_log")
            or "Уровень 1: коридор и комнаты. В одной из комнат — усиленные бойцы Монолита с ключ-картой."
        )
    )
    save_lab_session(storage, session)
    player = storage.get_character(telegram_id, refresh_energy=False) or player
    image = render_lab_for_player(storage, telegram_id, session, player)
    level_intro = str(
        lab_cfg.get("start_intro")
        or (
            f"🧪 «{session.label}»: лаборатория в «{session.location}».\n"
            "Уровень 1: коридор и комнаты. Зачисти комнату с усиленными бойцами Монолита — "
            "у них ключ-карта (помечается сама, это не предмет). Открой дверь в конце коридора.\n"
            "Зелёные отметки — лут, синяя рамка — дверь. Враги имеют HP — стреляй несколько раз."
        )
    )
    return ActionResult(
        True,
        f"Энергия −{LAB_ENERGY_COST}.\n" + level_intro,
        payload={
            "lab_image": image,
            "lab_active": True,
            "lab_started": True,
            "lab_stage": session.stage,
            "caption": lab_status_caption(session, player),
        },
    )


def lab_abandon(storage: Storage, telegram_id: int) -> ActionResult:
    session = get_lab_session(storage, telegram_id)
    if session is None:
        return ActionResult(False, "Активной вылазки в «Предел-1» нет.")
    from app.tactical_hp import sync_session_hp_to_db

    sync_session_hp_to_db(storage, telegram_id, int(session.hp.get(str(telegram_id), 0)), force=True)
    clear_lab_session(storage, telegram_id)
    return ActionResult(
        True,
        f"Ты свалил из «{session.label}». Добытые предметы остаются в инвентаре.",
        payload={"lab_active": False},
    )


def lab_move(storage: Storage, telegram_id: int, direction: str) -> ActionResult:
    session = get_lab_session(storage, telegram_id)
    if session is None:
        return ActionResult(False, "Нет активной вылазки в «Предел-1».")
    if session.stage not in ("combat", "ambush_combat"):
        return ActionResult(False, "Сейчас нельзя передвигаться.")
    if session.hp.get(str(telegram_id), 0) <= 0:
        return ActionResult(False, "Ты без сознания.")
    delta = MOVE_DELTAS.get(direction)
    if delta is None:
        return ActionResult(False, "Некорректное направление.")
    turn_seq = session.turn_seq
    cfg = _lab_level_cfg(session.lab_id, session.level)
    pos = session.pos(telegram_id)
    nxt = (pos[0] + delta[0], pos[1] + delta[1])
    if not (0 <= nxt[0] < session.grid and 0 <= nxt[1] < session.grid):
        return _frame_result(session, telegram_id, "Край поля.")
    if nxt in _enemy_cells(session):
        return _frame_result(session, telegram_id, "Клетка занята врагом — отстреливайся.")
    if session.stage == "combat" and _locked_room_at(session, cfg, nxt):
        hint = str(
            cfg.get("locked_room_hint")
            or "Дверь заперта: сначала зачисти комнату с учёными."
        )
        return _frame_result(session, telegram_id, hint)
    if not _is_walkable(session, nxt):
        return _frame_result(session, telegram_id, "Там стена.")

    player = storage.get_character(telegram_id, refresh_energy=False)
    session.set_pos(telegram_id, nxt)
    session.player_facing = direction
    _lab_stat_bump(session, "moves", 1)
    # Ближний бой: подойдя к врагу вплотную, игрок бьёт ножом до хода врагов.
    melee_note = ""
    if session.stage in ("combat", "ambush_combat") and session.enemies:
        for idx, e_raw in enumerate(session.enemies):
            e_pos = (int(e_raw[0]), int(e_raw[1]))
            if manhattan_distance(nxt, e_pos) == 1 and int(session.enemy_hp[idx] or 0) > 0:
                knife = max(3, int(round(weapon_damage("Нож"))))
                session.enemy_hp[idx] = max(0, int(session.enemy_hp[idx]) - knife)
                _lab_stat_bump(session, "damage_dealt", knife)
                _lab_stat_bump(session, "melee_hits", 1)
                kind = (
                    session.enemy_kinds[idx] if idx < len(session.enemy_kinds) else "mutant"
                )
                etype = (
                    session.enemy_types[idx]
                    if idx < len(session.enemy_types)
                    else "mutant"
                )
                label = _enemy_label(kind, npc=(etype == "npc"))
                melee_note = f"🗡 Ближний бой: {label} —{knife} HP."
                break
    hazard_cells = set((_lab_level_cfg(session.lab_id, 1).get("hazard_cells") or ())) if session.level == 1 else set()
    if session.stage == "combat" and nxt in hazard_cells:
        _apply_damage_to_player(session, LAB_HAZARD_DAMAGE, cause="hazard", killer_name="Аномальная растяжка")
        session.log.append(f"⚠ Растяжка! −{LAB_HAZARD_DAMAGE} HP.")
    _advance(session)
    _update_triggers(storage, session)
    done = _after_player_turn(storage, session)
    if done:
        return done
    if not _save_turn(storage, session, turn_seq):
        return ActionResult(False, STALE_TURN_MESSAGE)
    player = storage.get_character(telegram_id, refresh_energy=False) or player
    image = render_lab_for_player(storage, telegram_id, session, player)
    note = melee_note or (session.log[-1] if session.log else "Шаг.")
    return ActionResult(
        True,
        "Шаг.",
        payload={
            "lab_image": image,
            "lab_active": True,
            "lab_stage": session.stage,
            "caption": lab_status_caption(session, player),
            "lab_note": note,
        },
    )


def lab_shoot(storage: Storage, telegram_id: int, direction: str) -> ActionResult:
    session = get_lab_session(storage, telegram_id)
    if session is None:
        return ActionResult(False, "Нет активной вылазки в «Предел-1».")
    if session.stage not in ("combat", "ambush_combat"):
        return ActionResult(False, "Сейчас нельзя стрелять.")
    if session.hp.get(str(telegram_id), 0) <= 0:
        return ActionResult(False, "Ты без сознания.")
    if direction not in MOVE_DELTAS:
        return ActionResult(False, "Некорректный выстрел.")
    if not session.enemies:
        return _frame_result(session, telegram_id, "Врагов на поле нет — стрелять некого.")
    player = storage.get_character(telegram_id, refresh_energy=False)
    if player is None:
        return ActionResult(False, "Персонаж не найден.")
    weapon = str(player.equipment.get("weapon", "Нож"))
    if weapon_shoot_range(weapon) <= 0:
        return _frame_result(session, telegram_id, "Это оружие не стреляет на дистанции.")
    ammo_result = consume_shot_ammo(storage, telegram_id, weapon)
    if ammo_result is not None:
        return ammo_result
    from app.tactical_combat import weapon_ammo_type
    _lab_stat_bump(session, "shots", 1)
    _lab_stat_add_ammo_spent(session, weapon_ammo_type(weapon) or "")
    turn_seq = session.turn_seq
    origin = session.pos(telegram_id)
    cover = _cover_set(session)
    targets = {tuple(e): "enemy" for e in session.enemies}
    hits = collect_player_shot_hits(
        origin,
        direction,
        grid=session.grid,
        weapon_name=weapon,
        blockers=cover,
        targets=targets,
        cover=cover,
    )
    notes: list[str] = []
    if hits:
        any_hit = False
        for hit_cell, _kind in hits:
            idx = _enemy_index_at(session, hit_cell)
            if idx is None:
                continue
            any_hit = True
            raw = weapon_damage(weapon)
            before_hp = int(session.enemy_hp[idx] or 0)
            session.enemy_hp[idx] = max(0, before_hp - raw)
            dealt = before_hp - int(session.enemy_hp[idx])
            _lab_stat_bump(session, "damage_dealt", dealt)
            _lab_stat_bump(session, "hits", 1)
            label = _enemy_label(
                session.enemy_kinds[idx] if idx < len(session.enemy_kinds) else "mutant",
                npc=(session.enemy_types[idx] == "npc") if idx < len(session.enemy_types) else False,
            )
            if session.enemy_hp[idx] <= 0:
                killed = _remove_enemy_at_index(session, idx)
                if session.stage == "ambush_combat":
                    loot = grant_combat_loot(storage, telegram_id, npc=True)
                    loot_txt = f" Лут: {loot}." if loot else ""
                else:
                    loot_txt = ""
                notes.append(f"{h(player.nickname)} поразил {killed} ({weapon}).{loot_txt}")
            else:
                notes.append(
                    f"{h(player.nickname)} попал по {label}: −{raw} HP "
                    f"({session.enemy_hp[idx]}/{session.enemy_max_hp[idx]})."
                )
        if not any_hit:
            notes.append(f"{h(player.nickname)} промахнулся ({weapon}).")
    else:
        notes.append(f"{h(player.nickname)} промахнулся ({weapon}).")
    session.player_facing = direction
    session.log.extend(notes)
    _update_triggers(storage, session)
    if session.stage == "ambush_combat" and not session.enemies:
        # Засада отбита сразу после последнего выстрела — лут уже выдан выше.
        session.ambush_state = "won"
        return _finalize_ambush_win(storage, session)
    _advance(session)
    done = _after_player_turn(storage, session)
    if done:
        return done
    if not _save_turn(storage, session, turn_seq):
        return ActionResult(False, STALE_TURN_MESSAGE)
    player = storage.get_character(telegram_id, refresh_energy=False) or player
    image = render_lab_for_player(storage, telegram_id, session, player)
    note = " ".join(notes)
    return ActionResult(
        True,
        note,
        payload={
            "lab_image": image,
            "lab_active": True,
            "lab_stage": session.stage,
            "caption": lab_status_caption(session, player),
            "lab_note": note,
        },
    )


def lab_medkit(storage: Storage, telegram_id: int) -> ActionResult:
    session = get_lab_session(storage, telegram_id)
    if session is None:
        return ActionResult(False, "Нет активной вылазки в «Предел-1».")
    if session.stage not in ("combat", "ambush_combat"):
        return ActionResult(False, "Сейчас нельзя лечиться.")
    if session.hp.get(str(telegram_id), 0) <= 0:
        return ActionResult(False, "Ты без сознания.")
    turn_seq = session.turn_seq
    player = storage.get_character(telegram_id, refresh_energy=False)
    if player is None:
        return ActionResult(False, "Персонаж не найден.")
    current_hp = session.hp.get(str(telegram_id), int(player.health))
    result, new_hp, item_key = plan_tactical_medkit(storage, telegram_id, int(current_hp))
    if not result.ok:
        return result
    _lab_stat_bump(session, "medkits_used", 1)
    if item_key:
        med = session.stats.get("medkit_keys")
        if not isinstance(med, dict):
            med = {}
            session.stats["medkit_keys"] = med
        med[item_key] = int(med.get(item_key, 0)) + 1
    session.hp[str(telegram_id)] = new_hp
    session.log.append(result.text)
    _advance(session)
    _update_triggers(storage, session)
    done = _after_player_turn(storage, session)
    if done:
        if item_key:
            apply_tactical_medkit_spend(storage, telegram_id, item_key, result)
        return done
    if not _save_turn(storage, session, turn_seq):
        return ActionResult(False, STALE_TURN_MESSAGE)
    if item_key:
        apply_tactical_medkit_spend(storage, telegram_id, item_key, result)
    player = storage.get_character(telegram_id, refresh_energy=False) or player
    image = render_lab_for_player(storage, telegram_id, session, player)
    return ActionResult(
        True,
        result.text,
        payload={
            "lab_image": image,
            "lab_active": True,
            "lab_stage": session.stage,
            "caption": lab_status_caption(session, player),
            "lab_note": result.text,
        },
    )


def _exit_door_cells(cfg: dict) -> list:
    raw = cfg.get("exit_door") or (4, 0)
    if raw and isinstance(raw[0], (list, tuple)):
        return [(int(c[0]), int(c[1])) for c in raw]
    return [(int(raw[0]), int(raw[1]))]


def lab_interact(storage: Storage, telegram_id: int) -> ActionResult:
    """Обыск клетки: лут / записка / дверь уровня (переход, награда)."""
    session = get_lab_session(storage, telegram_id)
    if session is None:
        return ActionResult(False, "Нет активной вылазки в «Предел-1».")
    if session.stage == "ambush_choice":
        return ActionResult(
            False,
            "Сначала реши, что делать с артефактом — отдать или драться.",
            payload={"lab_ambush_choice": True, "lab_stage": "ambush_choice"},
        )
    if session.stage != "combat":
        return ActionResult(False, "Сейчас не до обысков.")
    if session.hp.get(str(telegram_id), 0) <= 0:
        return ActionResult(False, "Ты без сознания.")
    turn_seq = session.turn_seq
    pos = session.pos(telegram_id)
    cell_key = f"{pos[0]},{pos[1]}"
    cfg = _lab_level_cfg(session.lab_id, session.level)
    lab_cfg = _lab_def(session.lab_id)
    player = storage.get_character(telegram_id, refresh_energy=False)

    # Зона лута: ролл расходников по шансам тайника (патроны/аптечки/еда/вода).
    zone_map = cfg.get("loot_zones") or {}
    if cell_key in zone_map and not session.collected.get(f"zone:{cell_key}"):
        from app.game_logic import (
            STASH_CONSUMABLE_KEYS,
            STASH_CONSUMABLE_DROP_CHANCE,
            STASH_CONSUMABLE_DROP_CHANCE_BY_KEY,
        )
        session.collected[f"zone:{cell_key}"] = True
        found: list[str] = []
        for _k in STASH_CONSUMABLE_KEYS:
            _chance = STASH_CONSUMABLE_DROP_CHANCE_BY_KEY.get(_k, STASH_CONSUMABLE_DROP_CHANCE)
            if random.random() * 100 < _chance:
                storage.add_item(telegram_id, _k, 1)
                _lab_stat_add_loot(session, _k, 1)
                mark_lab_found_items(storage, telegram_id, [_k])
                found.append(ITEM_LABELS.get(_k, _k))
        if found:
            loot_text = "📦 Зона лута: " + ", ".join(found) + "."
        else:
            loot_text = "📦 Зона лута пуста — тут уже кто-то поживился."
        session.log.append(loot_text)
        if not _save_turn(storage, session, turn_seq):
            return ActionResult(False, STALE_TURN_MESSAGE)
        image = render_lab_for_player(storage, telegram_id, session, player or storage.get_character(telegram_id, refresh_energy=False))
        return ActionResult(
            True,
            loot_text,
            payload={
                "lab_image": image,
                "lab_active": True,
                "lab_stage": session.stage,
                "caption": lab_status_caption(session, player),
                "lab_note": loot_text,
            },
        )

    # Лут-клетка.
    loot_map = cfg.get("loot_cells") or {}
    if cell_key in loot_map and not session.collected.get(f"loot:{cell_key}"):
        item_key = str(loot_map[cell_key])
        session.collected[f"loot:{cell_key}"] = True
        label = ITEM_LABELS.get(item_key, item_key)
        if item_key.startswith("artifact_predel"):
            # Артефакт «Предел-X» попадёт в инвентарь только после полного выхода из лабы.
            _lab_stat_add_loot(session, item_key, 1, pending=True)
            session.log.append(f"🧪 Обыск: {label} найден, но заберёшь его только на выходе.")
            found_note = f"🧪 Обыск: {label} найден — заберёшь на выходе из лабы."
        else:
            storage.add_item(telegram_id, item_key, 1)
            _lab_stat_add_loot(session, item_key, 1)
            mark_lab_found_items(storage, telegram_id, [item_key])
            session.log.append(f"🧪 Обыск: найден {label} x1.")
            found_note = f"🧪 Обыск: найден {label} x1."
        if not _save_turn(storage, session, turn_seq):
            return ActionResult(False, STALE_TURN_MESSAGE)
        image = render_lab_for_player(storage, telegram_id, session, player or storage.get_character(telegram_id, refresh_energy=False))
        return ActionResult(
            True,
            found_note,
            payload={
                "lab_image": image,
                "lab_active": True,
                "lab_stage": session.stage,
                "caption": lab_status_caption(session, player),
                "lab_note": found_note,
            },
        )

    # Записка или документ: у лабы может быть несколько документов (notes).
    note_map = cfg.get("note_cells") or {}
    if cell_key in note_map and not session.collected.get(str(note_map[cell_key])):
        trigger = str(note_map[cell_key])
        session.collected[trigger] = True
        note_author = str(lab_cfg.get("note_author") or "Бунзова")
        if trigger == "note_level2":
            note_text = str(lab_cfg.get("note_level2_text") or NOTE_LEVEL2_TEXT)
            session.log.append(f"📄 Ты прочитал записку {note_author}.")
            if not _save_turn(storage, session, turn_seq):
                return ActionResult(False, STALE_TURN_MESSAGE)
            return ActionResult(
                True,
                "📄 Записка:\n" + note_text,
                payload={
                    "lab_active": True,
                    "lab_stage": session.stage,
                    "lab_note": note_text,
                },
            )
        notes = lab_cfg.get("notes") or {}
        note_text = str(notes.get(trigger) or "")
        if note_text:
            session.log.append(f"📄 Найден документ ({note_author}).")
            if not _save_turn(storage, session, turn_seq):
                return ActionResult(False, STALE_TURN_MESSAGE)
            return ActionResult(
                True,
                "📄 Документ:\n" + note_text,
                payload={
                    "lab_active": True,
                    "lab_stage": session.stage,
                    "lab_note": note_text,
                },
            )

    # Дверь уровня.
    for door in _exit_door_cells(cfg):
        if pos == door:
            return _try_enter_door(storage, session, turn_seq)

    return _frame_result(session, telegram_id, "Здесь нечего искать.")


def _try_enter_door(storage: Storage, session: LabSession, turn_seq: int) -> ActionResult:
    cfg = _lab_level_cfg(session.lab_id, session.level)
    lock = dict(cfg.get("door_lock") or {"type": "none"})
    lock_type = str(lock.get("type") or "none")
    tid = session.telegram_id

    if lock_type == "key_item":
        item = str(lock.get("item") or "keycard")
        if not session.collected.get(item):
            key_hint = str(
                cfg.get("key_hint")
                or "Дверь заперта. Нужна ключ-карта — она у усиленных бойцов Монолита в комнате слева."
            )
            return _frame_result(session, tid, key_hint)
    elif lock_type == "boss_kill":
        if not session.boss_killed:
            return _frame_result(
                session,
                tid,
                "Дверь заперта: система требует уничтожить образец на этом уровне.",
            )
    else:
        if session.enemies:
            return _frame_result(
                session,
                tid,
                "Дверь открыта, но сначала зачисти лабораторию от врагов.",
            )

    door_id = f"lvl{session.level}_door"
    if door_id not in session.opened_doors:
        session.opened_doors.append(door_id)

    _next_level = session.level + 1
    if _next_level in LAB_DEFS[session.lab_id]["levels"]:
        return _enter_next_level(storage, session, _next_level, turn_seq)
    return _grant_level3_reward(storage, session, turn_seq)


def _enter_next_level(storage: Storage, session: LabSession, level: int, turn_seq: int) -> ActionResult:
    tid = session.telegram_id
    door_text = f"🚪 Дверь открыта! «{_lab_level_cfg(session.lab_id, session.level).get('label', session.label)}» пройден."
    _load_level(session, tid, level, new_floor=True)
    intro = _level_intro(session.lab_id, level)
    session.log.append(f"Уровень {level}: {intro}")
    if not _save_turn(storage, session, turn_seq):
        return ActionResult(False, STALE_TURN_MESSAGE)
    player = storage.get_character(tid, refresh_energy=False)
    image = render_lab_for_player(storage, tid, session, player) if player is not None else None
    # Иконки мутантов уровня (не больше 3) — подсказки способностей, как в квестовых вылазках.
    hints = mutant_field_ability_warnings(session.enemy_kinds)[:3]
    body = door_text + "\n\n" + intro
    if hints:
        body += "\n" + "\n".join(hints)
    return ActionResult(
        True,
        body,
        payload={
            "lab_image": image,
            "lab_transition": True,
            "lab_stage": "transition",
            "lab_active": True,
            "caption": lab_status_caption(session, player),
        },
    )


def lab_enter_level(storage: Storage, telegram_id: int) -> ActionResult:
    session = get_lab_session(storage, telegram_id)
    if session is None:
        return ActionResult(False, "Нет активной вылазки в «Предел-1».")
    if session.stage != "transition":
        return ActionResult(False, "Некуда входить.", payload={"lab_stage": session.stage})
    turn_seq = session.turn_seq
    session.stage = "combat"
    session.turn_deadline = _deadline_iso(LAB_TURN_SECONDS)
    if not _save_turn(storage, session, turn_seq):
        return ActionResult(False, STALE_TURN_MESSAGE)
    player = storage.get_character(telegram_id, refresh_energy=False)
    if player is None:
        return ActionResult(False, "Персонаж не найден.")
    image = render_lab_for_player(storage, telegram_id, session, player)
    return ActionResult(
        True,
        "Входишь на уровень " + str(session.level) + ".",
        payload={
            "lab_image": image,
            "lab_active": True,
            "lab_stage": session.stage,
            "caption": lab_status_caption(session, player),
        },
    )


def _grant_level3_reward(storage: Storage, session: LabSession, turn_seq: int) -> ActionResult:
    tid = session.telegram_id
    art_key = f"artifact_predel{session.lab_id[-1]}"
    if not session.collected.get("reward_level3"):
        session.collected["reward_level3"] = True
        # Награды попадут в инвентарь только после полного выхода из лабы
        # (после решения по засаде). До этого игрок их не теряет и не носит.
        _lab_stat_add_loot(session, "intel_document", 1, pending=True)
        already_art = any(
            isinstance(e, dict) and e.get("key") == art_key
            for e in (session.stats.get("pending_loot") or [])
        )
        if not already_art:
            _lab_stat_add_loot(session, art_key, 1, pending=True)
    session.stage = "ambush_choice"
    session.ambush_state = "pending"
    if not _save_turn(storage, session, turn_seq):
        return ActionResult(False, STALE_TURN_MESSAGE)
    _mark_lab_done(storage, session.lab_id, tid)
    final_note = str(_lab_def(session.lab_id).get("note_final_text") or NOTE_FINAL_TEXT)
    doc_label = ITEM_LABELS.get("intel_document", "Документы")
    art_label = ITEM_LABELS.get(art_key, f"Артефакт «{session.label}»")
    text = (
        f"🚪 Дверь открыта — комната с наградой!\n"
        f"В комнате: {doc_label} и {art_label} — заберёшь в инвентарь только когда выйдешь из лабы.\n\n"
        f"Записка:\n«{final_note}»\n\n"
        f"⚠️ {AMBUSH_INTRO_TEXT}"
    )
    payload: dict[str, Any] = {"lab_ambush_choice": True, "lab_stage": "ambush_choice", "lab_active": True}
    player = storage.get_character(tid, refresh_energy=False)
    if player is not None:
        try:
            payload["lab_image"] = render_lab_for_player(storage, tid, session, player)
            payload["caption"] = lab_status_caption(session, player)
        except Exception:
            payload.pop("lab_image", None)
    return ActionResult(
        True,
        text,
        payload=payload,
    )


def lab_ambush_choice(storage: Storage, telegram_id: int, *, give_up: bool) -> ActionResult:
    session = get_lab_session(storage, telegram_id)
    if session is None:
        return ActionResult(False, "Нет активной вылазки в «Предел-1».")
    if session.stage != "ambush_choice":
        return ActionResult(False, "Засада уже решена.")

    if give_up:
        # Артефакт и документы ещё не выданы в инвентарь (они в отложенной награде) —
        # при отступлении их просто не забираем.
        _p = storage.get_character(telegram_id, refresh_energy=False)
        art_key = f"artifact_predel{session.lab_id[-1]}"
        if _p is not None:
            if int(_p.inventory.get(art_key, 0) or 0) > 0:
                storage.remove_item(telegram_id, art_key, 1)
            if int(_p.inventory.get("intel_document", 0) or 0) > 0:
                storage.remove_item(telegram_id, "intel_document", 1)
        session.ambush_state = "gave_up"
        _lab_stat_mark_lost_pending(session)
        text = (
            "🕊 Ты отдал артефакт и документы хай-сталкерам. Они молча пропускают тебя.\n"
            "Артефакт и документы потеряны — но факт прохождения лабы сохранён "
            "(для будущей сборки мега-артефакта)."
        )
        return _finalize_lab_success(storage, session, text=text, grant_pending=False)

    # Принять бой.
    turn_seq = session.turn_seq
    _spawn_ambush(session, telegram_id)
    session.log.append(AMBUSH_INTRO_TEXT)
    if not _save_turn(storage, session, turn_seq):
        return ActionResult(False, STALE_TURN_MESSAGE)
    player = storage.get_character(telegram_id, refresh_energy=False)
    image = render_lab_for_player(storage, telegram_id, session, player or storage.get_character(telegram_id, refresh_energy=False))
    return ActionResult(
        True,
        "⚔️ Засада! 6 хай-сталкеров на арене 7×7. Держись!",
        payload={
            "lab_image": image,
            "lab_active": True,
            "lab_stage": session.stage,
            "caption": lab_status_caption(session, player),
        },
    )


def _frame_result(
    session: LabSession,
    telegram_id: int,
    text: str,
    *,
    image: bytes | None = None,
    caption: str = "",
) -> ActionResult:
    payload: dict[str, Any] = {"lab_active": True, "lab_stage": session.stage}
    if image is not None:
        payload["lab_image"] = image
    if caption:
        payload["caption"] = caption
    return ActionResult(False, text, payload=payload)


def _after_player_turn(storage: Storage, session: LabSession) -> ActionResult | None:
    session.log.extend(_hostile_turn(storage, session))
    _update_triggers(storage, session)
    return _check_end(storage, session)


# ---------------------------------------------------------------------------
# Тексты и рендер.
# ---------------------------------------------------------------------------

def lab_status_caption(session: LabSession, character: Character | None = None) -> str:
    tid = session.telegram_id
    if session.stage == "ambush_combat":
        head = "⚔️ Засада хай-сталкеров"
    elif session.stage == "ambush_choice":
        head = f"🧪 «{session.label}» пройден — засада у выхода"
    else:
        head = f"🧪 «{session.label}» · Уровень {session.level}"
    lines = [head]
    lines.append(f"Врагов: {len(session.enemies)}")
    if session.enemies:
        seen: list[str] = []
        for i, kind in enumerate(session.enemy_kinds):
            label = _enemy_label(kind, npc=(i < len(session.enemy_types) and session.enemy_types[i] == "npc"))
            if label not in seen:
                seen.append(label)
        lines.append("Враги: " + ", ".join(seen))
    if session.collected.get("keycard"):
        lines.append("🗝 Ключ-карта получена.")
    if session.collected.get("note_level2"):
        note_author = str(_lab_def(session.lab_id).get("note_author") or "Бунзова")
        lines.append(f"📄 Записка {note_author} прочитана.")
    if session.boss_killed:
        lines.append("👹 Образец уничтожен — дверь открыта.")
    if session.collected.get("reward_level3"):
        lines.append(f"🧭 Артефакт «{session.label}» и документы ждут на выходе.")
    hp = session.hp.get(str(tid), 0)
    if character is not None:
        lines.append(f"HP {hp}/{effective_max_health(character)} · ⚡ {character.energy}")
    else:
        lines.append(f"HP {hp}")
    if session.log:
        lines.append(h(session.log[-1][:80]))
    lines.append("⭢ ход · 🔫 выстрел · 🧪 обыск/дверь · 💉 аптечка")
    return "\n".join(lines)


LAB_RENDER_CELL = 60


def render_lab_for_player(storage: Storage, telegram_id: int, session: LabSession, player: Character) -> bytes:
    return render_lab_frame(
        storage,
        session,
        player,
        rating_points=_lab_rating(storage, telegram_id),
    )


def _lab_rating(storage: Storage, telegram_id: int) -> int:
    try:
        return max(0, int(storage.get_player_stats(telegram_id).get("rating_points", 0)))
    except Exception:
        return 0


def _load_font(size: int) -> ImageFont.ImageFont:
    return load_tactical_font(size)


def _paste_lab_npc_sprite(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    *,
    cx: int,
    cy: int,
    kind: str,
    diameter: int,
    ring_color: tuple[int, int, int],
) -> None:
    """Спрайт НПС по своему виду (в лабах — Монолит), а не общий стуб «Малого».

    paste_npc_sprite из tactical_render игнорирует kind и всегда рисует
    «Малого», поэтому в лабах спрайт берём напрямую из npc_assets по kind.
    """
    sprite = npc_sprite_image(kind)
    if sprite is None:
        paste_npc_sprite(canvas, draw, cx=cx, cy=cy, kind=kind, diameter=diameter, ring_color=ring_color)
        return
    _paste_circle(canvas, sprite, cx, cy, diameter, ring_color=ring_color, ring_width=2)


def _apply_lab_fog(canvas: Image.Image, *, margin: int, grid_px: int, seed: int = 0) -> None:
    """Декоративный серый туман над полем (только уровень 1) — не влияет на геймплей, только атмосфера."""
    if grid_px <= 0:
        return
    rng = random.Random(seed)
    fog = Image.new("RGBA", (grid_px, grid_px), (0, 0, 0, 0))
    fog_draw = ImageDraw.Draw(fog)
    blob_count = max(10, grid_px // 24)
    for _ in range(blob_count):
        bx = rng.randint(0, grid_px)
        by = rng.randint(0, grid_px)
        radius = rng.randint(grid_px // 10, grid_px // 5)
        shade = rng.randint(180, 225)
        alpha = rng.randint(50, 90)
        fog_draw.ellipse(
            (bx - radius, by - radius, bx + radius, by + radius),
            fill=(shade, shade, shade, alpha),
        )
    fog = fog.filter(ImageFilter.GaussianBlur(radius=max(4, grid_px // 40)))
    canvas.alpha_composite(fog, (margin, margin))


def _draw_cell_label(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    *,
    left: int,
    top: int,
    cell: int,
    text: str,
    font: ImageFont.ImageFont,
    color: tuple[int, int, int],
) -> None:
    """Подпись клетки на тёмной плашке — читается и на светлой карте."""
    width = int(draw.textlength(text, font=font))
    x = left + 5
    y = top + cell - 18
    chip = Image.new("RGBA", (width + 8, 15), (8, 12, 16, 185))
    canvas.alpha_composite(chip, (x, y))
    draw.text((x + 4, y + 1), text, fill=color, font=font)


def render_lab_frame(
    storage: Storage,
    session: LabSession,
    character: Character | None = None,
    *,
    rating_points: int = 0,
) -> bytes:
    cell = 72 if session.grid >= 9 else 80
    grid = session.grid
    grid_px = grid * cell
    margin = 16
    panel_w = 300
    width = margin + grid_px + 14 + panel_w + margin
    height = max(margin + grid_px + margin, 640)
    canvas = Image.new("RGBA", (width, height), (16, 18, 20, 255))
    draw = ImageDraw.Draw(canvas)

    field = (margin - 6, margin - 6, margin + grid_px + 6, margin + grid_px + 6)
    draw.rounded_rectangle(field, radius=10, fill=(34, 36, 40, 255), outline=(70, 74, 80), width=2)

    has_photo = _paste_lab_field_background(canvas, session, margin=margin, grid_px=grid_px)

    walkable = _level_walkable(session)
    wall = (24, 25, 27)
    floor_tone = (62, 66, 70)
    room_tint = {
        "hostile": (92, 52, 52),
        "loot": (48, 80, 52),
        "cleared": (70, 74, 78),
    }
    room_cells = _level_room_cells(session)
    tid = session.telegram_id
    player_pos = session.pos(tid)
    cover = _cover_set(session)
    cfg_for_hazard = _lab_level_cfg(session.lab_id, session.level) if session.stage != "ambush_combat" else None
    hazard_cells = (
        {(int(c[0]), int(c[1])) for c in (cfg_for_hazard.get("hazard_cells") or ())}
        if cfg_for_hazard is not None
        else set()
    )
    for gy in range(grid):
        for gx in range(grid):
            cell_pos = (gx, gy)
            left = margin + gx * cell
            top = margin + gy * cell
            if cell_pos not in walkable:
                draw.rectangle((left, top, left + cell - 1, top + cell - 1), fill=wall)
                draw.rectangle((left, top, left + cell - 1, top + cell - 1), outline=(28, 30, 34), width=1)
                continue
            tone = floor_tone
            for room_id, cells in room_cells.items():
                if any(int(c[0]) == gx and int(c[1]) == gy for c in cells):
                    tone = room_tint.get(session.rooms.get(room_id, ""), floor_tone)
                    break
            fill = tuple(int(v) for v in tone)
            if has_photo:
                overlay = Image.new("RGBA", (cell, cell), (10, 12, 14, 25))
                canvas.alpha_composite(overlay, (left, top))
            else:
                draw.rectangle((left, top, left + cell - 1, top + cell - 1), fill=fill)
            draw.rectangle((left, top, left + cell - 1, top + cell - 1), outline=(28, 30, 34), width=1)
            if cell_pos in cover:
                draw.rounded_rectangle(
                    (left + 4, top + 4, left + cell - 5, top + cell - 5),
                    radius=6,
                    fill=(70, 62, 48, 220),
                    outline=(100, 90, 70),
                )
            if cell_pos in hazard_cells:
                hazard_overlay = Image.new("RGBA", (cell, cell), (255, 170, 20, 90))
                canvas.alpha_composite(hazard_overlay, (left, top))
                draw.rectangle(
                    (left + 2, top + 2, left + cell - 3, top + cell - 3),
                    outline=(255, 200, 40),
                    width=3,
                )

    if cfg_for_hazard is not None and cfg_for_hazard.get("fog") and session.level == 1:
        _apply_lab_fog(canvas, margin=margin, grid_px=grid_px, seed=int(session.turn_seq))

    # Спецклетки: лут/записка/дверь.
    small = _load_font(12)
    cfg = _lab_level_cfg(session.lab_id, session.level) if session.stage != "ambush_combat" else None
    if cfg is not None:
        loot_map = cfg.get("loot_cells") or {}
        for key, _item_key in loot_map.items():
            if session.stage == "ambush_combat":
                break
            cx, cy = (int(p) for p in key.split(","))
            if session.collected.get(f"loot:{key}"):
                continue
            left = margin + cx * cell
            top = margin + cy * cell
            draw.rounded_rectangle(
                (left + 3, top + 3, left + cell - 4, top + cell - 4),
                radius=6,
                outline=(80, 220, 90),
                width=2,
            )
            _draw_cell_label(
                canvas, draw, left=left, top=top, cell=cell,
                text="ЛУТ", font=small, color=(140, 230, 150),
            )
        # Зоны лута — оранжевая рамка и подпись «ЛУТ».
        zone_map = cfg.get("loot_zones") or {}
        for key in zone_map:
            if session.stage == "ambush_combat":
                break
            cx, cy = (int(p) for p in key.split(","))
            if session.collected.get(f"zone:{key}"):
                continue
            left = margin + cx * cell
            top = margin + cy * cell
            draw.rounded_rectangle(
                (left + 3, top + 3, left + cell - 4, top + cell - 4),
                radius=6,
                outline=(235, 150, 60),
                width=2,
            )
            _draw_cell_label(
                canvas, draw, left=left, top=top, cell=cell,
                text="ЛУТ", font=small, color=(245, 190, 110),
            )
        note_map = cfg.get("note_cells") or {}
        for key, trigger in note_map.items():
            if session.collected.get(str(trigger)):
                continue
            cx, cy = (int(p) for p in key.split(","))
            left = margin + cx * cell
            top = margin + cy * cell
            # Жёлтые маркеры на поле убраны по жалобе игроков — записка
            # помечается бледно-синей рамкой (дверь — синяя, лут — зелёный).
            draw.rounded_rectangle(
                (left + 3, top + 3, left + cell - 4, top + cell - 4),
                radius=6,
                outline=(215, 225, 240),
                width=2,
            )
            _draw_cell_label(
                canvas, draw, left=left, top=top, cell=cell,
                text="ЗАПИСЬ", font=small, color=(225, 235, 250),
            )
        for door in _exit_door_cells(cfg):
            dx, dy = int(door[0]), int(door[1])
            left = margin + dx * cell
            top = margin + dy * cell
            draw.rectangle(
                (left + 3, top + 3, left + cell - 4, top + cell - 4),
                outline=(80, 190, 230),
                width=3,
            )
            _draw_cell_label(
                canvas, draw, left=left, top=top, cell=cell,
                text="ДВЕРЬ", font=small, color=(120, 210, 240),
            )

    # Плашка врагов (живое HP).
    enemy_slots: list[EnemyHudSlot] = []
    for i, kind in enumerate(session.enemy_kinds):
        is_npc = i < len(session.enemy_types) and session.enemy_types[i] == "npc"
        hp_val = session.enemy_hp[i] if i < len(session.enemy_hp) else 0
        max_hp = session.enemy_max_hp[i] if i < len(session.enemy_max_hp) else hp_val
        enemy_slots.append(EnemyHudSlot(str(kind), bool(is_npc), int(hp_val), int(max_hp)))

    for i, pos_raw in enumerate(session.enemies):
        ex, ey = int(pos_raw[0]), int(pos_raw[1])
        cx = margin + ex * cell + cell // 2
        cy = margin + ey * cell + cell // 2
        kind = session.enemy_kinds[i] if i < len(session.enemy_kinds) else "blind_dog"
        is_npc = i < len(session.enemy_types) and session.enemy_types[i] == "npc"
        if is_npc:
            _paste_lab_npc_sprite(
                canvas,
                draw,
                cx=cx,
                cy=cy,
                kind=kind,
                diameter=MISSION_NPC_GRID_DIAMETER - 8,
                ring_color=(255, 90, 70),
            )
        else:
            paste_mutant_sprite(
                canvas,
                draw,
                cx=cx,
                cy=cy,
                kind=kind,
                diameter=mutant_grid_diameter(kind, default=MISSION_MUTANT_GRID_DIAMETER - 8),
                ring_color=(210, 55, 45),
            )

    # Игрок.
    px, py = player_pos
    pcx = margin + px * cell + cell // 2
    pcy = margin + py * cell + cell // 2
    player_diameter = cell - 6
    hp_now = session.hp.get(str(tid), 0)
    paste_player_avatar(
        canvas,
        draw,
        storage,
        pid=tid,
        cx=pcx,
        cy=pcy,
        diameter=player_diameter,
        ring_color=(72, 220, 90),
        hp=hp_now,
        is_active=True,
        viewer_cell=(margin, cell, px, py),
    )
    # Стрелка направления взгляда.
    draw_face = ImageDraw.Draw(canvas)
    facing = session.player_facing if session.player_facing in MOVE_DELTAS else "down"
    fdx, fdy = MOVE_DELTAS[facing]
    tip = (pcx + fdx * (player_diameter // 2 + 6), pcy + fdy * (player_diameter // 2 + 6))
    base_l = (pcx - fdy * 10 - fdx * 6, pcy + fdx * 10 - fdy * 6)
    base_r = (pcx + fdy * 10 - fdx * 6, pcy - fdx * 10 - fdy * 6)
    draw_face.polygon([tip, base_l, base_r], fill=(255, 230, 90), outline=(50, 45, 30))

    # Правая панель.
    pl = margin + grid_px + 14
    pr = width - margin
    pt = margin - 6
    pb = height - margin + 6
    draw.rounded_rectangle((pl, pt, pr, pb), radius=14, fill=(48, 50, 54, 255), outline=(100, 104, 110), width=2)
    thumb = (pl + 10, pt + 8, pr - 10, pt + 96)
    loc_img = _load_location_thumb(session.location)
    if loc_img is not None:
        _paste_rounded(canvas, loc_img, thumb, radius=8)
        ImageDraw.Draw(canvas).rounded_rectangle(thumb, radius=8, outline=(110, 120, 100), width=2)
    else:
        ImageDraw.Draw(canvas).rounded_rectangle(thumb, radius=8, fill=(30, 34, 28), outline=(90, 100, 80), width=2)

    draw = ImageDraw.Draw(canvas)
    title_font = _load_font(18)
    body = _load_font(14)
    tiny = _load_font(12)
    draw.text((pl + 14, pt + 102), f"{session.label} · Ур.{session.level}", fill=(245, 245, 245), font=title_font)
    y = pt + 128
    draw.text((pl + 14, y), f"Врагов: {len(session.enemies)}", fill=(230, 180, 160), font=body)
    y += 22
    if session.collected.get("keycard"):
        draw.text((pl + 14, y), "🗝 Ключ-карта", fill=(255, 220, 120), font=tiny)
        y += 16
    if session.collected.get("note_level2"):
        note_author = str(_lab_def(session.lab_id).get("note_author") or "Бунзова")
        draw.text((pl + 14, y), f"📄 Записка {note_author}", fill=(240, 215, 120), font=tiny)
        y += 16
    if session.boss_killed:
        draw.text((pl + 14, y), "👹 Образец уничтожен", fill=(220, 120, 120), font=tiny)
        y += 16
    if session.collected.get("reward_level3"):
        draw.text((pl + 14, y), "🧭 Артефакт и доки у тебя", fill=(120, 255, 140), font=tiny)
        y += 16
    y += 8
    hp = hp_now if character is None else int(hp_now)
    max_hp = int(effective_max_health(character)) if character else 100
    energy = int(character.energy) if character else 0
    max_energy = int(character.max_energy) if character else 100
    meds = 0
    if character is not None:
        meds = sum(int(character.inventory.get(k, 0)) for k in ("medkit", "medkit_army", "medkit_science"))
    bar_top = y
    draw.rounded_rectangle((pl + 14, bar_top, pr - 14, bar_top + 24), radius=6, fill=(30, 30, 34), outline=(90, 90, 95))
    fill_w = int((pr - pl - 34) * (hp / max(1, max_hp)))
    if fill_w > 0:
        draw.rounded_rectangle((pl + 16, bar_top + 2, pl + 16 + fill_w, bar_top + 22), radius=4, fill=(200, 60, 50))
    draw.text((pl + 18, bar_top + 4), f"HP {hp}/{max_hp}", fill=(255, 255, 255), font=tiny)
    draw.rounded_rectangle((pl + 14, bar_top + 32, pr - 14, bar_top + 52), radius=6, fill=(30, 30, 34), outline=(90, 90, 95))
    fill_w = int((pr - pl - 34) * min(1.0, energy / max(1, max_energy)))
    if fill_w > 0:
        draw.rounded_rectangle((pl + 16, bar_top + 34, pl + 16 + fill_w, bar_top + 52), radius=4, fill=(50, 120, 210))
    draw.text((pl + 18, bar_top + 36), f"EN {energy}/{max_energy}", fill=(255, 255, 255), font=tiny)
    draw.text((pl + 14, bar_top + 62), f"Аптечки: {meds}", fill=(180, 200, 180), font=tiny)

    if session.stage == "ambush_combat":
        draw.text((pl + 14, pb - 44), "Засада хай-сталкеров", fill=(220, 90, 80), font=body)
    elif session.stage == "ambush_choice":
        draw.text((pl + 14, pb - 44), "Выбор: отдать или драться", fill=(255, 220, 120), font=body)
    else:
        draw.text((pl + 14, pb - 44), "Стрелки — ход · 🔫 — стрельба", fill=(190, 190, 190), font=tiny)
    draw.text((pl + 14, pb - 26), "🧪 — обыск/дверь · 💉 — аптечка", fill=(190, 190, 190), font=tiny)

    draw_enemy_hud(
        canvas,
        enemy_slots,
        panel_left=pl,
        panel_top=pt,
        panel_right=pr,
        panel_bottom=pb,
        y_top=bar_top + 92,
    )

    out = canvas.convert("RGB")
    buf = BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _level_room_cells(session: LabSession) -> dict[str, list[list[int]]]:
    """Клетки комнат текущего уровня (для раскраски)."""
    if session.stage == "ambush_combat":
        return {}
    cfg = _lab_level_cfg(session.lab_id, session.level)
    return {str(k): [[int(c[0]), int(c[1])] for c in v] for k, v in (cfg.get("room_cells") or {}).items()}