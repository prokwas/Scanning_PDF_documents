# stage3_ocr.py — разбор документов: пайплайн + точка входа для запуска в Docker
import json
from pathlib import Path

from paddleocr import PPStructureV3

from common import load_page_files


DROP_BLOCK_LABELS = {
    "number",        # номера страниц, штампы формата (А1)
    "image",         # растровые картинки, логотипы, фрагменты чертежей
    "seal",          # печати и подписи
    "chart",         # диаграммы
    "figure_title",  # подписи к рисункам: даты штампов и прочий мусор
}


pipeline = PPStructureV3(
    # 1. Модели детекции и распознавания (отвечают за overall_ocr_res)
    text_detection_model_name="PP-OCRv5_server_det",       # гораздо ровнее держит длинные строки либо PP-OCRv6_small_det
    text_recognition_model_name="eslav_PP-OCRv5_mobile_rec", # точнее на цифрах, дробях и знаках №, —, /
    
    # 2. Параметры детекции текста
    #Для листа А3 размер 4000×2828 пикселей соответствует ~242 DPI
    text_det_limit_side_len=4000, # потому что text_detection_model_params по  умолчанию 4000, 
    text_det_limit_type="max",  # limit_type="max" картинки меньше 5500 px вообще не будут масштабироваться

    # Поднимаем встроенный предохранитель препроцессора:
    # text_detection_model_params={"max_side_limit": 6000},  #text_det_limit_side_len -- стоит поменятьтогда 

    text_det_unclip_ratio=1.5,      # уменьшаем с 2.0 до 1.5 — уберёт хвосты соседних строк сверху/снизу
    text_det_box_thresh=0.65,       # отсечёт мелкие точки/артефакты вроде [45] и [51]
    
    # 3. Препроцессинг (отвечает за заполнение doc_preprocessor_res)
    use_doc_orientation_classify=True,  # автоповорот страницы на 90/180/270 градусов
    use_doc_unwarping=False,            # выпрямление изогнутых страниц (для плоских сканов не нужно)
    use_textline_orientation=False,     # поворот отдельных строк (отключено для скорости и точности) ВАЖНО: отключаем!

    # 4. Явное включение таблиц и отключение лишнего (отвечает за table_res_list и layout_det_res)
    use_table_recognition=True,     # ЯВНО включаем, чтобы гарантированно получить table_res_list
    use_region_detection=True,      # ЯВНО включаем детекцию областей (layout_det_res)
    use_formula_recognition=False,  # отключаем распознавание формул
    use_chart_recognition=False,    # отключаем распознавание графиков и диаграмм  -- преобразование их в значения
    use_seal_recognition=False,     # отключаем распознавание круглых печатей 

)




def _mean_rec_score(res) -> float | None:
    """Средняя уверенность OCR по странице — метрика качества для отчётов."""
    scores = res.json["res"].get("overall_ocr_res", {}).get("rec_scores", [])
    return round(sum(scores) / len(scores), 4) if scores else None


def run_structure(images: list, out_dir="dir_debug/stage3") -> list[dict]:
    """
    Прогоняет страницы через PP-StructureV3.

    На вход — кортежи (page_no, path, img). 
    Возвращает разбор по страницам;
    визуализации и полный сырой JSON складываются в out_dir/<stem>/.
    """
    Path(out_dir).mkdir(parents=True, exist_ok=True)

    pages, skipped = [], []
    for page_no, path, img in images:
        stem = Path(path).stem                       # например "page_001"
        if img is None:
            skipped.append(page_no)
            print(f"стр. {page_no} ({stem}): cv2.imread вернул None — пропущена")
            continue

        page_dir = Path(out_dir) / stem              # своя папка под страницу
        page_dir.mkdir(parents=True, exist_ok=True)

        for res in pipeline.predict(input=img, markdown_ignore_labels=list(DROP_BLOCK_LABELS)):
            # визуализации этой страницы — внутри её папки
            res.save_to_img(save_path=str(page_dir))
            # полный сырой результат — архив под явным именем
            res.save_to_json(save_path=str(page_dir / f"{stem}_res.json"), ensure_ascii=False)

            res.save_to_markdown(save_path=str(page_dir))   # таблицы останутся HTML — это дефолт, исключены блоки: DROP_BLOCK_LABELS


            # компактное представление для шага 4
            blocks = [{"block_id": b.get("block_id"),
                       "block_order": b.get("block_order"),
                       "block_label": b["block_label"],
                       "block_content": b.get("block_content") or "",
                       "block_bbox": b["block_bbox"]}
                      for b in res.json["res"]["parsing_res_list"]]
            
            pages.append({"page": page_no,
                          "source": stem,
                          "mean_rec_score": _mean_rec_score(res),
                          "parsing_res_list": blocks})
            print(f"стр. {page_no} ({stem}): {len(blocks)} блоков, "
                  f"score={pages[-1]['mean_rec_score']}")

    if skipped:
        print(f"Пропущены страницы: {skipped}")

    # основной JSON для шага 4 — в корне stage3
    with open(Path(out_dir) / "pages.json", "w", encoding="utf-8") as f:
        json.dump(pages, f, ensure_ascii=False, indent=2)
    return pages


def load_stage2(dir_pth) -> list:
    pages = []
    for n, path in load_page_files(dir_pth, 'page_*/page_*.png'):
        img = cv2.imread(path)

        if img is None:
            print(f'[stage2] не удалось прочитать: {path}')
            continue
        
        pages.append((n, str(path), img))
    return pages


if __name__ == "__main__":
    import cv2

    DIR2 = "dir_debug/stage2"
    DIR3 = "dir_debug/stage3"

    # pages = [(n, path, cv2.imread(path)) for n, path in load_page_files(DIR2)]
    pages = load_stage2(DIR2)
    print(f"страниц к обработке: {len(pages)}")

    out = run_structure(pages, DIR3)
    print(f"stage3 done: {len(out)} pages -> {DIR3}/pages.json")










