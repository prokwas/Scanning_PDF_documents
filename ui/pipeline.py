"""Интерфейс управления pipeline: запуск конвейера и компактная таблица этапов."""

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


def render_pipeline_controls(job_id: str):
    """Отображает элементы управления запуском Pipeline."""
    st.subheader("Запуск Pipeline")

    pipeline_status = get_pipeline_status(job_id)
    running = pipeline_status.get("running", False)
    paused = pipeline_status.get("paused", False)

    # Кнопка запуска всего pipeline — выше отдельных этапов
    col1, col2, col3, col4 = st.columns(4)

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

    # Индикатор загрузки с анимацией точками
    if running:
        st.markdown(
            """
            <div style="display: flex; align-items: center; gap: 8px; margin-top: 10px;">
                <span style="font-size: 14px;">Pipeline выполняется</span>
                <span class="loading-dots" style="font-size: 16px;">....</span>
            </div>
            <style>
            .loading-dots {
                animation: pulse 1.5s infinite;
                display: inline-block;
            }
            @keyframes pulse {
                0% { opacity: 0.3; }
                50% { opacity: 1; }
                100% { opacity: 0.3; }
            }
            </style>
            """,
            unsafe_allow_html=True,
        )


def render_pipeline_stages(job_id: str):
    """Отображает этапы pipeline в виде компактной таблицы."""
    st.subheader("Этапы обработки")

    stages = get_all_stages(job_id)
    pipeline_status = get_pipeline_status(job_id)
    running = pipeline_status.get("running", False)

    # Цветной индикатор статуса
    status_color = {
        "Ожидает": "⚪",
        "Выполняется": "🔄",
        "Завершён": "✅",
        "Ошибка": "❌",
        "Приостановлен": "⏸️",
        "Пропущен": "⏭️",
    }

    # Заголовок таблицы
    cols = st.columns([2.5, 1.5, 1.8, 1.2, 1.2, 1.2])
    headers = ["Название", "Статус", "Дата", "Длительность", "Запустить", "Остановить"]
    for col, header in zip(cols, headers):
        with col:
            st.markdown(f"**{header}**")

    st.divider()

    for stage in stages:
        stage_id = stage["id"]
        status = stage["status"]
        icon = status_color.get(status, "⚪")

        cols = st.columns([2.5, 1.5, 1.8, 1.2, 1.2, 1.2])

        with cols[0]:
            st.write(f"**{stage_id}. {stage['name']}** {icon}")
            st.caption(f"Статус: {status}")

        with cols[1]:
            if stage.get("started_at"):
                st.caption(f"Начато: {stage['started_at'][:16]}")
            if stage.get("finished_at"):
                st.caption(f"Завершено: {stage['finished_at'][:16]}")

        with cols[2]:
            if stage.get("duration_seconds") is not None:
                st.caption(f"{stage['duration_seconds']} сек")
            else:
                st.caption("—")

        with cols[3]:
            # Показываем ошибку только когда статус этапа — "Ошибка"
            if status == "Ошибка" and stage.get("error"):
                error_text = stage['error']
                error_text = error_text[:50] + "..." if len(error_text) > 50 else error_text
                st.error(error_text)

        with cols[4]:
            # Кнопка запуска этапа
            can_run = True
            if stage_id > 1:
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

        with cols[5]:
            # Кнопка остановки этапа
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