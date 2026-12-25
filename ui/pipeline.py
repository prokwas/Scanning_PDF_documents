"""Интерфейс управления pipeline: запуск конвейера и компактная таблица этапов."""

import streamlit as st
from services.project_service import (
    get_all_stages,
    load_project,
    validate_project_params,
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


_PIPELINE_CSS = """
<style>
/* Строка кнопок запуска pipeline: главная кнопка крупная, остальные компактные */
.st-key-pipeline_run_row [data-testid="stHorizontalBlock"] {
    gap: 0.3rem;
    align-items: center;
}
.st-key-pipeline_run_row [data-testid="stColumn"]:not(:first-child) button {
    min-height: 1.9rem;
    padding: 0.15rem 0.5rem;
    font-size: 0.85rem;
    line-height: 1.1;
}

/* Компактная таблица этапов обработки */
.st-key-stages_table [data-testid="stHorizontalBlock"] {
    gap: 0.15rem;
    align-items: center;
}
.st-key-stages_table [data-testid="stVerticalBlock"] {
    gap: 0.1rem;
}
.st-key-stages_table [data-testid="stDivider"],
.st-key-stages_table hr {
    margin: 0.1rem 0;
}
.st-key-stages_table button {
    min-height: 1.7rem;
    padding: 0.1rem 0.35rem;
    font-size: 0.85rem;
    line-height: 1.1;
}
.st-key-stages_table [data-testid="stCaptionContainer"],
.st-key-stages_table [data-testid="stMarkdownContainer"] p {
    font-size: 0.85rem;
    margin-bottom: 0;
}

/* Компактная схема проверки параметров задачи */
.st-key-pipeline_params_check [data-testid="stVerticalBlock"] {
    gap: 0.1rem;
}
.st-key-pipeline_params_check [data-testid="stMarkdownContainer"] p {
    font-size: 0.85rem;
    margin: 0;
}
</style>
"""


def _inject_pipeline_css():
    """Внедряет компактные стили для блока запуска и таблицы этапов."""
    st.markdown(_PIPELINE_CSS, unsafe_allow_html=True)


def render_pipeline_controls(job_id: str):
    """Отображает элементы управления запуском Pipeline."""
    st.subheader("Запуск Pipeline")
    _inject_pipeline_css()

    pipeline_status = get_pipeline_status(job_id)
    running = pipeline_status.get("running", False)
    paused = pipeline_status.get("paused", False)

    # Проверяем полноту параметров задачи перед запуском pipeline
    project = load_project(job_id)
    checks = validate_project_params(project) if project else []
    missing = [c for c in checks if not c["ok"]]
    params_ok = bool(project) and not missing

    # Одна строка: крупная кнопка запуска всего pipeline + компактные кнопки управления
    with st.container(key="pipeline_run_row"):
        col_run, col_pause, col_resume, col_stop = st.columns([3, 1, 1, 1])

        with col_run:
            if st.button(
                "▶ Запустить весь pipeline",
                disabled=running or not params_ok,
                use_container_width=True,
                type="primary",
                key="run_full_pipeline_btn",
            ):
                # Страховка: повторная проверка параметров в обработчике
                project_check = load_project(job_id)
                if project_check:
                    missing_check = [
                        c for c in validate_project_params(project_check)
                        if not c["ok"]
                    ]
                    if missing_check:
                        st.error(
                            "Запуск невозможен — не заполнены параметры задачи: "
                            + "; ".join(
                                f"{c['label']} — {c['hint']}"
                                for c in missing_check
                            )
                        )
                        st.stop()

                result = run_full_pipeline(job_id)
                if result["success"]:
                    st.success("Pipeline запущен")
                else:
                    st.error(f"Ошибка: {result.get('error', 'Неизвестная ошибка')}")
                st.rerun()

        with col_pause:
            if st.button(
                "Пауза",
                disabled=not running,
                use_container_width=True,
                key="pause_pipeline_btn",
                help="Приостановить выполнение pipeline",
            ):
                pause_pipeline(job_id)
                st.info("Пауза запрошена")
                st.rerun()

        with col_resume:
            if st.button(
                "Продолжить",
                disabled=not paused,
                use_container_width=True,
                key="resume_pipeline_btn",
                help="Продолжить выполнение pipeline",
            ):
                resume_pipeline(job_id)
                st.info("Продолжение запрошено")
                st.rerun()

        with col_stop:
            if st.button(
                "Остановить",
                disabled=not running,
                use_container_width=True,
                key="stop_pipeline_btn",
                help="Остановить выполнение pipeline",
            ):
                stop_pipeline(job_id)
                st.info("Остановка запрошена")
                st.rerun()

    # Схема проверки параметров задачи (видна, пока не всё заполнено)
    if project and missing:
        with st.container(key="pipeline_params_check"):
            st.caption("Для запуска pipeline необходимо заполнить параметры задачи:")
            for c in checks:
                if c["ok"]:
                    st.markdown(f"✅ **{c['label']}:** {c['value']}")
                else:
                    st.markdown(
                        f"❌ **{c['label']}:** не заполнено — {c['hint']}"
                    )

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
    _inject_pipeline_css()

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

    col_weights = [2.6, 1.4, 0.9, 0.9, 0.7, 0.6, 0.5, 0.5]
    headers = [
        "Этап",
        "Статус",
        "Начато",
        "Завершено",
        "Длит.",
        "Ошибка",
        "▶",
        "■",
    ]

    with st.container(key="stages_table"):
        # Заголовок таблицы
        cols = st.columns(col_weights)
        for col, header in zip(cols, headers):
            with col:
                st.markdown(f"**{header}**")

        st.divider()

        for stage in stages:
            stage_id = stage["id"]
            status = stage["status"]
            icon = status_color.get(status, "⚪")

            cols = st.columns(col_weights)

            with cols[0]:
                st.markdown(f"**{stage_id}. {stage['name']}**")

            with cols[1]:
                st.markdown(f"{icon} {status}")

            with cols[2]:
                started = stage.get("started_at")
                st.markdown(f"{started[11:16]}" if started else "—")

            with cols[3]:
                finished = stage.get("finished_at")
                st.markdown(f"{finished[11:16]}" if finished else "—")

            with cols[4]:
                duration = stage.get("duration_seconds")
                st.markdown(f"{duration} сек" if duration is not None else "—")

            with cols[5]:
                error_text = stage.get("error") if status == "Ошибка" else None
                if error_text:
                    with st.popover("❌", help="Показать текст ошибки"):
                        st.caption(f"Этап {stage_id}: {stage['name']}")
                        st.code(error_text, language=None)
                else:
                    st.markdown("—")

            with cols[6]:
                # Кнопка запуска этапа
                can_run = True
                if stage_id > 1:
                    prev_stages = [s for s in stages if s["id"] < stage_id]
                    for prev in prev_stages:
                        if prev["status"] != "Завершён":
                            can_run = False
                            break

                if st.button(
                    "▶",
                    key=f"run_stage_{stage_id}",
                    disabled=running or not can_run,
                    use_container_width=True,
                    help=f"Запустить этап {stage_id}",
                ):
                    result = run_single_stage(job_id, stage_id)
                    if result["success"]:
                        st.success(f"Этап {stage_id} завершён")
                    else:
                        st.error(f"Ошибка: {result.get('error', 'Неизвестная ошибка')}")
                    st.rerun()

            with cols[7]:
                # Кнопка остановки этапа
                is_running_stage = status == "Выполняется"
                if st.button(
                    "■",
                    key=f"stop_stage_{stage_id}",
                    disabled=not is_running_stage,
                    use_container_width=True,
                    help=f"Остановить этап {stage_id}",
                ):
                    stop_pipeline(job_id)
                    st.info(
                        f"Остановка этапа {stage_id} запрошена. Созданные файлы сохранены."
                    )
                    st.rerun()

            st.divider()