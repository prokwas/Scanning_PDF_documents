#!/usr/bin/env python3
"""Скрипт-раннер для выполнения отдельного этапа или всего pipeline из фонового процесса.

Используется pipeline_service.py для запуска этапов в отдельном процессе.
Принимает аргументы: job_id stage_id (или 'all' для всего pipeline).

Поддерживает контрольные точки паузы/остановки через файл control.flag.
"""

import json
import os
import sys
import time
from pathlib import Path

# Добавляем корень проекта в путь для импорта существующих модулей
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from common import load_page_files
from services.project_service import (
    JOBS_DIR,
    get_job_dir,
    load_project,
    set_pipeline_flag,
    update_stage_status,
)

# Импорты этапов выполняются лениво — внутри каждой функции run_stageX,
# чтобы ошибка импорта одного этапа не блокировала все остальные.
# Stage 3 требует Docker — используем run_stage3_docker.



def _log(job_id: str, message: str) -> None:
    """Записывает сообщение в лог-файл проекта."""
    job_dir = get_job_dir(job_id)
    log_dir = job_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "pipeline.log"
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"[{timestamp}] {message}\n")


def _check_control_flag(job_id: str) -> bool:
    """
    Проверяет флаг управления (пауза/остановка).

    Returns:
        True — можно продолжать, False — нужно прервать.
    """
    flag_path = get_job_dir(job_id) / "logs" / "control.flag"
    if not flag_path.exists():
        return True
    try:
        with open(flag_path, "r", encoding="utf-8") as f:
            action = f.read().strip()
    except Exception:
        return True

    if action == "stop":
        return False
    if action == "pause":
        # Ждём, пока флаг не сменится на resume или stop
        while flag_path.exists():
            try:
                with open(flag_path, "r", encoding="utf-8") as f:
                    action = f.read().strip()
            except Exception:
                break
            if action == "resume":
                return True
            if action == "stop":
                return False
            time.sleep(1)
        return True
    return True


def _clear_stage_dir(job_id: str, stage_id: int) -> None:
    """Полностью очищает директорию этапа перед повторным запуском."""
    import shutil
    job_dir = get_job_dir(job_id)
    stage_dir = job_dir / "dir_debug" / f"stage{stage_id}"
    if stage_dir.exists():
        shutil.rmtree(str(stage_dir))
    stage_dir.mkdir(parents=True, exist_ok=True)


def _update_stage(job_id: str, stage_id: int, status: str, error: str = None) -> None:
    """Обновляет статус этапа и пишет в лог."""
    update_stage_status(job_id, stage_id, status, error=error)
    stage_name = {
        1: "PDF → изображения",
        2: "Предобработка изображений",
        3: "OCR и распознавание таблиц",
        4: "Подготовка и структурирование данных",
        5: "Разбиение текста на чанки",
        6: "Отправка запросов в GigaChat",
        7: "Объединение оборудования и итоговые JSON",
    }.get(stage_id, f"Этап {stage_id}")
    _log(job_id, f"Этап {stage_id} ({stage_name}): {status}" + (f" — {error}" if error else ""))


def run_stage1(job_id: str) -> bool:
    """Этап 1: PDF → изображения."""
    from stage1_render import pdf_to_images

    _clear_stage_dir(job_id, 1)

    job_dir = get_job_dir(job_id)
    stage1_dir = job_dir / "dir_debug" / "stage1"
    stage1_dir.mkdir(parents=True, exist_ok=True)

    source_pdf = job_dir / "source.pdf"
    if not source_pdf.exists():
        _update_stage(job_id, 1, "Ошибка", "Исходный PDF не найден")
        return False

    try:
        for i, img in pdf_to_images(str(source_pdf)):
            if not _check_control_flag(job_id):
                _update_stage(job_id, 1, "Приостановлен")
                return False
            img.save(str(stage1_dir / f"page_{i}.png"))
        _update_stage(job_id, 1, "Завершён")
        return True
    except Exception as e:
        _update_stage(job_id, 1, "Ошибка", str(e))
        return False


def run_stage2(job_id: str) -> bool:
    """Этап 2: Предобработка изображений."""
    import cv2
    from stage2_preprocess import preprocess

    _clear_stage_dir(job_id, 2)

    job_dir = get_job_dir(job_id)
    stage1_dir = job_dir / "dir_debug" / "stage1"
    stage2_dir = job_dir / "dir_debug" / "stage2"

    pages = load_page_files(str(stage1_dir), "page_*.png")
    if not pages:
        _update_stage(job_id, 2, "Ошибка", "Нет изображений из этапа 1")
        return False

    try:
        for page_no, path in pages:
            if not _check_control_flag(job_id):
                _update_stage(job_id, 2, "Приостановлен")
                return False

            from PIL import Image
            img = Image.open(path).convert("RGB")
            proc, metrics = preprocess(img)

            page_dir = stage2_dir / f"page_{page_no}"
            page_dir.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(page_dir / f"page_{page_no}.png"), proc)

            with open(page_dir / f"metrics_page_{page_no}.json", "w", encoding="utf-8") as f:
                json.dump(metrics, f, ensure_ascii=False, indent=2)

        _update_stage(job_id, 2, "Завершён")
        return True
    except Exception as e:
        _update_stage(job_id, 2, "Ошибка", str(e))
        return False


def run_stage3(job_id: str) -> bool:
    """Этап 3: OCR и распознавание таблиц (через Docker)."""
    _clear_stage_dir(job_id, 3)

    job_dir = get_job_dir(job_id)
    stage2_dir = job_dir / "dir_debug" / "stage2"
    stage3_dir = job_dir / "dir_debug" / "stage3"

    # Проверяем, что есть изображения из этапа 2
    pages = load_page_files(str(stage2_dir), "page_*/page_*.png")
    if not pages:
        _update_stage(job_id, 3, "Ошибка", "Нет изображений из этапа 2")
        return False

    try:
        from run_stage3_docker import run_stage3_docker

        # docker_stage3.sh монтирует $PWD:/work и запускает stage3_ocr.py из /work.
        # stage3_ocr.py и common.py находятся в корне проекта, поэтому копируем их
        # в job_dir, чтобы Docker контейнер нашёл их по пути /work/stage3_ocr.py.
        project_root = Path(__file__).resolve().parent
        for fname in ("stage3_ocr.py", "common.py"):
            src = project_root / fname
            dst = job_dir / fname
            if src.exists():
                import shutil
                shutil.copy2(str(src), str(dst))

        # run_stage3_docker запускает docker_stage3.sh, который монтирует
        # текущую рабочую директорию в контейнер как /work и выполняет
        # stage3_ocr.py. stage3_ocr.py использует относительные пути
        # dir_debug/stage2 и dir_debug/stage3, поэтому запускаем Docker из job_dir.
        # Скрипт docker_stage3.sh берём из корня проекта.
        orig_cwd = os.getcwd()
        try:
            run_stage3_docker(cwd=job_dir)
        finally:
            os.chdir(orig_cwd)

        _update_stage(job_id, 3, "Завершён")
        return True
    except FileNotFoundError as e:
        _update_stage(job_id, 3, "Ошибка", f"Docker не найден: {e}")
        return False
    except RuntimeError as e:
        _update_stage(job_id, 3, "Ошибка", f"Ошибка Docker: {e}")
        return False
    except Exception as e:
        _update_stage(job_id, 3, "Ошибка", str(e))
        return False


def run_stage4(job_id: str) -> bool:
    """Этап 4: Подготовка и структурирование данных."""
    from stage4_prepare import run_stage4

    _clear_stage_dir(job_id, 4)

    job_dir = get_job_dir(job_id)
    stage3_dir = job_dir / "dir_debug" / "stage3"
    stage4_dir = job_dir / "dir_debug" / "stage4"

    try:
        run_stage4(stage3_dir=str(stage3_dir), stage4_dir=str(stage4_dir))
        _update_stage(job_id, 4, "Завершён")
        return True
    except Exception as e:
        _update_stage(job_id, 4, "Ошибка", str(e))
        return False


def run_stage5(job_id: str) -> bool:
    """Этап 5: Разбиение текста на чанки."""
    from stage5_prepare import run_stage5

    _clear_stage_dir(job_id, 5)

    job_dir = get_job_dir(job_id)
    stage4_dir = job_dir / "dir_debug" / "stage4"
    stage5_dir = job_dir / "dir_debug" / "stage5"

    try:
        run_stage5(sources_dir=stage4_dir, out_dir=stage5_dir)
        _update_stage(job_id, 5, "Завершён")
        return True
    except Exception as e:
        _update_stage(job_id, 5, "Ошибка", str(e))
        return False


def run_stage6(job_id: str) -> bool:
    """Этап 6: Отправка запросов в GigaChat."""
    from stage6_llm_request import run_stage6

    _clear_stage_dir(job_id, 6)

    job_dir = get_job_dir(job_id)
    stage5_dir = job_dir / "dir_debug" / "stage5"
    stage6_dir = job_dir / "dir_debug" / "stage6"

    try:
        run_stage6(stage5_dir=stage5_dir, stage6_dir=stage6_dir)
        _update_stage(job_id, 6, "Завершён")
        return True
    except Exception as e:
        _update_stage(job_id, 6, "Ошибка", str(e))
        return False


def run_stage7(job_id: str) -> bool:
    """Этап 7: Объединение оборудования и итоговые JSON."""
    from stage7_merge_equipment import run_stage7

    _clear_stage_dir(job_id, 7)

    job_dir = get_job_dir(job_id)
    stage7_dir = job_dir / "dir_debug" / "stage7"

    try:
        # run_stage7() использует относительные пути dir_debug/stage5/6/7,
        # поэтому переключаем рабочую директорию в job_dir, чтобы результаты
        # писались напрямую в папку проекта, а не в общую dir_debug/stage7 корня.
        orig_cwd = os.getcwd()
        os.chdir(str(job_dir))
        try:
            run_stage7()
        finally:
            os.chdir(orig_cwd)

        _update_stage(job_id, 7, "Завершён")
        return True
    except Exception as e:
        _update_stage(job_id, 7, "Ошибка", str(e))
        return False


STAGE_RUNNERS = {
    1: run_stage1,
    2: run_stage2,
    3: run_stage3,
    4: run_stage4,
    5: run_stage5,
    6: run_stage6,
    7: run_stage7,
}


def run_single_stage(job_id: str, stage_id: int) -> bool:
    """Запускает один этап с проверкой контрольных точек."""
    project = load_project(job_id)
    if not project:
        return False

    set_pipeline_flag(job_id, "pipeline_running", True)
    set_pipeline_flag(job_id, "pipeline_paused", False)
    set_pipeline_flag(job_id, "pipeline_stopped", False)

    start_time = time.time()

    # Очищаем старую ошибку перед запуском этапа,
    # чтобы метка ошибки не оставалась после успешного завершения.
    update_stage_status(
        job_id, stage_id, "Выполняется",
        started_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        error=None,
    )

    runner = STAGE_RUNNERS.get(stage_id)
    if not runner:
        update_stage_status(
            job_id, stage_id, "Ошибка",
            error=f"Нет раннера для этапа {stage_id}",
            finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        )
        set_pipeline_flag(job_id, "pipeline_running", False)
        return False

    success = runner(job_id)

    duration = time.time() - start_time
    if success:
        update_stage_status(
            job_id, stage_id, "Завершён",
            finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            duration_seconds=round(duration, 2),
        )
    else:
        # Статус уже установлен runner'ом в случае ошибки
        pass

    set_pipeline_flag(job_id, "pipeline_running", False)
    return success


def run_full_pipeline(job_id: str) -> bool:
    """Запускает все этапы последовательно с проверкой контрольных точек."""
    project = load_project(job_id)
    if not project:
        return False

    set_pipeline_flag(job_id, "pipeline_running", True)
    set_pipeline_flag(job_id, "pipeline_paused", False)
    set_pipeline_flag(job_id, "pipeline_stopped", False)

    _log(job_id, "Запуск всего pipeline")

    for stage_id in range(1, 8):
        # Проверяем флаг остановки перед каждым этапом
        if not _check_control_flag(job_id):
            set_pipeline_flag(job_id, "pipeline_running", False)
            set_pipeline_flag(job_id, "pipeline_stopped", True)
            _log(job_id, "Pipeline остановлен пользователем")
            return False

        # Проверяем флаг паузы
        if not _check_control_flag(job_id):
            # Это pause — ждём
            pass

        # Пропускаем уже завершённые этапы
        project = load_project(job_id)
        stages = project.get("stages", [])
        stage_map = {s["id"]: s for s in stages}
        if stage_id in stage_map and stage_map[stage_id]["status"] == "Завершён":
            _log(job_id, f"Этап {stage_id} уже завершён, пропускаем")
            continue

        success = run_single_stage(job_id, stage_id)
        if not success:
            # Проверяем, была ли остановка/пауза
            project = load_project(job_id)
            if project.get("pipeline_stopped"):
                set_pipeline_flag(job_id, "pipeline_running", False)
                return False
            if project.get("pipeline_paused"):
                set_pipeline_flag(job_id, "pipeline_running", False)
                return False
            # Ошибка этапа — прерываем pipeline
            set_pipeline_flag(job_id, "pipeline_running", False)
            return False

    try:
        for stage_id in range(1, 8):
            # Проверяем флаг остановки перед каждым этапом
            if not _check_control_flag(job_id):
                set_pipeline_flag(job_id, "pipeline_running", False)
                set_pipeline_flag(job_id, "pipeline_stopped", True)
                _log(job_id, "Pipeline остановлен пользователем")
                return False

            # Проверяем флаг паузы
            if not _check_control_flag(job_id):
                # Это pause — ждём
                pass

            # Пропускаем уже завершённые этапы
            project = load_project(job_id)
            stages = project.get("stages", [])
            stage_map = {s["id"]: s for s in stages}
            if stage_id in stage_map and stage_map[stage_id]["status"] == "Завершён":
                _log(job_id, f"Этап {stage_id} уже завершён, пропускаем")
                continue

            success = run_single_stage(job_id, stage_id)
            if not success:
                # Проверяем, была ли остановка/пауза
                project = load_project(job_id)
                if project.get("pipeline_stopped"):
                    set_pipeline_flag(job_id, "pipeline_running", False)
                    return False
                if project.get("pipeline_paused"):
                    set_pipeline_flag(job_id, "pipeline_running", False)
                    return False
                # Ошибка этапа — прерываем pipeline
                set_pipeline_flag(job_id, "pipeline_running", False)
                return False
    finally:
        # Гарантированный сброс флагов при любом исходе
        set_pipeline_flag(job_id, "pipeline_running", False)
        set_pipeline_flag(job_id, "pipeline_stopped", False)
        _log(job_id, "Pipeline флаги сброшены в finally блоке")

    # Финальное сохранение проекта
    project = load_project(job_id)
    if project:
        project["status"] = "Завершён"
        from services.project_service import _save_project
        _save_project(job_id, project)
    _log(job_id, "Весь pipeline завершён успешно")
    return True


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Использование: python run_pipeline_stage.py <job_id> <stage_id|all>")
        sys.exit(1)

    job_id = sys.argv[1]
    stage_arg = sys.argv[2]

    if stage_arg == "all":
        success = run_full_pipeline(job_id)
    else:
        try:
            stage_id = int(stage_arg)
        except ValueError:
            print(f"Неверный номер этапа: {stage_arg}")
            sys.exit(1)
        success = run_single_stage(job_id, stage_id)

    sys.exit(0 if success else 1)