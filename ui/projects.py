"""Интерфейс управления проектами: список, создание, загрузка PDF."""

import streamlit as st
from pathlib import Path
import tempfile

from services.project_service import (
    create_job,
    list_projects,
    load_project,
    delete_project,
    get_job_dir,
    PIPELINE_STAGES,
    STAGE_STATUSES,
)
from services.pipeline_service import get_pipeline_status, get_logs


def render_sidebar():
    """Рисует боковую панель со списком проектов и созданием нового."""
    st.sidebar.title("Проекты")

    # Создание нового проекта
    st.sidebar.subheader("Создать проект")
    uploaded_file = st.sidebar.file_uploader(
        "Загрузить PDF-файл",
        type=["pdf"],
        help="Выберите сканированный PDF со спецификацией оборудования",
    )

    if uploaded_file is not None:
        if st.sidebar.button("Создать проект", type="primary"):
            # Сохраняем загруженный файл во временное место
            with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
                tmp.write(uploaded_file.read())
                tmp_path = Path(tmp.name)

            try:
                job_id = create_job(tmp_path, uploaded_file.name)
                st.sidebar.success(f"Проект создан: {job_id[:8]}...")
                st.session_state["selected_job_id"] = job_id
                st.rerun()
            except Exception as e:
                st.sidebar.error(f"Ошибка создания проекта: {e}")
            finally:
                tmp_path.unlink(missing_ok=True)

    st.sidebar.divider()

    # Список существующих проектов
    st.sidebar.subheader("Список проектов")
    projects = list_projects()

    if not projects:
        st.sidebar.info("Нет созданных проектов")
    else:
        for proj in projects:
            job_id = proj["job_id"]
            is_selected = st.session_state.get("selected_job_id") == job_id

            col1, col2 = st.sidebar.columns([4, 1])
            with col1:
                if st.button(
                    f"{proj['pdf_name']} ({job_id[:8]}...)",
                    key=f"select_{job_id}",
                    use_container_width=True,
                ):
                    st.session_state["selected_job_id"] = job_id
                    st.rerun()
            with col2:
                if st.button("🗑️", key=f"delete_{job_id}", help="Удалить проект"):
                    st.session_state["confirm_delete_job"] = job_id

            # Показываем статус конвейера
            status = proj["status"]
            running = proj.get("pipeline_running", False)
            if running:
                st.sidebar.caption(f"  Статус: 🔄 Выполняется")
            else:
                st.sidebar.caption(f"  Статус: {status}")

    # Подтверждение удаления
    if st.session_state.get("confirm_delete_job"):
        job_id = st.session_state["confirm_delete_job"]
        proj = load_project(job_id)
        if proj:
            st.sidebar.warning(f"Удалить проект '{proj['pdf_name']}'?")
            col1, col2 = st.sidebar.columns(2)
            with col1:
                if st.button("Да", key=f"confirm_yes_{job_id}"):
                    delete_project(job_id)
                    if st.session_state.get("selected_job_id") == job_id:
                        st.session_state["selected_job_id"] = None
                    st.session_state["confirm_delete_job"] = None
                    st.rerun()
            with col2:
                if st.button("Нет", key=f"confirm_no_{job_id}"):
                    st.session_state["confirm_delete_job"] = None
                    st.rerun()

    st.sidebar.divider()

    return st.session_state.get("selected_job_id")


def render_project_overview(job_id: str):
    """Рисует обзор выбранного проекта."""
    project = load_project(job_id)
    if not project:
        st.error("Проект не найден")
        return

    st.subheader(f"Проект: {project['pdf_name']}")
    st.caption(f"ID: {project['job_id']}")

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Создан", project["created_at"][:16])
    with col2:
        st.metric("Обновлён", project["updated_at"][:16])
    with col3:
        status = project["status"]
        if project.get("pipeline_running"):
            status = "🔄 Выполняется"
        st.metric("Статус", status)

    # Таблица этапов
    st.subheader("Этапы обработки")
    stages = project.get("stages", [])

    for stage in stages:
        with st.expander(
            f"Этап {stage['id']}: {stage['name']} — {stage['status']}",
            expanded=False,
        ):
            col1, col2, col3 = st.columns(3)
            with col1:
                st.write(f"**Статус:** {stage['status']}")
            with col2:
                if stage.get("started_at"):
                    st.write(f"**Начато:** {stage['started_at'][:16]}")
                if stage.get("finished_at"):
                    st.write(f"**Завершено:** {stage['finished_at'][:16]}")
            with col3:
                if stage.get("duration_seconds") is not None:
                    st.write(f"**Длительность:** {stage['duration_seconds']} сек")
                if stage.get("error"):
                    st.error(f"Ошибка: {stage['error']}")


