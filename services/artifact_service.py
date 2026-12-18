"""Сервис для просмотра артефактов проекта."""

import json
from pathlib import Path
from typing import Optional

from .project_service import get_job_dir, PIPELINE_STAGES


def get_job_dir_path(job_id: str) -> Path:
    """Возвращает путь к директории проекта."""
    return get_job_dir(job_id)


def list_artifacts(job_id: str) -> list[dict]:
    """
    Возвращает дерево файлов проекта для просмотра артефактов.

    Returns:
        Список файлов с информацией о типе, размере и пути.
    """
    job_dir = get_job_dir(job_id)
    if not job_dir.exists():
        return []

    artifacts = []
    _scan_directory(job_dir, job_dir, artifacts)
    return artifacts


def _scan_directory(base_dir: Path, current_dir: Path, artifacts: list, rel_path: str = "") -> None:
    """Рекурсивно сканирует директорию и собирает информацию о файлах."""
    try:
        items = sorted(current_dir.iterdir(), key=lambda p: (not p.is_dir(), p.name))
    except PermissionError:
        return

    for item in items:
        if item.name.startswith("."):
            continue

        item_rel = f"{rel_path}/{item.name}" if rel_path else item.name

        if item.is_dir():
            artifacts.append({
                "name": item.name,
                "path": str(item),
                "rel_path": item_rel,
                "type": "directory",
                "size": None,
                "children": [],
            })
            _scan_directory(base_dir, item, artifacts, item_rel)
        else:
            size = item.stat().st_size
            ext = item.suffix.lower()
            file_type = _get_file_type(ext)
            artifacts.append({
                "name": item.name,
                "path": str(item),
                "rel_path": item_rel,
                "type": "file",
                "size": size,
                "file_type": file_type,
                "extension": ext,
            })


def _get_file_type(ext: str) -> str:
    """Определяет тип файла по расширению."""
    image_exts = {".png", ".jpg", ".jpeg", ".tiff", ".bmp"}
    text_exts = {".txt", ".log", ".md"}
    json_exts = {".json"}
    html_exts = {".html", ".htm"}

    if ext in image_exts:
        return "image"
    if ext in text_exts:
        return "text"
    if ext in json_exts:
        return "json"
    if ext in html_exts:
        return "html"
    return "other"


def read_text_file(file_path: str) -> Optional[str]:
    """Читает текстовый файл и возвращает его содержимое."""
    path = Path(file_path)
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return None


def read_json_file(file_path: str) -> Optional[dict]:
    """Читает JSON-файл и возвращает его содержимое."""
    path = Path(file_path)
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def get_image_path(file_path: str) -> Optional[str]:
    """Возвращает путь к изображению, если файл существует."""
    path = Path(file_path)
    if path.exists() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".tiff", ".bmp"}:
        return str(path)
    return None


def get_stage_artifacts(job_id: str, stage_id: int) -> list[dict]:
    """
    Возвращает артефакты конкретного этапа.

    Args:
        job_id: ID проекта.
        stage_id: Номер этапа (1-7).

    Returns:
        Список файлов этапа.
    """
    job_dir = get_job_dir(job_id)
    stage_module = PIPELINE_STAGES[stage_id - 1]["module"] if 1 <= stage_id <= 7 else f"stage{stage_id}"
    stage_dir = job_dir / "dir_debug" / stage_module

    if not stage_dir.exists():
        return []

    artifacts = []
    _scan_directory(stage_dir, stage_dir, artifacts)
    return artifacts


def get_final_artifacts(job_id: str) -> list[dict]:
    """Возвращает итоговые артефакты (папка final)."""
    job_dir = get_job_dir(job_id)
    final_dir = job_dir / "final"
    if not final_dir.exists():
        return []

    artifacts = []
    _scan_directory(final_dir, final_dir, artifacts)
    return artifacts