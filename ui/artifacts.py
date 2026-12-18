"""Интерфейс просмотра артефактов проекта."""

import streamlit as st
from pathlib import Path
from services.artifact_service import (
    list_artifacts,
    read_text_file,
    read_json_file,
    get_image_path,
    get_stage_artifacts,
    get_final_artifacts,
    _get_file_type,
)


def render_artifacts(job_id: str):
    """Отображает дерево файлов проекта и позволяет просматривать артефакты."""
    st.subheader("Артефакты проекта")

    # Вкладки для разных категорий артефактов
    tab1, tab2, tab3 = st.tabs(["Все файлы", "По этапам", "Итоговые"])

    with tab1:
        _render_all_artifacts(job_id)

    with tab2:
        _render_stage_artifacts(job_id)

    with tab3:
        _render_final_artifacts(job_id)


def _render_all_artifacts(job_id: str):
    """Отображает все файлы проекта в древовидном виде."""
    artifacts = list_artifacts(job_id)

    if not artifacts:
        st.info("Артефакты не найдены")
        return

    # Группируем по типам
    images = [a for a in artifacts if a.get("file_type") == "image"]
    json_files = [a for a in artifacts if a.get("file_type") == "json"]
    text_files = [a for a in artifacts if a.get("file_type") == "text"]
    other_files = [a for a in artifacts if a.get("file_type") not in ("image", "json", "text", "directory")]

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Изображения", len(images))
    with col2:
        st.metric("JSON файлы", len(json_files))
    with col3:
        st.metric("Текстовые файлы", len(text_files))
    with col4:
        st.metric("Другие", len(other_files))

    st.divider()

    # Поиск и фильтр
    search = st.text_input("Поиск по имени файлу", key="artifact_search")

    # Отображаем файлы
    for artifact in artifacts:
        if artifact["type"] == "directory":
            continue

        name = artifact["name"]
        if search and search.lower() not in name.lower():
            continue

        file_type = artifact.get("file_type", "other")
        size_kb = round(artifact.get("size", 0) / 1024, 1) if artifact.get("size") else 0

        with st.expander(f"{name} ({size_kb} KB) — {file_type}", expanded=False):
            col1, col2 = st.columns([3, 1])

            with col1:
                st.caption(f"Путь: {artifact.get('rel_path', '')}")
                st.caption(f"Тип: {file_type}")

            with col2:
                if st.button("Просмотреть", key=f"view_{artifact['rel_path']}"):
                    st.session_state[f"viewing_{artifact['rel_path']}"] = True

            # Показываем содержимое если запрошено
            if st.session_state.get(f"viewing_{artifact['rel_path']}"):
                _display_file_content(artifact, job_id)

                if st.button("Закрыть", key=f"close_{artifact['rel_path']}"):
                    st.session_state[f"viewing_{artifact['rel_path']}"] = False
                    st.rerun()


def _render_stage_artifacts(job_id: str):
    """Отображает артефакты по этапам pipeline."""
    from services.project_service import PIPELINE_STAGES

    for stage_info in PIPELINE_STAGES:
        stage_id = stage_info["id"]
        stage_name = stage_info["name"]

        artifacts = get_stage_artifacts(job_id, stage_id)

        with st.expander(f"Этап {stage_id}: {stage_name} ({len(artifacts)} файлов)", expanded=False):
            if not artifacts:
                st.caption("Артефакты не найдены")
                continue

            for artifact in artifacts:
                if artifact["type"] == "directory":
                    continue

                name = artifact["name"]
                file_type = artifact.get("file_type", "other")
                size_kb = round(artifact.get("size", 0) / 1024, 1) if artifact.get("size") else 0

                col1, col2, col3 = st.columns([4, 2, 2])
                with col1:
                    st.write(f"📄 {name} ({size_kb} KB)")
                with col2:
                    st.caption(file_type)
                with col3:
                    if st.button("Просмотреть", key=f"view_stage_{stage_id}_{name}"):
                        st.session_state[f"viewing_stage_{stage_id}_{name}"] = True

                if st.session_state.get(f"viewing_stage_{stage_id}_{name}"):
                    _display_file_content(artifact, job_id)
                    if st.button("Закрыть", key=f"close_stage_{stage_id}_{name}"):
                        st.session_state[f"viewing_stage_{stage_id}_{name}"] = False
                        st.rerun()


def _render_final_artifacts(job_id: str):
    """Отображает итоговые артефакты (папка final)."""
    artifacts = get_final_artifacts(job_id)

    if not artifacts:
        st.info("Итоговые артефакты не найдены. Завершите pipeline, чтобы получить equipment_approved.json")
        return

    for artifact in artifacts:
        if artifact["type"] == "directory":
            continue

        name = artifact["name"]
        file_type = artifact.get("file_type", "other")
        size_kb = round(artifact.get("size", 0) / 1024, 1) if artifact.get("size") else 0

        with st.expander(f"📄 {name} ({size_kb} KB)", expanded=False):
            _display_file_content(artifact, job_id)


def _display_file_content(artifact: dict, job_id: str):
    """Отображает содержимое файла в зависимости от типа."""
    file_path = artifact["path"]
    file_type = artifact.get("file_type", "other")

    if file_type == "image":
        image_path = get_image_path(file_path)
        if image_path:
            st.image(image_path, caption=artifact["name"], use_column_width=True)
        else:
            st.error("Не удалось загрузить изображение")

    elif file_type == "json":
        data = read_json_file(file_path)
        if data is not None:
            st.json(data, expanded=False)
        else:
            st.error("Не удалось прочитать JSON-файл")

    elif file_type == "text":
        content = read_text_file(file_path)
        if content is not None:
            st.text_area("Содержимое", value=content, height=300, disabled=True)
        else:
            st.error("Не удалось прочитать файл")

    else:
        st.info(f"Предпросмотр для типа {file_type} не поддерживается")
        if st.button("Открыть как текст", key=f"open_text_{artifact['rel_path']}"):
            content = read_text_file(file_path)
            if content is not None:
                st.text_area("Содержимое", value=content, height=300, disabled=True)
            else:
                st.error("Не удалось прочитать файл")