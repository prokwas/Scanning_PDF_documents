"""Сервис для проверки и утверждения оборудования."""

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from .project_service import get_job_dir


def get_merged_path(job_id: str) -> Path:
    """Путь к файлу equipment_merged.json."""
    return get_job_dir(job_id) / "dir_debug" / "stage7" / "equipment_merged.json"


def get_review_path(job_id: str) -> Path:
    """Путь к файлу equipment_review.json."""
    return get_job_dir(job_id) / "dir_debug" / "stage7" / "equipment_review.json"


def get_approved_path(job_id: str) -> Path:
    """Путь к файлу equipment_approved.json."""
    return get_job_dir(job_id) / "final" / "equipment_approved.json"


def load_merged(job_id: str) -> Optional[dict]:
    """Загружает equipment_merged.json."""
    path = get_merged_path(job_id)
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def load_review(job_id: str) -> Optional[dict]:
    """Загружает equipment_review.json."""
    path = get_review_path(job_id)
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def load_approved(job_id: str) -> Optional[dict]:
    """Загружает equipment_approved.json, если существует."""
    path = get_approved_path(job_id)
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def save_approved(job_id: str, data: dict, operator: str = "Оператор") -> bool:
    """
    Сохраняет утверждённый результат в equipment_approved.json.

    Не перезаписывает equipment_merged.json и equipment_review.json.
    """
    path = get_approved_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)

    approved = {
        "job_id": job_id,
        "approved_at": datetime.now().isoformat(),
        "approved_by": operator,
        "source_merged": str(get_merged_path(job_id)),
        "source_review": str(get_review_path(job_id)),
        "data": data,
    }

    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(approved, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def get_all_positions(merged: Optional[dict]) -> list[dict]:
    """
    Извлекает все позиции из equipment_merged.json в плоский список.

    Returns:
        Список позиций с информацией о системе.
    """
    if not merged:
        return []

    positions = []
    for system in merged.get("systems", []):
        system_name = system.get("system", "неизвестно")
        for pos in system.get("positions", []):
            pos_copy = dict(pos)
            pos_copy["_system"] = system_name
            positions.append(pos_copy)
    return positions


def get_all_review_items(review: Optional[dict]) -> list[dict]:
    """
    Извлекает все элементы из equipment_review.json в плоский список.

    Returns:
        Список элементов на проверку.
    """
    if not review:
        return []

    items = []
    for record in review.get("review", []):
        for mention in record.get("mentions", []):
            item = {
                "reason": record.get("reason", "не разрешено однозначно"),
                "id": mention.get("id", ""),
                "batch": mention.get("batch", ""),
                "system": mention.get("system", ""),
                "name": mention.get("name", ""),
                "model": mention.get("model"),
                "unit": mention.get("unit"),
                "quantity": mention.get("quantity"),
                "chars": mention.get("chars", {}),
                "cells": mention.get("cells", []),
                "status": mention.get("status", ""),
            }
            items.append(item)
    return items