"""Сервис управления проектами: создание, загрузка, хранение метаданных."""

import json
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

STORAGE_ROOT = Path(__file__).resolve().parent.parent / "storage"
JOBS_DIR = STORAGE_ROOT / "jobs"
CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
GROUPS_CONFIG_PATH = CONFIG_DIR / "extraction_groups.json"


# 7 этапов pipeline
PIPELINE_STAGES = [
    {"id": 1, "name": "PDF → изображения", "module": "stage1"},
    {"id": 2, "name": "Предобработка изображений", "module": "stage2"},
    {"id": 3, "name": "OCR и распознавание таблиц", "module": "stage3"},
    {"id": 4, "name": "Подготовка и структурирование данных", "module": "stage4"},
    {"id": 5, "name": "Разбиение текста на чанки", "module": "stage5"},
    {"id": 6, "name": "Отправка запросов в GigaChat", "module": "stage6"},
    {"id": 7, "name": "Объединение оборудования и итоговые JSON", "module": "stage7"},
]

STAGE_STATUSES = [
    "Ожидает",
    "Выполняется",
    "Завершён",
    "Ошибка",
    "Приостановлен",
    "Пропущен",
]


def ensure_storage() -> None:
    """Создаёт корневую директорию хранения, если её нет."""
    JOBS_DIR.mkdir(parents=True, exist_ok=True)


def create_job(pdf_path: Path, pdf_name: str, task_name: str = None,
               subdivision_name: str = None, group_name: str = None,
               selected_systems: list = None) -> str:
    """
    Создаёт новый проект для загруженного PDF.

    Args:
        pdf_path: Путь к загруженному PDF-файлу.
        pdf_name: Исходное имя файла.
        task_name: Название задачи (по умолчанию имя файла).
        subdivision_name: Название подразделения.
        group_name: Название группы оборудования.
        selected_systems: Список выбранных систем.

    Returns:
        job_id: Уникальный идентификатор проекта.
    """
    ensure_storage()
    job_id = str(uuid.uuid4())
    job_dir = JOBS_DIR / job_id

    # Создаём структуру директорий
    (job_dir / "source.pdf").parent.mkdir(parents=True, exist_ok=True)
    (job_dir / "dir_debug").mkdir(parents=True, exist_ok=True)
    (job_dir / "final").mkdir(parents=True, exist_ok=True)
    (job_dir / "logs").mkdir(parents=True, exist_ok=True)

    # Копируем исходный PDF
    shutil.copy2(str(pdf_path), str(job_dir / "source.pdf"))

    # Инициализируем метаданные проекта
    now = datetime.now().isoformat()
    stages = []
    for s in PIPELINE_STAGES:
        stages.append({
            "id": s["id"],
            "name": s["name"],
            "module": s["module"],
            "status": "Ожидает",
            "started_at": None,
            "finished_at": None,
            "duration_seconds": None,
            "error": None,
        })

    project = {
        "job_id": job_id,
        "pdf_name": pdf_name,
        "task_name": task_name or pdf_name,
        "subdivision_name": subdivision_name or "",
        "group_name": group_name or "",
        "selected_systems": selected_systems or [],
        "created_at": now,
        "updated_at": now,
        "status": "Ожидает",
        "stages": stages,
        "current_stage": None,
        "pipeline_running": False,
        "pipeline_paused": False,
        "pipeline_stopped": False,
    }

    _save_project(job_id, project)
    return job_id


def get_job_dir(job_id: str) -> Path:
    """Возвращает путь к директории проекта."""
    return JOBS_DIR / job_id


def load_project(job_id: str) -> Optional[dict]:
    """Загружает метаданные проекта из project.json."""
    project_path = JOBS_DIR / job_id / "project.json"
    if not project_path.exists():
        return None
    with open(project_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_project(job_id: str, project: dict) -> None:
    """Сохраняет метаданные проекта в project.json."""
    project["updated_at"] = datetime.now().isoformat()
    project_path = JOBS_DIR / job_id / "project.json"
    with open(project_path, "w", encoding="utf-8") as f:
        json.dump(project, f, ensure_ascii=False, indent=2)


def list_projects() -> list[dict]:
    """Возвращает список всех проектов с базовой информацией."""
    ensure_storage()
    projects = []
    for job_dir in sorted(JOBS_DIR.iterdir(), key=lambda p: p.name, reverse=True):
        if not job_dir.is_dir():
            continue
        project = load_project(job_dir.name)
        if project:
            projects.append({
                "job_id": project["job_id"],
                "task_name": project.get("task_name", project["pdf_name"]),
                "pdf_name": project["pdf_name"],
                "subdivision_name": project.get("subdivision_name", ""),
                "group_name": project.get("group_name", ""),
                "created_at": project["created_at"],
                "updated_at": project["updated_at"],
                "status": project["status"],
                "pipeline_running": project.get("pipeline_running", False),
            })
    return projects


def delete_project(job_id: str) -> bool:
    """Удаляет проект и все его файлы. Возвращает True при успехе."""
    job_dir = JOBS_DIR / job_id
    if not job_dir.exists():
        return False
    shutil.rmtree(str(job_dir))
    return True


def update_stage_status(
    job_id: str,
    stage_id: int,
    status: str,
    error: Optional[str] = None,
    started_at: Optional[str] = None,
    finished_at: Optional[str] = None,
    duration_seconds: Optional[float] = None,
) -> None:
    """Обновляет статус этапа в project.json."""
    project = load_project(job_id)
    if not project:
        return

    for stage in project["stages"]:
        if stage["id"] == stage_id:
            stage["status"] = status
            if error is not None:
                stage["error"] = error
            if started_at is not None:
                stage["started_at"] = started_at
            if finished_at is not None:
                stage["finished_at"] = finished_at
            if duration_seconds is not None:
                stage["duration_seconds"] = duration_seconds
            break

    _save_project(job_id, project)


def set_pipeline_flag(job_id: str, flag: str, value: bool) -> None:
    """Устанавливает флаг конвейера (pipeline_running, pipeline_paused, pipeline_stopped)."""
    project = load_project(job_id)
    if not project:
        return
    project[flag] = value
    _save_project(job_id, project)


def get_stage(job_id: str, stage_id: int) -> Optional[dict]:
    """Возвращает информацию об этапе по его ID."""
    project = load_project(job_id)
    if not project:
        return None
    for stage in project["stages"]:
        if stage["id"] == stage_id:
            return stage
    return None


def get_all_stages(job_id: str) -> list[dict]:
    """Возвращает список всех этапов проекта."""
    project = load_project(job_id)
    if not project:
        return []
    return project["stages"]

def reset_pipeline_flags_if_needed(job_id: str) -> None:
    """
    Восстанавливает корректное состояние pipeline после аварийного завершения.
    Если pipeline_running=True, но все этапы в статусе 'Завершён' — сбрасываем флаг.
    
    Используется при инициализации Streamlit для восстановления состояния
    проекта после перезагрузки приложения.
    """
    project = load_project(job_id)
    if not project:
        return
    
    if project.get("pipeline_running"):
        # Проверяем статусы всех этапов
        all_completed = all(
            s["status"] == "Завершён" for s in project.get("stages", [])
        )
        if all_completed:
            # Pipeline завершен, но флаг не сбросился — сбрасываем
            set_pipeline_flag(job_id, "pipeline_running", False)
            set_pipeline_flag(job_id, "pipeline_stopped", False)


# ============================================================================
# Методы для работы с группами и системами оборудования
# ============================================================================

def load_groups_config() -> dict:
    """Загружает конфигурацию групп и систем из JSON-файла."""
    if not GROUPS_CONFIG_PATH.exists():
        return {"groups": [], "system_catalog": []}
    with open(GROUPS_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def get_groups() -> list[dict]:
    """Возвращает список всех групп оборудования."""
    config = load_groups_config()
    return config.get("groups", [])


def get_group_names() -> list[str]:
    """Возвращает список имён всех групп."""
    return [g["name"] for g in get_groups()]


def get_group_by_name(group_name: str) -> Optional[dict]:
    """Возвращает группу по её названию."""
    for group in get_groups():
        if group["name"] == group_name:
            return group
    return None


def get_group_systems(group_name: str) -> list[str]:
    """Возвращает стандартный список систем для указанной группы."""
    group = get_group_by_name(group_name)
    if group:
        return group.get("systems", [])
    return []


def get_system_catalog() -> list[str]:
    """Возвращает общий справочник всех доступных систем."""
    config = load_groups_config()
    return config.get("system_catalog", [])


def add_group(group_name: str, systems: list = None) -> bool:
    """Добавляет новую группу в конфигурацию."""
    config = load_groups_config()
    groups = config.get("groups", [])

    # Проверяем, что группа с таким именем не существует
    if any(g["name"] == group_name for g in groups):
        return False

    new_group = {
        "id": group_name.lower().replace(" ", "_"),
        "name": group_name,
        "systems": systems or [],
    }
    groups.append(new_group)
    config["groups"] = groups
    _save_groups_config(config)
    return True


def delete_group(group_name: str) -> bool:
    """Удаляет группу из конфигурации."""
    config = load_groups_config()
    groups = config.get("groups", [])
    original_len = len(groups)
    config["groups"] = [g for g in groups if g["name"] != group_name]

    if len(config["groups"]) < original_len:
        _save_groups_config(config)
        return True
    return False


def add_system_to_group(group_name: str, system_name: str) -> bool:
    """Добавляет систему в группу (только для конкретного экземпляра, не меняя шаблон)."""
    config = load_groups_config()
    groups = config.get("groups", [])

    for group in groups:
        if group["name"] == group_name:
            systems = group.get("systems", [])
            if system_name not in systems:
                systems.append(system_name)
                group["systems"] = systems
                _save_groups_config(config)
                return True
            return False  # Система уже есть в группе

    return False


def remove_system_from_group(group_name: str, system_name: str) -> bool:
    """Удаляет систему из группы."""
    config = load_groups_config()
    groups = config.get("groups", [])

    for group in groups:
        if group["name"] == group_name:
            systems = group.get("systems", [])
            if system_name in systems:
                systems.remove(system_name)
                group["systems"] = systems
                _save_groups_config(config)
                return True
            return False

    return False


def _save_groups_config(config: dict) -> None:
    """Сохраняет конфигурацию групп в JSON-файл."""
    GROUPS_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(GROUPS_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
