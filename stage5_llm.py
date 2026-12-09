# stage5_llm.py — этап 5: рассылка запросов в GigaChat и склейка ответов
import json
import uuid
import os
import re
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
STAGE4_DIR = Path("dir_debug/stage4")
STAGE5_DIR = Path("dir_debug/stage5")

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


# --- проход по страницам -------------------------------------------------
def run_llm_pages() -> list:
    """Читает page_*.request.json по одному, сохраняет сырые ответы."""
    STAGE5_DIR.mkdir(parents=True, exist_ok=True)

    request_files = load_page_files(str(STAGE4_DIR), "page_*.request.json")
    if not request_files:
        print(f"Нет файлов запросов в {STAGE4_DIR} -- сначала запустите stage4.")
        return []

    get_token()   # один токен на весь прогон, живет 30 минут

    results = []
    for page, req_path_str in request_files:
        req_path = Path(req_path_str)
        out_path = STAGE5_DIR / f"page_{page}.response.json"

        if out_path.exists():
            with open(out_path, encoding="utf-8") as f:
                response = json.load(f)
            print(f"Стр. {page}: ответ уже есть, пропускаю запрос")
        else:
            with open(req_path, encoding="utf-8") as f:
                payload = json.load(f)
            response = send_request(payload)
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(response, f, ensure_ascii=False, indent=2)

        finish = response["choices"][0].get("finish_reason")
        if finish == "length":
            print(f"стр. {page}: ВНИМАНИЕ — ответ оборван по лимиту, JSON может быть битым")

        usage = response.get("usage", {})
        print(f"Стр. {page}: ok (токены: вопрос {usage.get('prompt_tokens')}, "
              f"Ответ {usage.get('completion_tokens')}, finish={finish})")
        results.append({"page": page, "response": response})

    return results


# --- склейка -------------------------------------------------------------
def extract_content(response: dict) -> str:
    return response["choices"][0]["message"]["content"]


def parse_answer(content: str) -> dict:
    """Достаёт JSON из ответа модели (терпит ```-заборы вокруг)."""
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    return json.loads(text.strip())


def merge_responses(results: list) -> dict:
    doc = {"division": "", "group": "", "systems": []}
    by_system = {}

    for item in results:
        page = item["page"]
        try:
            data = parse_answer(extract_content(item["response"]))
        except (json.JSONDecodeError, KeyError, IndexError) as e:
            print(f"стр. {page}: не удалось разобрать ответ ({e}) — страница пропущена.")
            continue

        if not doc["division"] and data.get("division"):
            doc["division"] = data["division"].strip()
        if not doc["group"] and data.get("group"):
            doc["group"] = data["group"].strip()

        for system in data.get("systems", []):
            raw = system.get("system")
            name = raw if raw else "неизвестно"
            if name not in by_system:
                by_system[name] = {"system": name, "positions": []}
            for pos in system.get("positions", []):
                pos["page"] = page
                by_system[name]["positions"].append(pos)

    doc["systems"] = list(by_system.values())
    return doc


def run_stage5() -> dict:
    results = run_llm_pages()
    if not results:
        return {}

    doc = merge_responses(results)
    out = STAGE5_DIR / "merged.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)

    n = sum(len(s["positions"]) for s in doc["systems"])
    print(f"stage5 done: {n} позиций, {len(doc['systems'])} систем -> {out}")
    return doc


if __name__ == "__main__":
    run_stage5()