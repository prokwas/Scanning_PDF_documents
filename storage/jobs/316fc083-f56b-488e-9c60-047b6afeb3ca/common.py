
# def load_page_files(dir_path: str) -> list[tuple[int, str]]:
#     """Возвращает [(номер, путь)] для всех файлов page_<N>.png в папке, отсортировано по номеру."""
    
#     NAME_RE = re.compile(r'^page_(\d+)\.png$')
#     pages = []
#     for f in os.listdir(dir_path):
#         m = NAME_RE.fullmatch(f)
#         if m:
#             pages.append((int(m.group(1)), f'{dir_path}/{f}'))
#     return sorted(pages)

import re 
from pathlib import Path


def load_page_files(dir_path: str, pattern: str = "page_*.png") -> list[tuple[int, str]]:
    """
    Возвращает [(номер, путь)] для всех файлов, подходящих под pattern,
    отсортировано по номеру.

    Имя файла должно содержать "page_<N>". Работает и для page_<N>.png,
    и для page_<N>.request.json / page_<N>.response.json.
    """
    files: list[tuple[int, str]] = []
    for p in Path(dir_path).glob(pattern):
        m = re.search(r"^page_(\d+)", p.name)
        if m:
            files.append((int(m.group(1)), str(p)))
    return sorted(files, key=lambda item: item[0])