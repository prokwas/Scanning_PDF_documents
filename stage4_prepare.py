# stage4_prepare.py — этап 4: фильтрация блоков и подготовка LLM-запросов постранично
#
# Вход:  dir_debug/stage3/page_N.json — сырой результат PPStructureV3
# Выход: dir_debug/stage4/page_N.json — очищенный JSON страницы + текст для LLM
#
# Принцип этапа: НИКАКАЯ информация не теряется.
# - Блоки удаляются только по списку DROP_BLOCK_LABELS (решение по составу,
#   сырые файлы этапа 3 всегда остаются нетронутыми).
# - Пустые строки/столбцы таблиц НЕ удаляются: пустая строка после OCR может
#   быть нераспознанной данными строкой. Серии пустых строк (>= EMPTY_RUN_MIN)
#   сжимаются в рендере без потерь (строки серии идентичны), факты о пустых
#   строках/столбцах уходят в диагностику (warnings), данные сохраняются.
# - Если HTML таблицы не разобрался — в текст выводится исходное содержимое
#   блока с причиной, таблица не пропускается молча; ошибка одного блока
#   не останавливает страницу.
# - Заголовки таблиц переносятся в секцию таблицы (не удаляются, не дублируются).
#   Заголовки, не прошедшие строгую привязку, остаются обычным текстом в потоке.
# - Текст внутри <caption> и вне строк/ячеек таблицы (stray), в том числе
#   внутри <tr> вне ячеек (некорректный HTML), сохраняется и выводится.
# - Хвосты (tail) вложенных таблиц при удалении сохраняются в родительской ячейке.
# - Блоки без валидной геометрии не участвуют в привязке заголовков, но их
#   текст попадает в поток как обычно — ничего не теряется.
# - В выходной JSON входит весь очищенный page_json (координаты, layout, всё).

import json
import re
from pathlib import Path

from lxml import html as lhtml

from common import load_page_files

STAGE3_DIR = Path("dir_debug/stage3")
STAGE4_DIR = Path("dir_debug/stage4")


# === 1. ЧИСТКА БЛОКОВ ===========================================================

DROP_BLOCK_LABELS = {
    "number",        # номера страниц, штампы формата (А1)
    "image",         # растровые картинки, логотипы, фрагменты чертежей
    "seal",          # печати и подписи
    "chart",         # диаграммы
    "figure_title",  # подписи к рисункам: даты штампов и прочий мусор
}


def clean_blocks_on_page_json(page_json: dict) -> dict:
    """
    Чистит известные по структуре PP-StructureV3 места:
    parsing_res_list (block_label),
    layout_det_res.boxes (label), 
    seal_res_list.
    Возвращает новую копию; исходные данные этапа 3 не изменяются.



    Как чистим блоки. 
    Почему именно эти три места, по вашей же цитате из документации:

    parsing_res_list — единственное место, где живёт block_label; здесь же block_content и block_bbox — то, из чего этап 4 собирает текст запроса.
    layout_det_res — разметка детекции: боксы с label, cls_id, score. Чистим по label (строковая метка стабильнее, чем cls_id, привязанный к версии модели).
    seal_res_list — у печатей есть собственный подконвейер распознавания (rec_texts, rec_polys и т. д.); даже если когда-нибудь включите use_seal_recognition, содержимое печатей нам не нужно — список убираем целиком.
    Всё остальное из приведённой структуры трогать не нужно:

    Что не трогаем.
    overall_ocr_res (dt_polys, rec_texts, rec_scores...) — плоский список всех текстовых строк страницы без меток; отфильтровать по метке нельзя, а в запрос к LLM он не попадает (этап 4 передаёт только отрендеренный текст). Не трогаем.
    table_res_list (cell_box_list, pred_html, table_ocr_pred) — данные таблиц, они нам как раз нужны. Не трогаем. (Кстати, заметьте: pred_html там дублирует block_content таблиц — если захотите брать HTML прямо оттуда, это альтернативный источник того же самого.)
    doc_preprocessor_res, model_settings, width/height — метаданные, без меток. Не трогаем.
    formula_res_list — у вас use_formula_recognition: false, списка не будет; если когда-нибудь включите — это формулы, для спецификаций оборудования не нужны, тогда добавьте cleaned.pop("formula_res_list", None) рядом с seal_res_list.

    """
    cleaned = dict(page_json)

    cleaned["parsing_res_list"] = [
        b for b in page_json.get("parsing_res_list", [])
        if b.get("block_label") not in DROP_BLOCK_LABELS
    ]

    layout = cleaned.get("layout_det_res")
    if isinstance(layout, dict):
        layout = dict(layout)  # копия, чтобы не менять вложенный dict исходника
        layout["boxes"] = [
            b for b in layout.get("boxes", [])
            if b.get("label") not in DROP_BLOCK_LABELS
        ]
        cleaned["layout_det_res"] = layout

    cleaned.pop("seal_res_list", None)  # результаты распознавания печатей — целиком
    return cleaned


# === 2. РАЗБОР ТАБЛИЦ ===========================================================

def _clean_cell_text(el) -> str:
    r"""Текст ячейки: пробелы и переносы схлопываются в один пробел.
    HTML-сущности уже декодированы парсером lxml — повторный unescape
    НЕ применяем: он необратимо портит текст, где автор документа писал
    амперсанды буквально («&amp;» превращался бы в «&»). Неразрывный
    пробел (\xa0 от &nbsp;) корректно схлопывается регэкспом \s+."""
    txt = "".join(el.itertext())
    return re.sub(r"\s+", " ", txt).strip()


def _extract_nested_tables(cell) -> list[str]:
    """Удаляет из ячейки самые внешние вложенные <table> (у которых нет
    таблицы-предка среди найденных в этой ячейке), возвращает их HTML
    для отдельного разбора.

    При удалении каждого элемента его tail (текст сразу после закрывающего
    тега) СОХРАНЯЕТСЯ: приклеивается к предыдущему соседу, а если соседей
    нет — к тексту перед элементом внутри ячейки. Без этого фрагмент
    «Продолжение примечания.» после <table> терялся бы вместе с удалённым
    элементом. Таблицы большей глубины вложенности сериализуются вместе
    со своей внешней и разбираются рекурсивно — двойного разбора нет."""
    candidates = cell.xpath(".//table")
    top_nested = [t for t in candidates
                  if not any(a in candidates for a in t.xpath("ancestor::table"))]
    htmls = []
    for t in top_nested:
        htmls.append(lhtml.tostring(t, encoding="unicode"))
        parent = t.getparent()
        tail = t.tail or ""
        if tail:
            prev = t.getprevious()
            if prev is not None:
                prev.tail = (prev.tail or "") + tail
            else:
                parent.text = (parent.text or "") + tail
        parent.remove(t)
    return htmls


def _parse_span(cell, attr: str, warnings: list) -> int:
    """Безопасное чтение colspan/rowspan. Отсутствие атрибута — 1 (норма).
    Некорректное значение (не число, 0, отрицательное) трактуется как 1
    с записью предупреждения — ячейка гарантированно попадает в сетку,
    геометрия не ломается, страница не останавливается. Полноценная
    поддержка особых значений HTML (rowspan="0" = «до конца секции
    строк») — возможное расширение позже, когда встретится на данных."""
    raw = cell.get(attr)
    if raw is None:
        return 1
    try:
        val = int(str(raw).strip())
    except ValueError:
        warnings.append(f"{attr}={raw!r} не число -> 1")
        return 1
    if val < 1:
        warnings.append(f"{attr}={raw!r} некорректно (<=0) -> 1")
        return 1
    return val


def _extract_stray(table_el) -> tuple[str, list[str]]:
    """Текст непосредственно внутри <table> ВНЕ строк и ячеек: текст между
    элементами (table_el.text), хвосты прямых детей, содержимое прямых
    детей-не-строк. Ничего не теряется молча. Прямые дети-<table> (некор-
    ректный HTML, но бывает) сериализуются и возвращаются как вложенные —
    их содержимое тоже дойдёт до секций, а не исчезнет."""
    parts = []
    nested_htmls = []
    if table_el.text and table_el.text.strip():
        parts.append(table_el.text.strip())
    for child in list(table_el):
        tag = child.tag if isinstance(child.tag, str) else ""
        if tag == "table":
            nested_htmls.append(lhtml.tostring(child, encoding="unicode"))
            if child.tail and child.tail.strip():
                parts.append(child.tail.strip())
            table_el.remove(child)
            continue
        if tag not in ("tr", "thead", "tbody", "tfoot", "caption"):
            parts.append(_clean_cell_text(child))
        if child.tail and child.tail.strip():
            parts.append(child.tail.strip())
    return " ".join(p for p in parts if p).strip(), nested_htmls


def _extract_tr_stray(tr) -> tuple[str, list[str]]:
    """Текст и таблицы внутри <tr> ВНЕ ячеек (некорректный HTML, но lxml такое
    пропускает молча): текст до/между/после детей tr, хвосты детей,
    дети-не-ячейки. Прямые дети-<table> сериализуются и возвращаются как
    вложенные. Без этой функции содержимое таблицы-сиблинга td внутри tr
    терялось молча."""
    parts = []
    nested = []
    if tr.text and tr.text.strip():
        parts.append(tr.text.strip())
    for child in list(tr):
        tag = child.tag if isinstance(child.tag, str) else ""
        if tag == "table":
            nested.append(lhtml.tostring(child, encoding="unicode"))
        elif tag not in ("td", "th"):
            parts.append(_clean_cell_text(child))
        if child.tail and child.tail.strip():
            parts.append(child.tail.strip())
    return " ".join(p for p in parts if p).strip(), nested


def _parse_single_table(table_el, out: list) -> None:
    """Разбирает ОДНУ таблицу и добавляет её структуру в out.

    - внутренний <caption> читается отдельно и попадает в поле caption
      структуры (используется, если к блоку не привязан внешний заголовок);
    - текст вне строк и ячеек собирается в поле stray — не теряется молча
      (включая некорректный случай таблицы/текста внутри tr вне ячеек);
    - строки — только ПРЯМЫЕ потомки таблицы (./tr, ./thead/tr, ./tbody/tr,
      ./tfoot/tr): строки вложенных таблиц в сетку родителя не попадают;
    - colspan/rowspan читаются безопасно (_parse_span), предупреждения
      собираются в поле warnings;
    - объединённая ячейка (colspan/rowspan) разворачивается на все покрытые
      клетки с ПОВТОРОМ текста — для LLM это однозначный сигнал объединения;
    - размещение ячейки ищет место, где свободна ВСЯ её область
      (строки rowspan и столбцы colspan) — сетка не портится соседними
      объединениями;
    - если в ячейке была вложенная таблица, она извлекается из ячейки
      С СОХРАНЕНИЕМ tail, на её месте остаётся пометка «(вложенная таблица
      — см. следующую секцию)», а сама таблица разбирается следом отдельной
      секцией — ничего не теряется и не дублируется;
    - n_rows берётся из фактического списка tr: полностью пустая строка
      сохраняется; счётчики пустых строк/столбцов попадают в warnings,
      серии пустых строк сжимаются в рендере (см. render_table).
    """
    warnings: list[str] = []

    # внутренний <caption> — заголовок самой HTML-таблицы
    cap_els = table_el.xpath("./caption")
    internal_caption = _clean_cell_text(cap_els[0]) if cap_els else None

    # stray-текст и прямые дети-таблицы — до разбора строк
    stray_text, stray_nested = _extract_stray(table_el)
    pending_nested = list(stray_nested)
    stray_parts = [stray_text] if stray_text else []

    trs = table_el.xpath("./tr | ./thead/tr | ./tbody/tr | ./tfoot/tr")
    occupied = {}                      # (строка, столбец) -> текст ячейки
    for r, tr in enumerate(trs):
        # содержимое tr вне ячеек (таблицы-сиблинги td, хвосты) — не теряется
        tr_stray, tr_nested = _extract_tr_stray(tr)
        if tr_stray:
            stray_parts.append(tr_stray)
        pending_nested.extend(tr_nested)
        c = 0
        for cell in tr.xpath("./td|./th"):
            cs = _parse_span(cell, "colspan", warnings)
            rs = _parse_span(cell, "rowspan", warnings)
            # место, где свободна вся область ячейки: rs строк × cs столбцов
            while any((r + dr, c + dc) in occupied
                      for dr in range(rs) for dc in range(cs)):
                c += 1
            nested_htmls = _extract_nested_tables(cell)
            pending_nested.extend(nested_htmls)
            txt = _clean_cell_text(cell)
            if nested_htmls:
                note = "(вложенная таблица — см. следующую секцию)"
                txt = f"{txt} {note}" if txt else note
            for dr in range(rs):
                for dc in range(cs):
                    occupied[(r + dr, c + dc)] = txt
            c += cs

    n_rows = len(trs)
    n_cols = max((c for _, c in occupied), default=-1) + 1
    rows = [[occupied.get((r, c), "") for c in range(n_cols)] for r in range(n_rows)]

    # диагностика пустых строк и столбцов: данные НЕ меняем, только предупреждения.
    # Пустая строка после OCR может быть нераспознанной данными строкой — ничего
    # не удаляем, но серию пустых строк в рендере сжимаем (render_table), а
    # большую долю пустых строк или пустой столбец фиксируем в диагностике.
    empty_rows = sum(1 for row in rows if not any(cell.strip() for cell in row))
    empty_cols = [c + 1 for c in range(n_cols)
                  if all(not row[c].strip() for row in rows)]
    if empty_rows:
        warnings.append(f"полностью пустых строк: {empty_rows} из {n_rows}")
    if empty_cols:
        warnings.append("полностью пустые столбцы: "
                        + ", ".join(map(str, empty_cols))
                        + " (возможно, артефакт colspan/rowspan)")

    stray_text = " ".join(stray_parts).strip()

    entry = {"rows": rows, "n_rows": n_rows, "n_cols": n_cols}
    if internal_caption:
        entry["caption"] = internal_caption
    if stray_text:
        entry["stray"] = stray_text
    if warnings:
        entry["warnings"] = warnings
    out.append(entry)

    # вложенные таблицы — следом за родителем, в порядке следования
    for h in pending_nested:
        ndoc = lhtml.fromstring(h)
        for t in ndoc.xpath("//table[not(ancestor::table)]"):
            _parse_single_table(t, out)


def parse_tables_html(table_html: str) -> tuple[list[dict], str | None]:
    """Все верхние таблицы block_content -> (список структур, ошибка или None).

    Ошибка разбора HTML перехватывается ЗДЕСЬ и возвращается строкой —
    обработка страницы не прерывается, а вызывающий код выводит fallback
    с причиной. Пустое содержимое — не ошибка: возвращается пустой список,
    вызывающий код делает fallback на исходное содержимое блока.
    Ошибка при разборе ЧАСТИ таблиц (после уже разобранных) возвращает
    и разобранные структуры, и сообщение — ничего не теряется молча."""
    if not table_html or not table_html.strip():
        return [], None
    try:
        doc = lhtml.fromstring(table_html)
    except Exception as exc:  # разбор HTML не должен останавливать страницу
        return [], f"ошибка разбора HTML: {exc.__class__.__name__}: {exc}"
    result: list[dict] = []
    error: str | None = None
    try:
        for t in doc.xpath("//table[not(ancestor::table)]"):
            _parse_single_table(t, result)
    except Exception as exc:
        error = f"ошибка разбора таблицы: {exc.__class__.__name__}: {exc}"
    return result, error


# === 2a. НОРМАЛИЗАЦИЯ КООРДИНАТ =================================================

def normalize_bbox(bbox) -> list | None:
    """Приводит block_bbox к единому виду [x_min, y_min, x_max, y_max].

    Поддерживает фактические форматы PP-StructureV3:
    - плоский прямоугольник [x0, y0, x1, y1] — основной случай parsing_res_list;
    - полигон [[x0,y0], [x1,y1], ...] любой длины >= 3 точек — берётся
      описывающий прямоугольник по min/max координат;
    - нет данных / некорректный формат -> None (блок без геометрии:
      в привязке заголовков пропускается, текст попадает в поток как
      обычно — ничего не теряется).
    """
    if not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
        return None

    # плоский прямоугольник: все элементы — числа (bool отсекаем явно)
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in bbox):
        if len(bbox) == 4:
            x0, y0, x1, y1 = bbox
            return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
        return None

    # полигон: список точек [[x, y], ...]
    if all(isinstance(p, (list, tuple)) and len(p) == 2
           and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in p)
           for p in bbox):
        xs = [p[0] for p in bbox]
        ys = [p[1] for p in bbox]
        return [min(xs), min(ys), max(xs), max(ys)]

    return None


# === 3. ПОРЯДОК ЧТЕНИЯ ==========================================================

def sort_blocks_by_reading_order(blocks: list) -> list:
    """Возвращает блоки в порядке чтения страницы. ОДНА стратегия:

    1) у всех блоков есть block_order — сортируем по нему (модель сама
       задала порядок чтения, доверяем ему);
    2) иначе — сохраняем ИСХОДНЫЙ порядок parsing_res_list: он отражает
       порядок чтения, восстановленный моделью layout-анализа. Геометрическая
       пересортировка НЕ применяется: сортировка по (y, x) ломает порядок
       на двух колонках и таблицах на одной высоте (верхние кромки отличаются
       на пиксели), а совпадение с модельным порядком она не улучшает.

    Список копируется — исходный список блоков не пересортировывается.
    """
    if not blocks:
        return []
    if all(isinstance(b.get("block_order"), int) for b in blocks):
        return sorted(blocks, key=lambda b: b["block_order"])
    return list(blocks)


def sort_blocks_by_geometry(blocks: list) -> list:
    """Диагностическая функция, В ПАЙПЛАЙНЕ НЕ ИСПОЛЬЗУЕТСЯ.

    Альтернативный порядок по геометрии (сверху вниз по y_min, при равенстве —
    слева направо по x_min). Пригодится, если на какой-то странице порядок
    модели покажется подозрительным: прогоните обе сортировки и сравните
    page_text. Требует валидной геометрии у всех блоков (normalize_bbox)."""
    return sorted(
        blocks,
        key=lambda b: normalize_bbox(b["block_bbox"])[1:3],  # (y_min, x_min)
    )


# === 4. ПРИВЯЗКА ЗАГОЛОВКОВ К ТАБЛИЦАМ (строгая) ================================

CAPTION_MAX_GAP_FRAC = 0.05   # зазор до таблицы — не больше 5% высоты страницы
CAPTION_MIN_OVERLAP = 0.5     # перекрытие по горизонтали — не меньше 50% ширины узкого блока
CAPTION_MAX_LEN = 200         # заголовок — короткий текст; длиннее — абзац/примечание


def _x_overlap(a, b) -> float:
    """Доля перекрытия отрезков [a0,a1] и [b0,b1] от ширины узкого из них."""
    ov = min(a[1], b[1]) - max(a[0], b[0])
    w = min(a[1] - a[0], b[1] - b[0])
    return max(ov, 0.0) / w if w > 0 else 0.0


def attach_captions(blocks: list, page_height: float) -> tuple[dict, set]:
    """Привязывает заголовки к таблицам по геометрическим критериям.

    Алгоритм:

    1. Проверка входных данных: при page_height <= 0 привязка невозможна
       (допустимый зазор нулевой) — возвращается пустой результат.

    2. Сбор всех допустимых связей заголовок->таблица. Для пары
       (таблица ti, текстовый блок bi) связь допустима при ВСЕХ условиях:
       - метка блока text/paragraph_title, текст непустой и короткий
         (<= CAPTION_MAX_LEN);
       - у обоих блоков валидная геометрия (normalize_bbox);
       - заголовок строго НАД таблицей, зазор в пределах
         CAPTION_MAX_GAP_FRAC * page_height;
       - перекрытие по горизонтали >= CAPTION_MIN_OVERLAP ширины узкого блока;
       - между заголовком и таблицей нет блока, который вертикально
         пересекает зазор и горизонтально накрывает хотя бы одного из них
         (частично пересекающий зазор блок тоже блокирует).

    3. Оценка качества связи: (gap, -overlap, bi, ti) — меньше зазор лучше,
       больше перекрытие лучше; при полном совпадении приоритет у блока,
       стоящего раньше в потоке (порядок задан сортировкой чтения).

    4. Закрепление связей: кандидаты сортируются по оценке качества, связи
       закрепляются начиная с лучших; заголовок закрепляется максимум за
       одной таблицей, таблица — за максимум одним заголовком. Решение
       принимается по ВСЕМ кандидатам сразу, порядок обхода таблиц списка
       блоков на результат не влияет.

    Возвращает (captions, used):
      captions — {индекс блока таблицы: текст заголовка};
      used     — индексы блоков-заголовков (в общий поток не выводятся).
    """
    if page_height <= 0:
        return {}, set()

    # Собираем все допустимые связи с оценкой качества
    candidates = []
    for ti, t in enumerate(blocks):
        if t.get("block_label") != "table":
            continue
        tbox = normalize_bbox(t.get("block_bbox"))
        if tbox is None:
            continue

        for bi, b in enumerate(blocks):
            if bi == ti:
                continue
            if b.get("block_label") not in ("text", "paragraph_title"):
                continue
            content = (b.get("block_content") or "").strip()
            if not content or len(content) > CAPTION_MAX_LEN:
                continue
            bbox = normalize_bbox(b.get("block_bbox"))
            if bbox is None:
                continue

            gap = tbox[1] - bbox[3]
            if gap < 0 or gap > CAPTION_MAX_GAP_FRAC * page_height:
                continue

            overlap = _x_overlap(bbox[0::2], tbox[0::2])
            if overlap < CAPTION_MIN_OVERLAP:
                continue

            # Проверяем отсутствие блокирующих блоков: вертикальное пересечение
            # зазора (mb[1] < tbox[1] И mb[3] > bbox[3]) И горизонтальное
            # накрытие хотя бы одного из пары
            blocked = False
            for mi, m in enumerate(blocks):
                if mi in (ti, bi):
                    continue
                mb = normalize_bbox(m.get("block_bbox"))
                if mb is None:
                    continue
                if (mb[1] < tbox[1] and mb[3] > bbox[3]
                        and (_x_overlap(mb[0::2], tbox[0::2]) >= CAPTION_MIN_OVERLAP
                             or _x_overlap(mb[0::2], bbox[0::2]) >= CAPTION_MIN_OVERLAP)):
                    blocked = True
                    break

            if not blocked:
                candidates.append((gap, -overlap, bi, ti))

    # Сортируем по: зазор (меньше лучше), перекрытие (больше лучше);
    # при равенстве — по порядку в потоке (индексы bi, ti)
    candidates.sort()

    captions = {}
    used = set()

    for _gap, _neg_ov, bi, ti in candidates:
        if bi not in used and ti not in captions:
            captions[ti] = (blocks[bi].get("block_content") or "").strip()
            used.add(bi)

    return captions, used


# === 5. РЕНДЕР ТАБЛИЦЫ ==========================================================

EMPTY_RUN_MIN = 3  # серия пустых строк, начиная с которой рендер сжимает её в одну запись


def render_table(table: dict, table_no: int, caption: str | None) -> str:
    """Таблица -> формальная секция с явными границами:

        ТАБЛИЦА N
        Заголовок: ...        (внешняя привязка или внутренний <caption>)
        Строки:
        R01 [...]
        ...
        Текст вне строк таблицы: ...   (если есть)
        КОНЕЦ ТАБЛИЦЫ N

    Закрывающий маркер повторяет номер таблицы — пары «открывающий/закрываю-
    щий» однозначны при любом числе таблиц на странице. Строки — JSON-массивы
    ячеек: границы ячеек однозначны при любом содержимом (|, кавычки, пустые
    значения). Все маркеры — технические, их добавляет программа; значения
    ячеек остаются исходными. Нумерация R01..Rn — своя у каждой таблицы.

    Серии ПОЛНОСТЬЮ пустых строк длиной >= EMPTY_RUN_MIN сжимаются: первая
    пустая строка серии выводится полностью (ширина видна), остальные —
    одной записью с диапазоном номеров. Сжатие без потерь: все строки серии
    идентичны по построению (одинаковая ширина, пустые ячейки). Серии из
    1–2 пустых строк не сжимаются: одиночная пустая строка может быть
    осмысленным разделителем (шапка/таблица)."""
    lines = [f"ТАБЛИЦА {table_no}"]
    if caption:
        lines.append(f"Заголовок: {caption}")
    lines.append("Строки:")
    rows = table["rows"]
    i = 0
    while i < len(rows):
        row = rows[i]
        if any(cell.strip() for cell in row):
            lines.append(f"R{i + 1:02d} {json.dumps(row, ensure_ascii=False)}")
            i += 1
            continue
        # серия пустых строк: [i, j)
        j = i
        while j < len(rows) and not any(cell.strip() for cell in rows[j]):
            j += 1
        run = j - i
        lines.append(f"R{i + 1:02d} {json.dumps(row, ensure_ascii=False)}")
        if run >= EMPTY_RUN_MIN:
            lines.append(f"R{i + 2:02d}-R{j:02d} (пустых строк подряд: {run - 1} — "
                         f"все ячейки пустые, показаны одной записью)")
        else:
            for k in range(i + 1, j):
                lines.append(f"R{k + 1:02d} {json.dumps(rows[k], ensure_ascii=False)}")
        i = j
    if table.get("stray"):
        lines.append(f"Текст вне строк таблицы: {table['stray']}")
    lines.append(f"КОНЕЦ ТАБЛИЦЫ {table_no}")
    return "\n".join(lines)


# === 6. СБОРКА ТЕКСТА СТРАНИЦЫ ==================================================

def build_page_text(page_no: int, blocks: list, page_height: float) -> tuple[str, list[str]]:
    """Собирает текст запроса страницы и список предупреждений разбора.

    Текст: блоки в порядке чтения, каждая таблица — отдельная формальная
    секция (ТАБЛИЦА N ... КОНЕЦ ТАБЛИЦЫ N), заголовки привязаны к своим
    таблицам и не дублируются в общем тексте (внешняя привязка приоритетнее
    внутреннего <caption> той же таблицы). Непривязанные текстовые блоки
    выводятся как ТЕКСТ/ЗАГОЛОВОК. Ошибка разбора HTML одного блока не
    останавливает страницу: секция-fallback с исходным содержимым и
    причиной, обработка остальных блоков продолжается.

    Предупреждения (некорректные colspan/rowspan, пустые строки/столбцы)
    в текст для LLM НЕ попадают — они диагностические и возвращаются
    вторым элементом пары."""
    blocks = sort_blocks_by_reading_order(blocks)
    captions, used = attach_captions(blocks, page_height)
    warnings: list[str] = []
    parts = [f"СТРАНИЦА {page_no}", ""]
    table_no = 0
    for i, b in enumerate(blocks):
        label = b.get("block_label")
        if label == "table":
            tables, err = parse_tables_html(b.get("block_content", "") or "")
            if tables:
                start_no = table_no
                for t in tables:
                    table_no += 1
                    # заголовок блока — только первой таблице блока;
                    # если внешней привязки нет — внутренний <caption> таблицы
                    caption = captions.get(i) if table_no == start_no + 1 else None
                    if caption is None:
                        caption = t.get("caption")
                    parts.append(render_table(t, table_no, caption))
                    parts.append("")
                    warnings.extend(
                        f"табл. {table_no}: {w}" for w in t.get("warnings", []))
                if err:
                    # часть таблиц разобралась, часть — нет: и то, и то сохраняем
                    raw = (b.get("block_content") or "").strip()
                    parts.append(f"ТАБЛИЦА ? (часть таблиц блока не разобрана: {err})")
                    parts.append(raw if raw else "(пустое содержимое)")
                    parts.append("КОНЕЦ ТАБЛИЦЫ ?")
                    parts.append("")
            elif err:
                # разбор не удался целиком — fallback с причиной, страница продолжается
                raw = (b.get("block_content") or "").strip()
                parts.append(f"ТАБЛИЦА ? (не удалось разобрать HTML: {err})")
                parts.append(raw if raw else "(пустое содержимое)")
                parts.append("КОНЕЦ ТАБЛИЦЫ ?")
                parts.append("")
            else:
                # таблиц в содержимом нет (пустой блок) — тоже не теряем
                raw = (b.get("block_content") or "").strip()
                parts.append("ТАБЛИЦА ? (таблиц в содержимом нет — исходное содержимое)")
                parts.append(raw if raw else "(пустое содержимое)")
                parts.append("КОНЕЦ ТАБЛИЦЫ ?")
                parts.append("")
        elif i not in used:
            # непривязанные текстовые блоки: примечания, пояснения, абзацы.
            # Привязанные заголовки (i in used) уже живут внутри секций таблиц.
            content = (b.get("block_content") or "").strip()
            if content:
                tag = "ЗАГОЛОВОК" if label == "paragraph_title" else "ТЕКСТ"
                parts.append(f"{tag}: {content}")
                parts.append("")
    return "\n".join(parts).strip(), warnings


# === 7. ОСНОВНОЙ ПРОХОД =========================================================

def run_stage4(stage3_dir=STAGE3_DIR, stage4_dir=STAGE4_DIR) -> None:
    """Обход страниц этапа 3: чистка -> разбор таблиц -> текст страницы ->
    сохранение в dir_debug/stage4/page_N.json. В выходной файл входит и текст,
    и весь очищенный JSON страницы (координаты, layout — на случай сверки).
    Ошибка на одной странице не прерывает остальные страницы — по замыслу
    этапа такая страница просто получит fallback-секции с исходным содержимым."""
    stage4_dir = Path(stage4_dir)
    stage4_dir.mkdir(parents=True, exist_ok=True)

    # регэксп: "page_*" не матчит "page_1/", нужен явный page_\d+
    for num, path in load_page_files(str(stage3_dir), pattern="page_*/page_*_res.json"):
        with open(path, encoding="utf-8") as f:
            page_json = json.load(f)

        cleaned = clean_blocks_on_page_json(page_json)
        blocks = cleaned.get("parsing_res_list", [])
        table_blocks = sum(1 for b in blocks if b.get("block_label") == "table")
        page_text, warnings = build_page_text(num, blocks, cleaned.get("height") or 0)

        tables_rendered = sum(
            1 for line in page_text.splitlines() if line.startswith("ТАБЛИЦА "))

        out = {
            "page": num,
            "page_text": page_text,          # главный продукт — текст для LLM
            "page_json_cleaned": cleaned,    # весь очищенный JSON — для сверки, ничего не теряется
            "stats": {
                "blocks_in": len(page_json.get("parsing_res_list", [])),
                "blocks_out": len(blocks),
                "table_blocks": table_blocks,
                "tables_rendered": tables_rendered,
                "warnings": len(warnings),
            },
        }

        page_dir = stage4_dir / f"page_{num}"       # dir_debug/stage4/page_N/
        page_dir.mkdir(parents=True, exist_ok=True)

        with open(page_dir / f"page_{num}.json", "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        with open(page_dir / f"page_{num}.txt", "w", encoding="utf-8") as f:
            f.write(page_text)    

        # расхождение счётчиков = неразобранные таблицы ИЛИ вложенные секции
        # (счётчик tables_rendered считает секции, а не блоки)
        line = (f"стр. {num}: блоков {out['stats']['blocks_in']} -> {out['stats']['blocks_out']}, "
                f"таблиц {table_blocks} (в тексте {tables_rendered})")
        if warnings:
            line += f"; предупреждений: {len(warnings)}"
        print(line)
        for w in warnings:
            print(f"    {w}")


        """
        {
        "page": 6,
        "page_text": "СТРАНИЦА 6\n\nТАБЛИЦА 1\n...",
        "page_json_cleaned": { ... },
        "stats": {
            "blocks_in": 9,
            "blocks_out": 4,
            "table_blocks": 4,
            "tables_rendered": 4,
            "warnings": 4
        }
        }

        page — номер страницы.
        page_text — главный продукт этапа, готовый текст для отправки в LLM
        page_json_cleaned — тот же json с этапа 3 но без:
                            parsing_res_list (block_label),
                            layout_det_res.boxes (label), 
                            seal_res_list.
        Нужен чтобы, когда этап 5 (LLM) вернёт ответ, вы сможете по page_json_cleaned проверить — «эта строка из ТАБЛИЦЫ 2 действительно существует в данных,
        вот её block_bbox» — не отвлекаясь на мусорные блоки.

        stats — пять счётчиков:

        Поле	Что считает
        blocks_in	сколько блоков пришло с этапа 3 (parsing_res_list целиком)
        blocks_out	сколько осталось после чистки по DROP_BLOCK_LABELS
        table_blocks	сколько блоков-таблиц осталось после чистки
        tables_rendered	сколько секций ТАБЛИЦА реально попало в page_text
        warnings	сколько диагностических предупреждений собрано
        blocks_in - blocks_out = blocks_dropped — блоки, удалённые по списку (image, seal, number и т.д.).
                
        
        """    


if __name__ == "__main__":
    run_stage4()
