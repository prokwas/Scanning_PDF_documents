# stage6_llm_request.py — этап 6: отправка запросов к LLM и сохранение сырого ответа
#
# Вход:  dir_debug/stage5/page_<start>_<end>.request.json — запросы от этапа 5
# Выход: dir_debug/stage6/page_<start>_<end>.response.json — сырой ответ модели
#
# Логика:
# 1. Читает все page_*.request.json из dir_debug/stage5/ в порядке возрастания
#    стартовой страницы (извлекается из имени файла).
# 2. Для каждого запроса отправляет в GigaChat API.
# 3. Сохраняет сырой ответ в dir_debug/stage6/ с тем же именем файла, но
#    расширением .response.json.
# 4. Пропускает запросы, для которых ответ уже существует (дельта-повторяемость).

import json
import re
import uuid
import os
from pathlib import Path

import requests
import warnings
from urllib3.exceptions import InsecureRequestWarning
from dotenv import load_dotenv

from common import load_page_files

warnings.filterwarnings("ignore", category=InsecureRequestWarning)
load_dotenv()
GIGACHAT_KEY = os.environ["GIGACHAT_KEY"]

AUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"

STAGE5_DIR = Path("dir_debug/stage5")
STAGE6_DIR = Path("dir_debug/stage6")

_token = None


def get_token() -> str:
    """Токен 'живет' 30 мин."""
    global _token
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
        "RqUID": str(uuid.uuid4()),
        "Authorization": f"Basic {GIGACHAT_KEY}",
    }
    resp = requests.post(AUTH_URL, headers=headers, data={"scope": "GIGACHAT_API_PERS"}, verify=False, timeout=30)
    resp.raise_for_status()
    _token = resp.json()["access_token"]
    print("Получен access token")
    return _token


def send_request(payload: dict) -> dict:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Bearer {_token}",
    }
    resp = requests.post(CHAT_URL, headers=headers, json=payload, verify=False, timeout=120)
    resp.raise_for_status()
    return resp.json()


# === 1. ЧТЕНИЕ ЗАПРОСОВ ИЗ STAGE5 В ПОРЯДКЕ СТРАНИЦ ============================

def _extract_start_page(filename: str) -> int | None:
    """Извлекает стартовую страницу из имени файла запроса.

    page_6.request.json   -> 6
    page_6_10.request.json -> 6
    page_11_15.request.json -> 11
    """
    m = re.search(r"page_(\d+)_", filename)
    return int(m.group(1)) if m else None


def load_requests_in_order(stage5_dir: Path = STAGE5_DIR) -> list[tuple[int, Path]]:
    """Читает все page_*.request.json из stage5_dir, сортирует по стартовой странице.

    Возвращает список [(стартовая_страница, путь_к_файлу), ...] в порядке возрастания
    стартовой страницы.
    """
    files = []
    for p in stage5_dir.glob("page_*.request.json"):
        start_page = _extract_start_page(p.name)
        if start_page is not None:
            files.append((start_page, p))
    files.sort(key=lambda x: x[0])
    return files


# === 2. ОТПРАВКА И СОХРАНЕНИЕ ОТВЕТОВ ===========================================

def run_stage6(stage5_dir: Path = STAGE5_DIR, stage6_dir: Path = STAGE6_DIR) -> list[dict]:
    """Читает запросы из stage5, отправляет в GigaChat, сохраняет ответы в stage6.

    Возвращает список результатов: [{"start_page": N, "request_file": ..., "response_file": ..., "tokens": {...}}, ...]
    """
    stage6_dir = Path(stage6_dir)
    stage6_dir.mkdir(parents=True, exist_ok=True)

    requests_list = load_requests_in_order(stage5_dir)
    if not requests_list:
        print(f"Нет запросов в {stage5_dir} — сначала запустите этап 5.")
        return []

    print(f"Найдено запросов: {len(requests_list)}")

    get_token()  # один токен на весь прогон, живет 30 минут

    results = []
    for start_page, req_path in requests_list:
        # Имя файла ответа такое же, как у запроса, но с .response.json
        resp_name = req_path.name.replace(".request.json", ".response.json")
        resp_path = stage6_dir / resp_name

        if resp_path.exists():
            print(f"Стр. {start_page}: ответ уже есть, пропускаю запрос")
            with open(resp_path, encoding="utf-8") as f:
                response = json.load(f)
        else:
            with open(req_path, encoding="utf-8") as f:
                payload = json.load(f)
            response = send_request(payload)
            with open(resp_path, "w", encoding="utf-8") as f:
                json.dump(response, f, ensure_ascii=False, indent=2)

        finish = response["choices"][0].get("finish_reason")
        if finish == "length":
            print(f"стр. {start_page}: ВНИМАНИЕ — ответ оборван по лимиту, JSON может быть битым")

        usage = response.get("usage", {})
        print(f"Стр. {start_page}: ok (токены: вопрос {usage.get('prompt_tokens')}, "
              f"ответ {usage.get('completion_tokens')}, finish={finish})")

        results.append({
            "start_page": start_page,
            "request_file": str(req_path),
            "response_file": str(resp_path),
            "tokens": usage,
            "finish_reason": finish,
        })

    print(f"stage6 done: {len(results)} ответов в {stage6_dir}")
    return results


if __name__ == "__main__":
    run_stage6()