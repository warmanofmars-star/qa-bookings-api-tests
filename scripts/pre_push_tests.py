"""Pre-push хук: прогон всех тестов перед git push.

Запускает pre-commit (стадия pre-push). Скрипт использует только стандартную
библиотеку: его исполняет служебный Python хука, а не .venv проекта. Сами тесты
он запускает Python'ом из .venv проекта, поэтому venv не нужно активировать:
push работает из обычного PowerShell, Git Bash, macOS Terminal и Git в PyCharm.

Порядок работы:
1. Найти Python в .venv проекта.
2. Проверить, что стенд (API и MongoDB) отвечает. Нет — понятное сообщение и отказ.
3. Запустить python -m pytest -q на адресе стенда по умолчанию (3.0.0).
"""

import os
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

PROJECT_DIR = Path(__file__).resolve().parent.parent
STAND_DIR = r"C:\qa\qa-bookings-advanced"


def load_stand_config():
    """Адреса стенда из config.py проекта — для сборки по умолчанию (3.0.0).

    BASE_URL из терминала (например, 8082 для 3.1.0-rc с известными падениями)
    на push влиять не должен, поэтому убираем его до импорта config. Без него
    дефолт берёт и config.py, и pytest, запущенный ниже с этим же окружением.
    """
    os.environ.pop("BASE_URL", None)
    sys.path.insert(0, str(PROJECT_DIR))
    import config

    return config.BASE_URL, config.MONGO_URL


def find_venv_python():
    """Python из .venv проекта: Windows — Scripts/python.exe, macOS/Linux — bin/python."""
    for candidate in (
        PROJECT_DIR / ".venv" / "Scripts" / "python.exe",
        PROJECT_DIR / ".venv" / "bin" / "python",
    ):
        if candidate.is_file():
            return candidate
    return None


def api_problem(base_url):
    """None, если API отвечает; иначе — описание проблемы."""
    url = f"{base_url}/api/info"
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            response.read()
    except urllib.error.HTTPError as error:
        return f"{url} -> HTTP {error.code}"
    except (urllib.error.URLError, OSError) as error:
        reason = getattr(error, "reason", error)
        return f"{url} недоступен ({reason})"
    return None


def mongo_problem(mongo_url):
    """None, если порт MongoDB открыт; иначе — описание проблемы."""
    address = urlsplit(mongo_url)
    host, port = address.hostname or "localhost", address.port or 27017
    try:
        with socket.create_connection((host, port), timeout=5):
            pass
    except OSError as error:
        return f"MongoDB {host}:{port} недоступна ({error})"
    return None


def fail(lines):
    print("\n".join(["", "PUSH ОСТАНОВЛЕН pre-push хуком (тесты).", *lines, ""]))
    return 1


def main():
    python = find_venv_python()
    if python is None:
        return fail(
            [
                f"Не найден Python окружения проекта: {PROJECT_DIR / '.venv'}",
                "Создайте окружение и установите зависимости",
                "(см. docs/development.md, раздел «Разработка»).",
            ]
        )

    base_url, mongo_url = load_stand_config()
    problems = [p for p in (api_problem(base_url), mongo_problem(mongo_url)) if p]
    if problems:
        return fail(
            [
                "Стенд QA Bookings не запущен — тесты прогнать нельзя:",
                *(f"  - {problem}" for problem in problems),
                "",
                "Как поднять стенд (PowerShell):",
                f"  cd {STAND_DIR}",
                "  docker compose up -d",
                "и повторите git push.",
                "",
                "Если push без тестов нужен осознанно (например, правка только документации):",
                "  git push --no-verify",
            ]
        )

    print(f"Стенд {base_url} доступен. Запуск тестов: {python} -m pytest -q", flush=True)
    result = subprocess.run([str(python), "-m", "pytest", "-q"], cwd=PROJECT_DIR, check=False)
    if result.returncode != 0:
        return fail(
            [
                "Тесты не прошли — исправьте падения и повторите git push.",
                "Осознанно запушить с красными тестами: git push --no-verify",
            ]
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
