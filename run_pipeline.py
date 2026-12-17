import os
import json
import cv2
from pathlib import Path
from PIL import Image

from common import load_page_files

from stage1_render import pdf_to_images
from stage2_preprocess import preprocess
# from stage3_ocr import run_structure
from run_stage3_docker import run_stage3_docker

from stage4_prepare import run_stage4
from stage5_prepare import run_stage5
from stage6_llm_request import run_stage6
from stage7_merge_equipment import run_stage7



PDF = Path(__file__).resolve().parent / 'data' / 'ИТП_15стр.pdf'

os.makedirs('dir_debug', exist_ok=True)
DIR1, DIR2, DIR3 = 'dir_debug/stage1', 'dir_debug/stage2', 'dir_debug/check_stage3'


def load_stage1() -> list:
    """[(номер, PIL Image)]"""
    return [(n, Image.open(path).convert('RGB')) for n, path in load_page_files(DIR1, "page_*.png")]


def stage1():
    os.makedirs(DIR1, exist_ok=True)
    for i, img in pdf_to_images(str(PDF)):
        img.save(f'{DIR1}/page_{i}.png')


def stage2():
    for i, img in load_stage1():
        page_dir = Path(DIR2) / f'page_{i}'
        page_dir.mkdir(parents=True, exist_ok=True)

        proc, metrics = preprocess(img)
        cv2.imwrite(str(page_dir / f'page_{i}.png'), proc)

        with open(page_dir / f'metrics_page_{i}.json', 'w', encoding='utf-8') as f:
            json.dump(metrics, f, ensure_ascii=False, indent=2)


def stage3():
    root = Path(__file__).resolve().parent
    run_stage3_docker(root)  


def stage4():
    run_stage4()


def stage5():
    run_stage5()

def stage6():
    run_stage6()

def stage7():
    run_stage7()

if __name__ == '__main__':
    # stage1()   # закомментировать, когда dir_debug/stage1 заполнен
    # stage2()   
    # stage3()
    # stage4()
    # stage5()
    # stage6()
    stage7()





