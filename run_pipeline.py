import os
import json
import cv2
from pathlib import Path
from PIL import Image

from common import load_page_files

from stage1_render import pdf_to_images
from stage2_preprocess import preprocess
# from stage3_ocr import run_structure
from stage4_fragment import run_stage4
from stage5_llm import run_stage5

from debug_check_stages.stage2_check import check_stage2


PDF = Path(__file__).resolve().parent / 'scan_project' / 'ИТП_15стр.pdf'
# PDF = '/Users/kirillstamler/Downloads/scan_project/ИТП_15стр.pdf'

DIR1, DIR2, DIR3 = 'dir_debug/stage1', 'dir_debug/stage2', 'dir_debug/check_stage3'


# def load_stage1() -> list:   # [(номер, PIL Image)]
#     files = sorted(os.listdir(DIR1), key=lambda f: int(f[5:-4]))
#     return [(int(f[5:-4]), Image.open(f'{DIR1}/{f}').convert('RGB')) for f in files]


# def load_stage2() -> list:   # [(номер, BGR ndarray)] — как раз формат для stage3
#     files = sorted(os.listdir(DIR2), key=lambda f: int(f[5:-4]))
#     return [(int(f[5:-4]), cv2.imread(f'{DIR2}/{f}')) for f in files]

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
    pages = run_structure(load_stage2(), DIR3)
    with open(f'{DIR3}/pages.json', 'w', encoding='utf-8') as f:
        json.dump(pages, f, ensure_ascii=False, indent=2)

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





