"""Интерфейс управления этапами pipeline: отображение статусов и кнопки запуска."""

import streamlit as st
from services.project_service import (
    get_all_stages,
    PIPELINE_STAGES,
    STAGE_STATUSES,
)
from services.pipeline_service import (
    run_single_stage,
    run_full_pipeline,
    pause_pipeline,
    resume_pipeline,
    stop_pipeline,
    get_pipeline_status,
    get_logs,
)


def render_pipeline_stages(job_id: str):
    """Отображает все 7 этапов pipeline с текущим статусом."""
    st.subheader("Этапы обработки")

    stages = get_all_stages(job_id)
    pipeline_status = get_pipeline_status(job_id)
    running = pipeline_status.get("running", False)

    for stage in stages:
        stage_id = stage["id"]
        status = stage["status"]

        # Цветной индикатор статуса
        status_color = {
            "Ожидает": "⚪",
            "Выполняется": "🔄",
            "Завершён": "✅",
            "Ошибка": "❌",
            "Приостановлен": "⏸️",
            "Пропущен": "⏭️",
        }.get(status, "⚪")

        with st.container():
            col1, col2, col3, col4, col5, col6 = st.columns([3, 2, 2, 2, 1.5, 1.5])

            with col1:
                st.write(f"**{stage_id}. {stage['name']}** {status_color}")
                st.caption(f"Статус: {status}")

            with col2:
                if stage.get("started_at"):
                    st.caption(f"Начато: {stage['started_at'][:16]}")
                if stage.get("finished_at"):
                    st.caption(f"Завершено: {stage['finished_at'][:16]}")

            with col3:
                if stage.get("duration_seconds") is not None:
                    st.caption(f"Длительность: {stage['duration_seconds']} сек")

            with col4:
                # Показываем ошибку только когда статус этапа — "Ошибка",
                # чтобы старая метка не оставалась после успешного завершения.
                if status == "Ошибка" and stage.get("error"):
                    st.error(f"Ошибка: {stage['error'][:50]}..." if len(stage['error']) > 50 else f"Ошибка: {stage['error']}")

            with col5:
                # Кнопка запуска этапа
                can_run = True
                if stage_id > 1:
                    # Проверяем, что предыдущий этап завершён
                    prev_stages = [s for s in stages if s["id"] < stage_id]
                    for prev in prev_stages:
                        if prev["status"] != "Завершён":
                            can_run = False
                            break

                if st.button(
                    "Запустить",
                    key=f"run_stage_{stage_id}",
                    disabled=running or not can_run,
                    use_container_width=True,
                ):
                    result = run_single_stage(job_id, stage_id)
                    if result["success"]:
                        st.success(f"Этап {stage_id} завершён")
                    else:
                        st.error(f"Ошибка: {result.get('error', 'Неизвестная ошибка')}")
                    st.rerun()

            with col6:
                # Кнопка остановки этапа — активна только когда этап выполняется
                is_running_stage = status == "Выполняется"
                if st.button(
                    "Остановить",
                    key=f"stop_stage_{stage_id}",
                    disabled=not is_running_stage,
                    use_container_width=True,
                ):
                    stop_pipeline(job_id)
                    st.info(f"Остановка этапа {stage_id} запрошена. Созданные файлы сохранены.")
                    st.rerun()

            st.divider()


def render_pipeline_controls(job_id: str):
    """Отображает общие кнопки управления pipeline."""
    st.subheader("Управление конвейером")

    pipeline_status = get_pipeline_status(job_id)
    running = pipeline_status.get("running", False)
    paused = pipeline_status.get("paused", False)

    col1, col2, col3, col4, col5 = st.columns(5)

    with col1:
        if st.button("Запустить весь pipeline", disabled=running, use_container_width=True, type="primary"):
            result = run_full_pipeline(job_id)
            if result["success"]:
                st.success("Pipeline запущен")
            else:
                st.error(f"Ошибка: {result.get('error', 'Неизвестная ошибка')}")
            st.rerun()

    with col2:
        if st.button("Пауза", disabled=not running, use_container_width=True):
            pause_pipeline(job_id)
            st.info("Пауза запрошена")
            st.rerun()

    with col3:
        if st.button("Продолжить", disabled=not paused, use_container_width=True):
            resume_pipeline(job_id)
            st.info("Продолжение запрошено")
            st.rerun()

    with col4:
        if st.button("Остановить", disabled=not running, use_container_width=True):
            stop_pipeline(job_id)
            st.info("Остановка запрошена")
            st.rerun()

    with col5:
        if st.button("Перезапустить этап", use_container_width=True):
            st.session_state["show_stage_selector"] = True

    # Селектор этапа для запуска/перезапуска
    if st.session_state.get("show_stage_selector"):
        st.write("---")
        st.write("**Выберите этап для запуска/перезапуска:**")

        stage_options = {f"{s['id']}. {s['name']}": s["id"] for s in PIPELINE_STAGES}
        selected_stage_name = st.selectbox(
            "Этап",
            options=list(stage_options.keys()),
            key="stage_selector_box",
        )
        stage_id = stage_options[selected_stage_name]

        col_run, col_cancel = st.columns(2)
        with col_run:
            if st.button("Запустить этап", key="execute_selected_stage", use_container_width=True):
                result = run_single_stage(job_id, stage_id)
                if result["success"]:
                    st.success(f"Этап {stage_id} завершён")
                else:
                    st.error(f"Ошибка: {result.get('error', 'Неизвестная ошибка')}")
                st.session_state["show_stage_selector"] = False
                st.rerun()
        with col_cancel:
            if st.button("Отмена", key="cancel_stage_selector", use_container_width=True):
                st.session_state["show_stage_selector"] = False
                st.rerun()

    # Логи
    st.subheader("Логи выполнения")
    logs = get_logs(job_id, tail=100)
    if logs:
        st.text_area("Логи", value=logs, height=250, disabled=True, key="pipeline_logs")
    else:
        st.info("Логи пока пусты")