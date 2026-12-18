"""Интерфейс проверки и утверждения оборудования."""

import streamlit as st
import pandas as pd
import json

from services.review_service import (
    load_merged,
    load_review,
    load_approved,
    save_approved,
    get_all_positions,
    get_all_review_items,
    get_merged_path,
    get_review_path,
    get_approved_path,
)


def render_review(job_id: str):
    """Отображает страницу проверки и утверждения оборудования."""
    st.subheader("Проверка и утверждение оборудования")

    merged = load_merged(job_id)
    review = load_review(job_id)
    approved = load_approved(job_id)

    if not merged and not review:
        st.info("Нет данных для проверки. Завершите этап 7 (объединение оборудования).")
        return

    # Вкладки для разделов
    tab1, tab2, tab3, tab4 = st.tabs([
        "1. Итоговое оборудование",
        "2. Требует проверки",
        "3. Сопоставление с PDF",
        "4. Утверждение",
    ])

    with tab1:
        _render_merged_equipment(job_id, merged)

    with tab2:
        _render_review_equipment(job_id, review)

    with tab3:
        _render_pdf_comparison(job_id, merged, review)

    with tab4:
        _render_approval(job_id, merged, review, approved)


def _render_merged_equipment(job_id: str, merged: dict):
    """Раздел 1: Редактирование итогового оборудования."""
    st.write("### Итоговое оборудование (equipment_merged.json)")

    if not merged:
        st.warning("Файл equipment_merged.json не найден")
        return

    positions = get_all_positions(merged)

    if not positions:
        st.info("Нет позиций оборудования")
        return

    # Преобразуем в таблицу для редактирования
    rows = []
    for pos in positions:
        attrs = pos.get("attributes", [])
        attrs_str = "; ".join([f"{a.get('name', '')}={a.get('value', '')}" for a in attrs]) if attrs else ""

        rows.append({
            "name": pos.get("name", ""),
            "model": pos.get("model") or "",
            "supplier": pos.get("supplier") or "",
            "code": pos.get("code") or "",
            "unit": pos.get("unit") or "",
            "qty": pos.get("qty") if pos.get("qty") is not None else "",
            "attributes": attrs_str,
            "system": pos.get("_system", ""),
            "pages": ", ".join([str(p) for p in pos.get("pages", [])]) if pos.get("pages") else "",
        })

    df = pd.DataFrame(rows)

    st.write(f"Всего позиций: {len(df)}")

    edited_df = st.data_editor(
        df,
        use_container_width=True,
        num_rows="fixed",
        key="merged_editor",
        column_config={
            "name": st.column_config.TextColumn("Наименование", required=True),
            "model": st.column_config.TextColumn("Модель"),
            "supplier": st.column_config.TextColumn("Поставщик"),
            "code": st.column_config.TextColumn("Код"),
            "unit": st.column_config.TextColumn("Ед. изм."),
            "qty": st.column_config.NumberColumn("Количество", min_value=0),
            "attributes": st.column_config.TextColumn("Атрибуты"),
            "system": st.column_config.TextColumn("Система"),
            "pages": st.column_config.TextColumn("Страницы"),
        },
    )

    if st.button("Сохранить изменения в оборудовании", key="save_merged"):
        # Обновляем merged данные из отредактированной таблицы
        updated_merged = _update_merged_from_df(merged, edited_df)
        path = get_merged_path(job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(updated_merged, f, ensure_ascii=False, indent=2)
            st.success("Изменения сохранены в equipment_merged.json")
            st.rerun()
        except Exception as e:
            st.error(f"Ошибка сохранения: {e}")


def _update_merged_from_df(merged: dict, df: pd.DataFrame) -> dict:
    """Обновляет данные merged из отредактированного DataFrame."""
    updated = json.loads(json.dumps(merged))  # глубокая копия

    pos_index = 0
    for system in updated.get("systems", []):
        for pos in system.get("positions", []):
            if pos_index < len(df):
                row = df.iloc[pos_index]
                pos["name"] = row.get("name", pos.get("name", ""))
                pos["model"] = row.get("model") or None
                pos["supplier"] = row.get("supplier") or None
                pos["code"] = row.get("code") or None
                pos["unit"] = row.get("unit") or None
                qty = row.get("qty")
                pos["qty"] = qty if qty != "" and qty is not None else None
                # Атрибуты можно парсить из строки, но для простоты оставляем старые
            pos_index += 1

    return updated


def _render_review_equipment(job_id: str, review: dict):
    """Раздел 2: Оборудование, требующее проверки."""
    st.write("### Требует проверки (equipment_review.json)")

    if not review:
        st.warning("Файл equipment_review.json не найден")
        return

    items = get_all_review_items(review)

    if not items:
        st.info("Нет элементов, требующих проверки")
        return

    st.write(f"Всего элементов на проверку: {len(items)}")

    # Селектор элемента для просмотра/редактирования
    item_options = {f"{it['id']} — {it['name']} ({it['system']})": i for i, it in enumerate(items)}
    selected_name = st.selectbox("Выберите элемент для проверки", options=list(item_options.keys()))
    selected_idx = item_options[selected_name]
    item = items[selected_idx]

    # Отображаем детали элемента
    col1, col2 = st.columns(2)
    with col1:
        st.write(f"**Причина:** {item['reason']}")
        st.write(f"**Система:** {item['system']}")
        st.write(f"**Наименование:** {item['name']}")
        st.write(f"**Модель:** {item.get('model') or '—'}")
        st.write(f"**Поставщик:** {item.get('supplier') or '—'}")
        st.write(f"**Код:** {item.get('code') or '—'}")
    with col2:
        st.write(f"**Ед. изм.:** {item.get('unit') or '—'}")
        st.write(f"**Количество:** {item.get('quantity') or '—'}")
        st.write(f"**Статус:** {item.get('status') or '—'}")
        st.write(f"**Батч:** {item.get('batch') or '—'}")
        if item.get("cells"):
            cells_str = ", ".join([f"стр.{c.get('page')}, ряд {c.get('row')}" for c in item["cells"]])
            st.write(f"**Ячейки:** {cells_str}")

    if item.get("chars"):
        st.write("**Атрибуты:**")
        chars_df = pd.DataFrame([
            {"Имя": k, "Значение": v} for k, v in item["chars"].items()
        ])
        st.dataframe(chars_df, use_container_width=True, hide_index=True)

    # Редактирование и действия
    st.write("---")
    st.write("**Редактирование:**")

    edit_name = st.text_input("Наименование", value=item.get("name", ""), key="review_edit_name")
    edit_model = st.text_input("Модель", value=item.get("model") or "", key="review_edit_model")
    edit_supplier = st.text_input("Поставщик", value=item.get("supplier") or "", key="review_edit_supplier")
    edit_code = st.text_input("Код", value=item.get("code") or "", key="review_edit_code")
    edit_unit = st.text_input("Ед. изм.", value=item.get("unit") or "", key="review_edit_unit")
    edit_qty = st.text_input("Количество", value=str(item.get("quantity") or ""), key="review_edit_qty")

    col1, col2, col3, col4 = st.columns(4)

    with col1:
        if st.button("Подтвердить запись", key="review_confirm"):
            # Переносим в итоговый список
            _move_to_merged(job_id, item, {
                "name": edit_name,
                "model": edit_model or None,
                "supplier": edit_supplier or None,
                "code": edit_code or None,
                "unit": edit_unit or None,
                "qty": edit_qty if edit_qty else None,
            })
            st.success("Запись подтверждена и перенесена в итоговый список")
            st.rerun()

    with col2:
        if st.button("Отклонить запись", key="review_reject"):
            st.warning("Запись отклонена (не переносится в итоговый список)")
            # Здесь можно пометить запись как отклонённую в review
            st.rerun()

    with col3:
        if st.button("Исправить и подтвердить", key="review_fix_confirm"):
            _move_to_merged(job_id, item, {
                "name": edit_name,
                "model": edit_model or None,
                "supplier": edit_supplier or None,
                "code": edit_code or None,
                "unit": edit_unit or None,
                "qty": edit_qty if edit_qty else None,
            })
            st.success("Запись исправлена и перенесена в итоговый список")
            st.rerun()

    with col4:
        if st.button("Оставить в проверке", key="review_keep"):
            st.info("Запись оставлена в разделе проверки")


def _move_to_merged(job_id: str, review_item: dict, corrected_data: dict):
    """Переносит исправленную запись из review в merged."""
    merged = load_merged(job_id)
    if not merged:
        merged = {"division": "", "group": "", "systems": []}

    system_name = review_item.get("system", "неизвестно")

    # Находим или создаём систему
    target_system = None
    for sys_ in merged.get("systems", []):
        if sys_.get("system") == system_name:
            target_system = sys_
            break

    if not target_system:
        target_system = {"system": system_name, "positions": []}
        merged.setdefault("systems", []).append(target_system)

    # Добавляем позицию
    position = {
        "pages": [],
        "name": corrected_data["name"],
        "model": corrected_data["model"],
        "supplier": corrected_data["supplier"],
        "code": corrected_data["code"],
        "unit": corrected_data["unit"],
        "qty": corrected_data["qty"],
        "attributes": [],
    }
    target_system["positions"].append(position)

    path = get_merged_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)


def _render_pdf_comparison(job_id: str, merged: dict, review: dict):
    """Раздел 3: Сопоставление с PDF (страница и запись)."""
    st.write("### Сопоставление с PDF")

    if not merged:
        st.warning("Нет данных оборудования для сопоставления")
        return

    positions = get_all_positions(merged)

    if not positions:
        st.info("Нет позиций оборудования")
        return

    # Селектор позиции
    pos_options = {f"{p.get('name', 'Без имени')} (стр. {', '.join([str(x) for x in p.get('pages', [])]) or '—'})": i for i, p in enumerate(positions)}
    selected_name = st.selectbox("Выберите позицию оборудования", options=list(pos_options.keys()))
    selected_idx = pos_options[selected_name]
    pos = positions[selected_idx]

    pages = pos.get("pages", [])

    col1, col2 = st.columns(2)

    with col1:
        st.write("**Страница PDF**")
        if pages:
            # Если страниц несколько — селектор для выбора конкретной
            if len(pages) > 1:
                page_num = st.selectbox(
                    "Номер страницы",
                    options=pages,
                    key=f"pdf_page_select_{job_id}",
                )
            else:
                page_num = pages[0]

            # Ищем PNG изображение страницы
            from services.artifact_service import get_job_dir_path
            job_dir = get_job_dir_path(job_id)

            png_path = None
            # Пробуем этап 1 (оригинальные изображения страниц)
            candidate = job_dir / "dir_debug" / "stage1" / f"page_{page_num}.png"
            if candidate.exists():
                png_path = candidate
            else:
                # Пробуем этап 2 (предобработанные)
                candidate = job_dir / "dir_debug" / "stage2" / f"page_{page_num}" / f"page_{page_num}.png"
                if candidate.exists():
                    png_path = candidate

            if png_path:
                st.image(str(png_path), caption=f"Страница {page_num}", use_column_width=True)
            else:
                st.info(f"Изображение страницы {page_num} не найдено. Запустите этап 1 (PDF → изображения).")
        else:
            st.info("Информация о странице недоступна")

    with col2:
        st.write("**Запись оборудования**")
        st.write(f"**Наименование:** {pos.get('name', '')}")
        st.write(f"**Модель:** {pos.get('model') or '—'}")
        st.write(f"**Поставщик:** {pos.get('supplier') or '—'}")
        st.write(f"**Код:** {pos.get('code') or '—'}")
        st.write(f"**Ед. изм.:** {pos.get('unit') or '—'}")
        st.write(f"**Количество:** {pos.get('qty') or '—'}")
        st.write(f"**Система:** {pos.get('_system', '')}")
        st.write(f"**Страницы:** {', '.join([str(p) for p in pages]) if pages else '—'}")

        if pos.get("attributes"):
            st.write("**Атрибуты:**")
            for attr in pos["attributes"]:
                st.write(f"  • {attr.get('name', '')}: {attr.get('value', '')}")


def _render_approval(job_id: str, merged: dict, review: dict, approved: dict):
    """Раздел 4: Утверждение результата."""
    st.write("### Утверждение результата")

    if not merged:
        st.warning("Нет данных для утверждения")
        return

    if approved:
        st.info(f"Результат уже утверждён: {approved.get('approved_at', '—')} пользователем {approved.get('approved_by', '—')}")
        st.json(approved.get("data", {}), expanded=False)
        return

    st.write("Перед утверждением проверьте:")
    st.write("• Итоговое оборудование (раздел 1)")
    st.write("• Элементы, требующие проверки (раздел 2)")

    operator = st.text_input("Имя оператора", value="Оператор", key="approval_operator")

    if st.button("Утвердить результат", type="primary", key="approve_button"):
        # Собираем текущие данные из merged
        success = save_approved(job_id, merged, operator=operator)
        if success:
            st.success("Результат утверждён и сохранён в equipment_approved.json")
            st.rerun()
        else:
            st.error("Ошибка сохранения утверждённого результата")