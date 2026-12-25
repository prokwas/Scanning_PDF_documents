#!/usr/bin/env python3
"""Главное приложение Streamlit для интерфейса pipeline извлечения оборудования из PDF."""

import os
import time
import streamlit as st
from pathlib import Path
from dotenv import load_dotenv

from services.project_service import list_projects, load_project, get_job_dir, reset_pipeline_flags_if_needed
from ui.projects import render_task_list, render_task_creation_form, render_task_settings_panel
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

    # Верхний отступ области контента: оставляем место под фиксированную шапку Streamlit,
    # чтобы заголовок не перекрывался ею, но при этом не было лишнего «воздуха».
    st.markdown(
        """
        <style>
            .block-container,
            [data-testid="stMainBlockContainer"] {
                padding-top: 3.5rem;
            }
            /* Шапка Streamlit не должна визуально перекрывать заголовок */
            header[data-testid="stHeader"] {
                background: transparent;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.markdown("""
    <h3 style='margin-top: 0; margin-bottom: 0.5rem;'>📄 Извлечение оборудования из сканированных PDF</h3>
    """, unsafe_allow_html=True)

    # Инициализация session_state
    if "selected_job_id" not in st.session_state:
        st.session_state["selected_job_id"] = None
    if "active_tab" not in st.session_state:
        st.session_state["active_tab"] = "Задачи"

    # Вкладки всегда отображаются
    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "Задачи",
        "Запуск Pipeline",
        "Артефакты",
        "Проверка оборудования",
        "Логи",
    ])

    with tab1:
        # Всегда две колонки: слева список задач + настройки под выбранной задачей,
        # справа только форма создания задачи
        col_list, col_right = st.columns([1, 1])

        with col_list:
            render_task_list()

        with col_right:
            # Форма создания задачи всегда видна
            render_task_creation_form()

    with tab2:
        if st.session_state["selected_job_id"] is None:
            st.info("Выберите задачу из списка на вкладке «Задачи»")
        else:
            # Восстанавливаем состояние pipeline после перезагрузки
            reset_pipeline_flags_if_needed(st.session_state["selected_job_id"])
            render_pipeline_controls(st.session_state["selected_job_id"])
            render_pipeline_stages(st.session_state["selected_job_id"])

    with tab3:
        if st.session_state["selected_job_id"] is None:
            st.info("Выберите задачу из списка на вкладке «Задачи»")
        else:
            render_artifacts(st.session_state["selected_job_id"])

    with tab4:
        if st.session_state["selected_job_id"] is None:
            st.info("Выберите задачу из списка на вкладке «Задачи»")
        else:
            render_review(st.session_state["selected_job_id"])

    with tab5:
        if st.session_state["selected_job_id"] is None:
            st.info("Выберите задачу из списка на вкладке «Задачи»")
        else:
            from services.pipeline_service import get_logs
            st.subheader("Логи выполнения")
            logs = get_logs(st.session_state["selected_job_id"], tail=200)
            if logs:
                st.text_area("Логи", value=logs, height=400, disabled=True)
            else:
                st.info("Логи пока пусты")


if __name__ == "__main__":
    main()