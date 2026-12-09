# stage4_fragment.py — фрагментация: pages.json -> заготовки запросов для LLM
import json
from pathlib import Path
from lxml import html as lh

ST3_JSON = 'dir_debug/stage3/pages.json'
OUT_DIR = 'dir_debug/stage4'

ATTR_NAMES = [
    "Тип", "Тип соединения", "Тип изделия", "Материал", "Производитель/модель",
    "Максимальное давление", "Максимальная температура", "Диаметр", "Диаметр подключения",
    "Расход", "Пропускная способность", "Диапазон регулировки", "Диапазон давления",
    "Объем", "Высота подъема", "Количество пластин", "Время перемещения", "Питание",
    "Класс точности", "Класс защиты от влаги", "Рабочая среда",
]

TEMPLATE = """{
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
}"""


SYSTEM_PROMPT = f"""Ты извлекаешь данные об оборудовании ИТП из документов, прошедших OCR.
Тебе дают номер страницы, таблицы в виде массивов строк (каждая строка — массив ячеек)
и текстовые блоки.

Таблицы бывают разных типов: спецификации оборудования, опросные листы, листы расчётов,
паспорта. Столбцы могут быть как подписаны, так и нет. Работай так:
- Если есть строка заголовков — используй её, чтобы понять смысл колонок.
- Если заголовков нет — определяй по содержимому ячеек: наименования с характеристиками,
  марки и модели, поставщики, количества (шт.).
- Характеристики, написанные внутри наименования («Шаровой кран, фланцевый, сталь,
  Ру40, Тмакс=200°C, Ду150»), раскладывай в attributes парами имя/значение.

Типичный пример — спецификация со столбцами: Поз. | Наименование и техническая
характеристика | Тип, марка | Код ПРОДУКЦИИ | Поставщик | Ед. изм. | Количество |
Масса | Примечание. Но это лишь один из возможных форматов, не единственный.

В текстовых блоках оборудование тоже может упоминаться — если есть имя, характеристики
или количество, извлекай и оттуда.

Правила:
1. Исправляй ошибки OCR по смыслу: «Шоровой крон» -> «Шаровой кран», «флонец» ->
«фланцевый», «бор» -> «бар», «Тмокс» -> «Тмакс», «Зотвор» -> «Затвор», «Носос» -> «Насос».
2. Если строка таблицы съехала на соседние колонки — выровняй её по смыслу.
3. В attributes используй ТОЛЬКО эти имена: {', '.join(ATTR_NAMES)}.
Характеристику без подходящего имени опусти.
4. Ячейка пуста или нечитаема — ставь null. Не выдумывай значения. Если количество
написано нечислом («-», «по проекту») — qty = null.
5. Штампы, подписи, шапки, адреса, номера страниц, рекламные блоки и юридические
дисклеймеры — не оборудование, не включай.
6. Позиция без количества или без внятного наименования — сомнительная: включай только
если уверен, что это оборудование. Лучше меньше позиций, чем мусор.
7. Поле system: «Отопление», «ГВС», «Узлы учета тепловой энергии и КИП» или «неизвестно» —
по смыслу страницы.
8. Из штампа и шапок документа извлеки название объекта и раздел проекта — заполни
division (подразделение/организация, если читаемо) и group (группа конструктивных
элементов, например «ИТП жилые»). Если значения в тексте нет — оставь пустую
строку, не выдумывай.
9. В поле "name" оставляй ТОЛЬКО тип оборудования и его ключевую особенность
(например, «Шаровой кран», «Регулятор давления "после себя"»). Все характеристики,
которые ты разложил в attributes (давление, температура, диаметр, материал,
тип соединения и т. д.), НЕ повторяй в наименовании.


Ответ — только валидный JSON строго по шаблону, без пояснений:
{TEMPLATE}"""



def html_to_rows(html_str: str) -> list[list[str]]:
    """HTML-таблица -> массив строк (каждая строка — массив ячеек).

    Что делает:
    1. Разворачивает colspan/rowspan: каждая ячейка занимает все
       клетки сетки, которые она покрывает.
    2. Сжимает подряд идущие повторы ТОЛЬКО из одного исходного <td>
       (артефакт объединения). Легитимные дубли из разных ячеек
       (например, одинаковая марка в «Тип, марка» и «Код продукции»)
       сохраняются.
    3. Подрезает пустой хвост строки (шум в токенах).
    4. Выкидывает строки, где все ячейки пусты.

    Ведущие пустые ячейки НЕ режутся: по ним видно, что строка
    съехала, — LLM выровняет её по смыслу.
    """
    doc = lh.fromstring(html_str)

    # 1. Разворот объединённых ячеек в плотную сетку (row, col) -> (text, src_id)
    occupied: dict[tuple[int, int], tuple[str, int]] = {}
    src_counter = 0
    for r, tr in enumerate(doc.xpath('//tr')):
        col = 0
        for td in tr.xpath('./td|./th'):
            while (r, col) in occupied:      # клетка уже занята rowspan — идём правее
                col += 1
            cs = int(td.get('colspan', 1) or 1)
            rs = int(td.get('rowspan', 1) or 1)
            text = ' '.join(td.itertext()).strip()
            for dr in range(rs):
                for dc in range(cs):
                    occupied[(r + dr, col + dc)] = (text, src_counter)
            src_counter += 1                 # каждый <td> получает свой id
            col += cs

    # 2. Сетка -> строки
    rows: list[list[str]] = []
    max_row = max(rr for rr, _ in occupied) if occupied else -1
    for r in range(max_row + 1):
        cols = [c for (rr, c) in occupied if rr == r]
        if not cols:
            continue
        width = max(cols) + 1
        cells = [occupied.get((r, c), ('', -1)) for c in range(width)]
        if not any(t for t, _ in cells):     # строка целиком пустая
            continue

        # сжатие: подряд идущие клетки одного src_id -> одно значение
        squeezed = [t for i, (t, sid) in enumerate(cells)
                    if i == 0 or cells[i - 1][1] != sid]

        # подрезка пустого хвоста
        while squeezed and not squeezed[-1]:
            squeezed.pop()

        rows.append(squeezed)

    return rows



def make_fragment(page: dict) -> dict:
    """Страница stage3 -> фрагмент для LLM: таблицы как строки + тексты."""
    tables, texts = [], []
    for b in page.get('parsing_res_list', []):
        label = b.get('block_label')
        content = (b.get('block_content') or '').strip()
        if label == 'table' and content:
            rows = html_to_rows(content)
            if rows:
                tables.append(rows)
        elif label == 'text' and content:
            texts.append(content)
        # number, footnote и прочее — не данные, пропускаем
    return {'page': page['page'], 'tables': tables, 'texts': texts}


def make_request(fragment: dict) -> dict:
    """Готовое тело запроса к GigaChat."""
    return {
        'model': 'GigaChat',
        'messages': [
            {'role': 'system', 'content': SYSTEM_PROMPT},
            {'role': 'user', 'content': json.dumps(fragment, ensure_ascii=False)},
        ],
        'temperature': 0.2,
        'max_tokens': 6000,
    }


def run_stage4(st3_json: str = ST3_JSON, out_dir: str = OUT_DIR) -> list[dict]:
    """Читает pages.json, сохраняет fragments.json и page_N.request.json."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    with open(st3_json, encoding='utf-8') as f:
        pages = json.load(f)

    fragments = []
    for page in pages:
        frag = make_fragment(page)
        if not frag['tables'] and not frag['texts']:
            print(f"стр. {page['page']}: нет таблиц и текста — пропущена")
            continue
        fragments.append(frag)
        print(f"стр. {page['page']}: таблиц {len(frag['tables'])}, "
              f"текстов {len(frag['texts'])}")

    with open(out / 'fragments.json', 'w', encoding='utf-8') as f:
        json.dump(fragments, f, ensure_ascii=False, indent=2)

    for frag in fragments:
        req = make_request(frag)
        size = sum(len(m['content']) for m in req['messages'])
        path = out / f"page_{frag['page']}.request.json"
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(req, f, ensure_ascii=False, indent=2)
        print(f"  page_{frag['page']}.request.json: ~{size // 3} токенов запроса")

    print(f"stage4 done: {len(fragments)} фрагментов в {out_dir}")
    return fragments


if __name__ == '__main__':
    run_stage4()
