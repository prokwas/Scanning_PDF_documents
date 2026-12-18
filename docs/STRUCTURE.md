## Архитектура проекта

Проект содержит практически полную реализацию Streamlit-интерфейса для пайплайна извлечения оборудования из PDF.

### Точка входа

- __`app.py`__ — Streamlit приложение с боковой панелью, 5 вкладками (Обзор, Этапы pipeline, Артефакты, Проверка оборудования, Логи)

### Сервисный слой (`services/`)

- __`project_service.py`__ — управление проектами: создание job с UUID, хранение в `storage/jobs/<job_id>/`, статусы 7 этапов, флаги конвейера (running/paused/stopped), обновление статусов этапов
- __`pipeline_service.py`__ — фоновое выполнение через threading + subprocess, контрольные паузы/остановки через `control.flag`, проверка prerequisites между этапами, логирование
- __`artifact_service.py`__ — сканирование дерева файлов, чтение PNG/JSON/TXT/HTML, получение артефактов по этапам и итоговых
- __`review_service.py`__ — загрузка `equipment_merged.json`, `equipment_review.json`, сохранение `equipment_approved.json`, извлечение позиций и элементов на проверку

### UI слой (`ui/`)

- __`ui/projects.py`__ — боковая панель (загрузка PDF, список проектов, удаление с подтверждением), обзор проекта, элементы управления pipeline
- __`ui/pipeline.py`__ — отображение 7 этапов со статусами, временем, длительностью, ошибками, кнопки запуска этапов
- __`ui/artifacts.py`__ — дерево файлов, просмотр изображений, JSON, текста, ленивая загрузка
- __`ui/review.py`__ — 4 раздела: редактирование оборудования (st.data_editor), элементы на проверке, сопоставление с PDF, утверждение (equipment_approved.json)

### Пайплайн

- `stage1_render.py` — PDF → изображения (pymupdf)
- `stage2_preprocess.py` — предобработка (opencv)
- `stage3_ocr.py` — OCR (PaddleOCR, через Docker)
- `stage4_prepare.py` — подготовка и структурирование данных
- `stage5_prepare.py` — разбиение на чанки
- `stage6_llm_request.py` — запросы к GigaChat (с пропуском уже обработанных)
- `stage7_merge_equipment.py` — объединение оборудования
- `run_pipeline_stage.py` — раннер для фонового выполнения этапов

### Хранение

- `storage/jobs/<job_id>/` — source.pdf, dir_debug/stage1-7/, final/, logs/, project.json
