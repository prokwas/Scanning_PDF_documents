"""Сервис управления выполнением pipeline в фоновом процессе (неблокирующий)."""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from .project_service import (
    JOBS_DIR,
    PIPELINE_STAGES,
    get_job_dir,
    get_stage,
    get_all_stages,
    load_project,
    set_pipeline_flag,
    update_stage_status,
    validate_project_params,
)

# Корень проекта (где лежат stage*.py и run_pipeline.py)
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Скрипт-раннер для выполнения отдельного этапа или всего pipeline
RUNNER_SCRIPT = PROJECT_ROOT / "run_pipeline_stage.py"

# Активные процессы pipeline: job_id -> {"thread": Thread, "proc": Popen, "type": "stage"|"pipeline"}
_active_processes: dict[str, dict] = {}


def _log(job_id: str, message: str) -> None:
    """Записывает сообщение в лог-файл проекта."""
    job_dir = get_job_dir(job_id)
    log_dir = job_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "pipeline.log"
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"[{timestamp}] {message}\n")


def _read_logs(job_id: str, tail: int = 100) -> str:
    """Читает последние строки лога проекта."""
    job_dir = get_job_dir(job_id)
    log_path = job_dir / "logs" / "pipeline.log"
    if not log_path.exists():
        return ""
    with open(log_path, "r", encoding="utf-8") as f:
        lines = f.readlines()
    return "".join(lines[-tail:])


def _stop_flag_path(job_id: str) -> Path:
    """Путь к файлу-флагу остановки/паузы."""
    return get_job_dir(job_id) / "logs" / "control.flag"


def _write_control_flag(job_id: str, action: str) -> None:
    """Записывает команду управления в файл флага."""
    flag_path = _stop_flag_path(job_id)
    flag_path.parent.mkdir(parents=True, exist_ok=True)
    with open(flag_path, "w", encoding="utf-8") as f:
        f.write(action)


def _read_control_flag(job_id: str) -> Optional[str]:
    """Читает текущую команду управления."""
    flag_path = _stop_flag_path(job_id)
    if not flag_path.exists():
        return None
    with open(flag_path, "r", encoding="utf-8") as f:
        return f.read().strip()


def _clear_control_flag(job_id: str) -> None:
    """Удаляет файл флага управления."""
    flag_path = _stop_flag_path(job_id)
    if flag_path.exists():
        flag_path.unlink()


def _check_prerequisites(job_id: str, stage_id: int) -> tuple[bool, str]:
    """
    Проверяет наличие результатов предыдущих этапов перед запуском этапа.

    Returns:
        (можно_запускать, сообщение_об_ошибке)
    """
    stages = get_all_stages(job_id)
    stage_map = {s["id"]: s for s in stages}

    # Этап 1 не требует предыдущих этапов
    if stage_id == 1:
        return True, ""

    # Проверяем, что все предыдущие этапы завершены
    for prev_id in range(1, stage_id):
        prev_stage = stage_map.get(prev_id)
        if not prev_stage:
            return False, f"Этап {prev_id} не найден в проекте"
        if prev_stage["status"] != "Завершён":
            return False, (
                f"Этап {prev_id} ('{prev_stage['name']}') не завершён. "
                f"Текущий статус: {prev_stage['status']}"
            )

    return True, ""


def _run_subprocess_and_wait(
    job_id: str,
    args: list[str],
    process_type: str,
    stage_id: Optional[int] = None,
) -> None:
    """
    Запускает subprocess в отдельном потоке, читает вывод и обновляет статусы.

    Эта функция выполняется в потоке. После завершения subprocess
    обновляет project.json и удаляет запись из _active_processes.
    """
    project = load_project(job_id)
    if not project:
        _log(job_id, "Ошибка: проект не найден при запуске потока")
        _active_processes.pop(job_id, None)
        return

    try:
        proc = subprocess.Popen(
            args,
            cwd=str(PROJECT_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        # Сохраняем ссылку на процесс для возможности остановки
        if job_id in _active_processes:
            _active_processes[job_id]["proc"] = proc

        output_lines = []
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip()
            output_lines.append(line)
            _log(job_id, line)

        rc = proc.wait()

        if process_type == "stage" and stage_id is not None:
            if rc == 0:
                update_stage_status(
                    job_id, stage_id, "Завершён",
                    finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                )
                _log(job_id, f"Этап {stage_id} завершён успешно")
            else:
                error_msg = f"Этап {stage_id} завершён с кодом {rc}"
                update_stage_status(
                    job_id, stage_id, "Ошибка",
                    error=error_msg,
                    finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                )
                _log(job_id, error_msg)
        elif process_type == "pipeline":
            if rc == 0:
                project = load_project(job_id)
                if project:
                    project["status"] = "Завершён"
                    from services.project_service import _save_project
                    _save_project(job_id, project)
                _log(job_id, "Весь pipeline завершён успешно")
            else:
                error_msg = f"Pipeline завершён с кодом {rc}"
                set_pipeline_flag(job_id, "pipeline_running", False)
                project = load_project(job_id)
                if project:
                    project["status"] = "Ошибка"
                    from services.project_service import _save_project
                    _save_project(job_id, project)
                _log(job_id, error_msg)

    except Exception as e:
        error_msg = f"Ошибка выполнения {process_type}: {str(e)}"
        _log(job_id, error_msg)
        if process_type == "stage" and stage_id is not None:
            update_stage_status(
                job_id, stage_id, "Ошибка",
                error=error_msg,
                finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            )
        elif process_type == "pipeline":
            project = load_project(job_id)
            if project:
                project["status"] = "Ошибка"
                from services.project_service import _save_project
                _save_project(job_id, project)

    finally:
        set_pipeline_flag(job_id, "pipeline_running", False)
        _active_processes.pop(job_id, None)


def run_single_stage(job_id: str, stage_id: int) -> dict:
    """
    Запускает отдельный этап pipeline в фоновом потоке (неблокирующе).

    Возвращает сразу после запуска потока. Интерфейс Streamlit остаётся доступным.

    Returns:
        dict с результатом запуска.
    """
    project = load_project(job_id)
    if not project:
        return {"success": False, "error": "Проект не найден"}

    # Проверяем, что конвейер не запущен для этого проекта
    if project.get("pipeline_running"):
        return {"success": False, "error": "Конвейер уже запущен для этого проекта"}

    # Проверяем prerequisites
    can_run, msg = _check_prerequisites(job_id, stage_id)
    if not can_run:
        return {"success": False, "error": msg}

    # Проверяем, что этап существует
    stage = get_stage(job_id, stage_id)
    if not stage:
        return {"success": False, "error": f"Этап {stage_id} не найден"}

    # Если этап застрял в статусе "Выполняется" от предыдущего прерванного запуска,
    # переводим его в "Ошибка", чтобы не оставить зависший статус.
    if stage.get("status") == "Выполняется":
        update_stage_status(
            job_id, stage_id, "Ошибка",
            error="Предыдущий запуск прерван (приложение было закрыто или процесс упал)",
            finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        )
        _log(job_id, f"Этап {stage_id} переведён в Ошибка: застрял в статусе Выполняется")

    # Сбрасываем флаги управления
    set_pipeline_flag(job_id, "pipeline_running", True)
    set_pipeline_flag(job_id, "pipeline_paused", False)
    set_pipeline_flag(job_id, "pipeline_stopped", False)
    _clear_control_flag(job_id)

    # Очищаем старую ошибку перед запуском этапа,
    # чтобы метка ошибки не оставалась после успешного завершения.
    update_stage_status(
        job_id, stage_id, "Выполняется",
        started_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        error=None,
    )
    _log(job_id, f"Запуск этапа {stage_id}: {stage['name']}")

    # Запускаем в отдельном потоке (неблокирующе)
    args = [sys.executable, str(RUNNER_SCRIPT), job_id, str(stage_id)]
    thread = threading.Thread(
        target=_run_subprocess_and_wait,
        args=(job_id, args, "stage", stage_id),
        daemon=True,
    )
    _active_processes[job_id] = {"thread": thread, "proc": None, "type": "stage"}
    thread.start()

    return {"success": True, "started": True, "message": f"Этап {stage_id} запущен в фоне"}


def run_full_pipeline(job_id: str) -> dict:
    """
    Запускает весь pipeline последовательно в фоновом потоке (неблокирующе).

    Возвращает сразу после запуска потока.

    Returns:
        dict с результатом запуска.
    """
    project = load_project(job_id)
    if not project:
        return {"success": False, "error": "Проект не найден"}

    if project.get("pipeline_running"):
        return {"success": False, "error": "Конвейер уже запущен для этого проекта"}

    # Страховка: не запускаем pipeline, пока не заполнены параметры задачи
    missing = [c for c in validate_project_params(project) if not c["ok"]]
    if missing:
        parts = [f"{c['label']} — {c['hint']}" for c in missing]
        return {
            "success": False,
            "error": "Не заполнены параметры задачи: " + "; ".join(parts),
        }

    # Сбрасываем флаги
    set_pipeline_flag(job_id, "pipeline_running", True)
    set_pipeline_flag(job_id, "pipeline_paused", False)
    set_pipeline_flag(job_id, "pipeline_stopped", False)
    _clear_control_flag(job_id)

    _log(job_id, "Запуск всего pipeline")

    # Запускаем в отдельном потоке (неблокирующе)
    args = [sys.executable, str(RUNNER_SCRIPT), job_id, "all"]
    thread = threading.Thread(
        target=_run_subprocess_and_wait,
        args=(job_id, args, "pipeline", None),
        daemon=True,
    )
    _active_processes[job_id] = {"thread": thread, "proc": None, "type": "pipeline"}
    thread.start()

    return {"success": True, "started": True, "message": "Pipeline запущен в фоне"}


def pause_pipeline(job_id: str) -> dict:
    """Приостанавливает выполнение pipeline."""
    set_pipeline_flag(job_id, "pipeline_paused", True)
    _write_control_flag(job_id, "pause")
    _log(job_id, "Запрошена пауза")
    return {"success": True}


def resume_pipeline(job_id: str) -> dict:
    """Продолжает выполнение после паузы."""
    set_pipeline_flag(job_id, "pipeline_paused", False)
    set_pipeline_flag(job_id, "pipeline_stopped", False)
    _write_control_flag(job_id, "resume")
    _clear_control_flag(job_id)
    _log(job_id, "Запрошено продолжение")
    return {"success": True}


def stop_pipeline(job_id: str) -> dict:
    """Останавливает выполнение pipeline."""
    set_pipeline_flag(job_id, "pipeline_stopped", True)
    set_pipeline_flag(job_id, "pipeline_paused", False)
    _write_control_flag(job_id, "stop")
    _log(job_id, "Запрошена остановка")

    # Пытаемся завершить subprocess принудительно
    if job_id in _active_processes:
        proc = _active_processes[job_id].get("proc")
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass

    return {"success": True}


def restart_stage(job_id: str, stage_id: int) -> dict:
    """
    Перезапускает этап (не удаляет существующие результаты автоматически).
    """
    return run_single_stage(job_id, stage_id)


def get_pipeline_status(job_id: str) -> dict:
    """Возвращает текущий статус выполнения pipeline."""
    project = load_project(job_id)
    if not project:
        return {"running": False, "paused": False, "stopped": False}

    # Также проверяем, жив ли поток
    running = project.get("pipeline_running", False)
    if running and job_id in _active_processes:
        thread = _active_processes[job_id].get("thread")
        if thread is not None and not thread.is_alive():
            running = False

    return {
        "running": running,
        "paused": project.get("pipeline_paused", False),
        "stopped": project.get("pipeline_stopped", False),
        "status": project.get("status", "Ожидает"),
    }


def is_pipeline_running(job_id: str) -> bool:
    """Проверяет, выполняется ли pipeline для данного проекта в данный момент."""
    status = get_pipeline_status(job_id)
    return status.get("running", False)


def get_logs(job_id: str, tail: int = 100) -> str:
    """Возвращает логи проекта."""
    return _read_logs(job_id, tail)