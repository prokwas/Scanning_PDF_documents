#!/usr/bin/env python3
"""Главное приложение Streamlit для интерфейса pipeline извлечения оборудования из PDF."""

import os
import time
import streamlit as st
from pathlib import Path
from dotenv import load_dotenv

from services.project_service import list_projects, load_project, get_job_dir, reset_pipeline_flags_if_needed
from ui.projects import render_sidebar, render_project_overview
from ui.pipeline import render_pipeline_stages, render_pipeline_controls
from ui.artifacts import render_artifacts
from ui.review import render_review


def main():
    # Загружаем переменные окружения из .env
    load_dotenv()

    # Проверяем наличие GIGACHAT_KEY — необходим для этапа 6
    gigachat_key = os.environ.get("GIGACHAT_KEY", "")
    if not gigachat_key:
        st.error(
            "Не найден GIGACHAT_KEY в переменных окружения. "
            "Создайте файл .env в корне проекта с содержимым:\n\n"
            "GIGACHAT_KEY=ваш_ключ_api_gigachat\n\n"
            "Без этого ключа этап 6 (отправка запросов в GigaChat) не будет работать."
        )
        st.stop()

    st.set_page_config(
        page_title="Извлечение оборудования из PDF",
        page_icon="📄",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    st.title("📄 Извлечение оборудования из сканированных PDF")

    # Инициализация session_state
    if "selected_job_id" not in st.session_state:
        st.session_state["selected_job_id"] = None

    # Боковая панель — получаем выбранный job_id
    selected_job_id = render_sidebar()

    # Основная область
    if selected_job_id is None:
        st.info("Выберите проект из списка слева или создайте новый, загрузив PDF-файл.")
        st.markdown("""
        ### Быстрый старт

        1. Загрузите PDF-файл в боковой панели.
        2. Нажмите «Создать проект».
        3. Выберите созданный проект в списке.
        4. Запустите этапы pipeline по очереди или весь конвейер сразу.
        5. После завершения проверьте и утвердите оборудование.
        """)
        return

    # Восстанавливаем состояние pipeline после перезагрузки
    reset_pipeline_flags_if_needed(selected_job_id)

    # Загружаем проект
    project = load_project(selected_job_id)
    if not project:
        st.error("Проект не найден")
        st.session_state["selected_job_id"] = None
        st.rerun()

    # Авто-обновление страницы пока pipeline выполняется,
    # чтобы оператор видел актуальные статусы этапов и логи в реальном времени.
    # Ограничение: не чаще раза в 3 секунды, чтобы избежать бесконечного ререндера.
    if project.get("pipeline_running"):
        import time as _time
        now = _time.time()
        last_rerun = st.session_state.get("_last_rerun", 0)
        if now - last_rerun > 3:
            st.session_state["_last_rerun"] = now
            _time.sleep(1)
            st.rerun()

    # Навигация по разделам
    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "Обзор проекта",
        "Этапы pipeline",
        "Артефакты",
        "Проверка оборудования",
        "Логи",
    ])

    with tab1:
        render_project_overview(selected_job_id)

    with tab2:
        render_pipeline_stages(selected_job_id)
        st.divider()
        render_pipeline_controls(selected_job_id)

    with tab3:
        render_artifacts(selected_job_id)

    with tab4:
        render_review(selected_job_id)

    with tab5:
        from services.pipeline_service import get_logs
        st.subheader("Логи выполнения")
        logs = get_logs(selected_job_id, tail=200)
        if logs:
            st.text_area("Логи", value=logs, height=400, disabled=True)
        else:
            st.info("Логи пока пусты")


if __name__ == "__main__":
    main()
