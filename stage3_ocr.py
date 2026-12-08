# stage3_ocr.py — разбор документов: пайплайн + точка входа для запуска в Docker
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
    use_doc_orientation_classify=True,   # сканы могут быть на боку
    use_doc_unwarping=False,             # плоские сканы: экономим время
    use_textline_orientation=True,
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

        for res in pipeline.predict(input=img):
            # визуализации этой страницы — внутри её папки
            res.save_to_img(save_path=str(page_dir))
            # полный сырой результат — архив под явным именем
            res.save_to_json(save_path=str(page_dir / f"{stem}_res.json"))

            # компактный контракт для шага 4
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


if __name__ == "__main__":
    import cv2

    DIR2 = "dir_debug/stage2"
    DIR3 = "dir_debug/stage3"

    pages = [(n, path, cv2.imread(path)) for n, path in load_page_files(DIR2)]
    print(f"страниц к обработке: {len(pages)}")

    out = run_structure(pages, DIR3)
    print(f"stage3 done: {len(out)} pages -> {DIR3}/pages.json")










