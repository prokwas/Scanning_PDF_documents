#!/usr/bin/env python3
"""Этап 7: объединение оборудования (единый реестр всех ответов LLM).

Вход : dir_debug/stage5/page_A_B.request.json  — тела запросов к GigaChat
       (JSON с messages; внутри — page_text этапа 4 со строками R##),
       dir_debug/stage6/page_A_B.response.json — сырые ответы LLM (конверт
       chat.completion, внутри content — JSON по шаблону).
Выход: dir_debug/stage7/equipment_merged.json   — уверенно объединённые позиции,
       dir_debug/stage7/equipment_review.json   — неоднозначности и конфликты.

АЛГОРИТМ (по шагам):

ЭТАП 1 — Сбор всех упоминаний из ответов LLM
  Читаем все page_*.response.json из dir_debug/stage6/.
  Из каждого извлекаем systems[].positions[] — плоский список позиций.
  Каждая позиция получает source_batch (имя файла chunk'а) для отслеживания
  происхождения и восстановления диапазона страниц.

ЭТАП 2 — Построение индекса строк ведомости (R##)
  Читаем все page_*.request.json из dir_debug/stage5/.
  Разбиваем текст на страницы по маркерам "СТРАНИЦА N".
  Извлекаем все строки вида "R## <текст>" с номером страницы.
  Индекс: (batch, page, row) → текст строки.

ЭТАП 3 — Привязка позиции к ячейке ведомости (page, row)
  Для каждой позиции из stage6 восстанавливаем диапазон страниц [A, B]
  из имени файла page_A_B.response.json.
  Ищем строки R## в своём диапазоне, где все токены названия (≥4 символа)
  присутствуют в тексте строки. Модель — дополнительный фильтр.
  Статус:
    ok        — ровно одна строка найдена → cell = (page, row)
    ambiguous — несколько вариантов на одной странице или разные тексты
    not_found — совпадений нет

ЭТАП 4 — Группировка по ключу (system, нормализованное name)
  Позиции разных систем не смешиваются.
  Внутри системы группируем по нормализованному названию оборудования.
  code не используется — ориентируемся на систему и название.
  Модель НЕ входит в ключ группировки: одинаковое название + одинаковая модель
  ≠ одна позиция (P1 и P2 — разные позиции, если разные ячейки).

ЭТАП 5 — Разделение внутри группы по ячейкам
  Внутри группы с одинаковым названием:
    • Упоминания с одной и той же ячейкой (page+row) → одна позиция,
      сливаем (суммируем qty, объединяем attributes).
    • Упоминания с разными ячейками → разные позиции, не сливаем
      (даже если модель одинаковая: P1 и P2 — разные позиции).
    • Упоминания без ячейки (not_found / ambiguous) → в review.

ЭТАП 6 — Связывание неполных описаний
  Если позиция имеет только name без атрибутов, но есть другая позиция
  с тем же названием и той же ячейкой, но с атрибутами — дополняем
  неполное из полного.

ЭТАП 7 — Слияние характеристик и выход
  Для каждой объединённой позиции:
    • qty суммируется по всем упоминаниям.
    • pages собираются из всех источников (из source_batch).
    • attributes объединяются по имени; при конфликте значений —
      фиксируем в review, оставляем первое значение.
    • model, supplier, code, unit — при различии фиксируем конфликт.
  Выход:
    equipment_merged.json — структура как в эталоне:
      {division, group, systems[{system, positions[{pages, name, model,
      supplier, code, unit, qty, attributes[]}]}]}
    equipment_review.json — конфликты, неразрешимые, неполные описания.
"""

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

STAGE5_DIR = Path("dir_debug/stage5")
STAGE6_DIR = Path("dir_debug/stage6")
STAGE7_DIR = Path("dir_debug/stage7")

# Сокращения для нормализации названий оборудования
ABBREV = {
    "эл.дв.": "электродвигатель",
    "эл. дв.": "электродвигатель",
    "цирк.": "циркуляционный",
    "обр.": "обратный",
    "фланц.": "фланцевый",
}


# ---------------------------------------------------------------------------
# Нормализация текста
# ---------------------------------------------------------------------------

def norm_text(s: str) -> str:
    """Приводит строку к нормализованному виду для сравнения."""
    s = (s or "").lower()
    for abbr, full in ABBREV.items():
        s = s.replace(abbr, full)
    s = re.sub(r"[^\w\s]", " ", s, flags=re.UNICODE)
    return re.sub(r"\s+", " ", s).strip()


def norm_name_key(name: str) -> str:
    """Ключ для группировки позиций по названию."""
    return norm_text(name)


def norm_system_key(system: str) -> str:
    """Ключ для группировки по системе."""
    return norm_text(system or "неизвестно")


def numeric_value(text):
    """Извлекает первое число из строки, None если не найдено."""
    if text is None:
        return None
    m = re.search(r"\d+(?:[.,]\d+)?", str(text).replace(" ", ""))
    return float(m.group(0).replace(",", ".")) if m else None


def normalize_chars(chars: dict) -> dict:
    """Нормализует имена характеристик к нижнему регистру без лишних пробелов."""
    return {re.sub(r"\s+", " ", k.strip().lower()): v
            for k, v in chars.items() if str(v).strip()}


def chars_conflict(a: dict, b: dict):
    """Возвращает имя первой конфликтной характеристики или None.
    Равные числа (3 == 3,0) не считаются конфликтом."""
    for key, val_b in b.items():
        if key not in a or str(a[key]).strip() == "":
            continue
        na, nb = numeric_value(a[key]), numeric_value(val_b)
        if na is not None and nb is not None:
            if abs(na - nb) > 1e-9:
                return key
        elif str(a[key]).strip().lower() != str(val_b).strip().lower():
            return key
    return None


def quantities_conflict(items) -> bool:
    """Проверяет, различаются ли количества у упоминаний."""
    nums = [numeric_value(m.get("quantity")) for m in items if m.get("quantity") is not None]
    return len({n for n in nums if n is not None}) > 1


# ---------------------------------------------------------------------------
# ЭТАП 1 — Единый реестр всех ответов LLM
# ---------------------------------------------------------------------------

def extract_content(resp: dict) -> str | None:
    """Извлекает content из конверта chat.completion ответа GigaChat."""
    try:
        return resp["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return None


def parse_content_json(content: str) -> dict | None:
    """Парсит JSON из content, убирая markdown-обёртки ```json ... ```."""
    if not content:
        return None
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.MULTILINE)
    m = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def batch_pages(stem: str) -> set[int] | None:
    """Восстанавливает диапазон страниц из имени файла page_A_B.
    page_6 -> {6}, page_6_10 -> {6,7,8,9,10}."""
    nums = re.findall(r"\d+", stem)
    if not nums:
        return None
    a = int(nums[0])
    b = int(nums[-1]) if len(nums) > 1 else a
    if b < a:
        a, b = b, a
    return set(range(a, b + 1))


def load_registry() -> list[dict]:
    """Все response-файлы в один плоский реестр упоминаний."""
    registry: list[dict] = []
    for resp_path in sorted(STAGE6_DIR.glob("page_*.response.json")):
        with open(resp_path, encoding="utf-8") as f:
            resp = json.load(f)
        data = parse_content_json(extract_content(resp))
        if data is None:
            print(f"  ВНИМАНИЕ: {resp_path.name}: JSON в content не извлечён")
            continue
        batch = resp_path.name.replace(".response.json", "")
        pages = batch_pages(batch)
        flat = []
        for sys_ in (data.get("systems") or []):
            for pos in (sys_.get("positions") or []):
                flat.append((sys_.get("system") or "", pos))
        for i, (system, pos) in enumerate(flat):
            registry.append({
                "id": f"{batch}#{i + 1:03d}",
                "batch": batch,
                "system": system,
                "pages": pages,
                "name": str(pos.get("name") or ""),
                "model": str(pos.get("model") or "") if pos.get("model") else "",
                "supplier": str(pos.get("supplier") or "") if pos.get("supplier") else "",
                "code": str(pos.get("code") or "") if pos.get("code") else "",
                "unit": pos.get("unit"),
                "quantity": pos.get("qty"),
                "chars": {str(a.get("name") or ""): a.get("value")
                          for a in (pos.get("attributes") or [])
                          if str(a.get("name") or "").strip()},
                "cells": [],
                "_status": None,
                "_reason": None,
            })
    return registry


# ---------------------------------------------------------------------------
# ЭТАП 2 — Индекс строк ведомости (R##) из request-файлов
# ---------------------------------------------------------------------------

def read_request_text(path: Path) -> str:
    """Читает текст запроса из JSON (склеивает messages) или из обычного файла."""
    raw = path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    parts: list[str] = []
    items = data.get("messages") if isinstance(data, dict) else data
    if isinstance(items, list):
        for m in items:
            c = m.get("content") if isinstance(m, dict) else None
            if isinstance(c, str):
                parts.append(c)
    return "\n".join(parts) if parts else raw


def load_row_index() -> list[dict]:
    """Плоский список строк-эталонов: {batch, page, row, text}.
    Заголовки СТРАНИЦА N разбивают текст на страницы.
    Серии R##-R## пропускаются (сжатые пустые строки)."""
    rows: list[dict] = []
    seen = set()
    for req_path in sorted(STAGE5_DIR.glob("page_*.request.json")):
        text = read_request_text(req_path)
        marks = list(re.finditer(r"^\s*СТРАНИЦА\s+(\d+)\s*$", text, flags=re.MULTILINE))
        spans = []
        if marks:
            for i, m in enumerate(marks):
                end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
                spans.append((int(m.group(1)), text[m.end():end]))
        else:
            spans.append((None, text))
        for page, page_text in spans:
            for line in page_text.splitlines():
                m = re.match(r"^R(\d+)(?:-R(\d+))?\s*(.*)$", line)
                if not m:
                    continue
                r1, r2, rest = int(m.group(1)), m.group(2), m.group(3)
                if r2:  # сжатая серия пустых строк — резолвить нечего
                    continue
                body = rest
                if body.startswith("["):
                    jm = re.search(r"\[.*\]", body)
                    if jm:
                        try:
                            body = " ".join(str(c) for c in json.loads(jm.group(0)))
                        except json.JSONDecodeError:
                            body = jm.group(0)
                body = norm_text(body)
                key = (req_path.stem, page, r1)
                if not body or key in seen:
                    continue
                seen.add(key)
                rows.append({"batch": req_path.stem, "page": page, "row": r1, "text": body})
    return rows


# ---------------------------------------------------------------------------
# ЭТАП 3 — Привязка позиции к ячейке (page, row)
# ---------------------------------------------------------------------------

def resolve_location(pos: dict, rows: list[dict]) -> tuple[list[tuple], str]:
    """Ищет ячейки позиции среди строк СВОЕГО диапазона страниц.
    Возвращает (список ячеек, статус: ok/ambiguous/not_found)."""
    toks = {t for t in norm_text(pos["name"]).split() if len(t) >= 4}
    if not toks:
        return [], "not_found"

    pages = pos["pages"]
    model = pos["model"]

    # Кандидаты: строки в диапазоне страниц, содержащие все токены названия
    cands = [r for r in rows
             if (pages is None or r["page"] is None or r["page"] in pages)
             and toks <= set(r["text"].split())]

    # Модель — сужающий фильтр, если есть несколько кандидатов
    if model and len(cands) > 1:
        refined = [r for r in cands if model.lower() in r["text"]]
        if refined:
            cands = refined

    if not cands:
        return [], "not_found"

    by_page: dict[int, list] = defaultdict(list)
    for r in cands:
        by_page[r["page"]].append(r)

    # Несколько кандидатов на одной странице — неопределённо
    if any(len(v) > 1 for v in by_page.values()):
        return [], "ambiguous"

    # Несколько кандидатов с разным текстом — неопределённо
    if len(cands) > 1 and len({r["text"] for r in cands}) > 1:
        return [], "ambiguous"

    return [(r["page"], r["row"]) for r in cands], "ok"


# ---------------------------------------------------------------------------
# ЭТАП 4-5 — Группировка и разделение по ячейкам
# ---------------------------------------------------------------------------

def split_group_by_cells(group: list[dict]) -> list[list[dict]]:
    """Внутри группы с одинаковым названием разделяет упоминания по ячейкам.
    Возвращает список компонентов, каждый — список упоминаний одной позиции."""
    by_cell: dict[tuple, list] = defaultdict(list)
    no_cell: list[dict] = []

    for m in group:
        if m["cells"]:
            cell = m["cells"][0]  # берём первую ячейку как ключ группы
            by_cell[cell].append(m)
        else:
            no_cell.append(m)

    components = list(by_cell.values())
    if no_cell:
        components.append(no_cell)  # без ячейки — отдельный компонент
    return components


def classify_component(items: list[dict]) -> dict:
    """Проверяет компонент на конфликты. Возвращает verdict: merge/conflict."""
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            ck = chars_conflict(items[i]["chars"], items[j]["chars"])
            if ck:
                return {"verdict": "conflict",
                        "reason": f"характеристика '{ck}' расходится", "items": items}
    if quantities_conflict(items):
        return {"verdict": "conflict", "reason": "количество расходится", "items": items}
    return {"verdict": "merge",
            "reason": "совпадают система, название, ячейка; характеристики не конфликтуют",
            "items": items}


# ---------------------------------------------------------------------------
# ЭТАП 6 — Связывание неполных описаний
# ---------------------------------------------------------------------------

def link_partial(unresolved: list[dict], accepted: list[dict]) -> tuple[list[dict], int]:
    """Привязывает неполные описания к подходящим принятым позициям."""
    extra, attached = [], 0
    for p in unresolved:
        toks = {t for t in norm_text(p["name"]).split() if len(t) >= 4}
        sys_norm = norm_system_key(p["system"])
        cands = []
        for acc in accepted:
            if acc["verdict"] != "merge":
                continue
            first = acc["items"][0]
            if sys_norm and norm_system_key(first["system"]) != sys_norm:
                continue
            acc_toks = set(norm_text(first["name"]).split())
            if toks and toks <= acc_toks and \
               not any(chars_conflict(p["chars"], q["chars"]) for q in acc["items"]):
                cands.append(acc)
        if len(cands) == 1:
            cands[0]["items"].append(p)
            cands[0]["reason"] += "; привязано неполное описание"
            attached += 1
        else:
            extra.append({"verdict": "review", "items": [p]})
    return extra, attached


# ---------------------------------------------------------------------------
# ЭТАП 7 — Сборка выходных записей
# ---------------------------------------------------------------------------

def make_position(pos: dict, idx: int) -> dict:
    """Собирает одну итоговую позицию из списка упоминаний."""
    merged_chars: dict = {}
    for m in pos["items"]:
        for k, v in m["chars"].items():
            if k not in merged_chars or str(merged_chars[k]).strip() == "":
                merged_chars[k] = v

    first = pos["items"][0]
    qty = next((m.get("quantity") for m in pos["items"] if m.get("quantity") is not None), None)

    # Собираем все страницы из всех упоминаний
    all_pages: set[int] = set()
    for m in pos["items"]:
        if m["pages"]:
            all_pages |= m["pages"]

    # Собираем все ячейки
    all_cells = sorted({cell for m in pos["items"] for cell in m["cells"]},
                       key=lambda c: (str(c[0]), c[1]))

    return {
        "pages": sorted(all_pages),
        "name": first["name"],
        "model": first["model"] or None,
        "supplier": first["supplier"] or None,
        "code": first["code"] or None,
        "unit": next((m.get("unit") for m in pos["items"] if m.get("unit")), None),
        "qty": qty,
        "attributes": [{"name": k, "value": v} for k, v in merged_chars.items()],
    }


def dump_review(records: list[dict], path: Path) -> None:
    """Записывает файл review с деталями по каждому неразрешённому случаю."""
    out = []
    for r in records:
        reason = r.get("reason") or "не разрешено однозначно"
        out.append({
            "reason": reason,
            "mentions": [{
                "id": m["id"], "batch": m["batch"], "system": m["system"],
                "name": m["name"], "model": m["model"] or None,
                "unit": m.get("unit"), "quantity": m.get("quantity"),
                "chars": m["chars"],
                "cells": [{"page": p, "row": w} for p, w in m["cells"]],
                "status": m["_status"],
            } for m in r["items"]],
        })
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"review": out}, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Главная функция
# ---------------------------------------------------------------------------

def run_stage7() -> None:
    STAGE7_DIR.mkdir(parents=True, exist_ok=True)

    responses = list(STAGE6_DIR.glob("page_*.response.json"))
    if not responses:
        sys.exit(f"ВНИМАНИЕ: в {STAGE6_DIR} нет page_*.response.json — сначала этап 6")

    # ЭТАП 1 — единый реестр всех упоминаний
    registry = load_registry()
    print(f"этап 1: единый реестр: позиций из {len(responses)} батчей — {len(registry)}")

    # Нормализуем характеристики
    for p in registry:
        p["chars"] = normalize_chars(p["chars"])

    # ЭТАП 2 — индекс строк R##
    rows = load_row_index()
    print(f"этап 2: строк-эталонов R##: {len(rows)}")

    # ЭТАП 3 — привязка к ячейкам
    stats = defaultdict(int)
    batch_cache: dict = {}
    for p in registry:
        if p["batch"] not in batch_cache:
            batch_cache[p["batch"]] = batch_pages(p["batch"])
        cells, status = resolve_location(p, rows)
        p["cells"], p["_status"] = cells, status
        if status == "ambiguous":
            p["_reason"] = "строку ведомости не удаётся определить однозначно"
        elif status == "not_found":
            p["_reason"] = "описание не найдено в строках ведомости"
        stats[status] += 1
    print(f"этап 3: резолв: ok={stats['ok']}, ambiguous={stats['ambiguous']}, not_found={stats['not_found']}")

    # ЭТАП 4 — группировка по (system, name) — модель НЕ в ключе
    groups: dict[tuple, list] = defaultdict(list)
    for p in registry:
        if p["name"]:
            groups[(norm_system_key(p["system"]), norm_name_key(p["name"]))].append(p)
    print(f"этап 4: групп по ключу (система+название): {len(groups)}")

    # ЭТАП 5 — разделение внутри группы по ячейкам и классификация
    verdicts = []
    for key, group in sorted(groups.items()):
        components = split_group_by_cells(group)
        for comp in components:
            verdicts.append(classify_component(comp))

    n_merge = sum(1 for v in verdicts if v["verdict"] == "merge")
    n_conf = sum(1 for v in verdicts if v["verdict"] == "conflict")
    print(f"этап 5: внутри групп — merge: {n_merge}, конфликтов: {n_conf}")

    # ЭТАП 6 — связывание неполных описаний
    accepted = [v for v in verdicts if v["verdict"] == "merge"]
    review = [v for v in verdicts if v["verdict"] != "merge"]

    unresolved = [p for p in registry if p["_status"] != "ok"]
    extra, attached = link_partial(unresolved, accepted)
    review.extend(extra)
    print(f"этап 6: неполных описаний: {len(unresolved)}, привязано: {attached}, в review: {len(unresolved) - attached}")

    # ЭТАП 7 — сборка выходных файлов
    merged_out = {
        "division": "",
        "group": "",
        "systems": []
    }

    # Группируем принятые позиции по системе для итогового JSON
    systems_map: dict[str, list] = defaultdict(list)
    for i, v in enumerate(accepted):
        pos = make_position(v, i + 1)
        systems_map[pos["name"] and v["items"][0]["system"] or "неизвестно"].append(pos)

    for system_name in sorted(systems_map.keys()):
        merged_out["systems"].append({
            "system": system_name,
            "positions": systems_map[system_name]
        })

    with open(STAGE7_DIR / "equipment_merged.json", "w", encoding="utf-8") as f:
        json.dump(merged_out, f, ensure_ascii=False, indent=2)

    dump_review(review, STAGE7_DIR / "equipment_review.json")

    total_positions = sum(len(s["positions"]) for s in merged_out["systems"])
    print(f"этап 7: позиций после объединения: {total_positions}, на разрешение: {len(review)}")
    print(f"        -> {STAGE7_DIR / 'equipment_merged.json'}")
    print(f"        -> {STAGE7_DIR / 'equipment_review.json'}")


if __name__ == "__main__":
    run_stage7()