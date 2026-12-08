#!/bin/bash
# Запуск stage3 в контейнере. Запускать из папки проекта.
docker run --rm -it \
  -v "$PWD:/work" \
  -v "$HOME/.paddlex:/root/.paddlex" \
  -w /work \
  stage3-image python stage3_ocr.py
