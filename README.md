# QA Bookings API Tests

Учебный проект автоматизации API для стенда **QA Bookings v3**.

Проект создан на уроке и дальше развивается самостоятельно. Покрытие требований, найденные дефекты и план — в `docs/COVERAGE.md`.

## Перед началом

1. Стенд запущен: `docker compose up -d` в папке `qa-bookings-advanced`.
2. Открываются http://localhost:8080 (Web UI) и http://localhost:8080/api-docs (Swagger UI).

Подробная подготовка — `SETUP_WINDOWS.md` или `SETUP_MACOS.md`.

## Установка (один раз)

| Шаг | Windows (PowerShell) | macOS (Terminal) |
|---|---|---|
| папка проекта | `cd C:\qa\qa-bookings-api-tests` | `cd ~/qa/qa-bookings-api-tests` |
| создать окружение | `python -m venv .venv` | `python3 -m venv .venv` |
| включить окружение | `.\.venv\Scripts\Activate.ps1` | `source .venv/bin/activate` |
| установить библиотеки | `python -m pip install -r requirements.txt` | `python -m pip install -r requirements.txt` |

PyCharm: File → Open → эта папка; интерпретатор проекта — `.venv\Scripts\python.exe` (Windows) или `.venv/bin/python` (macOS).

## Запуск тестов (из корня проекта)

| Что запускаем | Команда |
|---|---|
| все тесты | `python -m pytest` |
| один файл | `python -m pytest tests/test_auth.py` |
| один тест | `python -m pytest tests/test_auth.py::test_admin_login_success` |
| тесты механизма проверок (без стенда) | `python -m pytest selftests` |

`python -m pytest` запускает только API-тесты из `tests/`. Папка `selftests/` проверяет сам механизм: проверку контракта, отложенную проверку и реестр известных дефектов. Стенд и сеть им не нужны.

Другой адрес стенда (с части 6 урока):

| Система | Включить | Вернуть 8080 |
|---|---|---|
| Windows PowerShell | `$env:BASE_URL="http://localhost:8082"` | `Remove-Item Env:BASE_URL` |
| macOS | `export BASE_URL=http://localhost:8082` | `unset BASE_URL` |

## Разработка

Инструменты качества кода: **ruff** (линтер и форматирование, настройки в `pyproject.toml`), **pre-commit** (проверки перед коммитом и push), **pip-tools** (lock-файлы зависимостей).

### Установка (один раз, окружение включено)

```
python -m pip install -r requirements-dev.txt
pre-commit install --hook-type pre-commit --hook-type pre-push
```

`requirements-dev.txt` включает и библиотеки тестов, и инструменты. Хуки ставятся в `.git/hooks` и дальше работают сами, без включённого окружения: из PowerShell, Git Bash и Git в PyCharm.

### Что проверяется

| Когда | Что |
|---|---|
| `git commit` | ruff (с автоисправлением), ruff format, лишние пробелы, перевод строки в конце файла, окончания строк LF, синтаксис YAML, маркеры конфликтов слияния, большие файлы |
| `git push` | все тесты: `python -m pytest -q` на стенде по умолчанию (3.0.0, порт 8080); `BASE_URL` из терминала не учитывается |
| GitHub Actions | хуки стадии commit, `pytest --collect-only` (тесты импортируются и собираются; стенда там нет) и `pytest selftests` (механизм проверок) |

Если хук что-то исправил (ruff, пробелы), коммит останавливается: проверьте изменения, `git add` и повторите коммит.

Проверить всё вручную: `pre-commit run --all-files` (только стадия commit) и `pre-commit run --hook-stage pre-push --all-files` (тесты).

### Хук перед push и стенд

Перед прогоном хук проверяет, что стенд отвечает (API и MongoDB). Если стенд не запущен, push останавливается с подсказкой: `docker compose up -d` в папке `C:\qa\qa-bookings-advanced`. Упавшие тесты тоже останавливают push.

Осознанно запушить без тестов (например, правку только документации): `git push --no-verify`.

### Известные дефекты (сборка 3.1.0-rc)

На 3.1.0-rc часть тестов падает из-за уже заведённых issue. Реестр `tests/known_defects.yaml` отделяет эти «знакомые» падения от новых. Версию сборки плагин берёт из `GET /api/info`; на 3.0.0 записей нет, и реестр ничего не меняет.

У записи два вида шаблонов: `match` — первичная причина падения (текст исключения теста), `contract` — нарушения контракта, которые вызывает дефект. Тест становится xfailed, только если причина известна **и** каждое нарушение контракта в тесте объяснено полем `contract` какой-либо записи, действующей на этой сборке. Проверка контракта сообщает все нарушения ответа, а не первое: новое нарушение рядом с известным не теряется.

```
$env:BASE_URL="http://localhost:8082"; python -m pytest -rxXf; Remove-Item Env:BASE_URL
```

| В отчёте | Что значит | Что делать |
|---|---|---|
| `XFAIL … known defect #N: …` | первичная причина известна (совпал `match`, или тест упал только на контракте и нарушение совпало с `contract` его записи), и все нарушения контракта в тесте объяснены | ничего: дефект известен, issue открыт |
| `FAILED` + секция `Known defects`: `expected known defect #N, but the failure is different — investigate` | тест из реестра упал, но не так, как записано. Нарушение из секции «Contract violations» не объясняет падение на собственной проверке теста | разобрать падение: новый дефект (завести issue) или дефект изменился (уточнить `match` / `contract`) |
| `FAILED` + секция `Known defects`: `new contract violation next to known defect #N — investigate` и список нарушений | причина известна, но в тесте есть нарушение контракта, которое не объясняет ни одна запись | разобрать каждое нарушение из списка: новый дефект — завести issue и запись |
| `FAILED … #N looks fixed on <версия>: test passed …` | тест из реестра прошёл | проверить исправление, закрыть issue, убрать тест (или всю запись) из реестра |
| предупреждение `KnownDefectsWarning: … is not among collected tests` | в реестре node id, которого нет среди тестов (переименовали или удалили тест) | поправить node id в реестре |

В конце прогона — таблица по дефектам: сколько тестов xfailed / unexpected (причина другая) / new (новое нарушение рядом) / fixed.

Отключить реестр (все тесты показывают реальный результат, например для отладки): `python -m pytest --no-known-defects` или `$env:KNOWN_DEFECTS="off"` (вернуть: `Remove-Item Env:KNOWN_DEFECTS`).

### Зависимости и lock-файлы

| Файл | Что в нём |
|---|---|
| `requirements.in` | прямые зависимости тестов, без жёстких версий (только нижние границы) |
| `requirements-dev.in` | инструменты разработчика; общие пакеты — тех же версий, что в `requirements.txt` |
| `requirements.txt`, `requirements-dev.txt` | lock-файлы: точные версии всех пакетов и хэши. Руками не правим |

Добавить зависимость или обновить версии — правим `.in` и пересобираем оба lock-файла (сначала runtime, потом dev):

```
pip-compile --allow-unsafe --generate-hashes --strip-extras requirements.in
pip-compile --allow-unsafe --generate-hashes --strip-extras requirements-dev.in
python -m pip install -r requirements-dev.txt
```

Обновить всё до свежих версий: те же команды с `--upgrade`. Точная команда сборки записана в шапке каждого lock-файла.
