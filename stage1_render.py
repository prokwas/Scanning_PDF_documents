from pathlib import Path
import pymupdf 
import numpy as np
from PIL import Image

def pdf_to_images(pdf_path: str, dpi: int = 300, dpi_lowq: int = 450) -> list[tuple[int, Image.Image]]:
    """[(номер_страницы, изображение), ...]. Страницы со слабым исходником — в повышенном dpi.
    
    Логика: если исходник уже слабый (меньше 200 DPI) — при рендере в 300 DPI он всё равно будет мыльным,
    так что рисуем крупнее — 450 DPI, чтобы выжать максимум из того, что есть. 
    Если страница текстовая (без картинок) или исходник нормальный — рендерим в обычные 300 DPI.
    """
    out = []
    with pymupdf.open(pdf_path) as doc:
        for i, page in enumerate(doc, start=1):
            native_dpi = None
            if page.get_images(full=True):  # список всех картинок, встроенных в страницу.
                pix = pymupdf.Pixmap(doc, page.get_images(full=True)[0][0])
                native_dpi = min(pix.width / (page.rect.width / 72),
                                 pix.height / (page.rect.height / 72))
            target = dpi_lowq if (native_dpi and native_dpi < 200) else dpi
            pm = page.get_pixmap(dpi=target, colorspace=pymupdf.csRGB, alpha=False)
            img = Image.frombytes("RGB", (pm.width, pm.height), pm.samples)
            out.append((i, img))
    return out


if __name__ == '__main__':
    import os

    os.makedirs('dir_debug', exist_ok=True)
    PDF = Path(__file__).resolve().parent / 'data' / 'ИТП_15стр.pdf'
    DIR1 = 'dir_debug/stage1'
    os.makedirs(DIR1, exist_ok=True)

    for i, img in pdf_to_images(str(PDF)):
        img.save(f'{DIR1}/page_{i}.png')

    print('Stage 1 is completed')