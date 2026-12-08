# stage6_validate.py — этап 6: валидация (Pydantic + регулярки) и дедупликация позиций
#
# Вход:  dir_debug/stage5/merged.json
# Выход: dir_debug/stage6/validated.json — чистый документ (позиции с "pages", "issues")
#        dir_debug/stage6/report.json    — что исправлено, что не разобралось

import json
import re
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

STAGE5_DIR = Path("dir_debug/stage5")
STAGE6_DIR = Path("dir_debug/stage6")
MERGED_PATH = STAGE5_DIR / "merged.json"

# --- справочники ----------------------------------------------------------

def norm_key(s) -> str:
    """'Макс температура,°С' -> 'макс температура с' — ключ для словарей."""
    s = re.sub(r"[^\wа-я ]", "", str(s or "").lower().replace("ё", "е"))
    return re.sub(r"\s+", " ", s).strip()


CANON_ATTRS = [
    "Тип", "Тип соединения", "Тип изделия", "Материал", "Производитель/модель",
    "Максимальное давление", "Максимальная температура", "Диаметр",
    "Диаметр подключения", "Расход", "Пропускная способность",
    "Диапазон регулировки", "Диапазон давления", "Объем", "Высота подъема",
    "Количество пластин", "Время перемещения", "Питание", "Класс точности",
    "Класс защиты от влаги", "Рабочая среда",
]

# варианты OCR и сокращения -> каноническое имя (ключи в нормализованном виде)
ATTR_ALIASES = {**{norm_key(n): n for n in CANON_ATTRS},   # канон -> канон

    "давление": "Максимальное давление",
    "макс давление": "Максимальное давление",
    "pn": "Максимальное давление",
    "ру": "Максимальное давление",
    "тмакс": "Максимальная температура",
    "температура": "Максимальная температура",
    "макс температура": "Максимальная температура",
    "макс температура с": "Максимальная температура",
    "макс температурас": "Максимальная температура",
    "диаметр": "Диаметр",
    "ду": "Диаметр",
    "диаметр присоединений": "Диаметр подключения",
    "dn": "Диаметр подключения",
    "расход": "Расход",
    "q": "Расход",
    "kvs": "Пропускная способность",
    "ку": "Пропускная способность",
    "диапазон": "Диапазон регулировки",
    "диапазон настройки": "Диапазон регулировки",
    "объем": "Объем",
    "объем жидкости": "Объем",
    "число пластин": "Количество пластин",
    "питание": "Питание",
    "время перемещения": "Время перемещения",
    "материал": "Материал",
    "материал пластин": "Материал",
    "материал прокладок": "Материал",
    "среда": "Рабочая среда",
    "назначение": "Рабочая среда",
    "производитель": "Производитель/модель",
    "производитель модель": "Производитель/модель",
    "модель": "Производитель/модель",
    "тип": "Тип",
    "тип изделия": "Тип изделия",
    "класс точности": "Класс точности",
    "класс защиты от влаги": "Класс защиты от влаги",
    "высота подъема": "Высота подъема",
    "тип соединения": "Тип соединения",
    "соединения": "Тип соединения",
    "тип теплообменника": "Производитель/модель",
}

# характеристики-строки: значение не число и не подлежит нормализации
KEEP_RAW_ATTRS = {
    "Тип", "Тип соединения", "Тип изделия", "Материал", "Производитель/модель",
    "Рабочая среда", "Класс точности", "Класс защиты от влаги", "Высота подъема",
}

# единица по умолчанию, если значение — голое число
UNIT_BY_ATTR = {
    "Максимальное давление": "бар",
    "Максимальная температура": "°C",
    "Диаметр": "Ду",
    "Диаметр подключения": "DN",
    "Расход": "м3/ч",
    "Пропускная способность": "м3/ч",
    "Количество пластин": "шт.",
    "Объем": "л",
    "Время перемещения": "с",
}

# извлечение числа из «грязного» значения (Ру40, Тмакс=200°С, Kvs=69,68м3/ч ...)
NUM = r"(\d+(?:[.,]\d+)?)"
BARE_NUM = re.compile(rf"^{NUM}$")

VALUE_EXTRACT = {
    "Максимальное давление": (re.compile(rf"(?:ру|pn|рn)\s*=?\s*{NUM}", re.I), "бар"),
    "Максимальная температура": (re.compile(rf"тм[ао]х\s*=?\s*{NUM}", re.I), "°C"),
    "Диаметр": (re.compile(rf"\bду\s*{NUM}", re.I), "Ду"),
    "Диаметр подключения": (re.compile(rf"d[nн№]\s*{NUM}", re.I), "DN"),
    "Расход": (re.compile(rf"\bq\s*=?\s*{NUM}", re.I), "м3/ч"),
    "Пропускная способность": (re.compile(rf"(?:kvs|ку)\s*=?\s*{NUM}", re.I), "м3/ч"),
    "Время перемещения": (re.compile(rf"{NUM}\s*с\b", re.I), "с"),
    "Питание": (re.compile(rf"{NUM}\s*в", re.I), "В"),
}

# типовые ошибки OCR в наименованиях (для ключа дедупликации)
OCR_FIX = [
    (r"\bкрон\b", "кран"),
    (r"клопон", "клапан"),
    (r"шломоотделител", "шламоотделител"),
    (r"зотвор", "затвор"),
    (r"\bносос\b", "насос"),
    (r"флонц", "фланц"),
    (r"довления", "давления"),
    (r"переподо", "перепада"),
    (r"встовк", "вставк"),
    (r"сетчот", "сетчат"),
]

# --- pydantic-модели (проверка структуры документа) ------------------------

class Attribute(BaseModel):
    name: str
    value: str | float | int | None = None

    @field_validator("name", "value", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v


class Position(BaseModel):
    page: int | None = None
    name: str
    model: str | None = None
    supplier: str | None = None
    code: str | None = None
    unit: str | None = None
    qty: str | float | int | None = None
    attributes: list[Attribute] = Field(default_factory=list)


class System(BaseModel):
    system: str = "неизвестно"
    positions: list[Position] = Field(default_factory=list)


class Document(BaseModel):
    division: str = ""
    group: str = ""
    systems: list[System] = Field(default_factory=list)


# --- нормализация значений -------------------------------------------------

def fmt_num(s: str) -> str:
    v = float(s.replace(",", "."))
    return str(int(v)) if v.is_integer() else f"{v:g}"


def norm_unit(raw) -> str:
    s = re.sub(r"['\".,\s]", "", str(raw or "").strip().lower())
    return "шт." if s in {"шт", "шt", "im"} else str(raw or "").strip()


def parse_qty(raw):
    """'2' -> 2; '-' -> None; 'а', '98\'0' -> None + предупреждение."""
    if raw is None:
        return None, None
    s = str(raw).strip().replace(" ", "")
    if s in {"", "-", "—", "–"}:
        return None, "количество не указано («-»)"
    if not re.fullmatch(r"\d+(?:[.,]\d+)?", s):
        return None, f"нечитаемое количество «{raw}» — поставлено null"
    v = float(s.replace(",", "."))
    return (int(v) if v.is_integer() else v), None


def norm_attr_value(canon: str, raw):
    """Числа и единицы к каноническому виду. Возвращает (значение, предупреждение)."""
    s = str(raw or "").strip()
    if not s:
        return None, "пустое значение характеристики"
    unit = UNIT_BY_ATTR.get(canon, "")

    m = BARE_NUM.match(s)                       # "40" -> "40 бар", "150" -> "Ду150"
    if m:
        return f"{unit}{fmt_num(m.group(1))}" if unit in ("Ду", "DN") \
            else f"{fmt_num(m.group(1))} {unit}".strip(), None

    rule = VALUE_EXTRACT.get(canon)             # "Ру40" -> "40 бар", "Ду150" -> "Ду150"
    if rule:
        rx, u = rule
        m = rx.search(s)
        if m:
            return f"{u}{fmt_num(m.group(1))}" if u in ("Ду", "DN") \
                else f"{fmt_num(m.group(1))} {u}", None

    if canon.startswith("Диапазон"):            # "0,9-10,0 бор" -> "0.9-10 бар"
        m = re.search(rf"{NUM}\s*[-–]\s*{NUM}", s)
        if m:
            u = UNIT_BY_ATTR.get(canon, "бар")
            return f"{fmt_num(m.group(1))}-{fmt_num(m.group(2))} {u}", None

    if canon in KEEP_RAW_ATTRS:                 # "ET-015M-2052872", "чугун" — как есть
        return s, None

    nums = re.findall(NUM, s)                   # ровно одно число в тексте -> берём
    if len(nums) == 1:
        return f"{fmt_num(nums[0])} {unit}".strip(), None

    return s, f"значение не нормализовано: «{s}»"


def norm_name(s) -> str:
    s = re.sub(r"\s+", " ", str(s or "").lower().replace("ё", "е")).strip()
    for pat, rep in OCR_FIX:
        s = re.sub(pat, rep, s)
    return s


def normalize_position(pos: dict):
    """Нормализует одну позицию. Возвращает (позиция|None, предупреждения);
    None — позиция отброшена (пустое имя)."""
    issues = []
    pos["name"] = " ".join(str(pos.get("name") or "").split())
    if not pos["name"]:
        return None, ["пустое наименование — позиция отброшена"]

    qty, issue = parse_qty(pos.get("qty"))
    if issue:
        issues.append(issue)
    pos["qty"] = qty

    new_unit = norm_unit(pos.get("unit"))
    if new_unit != (pos.get("unit") or "").strip():
        issues.append(f"единица «{pos.get('unit')}» -> «{new_unit}»")
    pos["unit"] = new_unit

    attrs, seen = [], set()
    for a in pos.get("attributes") or []:
        canon = ATTR_ALIASES.get(norm_key(a.get("name")))
        if canon is None:
            issues.append(f"характеристика «{a.get('name')}» вне словаря — отброшена")
            continue
        if canon in seen:
            issues.append(f"дубль характеристики «{canon}» — оставлено первое")
            continue
        seen.add(canon)
        val, issue = norm_attr_value(canon, a.get("value"))
        if issue:
            issues.append(f"«{a.get('name')}»: {issue}")
        if val is not None:
            attrs.append({"name": canon, "value": val})
    pos["attributes"] = attrs
    return pos, issues


# --- дедупликация ----------------------------------------------------------

def dedup_key(p: dict):
    """Ключ группы: код продукции > модель > нормализованное наименование.
    Дедупликация идёт только внутри системы — одинаковые позиции разных
    систем не сливаются."""
    code = (p.get("code") or "").strip().upper()
    if code:
        return ("code", code)
    model = (p.get("model") or "").strip().upper()
    if model:
        return ("model", model)
    return ("name", norm_name(p.get("name") or ""))


def merge_group(grp: list, key, report: dict) -> dict:
    """Сливает группу дублей: суммирует qty, собирает страницы, честно
    помечает расхождения."""
    base = dict(grp[0])
    base["pages"] = [p.get("page") for p in grp if p.get("page") is not None]
    base.pop("page", None)
    issues = base.get("issues", [])

    qty_vals = [p.get("qty") for p in grp if p.get("qty") is not None]
    if qty_vals:
        base["qty"] = sum(qty_vals)
        if len(qty_vals) < len(grp):
            issues.append("количество известно не во всех строках — просуммировано по известным")
    else:
        base["qty"] = None

    for field in ("model", "supplier", "code", "unit"):
        vals = sorted({p.get(field) for p in grp if p.get(field)})
        if len(vals) > 1:
            issues.append(f"«{field}» различается в строках: {vals}")

    attrs, conflicts = {}, set()
    for p in grp:
        for a in p.get("attributes", []):
            if a["name"] in attrs and attrs[a["name"]] != a["value"]:
                conflicts.add(a["name"])
            attrs.setdefault(a["name"], a["value"])
    for n in sorted(conflicts):
        issues.append(f"характеристика «{n}» различается в дублях — оставлено первое значение")
    base["attributes"] = [{"name": k, "value": v} for k, v in attrs.items()]

    base["issues"] = issues
    report["merged_groups"].append({
        "key": list(key), "pages": base["pages"], "qty_total": base["qty"],
    })
    return base


def dedup_system(positions: list, report: dict) -> list:
    groups, order = {}, []
    for pos in positions:
        k = dedup_key(pos)
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(pos)

    out = []
    for k in order:
        grp = groups[k]
        if len(grp) == 1:
            p = grp[0]
            p["pages"] = [p.pop("page")] if p.get("page") is not None else []
            out.append(p)
        else:
            out.append(merge_group(grp, k, report))
    return out


# --- основной проход -------------------------------------------------------

def run_stage6(merged_path=MERGED_PATH, out_dir=STAGE6_DIR) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    with open(merged_path, encoding="utf-8") as f:
        raw = json.load(f)

    doc = Document.model_validate(raw)          # 1) структура документа

    report = {"positions_raw": 0, "positions_after_dedup": 0,
              "merged_groups": [], "issues": []}

    out_systems = []
    for system in doc.systems:
        positions = []
        for pos in system.positions:
            report["positions_raw"] += 1
            p = pos.model_dump()
            p, issues = normalize_position(p)   # 2) нормализация значений
            if p is None:
                report["issues"].extend(i for i in issues)
                continue
            if issues:
                p["issues"] = issues
                report["issues"].extend(f"стр. {p.get('page')}: {i}" for i in issues)
            positions.append(p)
        deduped = dedup_system(positions, report)  # 3) дедупликация и суммирование
        report["positions_after_dedup"] += len(deduped)
        out_systems.append({"system": system.system or "неизвестно", "positions": deduped})

    out_doc = {"division": doc.division, "group": doc.group, "systems": out_systems}

    with open(out_dir / "validated.json", "w", encoding="utf-8") as f:
        json.dump(out_doc, f, ensure_ascii=False, indent=2)
    with open(out_dir / "report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"stage6 done: позиций {report['positions_raw']} -> {report['positions_after_dedup']} "
          f"(склеено групп: {len(report['merged_groups'])}), "
          f"предупреждений: {len(report['issues'])}")
    return out_doc


if __name__ == "__main__":
    run_stage6()
