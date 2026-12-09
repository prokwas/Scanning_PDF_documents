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
from stage4_fragment import run_stage4
from stage5_llm import run_stage5

from debug_check_stages.stage2_check import check_stage2


PDF = Path(__file__).resolve().parent / 'data' / 'ИТП_15стр.pdf'

os.makedirs('dir_debug', exist_ok=True)
DIR1, DIR2, DIR3 = 'dir_debug/stage1', 'dir_debug/stage2', 'dir_debug/check_stage3'


def load_stage1() -> list:
    """[(номер, PIL Image)]"""
    return [(n, Image.open(path).convert('RGB')) for n, path in load_page_files(DIR1, "page_*.png")]


def load_stage2() -> list:
    return [(n, cv2.imread(path)) for n, path in load_page_files(DIR2, "page_*.png")]



def stage1():
    os.makedirs(DIR1, exist_ok=True)
    for i, img in pdf_to_images(str(PDF)):
        img.save(f'{DIR1}/page_{i}.png')


def stage2():
    os.makedirs(DIR2, exist_ok=True)
    for i, img in load_stage1():
        proc, metrics = preprocess(img)
        cv2.imwrite(f'{DIR2}/page_{i}.png', proc)

        # report = check_stage2(img, proc, metrics, i)
        # print(report)  

def stage3():
    os.makedirs(DIR3, exist_ok=True)
    root = Path(__file__).resolve().parent
    run_stage3_docker(root)  

    # pages = run_structure(load_stage2(), DIR3)
    # with open(f'{DIR3}/pages.json', 'w', encoding='utf-8') as f:
    #     json.dump(pages, f, ensure_ascii=False, indent=2)

def stage4():
    run_stage4()


def stage5():
    run_stage5()

if __name__ == '__main__':
    # stage1()   # закомментировать, когда dir_debug/stage1 заполнен
    # stage2()   
    # stage3()
    # stage4()
    stage5()





