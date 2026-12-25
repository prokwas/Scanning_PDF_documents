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
    add_system_to_catalog,
    remove_system_from_group,
    remove_system_from_catalog,
)
from services.pipeline_service import get_pipeline_status, get_logs


_TASK_DETAILS_CSS = """
<style>
/* Серый блок с параметрами выбранной задачи: ширина = ширина кнопки названия */
[class*="st-key-task_details_"] {
    background-color: #f0f2f6;
    border-radius: 0.5rem;
    /* Верхние/боковые отступы 0.75rem, нижний увеличен (после «Создано» нужен воздух) */
    padding: 0.75rem 0.75rem 1.25rem 0.75rem;
    margin-top: 0.25rem;
    width: 100%;
    box-sizing: border-box;
}
/* Одинаковые промежутки между строками и без лишних отступов у первой/последней */
[class*="st-key-task_details_"] [data-testid="stVerticalBlock"] {
    gap: 0.4rem;
}
[class*="st-key-task_details_"] [data-testid="stMarkdownContainer"] p {
    font-size: 0.85rem;
    margin: 0;
}
/* Убираем внешние margin'ы первого/последнего элемента, чтобы отступы были симметричны */
[class*="st-key-task_details_"] [data-testid="stElementContainer"]:first-child {
    margin-top: 0;
}
[class*="st-key-task_details_"] [data-testid="stElementContainer"]:last-child {
    margin-bottom: 0;
}
</style>
"""


def _inject_task_details_css():
    """Внедряет стили серого блока с параметрами задачи."""
    st.markdown(_TASK_DETAILS_CSS, unsafe_allow_html=True)


def render_task_list():
    """Отображает список созданных задач с датой создания."""
    st.subheader("Сохранённые задачи")
    _inject_task_details_css()

    projects = list_projects()
    st.caption(f"Найдено задач: {len(projects)}")

    if not projects:
        st.info("Нет созданных задач")
        return

    selected_job_id = st.session_state.get("selected_job_id")
    confirm_delete_job = st.session_state.get("confirm_delete_job")

    # Плейсхолдеры под серый блок параметров: заполняются во втором проходе,
    # чтобы за один прогон скрипта рендерился ровно один блок
    # (без «двух блоков» при переключении между задачами).
    details_placeholders = {}

    for proj in projects:
        job_id = proj["job_id"]
        is_selected = selected_job_id == job_id

        # Кнопка задачи: клик выбирает/снимает выбор (toggle)
        btn_label = f"{'✅ ' if is_selected else ''}{proj['task_name']} ({job_id[:8]}...)"

        with st.container(key=f"task_item_{job_id}"):
            col_name, col_del = st.columns([5, 1])

            with col_name:
                clicked = st.button(
                    btn_label,
                    key=f"select_{job_id}",
                    use_container_width=True,
                )
                if clicked:
                    st.session_state["selected_job_id"] = (
                        None if is_selected else job_id
                    )
                    st.rerun()

                # Место под серый блок параметров (заполняется после цикла)
                details_placeholders[job_id] = st.empty()

                # Подтверждение удаления — внутри той же колонки (ширина как у кнопки)
                if confirm_delete_job == job_id:
                    project_for_del = load_project(job_id)
                    if project_for_del:
                        st.warning(
                            f"Удалить задачу "
                            f"'{project_for_del.get('task_name', project_for_del['pdf_name'])}'?"
                        )
                        col_yes, col_no = st.columns(2)
                        with col_yes:
                            if st.button(
                                "Да",
                                key=f"confirm_yes_{job_id}",
                                use_container_width=True,
                            ):
                                delete_project(job_id)
                                if st.session_state.get("selected_job_id") == job_id:
                                    st.session_state["selected_job_id"] = None
                                st.session_state["confirm_delete_job"] = None
                                st.rerun()
                        with col_no:
                            if st.button(
                                "Нет",
                                key=f"confirm_no_{job_id}",
                                use_container_width=True,
                            ):
                                st.session_state["confirm_delete_job"] = None
                                st.rerun()

            with col_del:
                if st.button(
                    "🗑️",
                    key=f"delete_{job_id}",
                    use_container_width=True,
                    help="Удалить задачу",
                ):
                    st.session_state["confirm_delete_job"] = job_id
                    st.rerun()

    # Второй проход: серый блок параметров только для выбранной задачи.
    # Размещается в её плейсхолдере внутри col_name → ширина как у кнопки названия.
    placeholder = (
        details_placeholders.get(selected_job_id) if selected_job_id else None
    )
    if placeholder is not None:
        project = load_project(selected_job_id)
        if project:
            status = project.get("status", "Ожидает")
            if project.get("pipeline_running"):
                status_icon, status_text = "🔄", "Выполняется"
            elif status == "Завершён":
                status_icon, status_text = "✅", status
            elif status == "Ошибка":
                status_icon, status_text = "❌", status
            else:
                status_icon, status_text = "⚪", status

            created_at_full = project["created_at"][:16].replace("T", " ")
            systems = project.get("selected_systems", [])
            with placeholder.container():
                with st.container(key=f"task_details_{selected_job_id}"):
                    st.markdown(
                        f"**Название задачи:** "
                        f"{project.get('task_name', project['pdf_name'])}"
                    )
                    st.markdown(
                        f"**Подразделение:** {project.get('subdivision_name', '—')}"
                    )
                    st.markdown(
                        f"**Группа оборудования:** {project.get('group_name', '—')}"
                    )
                    st.markdown(
                        f"**Системы:** {', '.join(systems) if systems else '—'}"
                    )
                    st.markdown(f"**Статус:** {status_icon} {status_text}")
                    st.markdown(f"**Создано:** {created_at_full}")


def _normalize_group_name(name: str) -> str:
    """Нормализует название группы для сравнения (без регистра и пробелов по краям)."""
    return (name or "").strip().casefold()


def _ensure_groups_initialized() -> list:
    """Гарантирует наличие групп в конфигурации и корректность выбранного значения."""
    group_names = get_group_names()
    if not group_names:
        add_group(
            "ИТП",
            ["Отопление", "Узлы учета тепловой энергии и контрольно-измерительные приборы", "ГВС"],
        )
        group_names = get_group_names()

    # По умолчанию группа оборудования не выбрана («Не выбрана ▾»)
    if "selected_group_name" not in st.session_state:
        st.session_state["selected_group_name"] = None

    selected = st.session_state.get("selected_group_name")
    if selected is not None and selected not in group_names:
        st.session_state["selected_group_name"] = None

    return group_names


_GROUP_LABEL_CSS = """
<style>
/* Подписи «Группа оборудования» и «Системы» — чёрным цветом */
.st-key-group_selector_label [data-testid="stCaptionContainer"],
.st-key-group_selector_label [data-testid="stCaptionContainer"] p,
.st-key-group_selector_label [data-testid="stMarkdownContainer"] p,
.st-key-systems_selector_label [data-testid="stCaptionContainer"],
.st-key-systems_selector_label [data-testid="stCaptionContainer"] p,
.st-key-systems_selector_label [data-testid="stMarkdownContainer"] p {
    color: #000 !important;
    opacity: 1 !important;
}
/* Вертикальный список выбранных систем под кнопкой «Выбрать системы» */
.st-key-selected_systems_list ul {
    margin: 0.15rem 0 0 0;
    padding-left: 1.1rem;
}
.st-key-selected_systems_list li {
    font-size: 0.85rem;
    line-height: 1.35;
    margin: 0;
}
.st-key-selected_systems_list [data-testid="stCaptionContainer"] {
    margin-top: 0.15rem;
}
</style>
"""


_GROUP_POPOVER_CSS = """
<style>
/* Кнопка-триггер поповера: серый вид как у поля ввода */
.st-key-group_selector button[data-testid="stPopoverButton"] {
    background-color: var(--secondary-background-color, #f0f2f6);
    border: 1px solid rgba(49, 51, 63, 0.2);
    color: inherit;
    justify-content: flex-start;
    font-weight: 400;
}
.st-key-group_selector button[data-testid="stPopoverButton"]:hover,
.st-key-group_selector button[data-testid="stPopoverButton"]:focus {
    background-color: var(--secondary-background-color, #f0f2f6);
    border-color: rgba(49, 51, 63, 0.35);
    color: inherit;
}
.st-key-group_selector button[data-testid="stPopoverButton"] p {
    font-size: 0.875rem;
}
/* Список групп: максимально широкая область, компактные строки */
.st-key-groups_list {
    width: 100%;
}
.st-key-groups_list [data-testid="stVerticalBlock"] {
    gap: 0.1rem;
}
.st-key-groups_list [data-testid="stHorizontalBlock"] {
    gap: 0.15rem;
    align-items: center;
}
.st-key-groups_list button {
    min-height: 1.7rem;
    padding: 0.1rem 0.4rem;
    font-size: 0.85rem;
    line-height: 1.1;
}
/* Разделитель: уменьшенный отступ от списка, без вертикальных полей */
.st-key-groups_divider {
    margin-top: -0.5rem;
    margin-bottom: -0.25rem;
}
.st-key-groups_divider [data-testid="stDivider"],
.st-key-groups_divider hr {
    margin: 0.1rem 0;
}
/* Радио-кнопки выбора группы: компактные строки */
.st-key-groups_list [data-testid="stRadio"] {
    margin: 0;
}
.st-key-groups_list [data-testid="stRadio"] > div {
    gap: 0;
}
.st-key-groups_list [data-testid="stRadio"] label {
    min-height: 1.7rem;
    padding: 0 0.2rem;
    margin: 0;
    font-size: 0.85rem;
    line-height: 1.1;
}
.st-key-groups_list [data-testid="stRadio"] label p {
    font-size: 0.85rem;
    line-height: 1.1;
}
/* Строка добавления новой группы */
.st-key-groups_add_row [data-testid="stHorizontalBlock"] {
    gap: 0.2rem;
    align-items: center;
}
.st-key-groups_add_row button {
    min-height: 1.7rem;
    padding: 0.1rem 0.4rem;
    font-size: 0.85rem;
}
.st-key-groups_add_row [data-baseweb="input"] input {
    padding-top: 0.2rem;
    padding-bottom: 0.2rem;
}
</style>
"""


def _inject_group_popover_css():
    """Внедряет компактные стили для поповера выбора группы оборудования."""
    st.markdown(_GROUP_POPOVER_CSS, unsafe_allow_html=True)


def _inject_group_label_css():
    """Внедряет стиль подписей «Группа оборудования» / «Системы»."""
    st.markdown(_GROUP_LABEL_CSS, unsafe_allow_html=True)


def _on_group_radio_change(group_name: str, popover_version: int) -> None:
    """Обработчик выбора группы радиокнопкой.

    Запоминает выбранную группу и увеличивает версию popover,
    чтобы он пересоздался закрытым (авто-закрытие после выбора).
    """
    st.session_state["selected_group_name"] = group_name
    st.session_state["group_popover_version"] = popover_version + 1


def render_group_selector():
    """Компактный dropdown выбора группы оборудования на базе st.popover."""
    group_names = _ensure_groups_initialized()
    selected_group = st.session_state.get("selected_group_name")

    # Стили подписи внедряются на верхнем уровне (а не внутри popover),
    # чтобы подпись «Группа оборудования» гарантированно была чёрной.
    _inject_group_label_css()

    with st.container(key="group_selector_label"):
        st.caption("Группа оборудования")
    label = f"{selected_group} ▾" if selected_group else "Не выбрана ▾"

    # Версия виджета popover: меняется при выборе/добавлении группы,
    # чтобы popover пересоздавался закрытым (авто-закрытие после выбора).
    popover_version = st.session_state.get("group_popover_version", 0)

    with st.container(key="group_selector"):
        with st.popover(
            label,
            use_container_width=True,
            key=f"group_popover_{popover_version}",
        ):
            _inject_group_popover_css()

            if group_names:
                height = min(340, 44 * len(group_names) + 8)
                with st.container(height=height, border=False, key="groups_list"):
                    for name in group_names:
                        col_name, col_del = st.columns([5, 1])
                        with col_name:
                            # Radio Button (единственный выбор) без «✓» в названии
                            st.radio(
                                name,
                                options=[name],
                                index=0 if name == selected_group else None,
                                key=f"grp_radio_{name}_{popover_version}",
                                label_visibility="collapsed",
                                on_change=_on_group_radio_change,
                                args=(name, popover_version),
                            )
                        with col_del:
                            if st.button(
                                "✕",
                                key=f"grp_del_{name}",
                                help=f"Удалить '{name}'",
                            ):
                                if delete_group(name):
                                    if name == selected_group:
                                        remaining = [g for g in group_names if g != name]
                                        st.session_state["selected_group_name"] = (
                                            remaining[0] if remaining else None
                                        )
                                    st.rerun()
                                else:
                                    st.error("Не удалось удалить группу")
            else:
                st.caption("Нет групп. Добавьте первую.")

            with st.container(key="groups_divider"):
                st.divider()

            with st.container(key="groups_add_row"):
                col_input, col_add = st.columns([4, 1])
                with col_input:
                    new_group_name = st.text_input(
                        "Новая группа",
                        key="new_group_name_input",
                        placeholder="Новая группа",
                        label_visibility="collapsed",
                    )
                with col_add:
                    if st.button(
                        "+",
                        key="add_group_btn",
                        use_container_width=True,
                        help="Добавить группу",
                    ):
                        cleaned = (new_group_name or "").strip()
                        if not cleaned:
                            st.error("Введите название группы")
                        elif any(
                            _normalize_group_name(cleaned)
                            == _normalize_group_name(g)
                            for g in group_names
                        ):
                            st.error("Такая группа уже существует")
                        elif add_group(cleaned):
                            st.session_state["selected_group_name"] = cleaned
                            st.session_state["group_popover_version"] = (
                                popover_version + 1
                            )
                            st.rerun()
                        else:
                            st.error("Не удалось добавить группу")

    return st.session_state.get("selected_group_name")


def _systems_list_key(group_name: str) -> str:
    """Ключ session_state со списком выбранных систем для группы."""
    return f"selected_systems::{group_name}"


def _system_cb_prefix(group_name: str) -> str:
    """Префикс ключей чекбоксов систем для группы."""
    return f"sys_cb::{group_name}::"


def _system_cb_key(group_name: str, system_name: str) -> str:
    """Ключ чекбокса конкретной системы в группе."""
    return f"{_system_cb_prefix(group_name)}{system_name}"


def _on_system_toggle(group_name: str, system_name: str) -> None:
    """Синхронизирует состав выбранных систем с состоянием чекбокса.

    Снятие галочки исключает систему только из текущей группы,
    справочник при этом не меняется.
    """
    list_key = _systems_list_key(group_name)
    cb_key = _system_cb_key(group_name, system_name)
    checked = bool(st.session_state.get(cb_key))
    systems = list(st.session_state.get(list_key, []))
    norm = {_normalize_group_name(s) for s in systems}

    if checked:
        if _normalize_group_name(system_name) not in norm:
            systems.append(system_name)
    else:
        systems = [
            s
            for s in systems
            if _normalize_group_name(s) != _normalize_group_name(system_name)
        ]

    st.session_state[list_key] = systems


def render_task_creation_form():
    """Отображает форму создания новой задачи."""
    st.subheader("Создание задачи")
    st.caption("Загрузите PDF и укажите параметры")

    # Загрузка PDF
    uploaded_file = st.file_uploader(
        "Загрузить PDF-файл",
        type=["pdf"],
        help="Выберите сканированный PDF со спецификацией оборудования",
        key="task_pdf_uploader",
    )

    # Имя задачи: по умолчанию подставляется имя загруженного PDF.
    # Значение не перетирается, если пользователь ввёл своё название вручную.
    pdf_name = uploaded_file.name if uploaded_file else ""
    if "task_name_input" not in st.session_state:
        st.session_state["task_name_input"] = pdf_name
        st.session_state["_task_name_autofill"] = pdf_name
    else:
        prev_autofill = st.session_state.get("_task_name_autofill", "")
        current_name = st.session_state.get("task_name_input", "")
        if pdf_name and pdf_name != prev_autofill:
            # Файл сменился: обновляем название, только если оно пустое
            # или совпадает с прежним авто-значением
            if not current_name.strip() or current_name == prev_autofill:
                st.session_state["task_name_input"] = pdf_name
            st.session_state["_task_name_autofill"] = pdf_name

    task_name = st.text_input(
        "Название задачи",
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

    # Группа оборудования — компактный dropdown на базе st.popover
    selected_group = render_group_selector() or ""

    # Системы — компактный dropdown на базе st.popover
    group_systems_all = get_group_systems(selected_group) if selected_group else []
    selected_systems = []

    if not selected_group:
        st.info("Выберите или добавьте «Группу оборудования», чтобы настроить системы.")
    else:
        systems_key = _systems_list_key(selected_group)
        if systems_key not in st.session_state:
            st.session_state[systems_key] = list(group_systems_all)

        # Если сменили группу — берём стандартный состав систем новой группы
        group_changed = st.session_state.get("_last_selected_group") != selected_group
        if group_changed:
            st.session_state[systems_key] = list(group_systems_all)
            st.session_state["_last_selected_group"] = selected_group

        # Строки списка: весь справочник (+ системы группы, которых в нём нет)
        display_systems = list(get_system_catalog())
        display_normalized = {_normalize_group_name(s) for s in display_systems}
        for system in st.session_state[systems_key]:
            norm = _normalize_group_name(system)
            if norm not in display_normalized:
                display_systems.append(system)
                display_normalized.add(norm)

        # Прунинг: выбранными могут быть только существующие системы
        st.session_state[systems_key] = [
            s
            for s in st.session_state[systems_key]
            if _normalize_group_name(s) in display_normalized
        ]

        # Актуальный состав выбранных систем (count для кнопки-триггера)
        selected_systems = list(st.session_state[systems_key])
        selected_normalized = {
            _normalize_group_name(s) for s in selected_systems
        }

        # Состояние чекбоксов: до рендера виджетов, чтобы не конфликтовать
        # с value/key и не получать ошибок Streamlit при обновлении списка
        for system in display_systems:
            cb_key = _system_cb_key(selected_group, system)
            if group_changed or cb_key not in st.session_state:
                st.session_state[cb_key] = (
                    _normalize_group_name(system) in selected_normalized
                )

        input_version = st.session_state.get("systems_input_version", 0)

        with st.container(key="systems_selector_label"):
            st.caption("Системы")

        with st.container(key="systems_selector"):
            with st.popover(
                f"Выбрать системы ({len(selected_systems)})",
                use_container_width=True,
                key=f"systems_popover_{selected_group}",
            ):
                if display_systems:
                    height = min(340, 44 * len(display_systems) + 8)
                    with st.container(
                        height=height, border=False, key="systems_list"
                    ):
                        for system in display_systems:
                            cb_key = _system_cb_key(selected_group, system)
                            col_cb, col_del = st.columns([6, 1])
                            with col_cb:
                                st.checkbox(
                                    system,
                                    key=cb_key,
                                    on_change=_on_system_toggle,
                                    args=(selected_group, system),
                                )
                            with col_del:
                                if st.button(
                                    "✕",
                                    key=f"sys_del_{system}_{selected_group}",
                                    help=f"Удалить '{system}' из справочника",
                                ):
                                    if remove_system_from_catalog(system):
                                        target_norm = _normalize_group_name(system)
                                        # Убираем систему из состава всех групп
                                        for group_name in get_group_names():
                                            gkey = _systems_list_key(group_name)
                                            if gkey in st.session_state:
                                                st.session_state[gkey] = [
                                                    s
                                                    for s in st.session_state[gkey]
                                                    if _normalize_group_name(s)
                                                    != target_norm
                                                ]
                                        st.rerun()
                                    else:
                                        st.error("Не удалось удалить систему")
                else:
                    st.caption("Справочник пуст. Добавьте первую систему.")

                with st.container(key="systems_add_row"):
                    st.divider()
                    col_input, col_plus = st.columns([4, 1])
                    with col_input:
                        new_system = st.text_input(
                            "Новая система",
                            key=f"new_system_input_{selected_group}_{input_version}",
                            placeholder="Новая система",
                            label_visibility="collapsed",
                        )
                    with col_plus:
                        if st.button(
                            "+",
                            key=f"add_sys_btn_{selected_group}",
                            use_container_width=True,
                            help="Добавить систему",
                        ):
                            cleaned = (new_system or "").strip()
                            if not cleaned:
                                st.warning("Введите название системы")
                            elif any(
                                _normalize_group_name(cleaned)
                                == _normalize_group_name(s)
                                for s in display_systems
                            ):
                                st.warning("Такая система уже есть в справочнике")
                            else:
                                add_system_to_catalog(cleaned)
                                add_system_to_group(selected_group, cleaned)
                                updated = list(st.session_state[systems_key])
                                updated.append(cleaned)
                                st.session_state[systems_key] = updated
                                # Новая система сразу отмечена и попадает в состав
                                st.session_state[
                                    _system_cb_key(selected_group, cleaned)
                                ] = True
                                st.session_state["systems_input_version"] = (
                                    input_version + 1
                                )
                                st.rerun()

        # Компактный вертикальный список только отмеченных систем
        with st.container(key="selected_systems_list"):
            if selected_systems:
                for system in selected_systems:
                    st.markdown(f"- {system}")
            else:
                st.caption("Системы не выбраны")

    # Проверка полноты параметров перед созданием задачи
    missing_params = []
    if not uploaded_file:
        missing_params.append("PDF-файл — загрузите файл")
    if not (task_name or "").strip():
        missing_params.append("Название задачи — укажите название")
    if not (subdivision_name or "").strip():
        missing_params.append("Название подразделения — укажите подразделение")
    if not selected_group:
        missing_params.append("Группа оборудования — выберите группу")
    elif not selected_systems:
        missing_params.append("Системы — выберите хотя бы одну систему")

    can_create = not missing_params

    if missing_params:
        st.caption(
            "Для создания задачи не хватает: " + "; ".join(missing_params)
        )

    # Кнопка создания задачи (недоступна, пока не заполнены все параметры)
    if st.button(
        "Создать задачу",
        type="primary",
        key="create_task_btn",
        use_container_width=True,
        disabled=not can_create,
    ):
        # Страховка: повторная проверка в обработчике
        if not uploaded_file:
            st.error("Пожалуйста, загрузите PDF-файл")
            return

        if not (task_name or "").strip():
            st.error("Укажите название задачи")
            return

        if not (subdivision_name or "").strip():
            st.error("Укажите название подразделения")
            return

        if not selected_group:
            st.error("Выберите группу оборудования")
            return

        if not selected_systems:
            st.error("Выберите хотя бы одну систему")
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