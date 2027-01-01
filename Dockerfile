# syntax=docker/dockerfile:1
# Образ для запуска API-тестов: docker compose -f compose.tests.yaml run --rm tests-stable
# Всё после имени сервиса — аргументы pytest (см. docs/development.md, «Запуск в Docker»).

# Базовый образ закреплён точно: тег (версия Python и Debian) + digest.
# Обновление: docker buildx imagetools inspect python:<новый тег> → новый digest.
FROM python:3.14.11-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0

# Без .pyc в образе и без буферизации вывода (лог pytest виден сразу).
# pip: без кэша скачанных пакетов и без проверки своей версии.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Сначала только зависимости: пока requirements.txt не менялся, этот слой
# берётся из кэша, и правка кода не переустанавливает библиотеки.
# Только runtime-зависимости (без ruff, pre-commit, pip-tools); --require-hashes —
# каждый пакет сверяется с хэшем из lock-файла.
COPY requirements.txt .
RUN python -m pip install --require-hashes --no-deps -r requirements.txt

# Пользователь без прав root. Числовой UID: его можно переопределить
# при запуске (user: в compose), а системы оркестрации видят, что это не root.
# /reports — папка для отчётов, если её не подменяет том при запуске.
RUN groupadd --gid 10001 tester \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin tester \
    && mkdir /reports \
    && chown 10001:10001 /reports

# Код — последним слоем. Что попадает в образ, решает .dockerignore.
# Владелец файлов — root: пользователь тестов их только читает.
COPY . .

USER 10001:10001

# Кэш pytest (.pytest_cache) в образе не нужен: /app только для чтения.
ENTRYPOINT ["python", "-m", "pytest", "-p", "no:cacheprovider"]
