# -*- coding: utf-8 -*-
"""Собирает множество уникальных имён атрибутов из JSON-выгрузки.

Запуск: python collect_attr_names.py input.json [output.json]
"""

import json
import sys
from pathlib import Path


def collect_attribute_names(data):
    names = set()
    for system in data.get("systems", []):
        for position in system.get("positions", []):
            for attr in position.get("attributes", []):
                name = attr.get("name")
                if name is not None:
                    names.add(name)
    return names


def main():
    src = Path(__file__).resolve().parent / "ИТП - преобразованный исходник.json"
    with open(src, encoding="utf-8") as f:
        data = json.load(f)

    names = collect_attribute_names(data)

    print(f"Уникальных атрибутов: {len(names)}")
    for name in sorted(names):
        print(" ", name)
  


if __name__ == "__main__":
    main()
