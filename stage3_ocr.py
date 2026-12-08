# stage3_ocr.py — разбор документов: пайплайн + точка входа для запуска в Docker
import re
import json
from pathlib import Path
from paddleocr import PPStructureV3

from common import load_page_files

# более тяжелая модель
# pipeline = PPStructureV3(
#     text_recognition_model_name="eslav_PP-OCRv5_mobile_rec",  # русский
#     use_doc_orientation_classify=True,   # сканы могут быть на боку
#     use_doc_unwarping=False,             # плоские сканы: экономим время
#     use_textline_orientation=True,
# )

pipeline = PPStructureV3(
    text_detection_model_name="PP-OCRv5_mobile_det",       # легче по памяти и быстрее на CPU
    text_recognition_model_name="eslav_PP-OCRv5_mobile_rec",
    use_doc_orientation_classify=True,
    use_doc_unwarping=False,
    use_textline_orientation=True,
)


def run_structure(images: list, out_dir="dir_debug/stage3") -> list[dict]:
    """Прогоняет страницы, сохраняет визуализацию, возвращает разбор по страницам."""
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    pages, skipped = [], []
    for page_no, img in images:
        if img is None:
            skipped.append(page_no)
            print(f"стр. {page_no}: cv2.imread вернул None — пропущена")
            continue
        for res in pipeline.predict(input=img):
            res.save_to_img(save_path=out_dir)
            blocks = [{"block_label": b["block_label"],
                       "block_content": b.get("block_content") or "",
                       "block_bbox": b["block_bbox"]}
                      for b in res.json["res"]["parsing_res_list"]]
            pages.append({"page": page_no, "parsing_res_list": blocks})
            print(f"стр. {page_no}: {len(blocks)} блоков")
            
    if skipped:
        print(f"Пропущены страницы: {skipped}")
    return pages


if __name__ == '__main__':
    import cv2
    import os

    DIR2 = 'dir_debug/stage2'
    DIR3 = 'dir_debug/stage3'

    pages = [(n, cv2.imread(path)) for n, path in load_page_files(DIR2)]
    print(f"страниц к обработке: {len(pages)}")
 
    out = run_structure(pages, DIR3)
    with open('dir_debug/stage3/pages.json', 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print('stage3 done:', len(out), 'pages')
