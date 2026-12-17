"""
Читает Excel-выгрузку (сводка: Подразделение -> Группа конструктивных
элементов -> Конструктивный элемент -> Оборудование) и переводит её в JSON.

TEMPLATE_JSON = {
  "division": "",
  "group": "",
  "systems": [
    {
      "system": "",
      "positions": [
        {
          "page": null,
          "name": "",
          "model": null,
          "supplier": null,
          "code": null,
          "unit": null,
          "qty": null,
          "attributes": [
            {"name": "", "value": null}
          ]
        }
      ]
    }
  ]
}

Уровень иерархии определяется отступом первой ячейки строки:
  0 — Подразделение, 2 — Группа конструктивных элементов,
  4 — Конструктивный элемент (система), 6 — Оборудование (позиция),
  8 — атрибут позиции (Наименование в A, Значение в D).
Количество позиции — в столбце G.
Если отступов в файле нет, уровни определяются по строкам-заголовкам.
"""

import json
import re
import sys

import openpyxl

LEVEL_DIVISION = "Подразделение"
LEVEL_GROUP = "Группа конструктивных элементов"
LEVEL_SYSTEM = "Конструктивный элемент"
LEVEL_EQUIPMENT = "Оборудование"
HEADER_LABELS = {LEVEL_DIVISION, LEVEL_GROUP, LEVEL_SYSTEM, LEVEL_EQUIPMENT}
SKIP_LABELS = {"Наименование", "Значение"}


def clean(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        return value if value else None
    return value


def parse_filter(ws):
    """Достаёт division и group из строки 'Отбор: ...' (если она есть)."""
    for row in ws.iter_rows(min_row=1, max_row=10):
        cells = [clean(c.value) for c in row]
        if any(isinstance(v, str) and v.startswith("Отбор") for v in cells):
            text = " ".join(str(v) for v in cells if v)
            m = re.search(r'Подразделение\s+Равно\s+"([^"]*)"', text)
            division = m.group(1).strip() if m else None
            m = re.search(r'В\s+группе\s+"([^"]*)"', text)
            group = m.group(1).strip() if m else None
            return division, group
    return None, None


def new_position(name, qty):
    return {
        "page": None,
        "name": str(name),
        "model": None,
        "supplier": None,
        "code": None,
        "unit": None,
        "qty": qty,
        "attributes": [],
    }


def rows_with_meta(ws):
    """(строка A, значение D, количество G, отступ A)."""
    for row in ws.iter_rows():
        a = clean(row[0].value)
        d = clean(row[3].value) if len(row) > 3 else None
        g = clean(row[6].value) if len(row) > 6 else None
        indent = row[0].alignment.indent or 0
        yield a, d, g, indent


def convert_by_indent(rows):
    result = {"division": "", "group": "", "systems": []}
    current_system = None

    for a, d, g, indent in rows:
        if a is None or a in SKIP_LABELS or a in HEADER_LABELS:
            continue

        if indent <= 0:                       # Подразделение
            if not result["division"] and g is not None:
                result["division"] = str(a)
        elif indent <= 2:                     # Группа конструктивных элементов
            if not result["group"] and g is not None:
                result["group"] = str(a)
        elif indent <= 4:                     # Конструктивный элемент (система)
            current_system = {"system": str(a), "positions": []}
            result["systems"].append(current_system)
        elif indent <= 6:                     # Оборудование (позиция)
            if current_system is None:
                current_system = {"system": "", "positions": []}
                result["systems"].append(current_system)
            current_system["positions"].append(new_position(a, g))
        else:                                 # Атрибут позиции
            if current_system is not None and current_system["positions"]:
                current_system["positions"][-1]["attributes"].append(
                    {"name": str(a), "value": d}
                )
    return result


def convert_by_headers(rows):
    """Fallback: уровни — по строкам-заголовкам («Подразделение» и т.д.)."""
    result = {"division": "", "group": "", "systems": []}
    pending = []
    in_equipment = False
    current_system = None

    for a, d, g, _ in rows:
        if a is None:
            continue
        if a in HEADER_LABELS:
            if a == LEVEL_EQUIPMENT:
                in_equipment = True
            else:
                pending.append(a)
            continue
        if a in SKIP_LABELS:
            continue

        if g is not None and d is None:
            if pending:
                level = pending.pop(0)
                if level == LEVEL_DIVISION and not result["division"]:
                    result["division"] = str(a)
                elif level == LEVEL_GROUP and not result["group"]:
                    result["group"] = str(a)
                elif level == LEVEL_SYSTEM:
                    current_system = {"system": str(a), "positions": []}
                    result["systems"].append(current_system)
            else:
                if current_system is None:
                    current_system = {"system": "", "positions": []}
                    result["systems"].append(current_system)
                current_system["positions"].append(new_position(a, g))
        elif d is not None:
            if current_system is not None and current_system["positions"]:
                current_system["positions"][-1]["attributes"].append(
                    {"name": str(a), "value": d}
                )
    return result


def convert(path, sheet_name=None):
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet_name] if sheet_name else wb.worksheets[0]

    division, group = parse_filter(ws)
    rows = list(rows_with_meta(ws))

    if any(r[3] > 0 for r in rows):
        result = convert_by_indent(rows)
    else:
        result = convert_by_headers(rows)

    result["division"] = result["division"] or division or ""
    result["group"] = result["group"] or group or ""
    return result


def main():    
    from pathlib import Path

    dir_pth = Path(__file__).resolve().parent
    excel_pth = dir_pth.parent / 'data/ИТП - преобразованный исходник.xlsx'

    json_pth = dir_pth / (excel_pth.stem + ".json")

    data = convert(excel_pth)
    with open(json_pth, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"Готово: {json_pth}")


if __name__ == "__main__":
    main()
