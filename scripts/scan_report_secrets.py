"""Ищет незамаскированные секреты в папке результатов Allure.

    python scripts/scan_report_secrets.py [папка]      # по умолчанию allure-results

Виды: JWT, Authorization, пароли в полях, пароли учебных учёток из config.py.
Печатает файл и вид секрета, само значение — никогда.
Коды: 0 — чисто, 1 — найдено, 2 — папки нет или она пуста.
"""

import argparse
import json
import sys
from pathlib import Path

# Скрипт запускают из корня проекта как файл: пакеты проекта ищем рядом.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils.masking import MASK, find_secrets, is_secret_name  # noqa: E402


def json_strings(value):
    """Все строки JSON-документа; параметр шага password=… — в виде «имя: значение»."""
    if isinstance(value, dict):
        name, shown = value.get("name"), value.get("value")
        if isinstance(name, str) and is_secret_name(name) and shown and shown != MASK:
            yield f'"password": "{shown}"'
        for key, item in value.items():
            if isinstance(item, str):
                yield f"{json.dumps(key)}: {json.dumps(item, ensure_ascii=False)}"
            yield from json_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from json_strings(item)
    elif isinstance(value, str):
        yield value


def scan_file(path):
    """Виды секретов в файле. JSON смотрим и как текст, и по строкам без экранирования."""
    text = path.read_bytes().decode("utf-8", errors="replace")
    kinds = set(find_secrets(text))
    if path.suffix == ".json":
        try:
            for string in json_strings(json.loads(text)):
                kinds.update(find_secrets(string))
        except ValueError:
            pass  # битый JSON уже проверен как текст
    return sorted(kinds)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Поиск секретов в результатах Allure")
    parser.add_argument("directory", nargs="?", default="allure-results", type=Path)
    directory = parser.parse_args(argv).directory
    files = sorted(path for path in directory.rglob("*") if path.is_file())
    if not files:
        print(f"{directory}: no such directory or it is empty", file=sys.stderr)
        return 2
    found = 0
    for path in files:
        for kind in scan_file(path):
            found += 1
            print(f"{path.relative_to(directory)}: {kind}")
    print(f"{len(files)} file(s) scanned, {found} finding(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
