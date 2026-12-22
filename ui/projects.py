"""Интерфейс управления задачами: список, создание, загрузка PDF."""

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
    get_groups,
    get_group_names,
    get_group_systems,
    get_system_catalog,
    add_group,
    delete_group,
    add_system_to_group,
    remove_system_from_group,
)
from services.pipeline_service import get_pipeline_status, get_logs


def render_task_list():
    """Отображает список созданных задач с датой создания."""
    projects = list_projects()

    if not projects:
        st.info("Нет созданных задач")
        return

    selected_job_id = st.session_state.get("selected_job_id")

    for proj in projects:
        job_id = proj["job_id"]
        is_selected = selected_job_id == job_id

        # Статус и иконка
        status = proj["status"]
        running = proj.get("pipeline_running", False)
        if running:
            status_icon = "🔄"
            status_text = "Выполняется"
        elif status == "Завершён":
            status_icon = "✅"
            status_text = status
        elif status == "Ошибка":
            status_icon = "❌"
            status_text = status
        else:
            status_icon = "⚪"
            status_text = status

        # Дата создания (без микросекунд)
        created_at = proj["created_at"][:16].replace("T", " ")

        col1, col2 = st.columns([5, 1])

        # Кнопка задачи: клик выбирает/снимает выбор (toggle)
        btn_label = f"{'✅ ' if is_selected else ''}{proj['task_name']} ({job_id[:8]}...)"
        with col1:
            if st.button(
                btn_label,
                key=f"select_{job_id}",
                use_container_width=True,
            ):
                if is_selected:
                    st.session_state["selected_job_id"] = None
                else:
                    st.session_state["selected_job_id"] = job_id
                st.rerun()

        with col2:
            if st.button("🗑️", key=f"delete_{job_id}", help="Удалить задачу"):
                st.session_state["confirm_delete_job"] = job_id

        # Серый контейнер с настройками (только для выбранной задачи)
        if is_selected:
            project = load_project(job_id)
            if project:
                created_at_full = project["created_at"][:16].replace("T", " ")
                systems = project.get("selected_systems", [])
                settings_html = f"""
                <div style="background-color: #f0f2f6; padding: 1rem; border-radius: 0.5rem; margin-top: 0.5rem; margin-bottom: 1rem;">
                    <strong>Название задачи:</strong> {project.get('task_name', project['pdf_name'])}<br>
                    <strong>Подразделение:</strong> {project.get('subdivision_name', '—')}<br>
                    <strong>Группа оборудования:</strong> {project.get('group_name', '—')}<br>
                    <strong>Системы:</strong> {', '.join(systems) if systems else '—'}<br>
                    <strong>Статус:</strong> {project['status']}<br>
                    <strong>Создано:</strong> {created_at_full}
                </div>
                """
                st.markdown(settings_html, unsafe_allow_html=True)

    # Подтверждение удаления
    if st.session_state.get("confirm_delete_job"):
        job_id = st.session_state["confirm_delete_job"]
        proj = load_project(job_id)
        if proj:
            st.warning(f"Удалить задачу '{proj.get('task_name', proj['pdf_name'])}'?")
            col1, col2 = st.columns(2)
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


def render_task_creation_form():
    """Отображает форму создания новой задачи."""
    st.subheader("Создать задачу")

    # Загрузка PDF
    uploaded_file = st.file_uploader(
        "Загрузить PDF-файл",
        type=["pdf"],
        help="Выберите сканированный PDF со спецификацией оборудования",
        key="task_pdf_uploader",
    )

    # Имя задачи (по умолчанию имя файла)
    default_name = uploaded_file.name if uploaded_file else ""
    task_name = st.text_input(
        "Название задачи",
        value=default_name,
        help="По умолчанию используется имя загруженного файла",
        key="task_name_input",
    )

    # Название подразделения
    subdivision_name = st.text_input(
        "Название подразделения",
        value="",
        help="Пример: Нивы Петровой 6/1 (ЮгТаун) (УК)",
        key="subdivision_name_input",
    )

    # Группа оборудования — выпадающий список с добавлением/удалением
    group_names = get_group_names()
    if not group_names:
        group_names = ["ИТП"]
        add_group("ИТП", ["Отопление", "Узлы учета тепловой энергии и контрольно-измерительные приборы", "ГВС"])

    # Выбор группы через выпадающий список
    selected_group = st.selectbox(
        "Группа оборудования",
        options=group_names,
        index=0,
        key="group_select",
    )

    # Строка управления группами справа от списка
    col_gadd, col_gdel = st.columns([3, 1])
    with col_gadd:
        new_group_name = st.text_input(
            "Новая группа",
            key="new_group_name_input",
            placeholder="Введите название группы",
            label_visibility="collapsed",
        )
    with col_gdel:
        if st.button("+ Добавить группу", key="add_group_btn", use_container_width=True):
            if new_group_name and new_group_name.strip():
                if add_group(new_group_name.strip()):
                    st.rerun()
                else:
                    st.error("Группа с таким названием уже существует")
            else:
                st.error("Введите название группы")

    # Удаление выбранной группы
    col_gdel2, _ = st.columns([3, 1])
    with col_gdel2:
        if st.button("🗑️ Удалить группу", key="del_group_btn", use_container_width=True):
            if len(group_names) > 1:
                if delete_group(selected_group):
                    remaining = [g for g in group_names if g != selected_group]
                    st.session_state["group_select"] = remaining[0] if remaining else None
                    st.rerun()
            else:
                st.error("Нельзя удалить последнюю группу")

    # Пояснение под группой
    st.caption("Выберите тип объекта, для которого извлекается оборудование.")
    st.divider()

    # Системы - чекбоксы (только выбранные системы отображаются)
    group_systems_all = get_group_systems(selected_group)
    if not group_systems_all:
        group_systems_all = []

    st.write("**Системы, которые необходимо сформировать**")

    # Инициализация выбранных систем в session_state
    systems_key = f"selected_systems_{selected_group}"
    if systems_key not in st.session_state:
        st.session_state[systems_key] = list(group_systems_all)

    # Если сменили группу, сбрасываем выбор систем на стандартные для новой группы
    if st.session_state.get("_last_selected_group") != selected_group:
        st.session_state[systems_key] = list(group_systems_all)
        st.session_state["_last_selected_group"] = selected_group

    # Отображаем только системы, которые ещё не убраны через ✕
    selected_systems = []
    for system in st.session_state[systems_key]:
        col_cb, col_remove = st.columns([5, 1])
        with col_cb:
            checked = st.checkbox(
                system,
                value=True,
                key=f"system_cb_{system}_{selected_group}",
            )
            if checked:
                selected_systems.append(system)
        with col_remove:
            if st.button("✕", key=f"remove_sys_{system}_{selected_group}", help=f"Убрать '{system}'"):
                st.session_state[systems_key].remove(system)
                st.rerun()

    # Показываем количество выбранных систем
    st.caption(f"Выбрано систем: {len(selected_systems)}")
    st.caption("Для выбранной группы уже предложен стандартный состав систем. Можно изменить его.")

    # Добавление новой системы из справочника или возвращённой через ✕
    system_catalog = get_system_catalog()
    available_for_add = [s for s in system_catalog if s not in st.session_state[systems_key]]

    if available_for_add:
        col_add1, col_add2 = st.columns([3, 1])
        with col_add1:
            new_system = st.selectbox(
                "+ Добавить систему",
                options=available_for_add,
                key="add_system_select",
                label_visibility="collapsed",
            )
        with col_add2:
            if st.button("Добавить", key="add_system_btn", use_container_width=True):
                st.session_state[systems_key].append(new_system)
                add_system_to_group(selected_group, new_system)
                st.rerun()
    else:
        st.info("Все системы из справочника уже добавлены")

    # Кнопка создания задачи
    if st.button("Создать задачу", type="primary", key="create_task_btn", use_container_width=True):
        if not uploaded_file:
            st.error("Пожалуйста, загрузите PDF-файл")
            return

        # Сохраняем загруженный файл во временное место
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
            tmp.write(uploaded_file.read())
            tmp_path = Path(tmp.name)

        try:
            job_id = create_job(
                tmp_path,
                uploaded_file.name,
                task_name=task_name or uploaded_file.name,
                subdivision_name=subdivision_name,
                group_name=selected_group,
                selected_systems=selected_systems,
            )
            st.success(f"Задача создана: {job_id[:8]}...")
            st.session_state["selected_job_id"] = job_id
            st.rerun()
        except Exception as e:
            st.error(f"Ошибка создания задачи: {e}")
        finally:
            tmp_path.unlink(missing_ok=True)


def render_task_settings_panel(job_id: str):
    """Отображает компактную панель настроек выбранной задачи."""
    project = load_project(job_id)
    if not project:
        st.error("Задача не найдена")
        return

    st.subheader("Настройки задачи")
    st.caption(f"ID: {project['job_id'][:8]}...")

    # Название задачи
    st.text_input(
        "Название задачи",
        value=project.get("task_name", project["pdf_name"]),
        disabled=True,
        key="settings_task_name",
    )

    # Подразделение
    st.text_input(
        "Название подразделения",
        value=project.get("subdivision_name", ""),
        disabled=True,
        key="settings_subdivision",
    )

    # Группа оборудования
    st.text_input(
        "Группа оборудования",
        value=project.get("group_name", "—"),
        disabled=True,
        key="settings_group",
    )

    # Системы
    st.write("**Системы:**")
    systems = project.get("selected_systems", [])
    if systems:
        for system in systems:
            st.checkbox(system, value=True, disabled=True, key=f"settings_sys_{system}")
    else:
        st.caption("Системы не выбраны")

    # Статус
    status = project["status"]
    if project.get("pipeline_running"):
        status = "🔄 Выполняется"
    st.caption(f"Статус: {status}")