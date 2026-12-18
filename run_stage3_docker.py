import subprocess
import sys
from pathlib import Path

def run_stage3_docker(project_root: Path | None = None, cwd: Path | None = None) -> None:
    """
    Запускает stage3 через Docker.

    Args:
        project_root: Директория, где искать docker_stage3.sh (по умолчанию — корень проекта).
        cwd: Рабочая директория для subprocess (по умолчанию — project_root).
             Используется, когда нужно запустить Docker из job_dir, а скрипт взять из корня проекта.
    """
    project_root = project_root or Path(__file__).resolve().parent
    script = project_root / "docker_stage3.sh"
    run_cwd = cwd or project_root

    if not script.exists():
        raise FileNotFoundError(f"Не найден скрипт: {script}")

    print(f"[stage3] запускаю {script.name} ...")
    proc = subprocess.Popen(
        ["bash", str(script)],           # bash — на случай, если файл не executable
        cwd=str(run_cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,        # слить stderr в stdout, чтобы не терять строки
        text=True,
        bufsize=1,                       # построчная буферизация
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        print("[stage3]", line.rstrip())
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"docker_stage3.sh завершился с кодом {rc}")
    print("[stage3] готово")
