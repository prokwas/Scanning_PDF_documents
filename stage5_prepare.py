# stage5_prepare.py — этап 5: подготовка чанков и запросов к LLM
#
# Вход:  dir_debug/stage4/page_N/page_N.json — результат этапа 4 (page_text)
# Выход: dir_debug/stage5/page_<start>_<end>.request.json — запросы по чанкам
#
# Логика:
# 1. Читает все page_N.json из new_sours/ по возрастанию номера страницы.
# 2. Объединяет page_text в порядке страниц.
# 3. Делит на чанки по лимиту токенов (MAX_TOKENS_PER_CHUNK), граница чанка —
#    всегда между страницами (страница не рвётся посередине).
# 4. Для каждого чанка формирует тело запроса к LLM (системный промпт +
#    шаблон ответа) и сохраняет как page_<start>_<end>.request.json.
#
# max_tokens для модели = 3000 * число страниц в чанке.

import os
import re
import json
from pathlib import Path
from dotenv import load_dotenv

from common import load_page_files

STAGE4_DIR = Path("dir_debug/stage4")
STAGE5_DIR = Path("dir_debug/stage5")

MAX_TOKENS_PER_CHUNK = 12000  # лимит входных токенов на чанк (единый параметр)

GIGA_MODEL = os.getenv("GIGA_MODEL", "GigaChat")


# Приближённая оценка токенов для русского текста: ~3 символа на токен.
# Если tiktoken доступен — можно заменить на точный подсчёт.
def estimate_tokens(text: str) -> int:
    """Приближённая оценка количества токенов в тексте."""
    return max(1, len(text) // 3)


# === 1. ЗАГРУЗКА СТРАНИЦ =======================================================

def load_all_pages(sources_dir: Path = STAGE4_DIR) -> list[dict]:
    """Читает все page_N/page_N.json из sources_dir, сортирует по номеру страницы.

    Возвращает список словарей: [{"page": N, "page_text": "..."}, ...]
    """
    pages = []
    for num, path in load_page_files(str(sources_dir), pattern="page_*/page_*.json"):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        pages.append({
            "page": data["page"],
            "page_text": data.get("page_text", ""),
        })
    pages.sort(key=lambda p: p["page"])
    return pages


# === 2. ЧАНКОВАНИЕ =============================================================

def create_chunks(pages: list[dict], max_tokens: int = MAX_TOKENS_PER_CHUNK) -> list[dict]:
    """
    Делит страницы на чанки по лимиту токенов.

    Граница чанка — всегда между страницами. Если одна страница превышает
    max_tokens, она всё равно образует отдельный чанк (не рвём страницу).

    Возвращает список чанков:
    [{"pages": [6, 7, 8], "text": "СТРАНИЦА 6...\n\nСТРАНИЦА 7...\n...", "token_count": ...}, ...]
    """
    chunks = []
    current_pages = []
    current_text_parts = []
    current_tokens = 0

    for page in pages:
        page_text = page["page_text"]
        page_tokens = estimate_tokens(page_text)

        # Если текущий чанк не пуст и добавление страницы превысит лимит — закрываем чанк
        if current_pages and (current_tokens + page_tokens > max_tokens):
            chunks.append({
                "pages": list(current_pages),
                "text": "\n\n".join(current_text_parts),
                "token_count": current_tokens,
            })
            current_pages = []
            current_text_parts = []
            current_tokens = 0

        current_pages.append(page["page"])
        current_text_parts.append(page_text)
        current_tokens += page_tokens

    # Последний чанк
    if current_pages:
        chunks.append({
            "pages": list(current_pages),
            "text": "\n\n".join(current_text_parts),
            "token_count": current_tokens,
        })

    return chunks


# === 3. ПРОМПТ И ШАБЛОН ========================================================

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


def build_system_prompt(page_range: str) -> str:
    """Системный промпт для чанка с указанным диапазоном страниц."""
    return f"""Ты извлекаешь данные об оборудовании ИТП из документов, прошедших OCR.
Тебе дают текст страниц {page_range}, содержащий таблицы и текстовые блоки
в формате, подготовленном этапом 4.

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


def make_chunk_request(chunk: dict, chunk_index: int) -> dict:
    """Формирует тело запроса к GigaChat для одного чанка.

    max_tokens = 3000 * число страниц в чанке.
    """
    pages = chunk["pages"]
    page_range = f"{pages[0]}-{pages[-1]}" if len(pages) > 1 else str(pages[0])
    max_tokens = 3000 * len(pages)

    return {
        "model": GIGA_MODEL,
        "messages": [
            {"role": "system", "content": build_system_prompt(page_range)},
            {"role": "user", "content": chunk["text"]},
        ],
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }


# === 4. ОСНОВНОЙ ПРОХОД ========================================================

def ъrun_stage5(sources_dir: Path = STAGE4_DIR, out_dir: Path = STAGE5_DIR) -> list[dict]:
    """Читает dir_debug/stage4/page_N/page_N.json, делит на чанки, сохраняет запросы.

    Возвращает список созданных чанков с информацией о файлах запросов.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    pages = load_all_pages(sources_dir)
    if not pages:
        print(f"Нет страниц в {sources_dir} — сначала запустите этап 4.")
        return []

    print(f"Загружено страниц: {len(pages)}")

    chunks = create_chunks(pages, MAX_TOKENS_PER_CHUNK)
    print(f"Создано чанков: {len(chunks)}")

    created = []
    for i, chunk in enumerate(chunks):
        pages = chunk["pages"]
        start_page = pages[0]
        end_page = pages[-1]
        req_name = f"page_{start_page}_{end_page}.request.json"
        req_path = out_dir / req_name

        request = make_chunk_request(chunk, i)
        size = sum(len(m['content']) for m in request["messages"])

        with open(req_path, "w", encoding="utf-8") as f:
            json.dump(request, f, ensure_ascii=False, indent=2)

        page_range_str = f"{start_page}-{end_page}" if start_page != end_page else str(start_page)

        created.append({
            "chunk_index": i,
            "pages": pages,
            "page_range": page_range_str,
            "token_count": chunk["token_count"],
            "request_file": str(req_path),
            "request_size_chars": size,
        })

        print(f"{req_name}: страницы {page_range_str}, "
              f"токенов для страниц: ~{chunk['token_count']}, токенов запрос + страницы: ~{size // 3}")

    print(f"stage5_prepare done: {len(created)} чанков в {out_dir}")
    return created


if __name__ == "__main__":
    run_stage5()