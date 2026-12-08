from pathlib import Path
import pymupdf 
import numpy as np
from PIL import Image

def pdf_to_images(pdf_path: str, dpi: int = 300, dpi_lowq: int = 450) -> list[tuple[int, Image.Image]]:
    """[(номер_страницы, изображение), ...]. Страницы со слабым исходником — в повышенном dpi."""
    out = []
    with pymupdf.open(pdf_path) as doc:
        for i, page in enumerate(doc, start=1):
            native_dpi = None
            if page.get_images(full=True):
                pix = pymupdf.Pixmap(doc, page.get_images(full=True)[0][0])
                native_dpi = min(pix.width / (page.rect.width / 72),
                                 pix.height / (page.rect.height / 72))
            target = dpi_lowq if (native_dpi and native_dpi < 200) else dpi
            pm = page.get_pixmap(dpi=target, colorspace=pymupdf.csRGB, alpha=False)
            img = Image.frombytes("RGB", (pm.width, pm.height), pm.samples)
            out.append((i, img))
    return out


if __name__ == '__main__':
    # file_path = '/Users/kirillstamler/Downloads/scan_project/ИТП_15стр.pdf'
    BASE_DIR = Path(__file__).resolve().parent
    file_path = BASE_DIR / 'scan_project' / 'ИТП_15стр.pdf'

    debug_dir = BASE_DIR / "dir_debug" / "stage1"

    out = pdf_to_images(str(file_path))
    for i, img in out:
        img.save(debug_dir / f"page_{i}.png")

    print('Stage 1 is completed')