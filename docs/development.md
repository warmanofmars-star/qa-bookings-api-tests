# Разработка и запуск тестов

Подробная инструкция к автотестам API стенда **QA Bookings v3**: установка, запуск, отчёты, CI, хуки, зависимости. Краткое описание проекта — [README.ru.md](../README.ru.md). Покрытие требований, найденные дефекты и план — [COVERAGE.md](COVERAGE.md).

Команды выполняются из корня проекта, пути к файлам указаны от него же.

## Оглавление

- [Перед началом](#перед-началом)
- [Установка (один раз)](#установка-один-раз)
- [Запуск тестов (из корня проекта)](#запуск-тестов-из-корня-проекта)
- [Запуск в Docker](#запуск-в-docker)
- [Отчёт Allure](#отчёт-allure)
- [Jenkins (CI)](#jenkins-ci)
- [GitHub Actions (CI)](#github-actions-ci)
- [Разработка](#разработка)
  - [Установка (один раз, окружение включено)](#установка-один-раз-окружение-включено)
  - [Что проверяется](#что-проверяется)
  - [Хук перед push и стенд](#хук-перед-push-и-стенд)
  - [README на двух языках](#readme-на-двух-языках)
  - [Известные дефекты (сборки 3.0.0 и 3.1.0-rc)](#известные-дефекты-сборки-300-и-310-rc)
  - [Зависимости и lock-файлы](#зависимости-и-lock-файлы)
  - [Dependabot](#dependabot)

## Перед началом

1. Стенд запущен в папке `qa-bookings-advanced`: `docker compose up -d` (3.0.0); вместе с 3.1.0-rc — `docker compose --profile candidate up -d`.
2. Открываются http://localhost:8080 (Web UI) и http://localhost:8080/api-docs (Swagger UI).

Образы стенда приватные (учебный материал курса). Без доступа к ним запускаются только selftests: `python -m pytest selftests`.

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
| smoke: стенд жив, версия и тип сборки не противоречат друг другу (`/health`, `/ready`, `/api/info`) | `python -m pytest -m smoke` |
| тесты механизма проверок (без стенда) | `python -m pytest selftests` |

`python -m pytest` запускает только API-тесты из `tests/`. Папка `selftests/` проверяет сам механизм: проверку контракта, отложенную проверку, реестр известных дефектов, отчёт Allure и маскировку секретов. Стенд и сеть им не нужны.

Другой адрес стенда (3.1.0-rc — порт 8082):

| Система | Включить | Вернуть 8080 |
|---|---|---|
| Windows PowerShell | `$env:BASE_URL="http://localhost:8082"` | `Remove-Item Env:BASE_URL` |
| macOS | `export BASE_URL=http://localhost:8082` | `unset BASE_URL` |

## Запуск в Docker

Тесты можно запускать в контейнере, без Python и `.venv` на машине: нужен только Docker и запущенный стенд. На этом же основан запуск в CI (Jenkins, GitHub Actions).

Контейнер подключается к сети стенда (`qa-bookings-advanced_default`) и обращается к сервисам по именам: `api:3000` (3.0.0), `api-candidate:3000` (3.1.0-rc), `mongo:27017`. Порты хоста (8080, 8082, 27018) не нужны.

| Что делаем | Команда (из корня проекта) |
|---|---|
| собрать образ (один на обе сборки) | `docker compose -f compose.tests.yaml build tests-stable` |
| все тесты на 3.0.0 | `docker compose -f compose.tests.yaml run --rm tests-stable` |
| все тесты на 3.1.0-rc (с реестром известных дефектов; на 3.0.0 он тоже действует) | `docker compose -f compose.tests.yaml run --rm tests-rc` |
| один файл | `docker compose -f compose.tests.yaml run --rm tests-stable tests/test_auth.py` |
| отбор по имени | `docker compose -f compose.tests.yaml run --rm tests-rc -k overlap` |
| rc без реестра | `docker compose -f compose.tests.yaml run --rm tests-rc --no-known-defects` |
| пересобрать образ и сразу запустить | `docker compose -f compose.tests.yaml run --rm --build tests-stable` |
| тесты механизма проверок (без стенда и сети) | `docker run --rm --network none qa-bookings-api-tests:local selftests` |

- Всё после имени сервиса передаётся в `python -m pytest` как есть.
- Код выхода команды равен коду выхода pytest: `0` — всё прошло, `1` — есть упавшие тесты, `4` — стенд недоступен (см. ниже).
- Простой `docker compose -f compose.tests.yaml up` ничего не запускает: у сервисов есть профили, их запускают только явно, через `run`.
- `--rm` удаляет контейнер после прогона. Образ берёт код на момент сборки: после правки тестов добавьте `--build` (слой зависимостей возьмётся из кэша, пересоберётся только код).

**Отчёты.** JUnit XML лежит в `reports/`: `junit-stable.xml` и `junit-rc.xml`, у каждой сборки свой файл. Папка не попадает в git (`.gitignore`).

**Права на `reports/`.** Тесты в контейнере работают не от root, а от пользователя с UID 10001. Номер задаётся переменными `TESTS_UID` / `TESTS_GID`:

| Система | Что сделать |
|---|---|
| Windows, macOS (Docker Desktop) | ничего: Docker Desktop разрешает контейнеру создавать файлы в папке проекта |
| Linux | создать папку заранее и запускать от своего UID: `mkdir -p reports && export TESTS_UID=$(id -u) TESTS_GID=$(id -g)` |

В Jenkins это не нужно: там нет монтирования `./reports`, отчёты забирает `ci/run.sh` через `docker cp`.

На Linux папка проекта принадлежит вашему пользователю. Контейнер с чужим UID не может в неё писать, а если папки нет, Docker создаст её от root. Со своим UID отчёты принадлежат вам: их можно удалить без `sudo`, а Jenkins сможет очистить workspace. Docker Desktop запоминает владельца файла, созданного в контейнере. Если вы сменили `TESTS_UID`, старый отчёт с тем же именем не перезапишется: удалите папку `reports/`.

**Частые ошибки**

| Сообщение | Причина | Что делать |
|---|---|---|
| `network qa-bookings-advanced_default declared as external, but could not be found` | стенд не запущен или его сеть называется иначе | поднять стенд в `qa-bookings-advanced`: 3.0.0 — `docker compose up -d`, 3.1.0-rc — `docker compose --profile candidate up -d`; другое имя сети — посмотреть в `docker network ls` и задать `$env:STAND_NETWORK="<имя>"` (macOS/Linux: `export STAND_NETWORK=<имя>`) |
| `stand is not ready: http://api:3000/ready is unavailable …`, код выхода 4 | сеть есть, но контейнер API остановлен, ещё стартует или `BASE_URL` указывает не туда | `docker ps`: контейнеры стенда запущены (`Up`), mongo — `healthy`; нет контейнера rc — поднять: `docker compose --profile candidate up -d` в `qa-bookings-advanced`, 3.0.0 — `docker compose up -d`; проверить `BASE_URL` |
| `PermissionError: … /reports/junit-….xml` | у пользователя контейнера нет прав на `reports/` (Linux) или отчёт создан от другого UID | см. «Права на `reports/`» выше |
| `no service selected` | запущен `up` без имени сервиса | запускать через `run --rm tests-stable` / `tests-rc` |

Ранняя проверка стенда (`GET /ready`, один раз за прогон) работает и без Docker: при недоступном стенде `python -m pytest` выводит одно сообщение вместо сотни одинаковых ошибок. При `--collect-only` и в `selftests` проверки нет.

## Отчёт Allure

Отчёт создаётся только с ключом `--alluredir`; без него запуск ничего не пишет. Обе сборки складываются в одну папку и видны в одном отчёте. Для просмотра нужны Java и [Allure 2](https://allurereport.org/docs/install/) (команда `allure`).

Команды для PowerShell, из корня проекта с включённым окружением:

```powershell
# 1. Прогон 3.0.0; --clean-alluredir удаляет прошлые результаты
python -m pytest --alluredir allure-results --clean-alluredir

# 2. Прогон 3.1.0-rc в ту же папку, уже без --clean-alluredir
$env:BASE_URL="http://localhost:8082"; python -m pytest --alluredir allure-results; Remove-Item Env:BASE_URL

# 3. Проверка на секреты: 0 — чисто, 1 — найдено, 2 — папки нет или она пуста
python scripts/scan_report_secrets.py allure-results; $LASTEXITCODE

# 4. Открыть отчёт в браузере (остановить — Ctrl+C)
allure serve allure-results

# Или собрать в папку и открыть её
allure generate allure-results -o allure-report --clean; allure open allure-report
```

`index.html` двойным щелчком не откроется: отчёту нужен веб-сервер, его запускают `allure serve` и `allure open`. Без сервера открывается отчёт одним файлом: `allure generate allure-results -o allure-report --clean --single-file`; такой же GitHub Actions сохраняет в артефакт. Папки `allure-results/` и `allure-report/` не попадают в git и в Docker-образ.

**Готовый отчёт из CI.** Jenkins: ссылка **Allure Report** на странице сборки (последние 10 сборок). GitHub Actions: последний отчёт с `main` — на [GitHub Pages](https://warmanofmars-star.github.io/qa-bookings-api-tests/), без входа в GitHub; отчёт любого прогона, в том числе PR, — артефакт `allure-report` (7 дней), распаковать и открыть `index.html`. Во всех случаях результаты сначала проверяются на секреты: найдены — отчёта нет, сборка красная.

| Где в отчёте | Что там |
|---|---|
| Behaviors | правило (`BR-04. No overlapping bookings`, `§8. Authorization`) → тема файла → тест. Тест с двумя правилами виден в обоих |
| Suites | сборка → файл → тест |
| Categories | известные дефекты; нарушения контракта; сбои стенда и подготовки; падения тестов |
| шаги теста | `POST /api/bookings → 201` с вложениями Request и Response; тело длиннее 10 000 символов обрезано с пометкой. Опрос отчёта — один шаг с числом запросов. Раунд одновременных запросов — один шаг: Request и Response каждого запроса и вложение Timing |
| Set up / Tear down | запросы фикстур: вход, подготовка, уборка |

- **Известный дефект** — `skipped` с причиной и ссылкой на issue. «failure is different», «new contract violation» и «looks fixed» — `failed`, текст реестра в начале сообщения. Плавающий дефект не проявился — `passed`, последний шаг `Known defect #N was not reproduced in this run on <версия>` и ссылка на issue.
- **Сбой фикстуры** (подготовка, уборка) — `broken`, а не `failed`: проверка теста ни при чём.
- **Названия правил** — в `data/requirements.py`. Неизвестный номер в `@pytest.mark.br(...)` останавливает запуск с ошибкой.
- **Повтор прогона** в ту же папку без `--clean-alluredir` виден в отчёте как retry; тесты разных сборок не смешиваются.
- **Секреты** (токены, `Authorization`, пароли) заменяются на `***` до записи на диск (`utils/masking.py`). В консоли сообщения прежние, поэтому вывод терминала публиковать нельзя. Перед тем как отдать отчёт кому-либо, запустите проверку из шага 3.

## Jenkins (CI)

`Jenkinsfile` на каждую сборку поднимает свой чистый стенд (`compose.ci.yaml`: 3.0.0, 3.1.0-rc, mongo в памяти, своя сеть), гоняет selftests и тесты на обеих сборках, публикует JUnit и отчёт Allure и всё за собой удаляет. Рабочий стенд `qa-bookings-advanced` не затрагивается. Вся логика — в `ci/run.sh` (POSIX sh), его же можно вызвать вручную:

```sh
export COMPOSE_PROJECT_NAME=qabt-ci-manual   # префикс qabt-ci- обязателен
sh ci/run.sh prepare && sh ci/run.sh build && sh ci/run.sh selftests
sh ci/run.sh stable; sh ci/run.sh rc; sh ci/run.sh report; sh ci/run.sh down
```

Коды: `0` — успех, `1` — есть упавшие тесты, `2` — сбой инфраструктуры. У `report` (общие результаты Allure и проверка на секреты) свои: `0` — можно публиковать, `1` — найдены секреты, `2` — проверка не выполнена, `3` — результатов нет. Настройка job, плагин Allure, вебхук и статусы — [jenkins-setup.md](jenkins-setup.md).

## GitHub Actions (CI)

`api-tests.yml` делает то же, что Jenkins: свой стенд из `compose.ci.yaml` на раннере GitHub, команды `ci/run.sh`. Образы стенда берутся из приватного пакета `ghcr.io` по digest (вход токеном из секрета `GHCR_READ_TOKEN`, только чтение). Две независимые job: **3.0.0 (gate)** и **3.1.0-rc**; падение одной не отменяет другую.

| Проверка | Когда | Где | Что |
|---|---|---|---|
| хук pre-commit / pre-push | `git commit` / `git push` | ваш компьютер | ruff и проверки файлов; перед push — все тесты на рабочем стенде (см. [«Разработка»](#разработка)) |
| `lint.yml` | pull request, push в `main` | GitHub, без стенда | хуки стадии commit, `pytest --collect-only`, selftests |
| `api-tests.yml` | pull request, push в `main`, вручную (Actions → api-tests → Run workflow) | GitHub, свой стенд на раннере | тесты на 3.0.0 и 3.1.0-rc, JUnit XML, сводка, отчёт Allure; на `main` — публикация отчёта на GitHub Pages |
| Jenkins | push в ветку job (вебхук через ngrok), вручную | локальный Jenkins, свой стенд в Docker хоста | selftests, тесты на 3.0.0 и 3.1.0-rc, JUnit, отчёт Allure ([jenkins-setup.md](jenkins-setup.md)) |

- В PR ветка проверяется только событием `pull_request`: push в ветку не запускает workflow второй раз. Новый push в тот же PR отменяет его прошлый прогон; прогоны `main` не отменяются.
- PR из форка: идёт только `lint.yml`, job тестов и Allure report пропускаются — секреты форкам не передаются, образы стенда им недоступны ([подробно](github-actions.md#какие-прогоны-идут)).
- Результат job: зелёный — код `0`; красный — любой другой код. Причина в аннотации: «Упавшие тесты» (код `1`) или «Сбой инфраструктуры» (код `2`: нет или просрочен `GHCR_READ_TOKEN`, образ не скачан, стенд не поднялся, нет отчёта).
- Сводка (вкладка прогона → Summary): passed / failed / xfailed и список упавших тестов. Нет отчёта — так и написано, без «0 упавших».
- JUnit XML — артефакт `junit-stable` / `junit-rc`, хранится 7 дней, загружается и при упавших тестах.
- Отчёт Allure — артефакт `allure-report`, 7 дней, ссылка в сводке; собирается и при упавших тестах. На `main` отчёт ещё и публикуется на GitHub Pages, если есть полные результаты обеих сборок и в них нет секретов. Подробно — [github-actions.md](github-actions.md#живой-отчёт-на-github-pages).
- Новая версия стенда: загрузить образ в `ghcr.io` и обновить digest в `api-tests.yml` — [github-actions.md](github-actions.md).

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
| `git commit` | ruff (с автоисправлением), ruff format, лишние пробелы, перевод строки в конце файла, окончания строк LF, синтаксис YAML, маркеры конфликтов слияния, большие файлы; при правке README — что английская и русская версии согласованы (`scripts/check_translations.py`) |
| `git push` | все тесты: `python -m pytest -q` на стенде по умолчанию (3.0.0, порт 8080); `BASE_URL` из терминала не учитывается |
| GitHub Actions, `lint.yml` | хуки стадии commit, `pytest --collect-only` (тесты импортируются и собираются) и `pytest selftests` (механизм проверок); API-тесты — в `api-tests.yml` (см. [«GitHub Actions (CI)»](#github-actions-ci)) |

Если хук что-то исправил (ruff, пробелы), коммит останавливается: проверьте изменения, `git add` и повторите коммит.

Проверить всё вручную: `pre-commit run --all-files` (только стадия commit) и `pre-commit run --hook-stage pre-push --all-files` (тесты).

### Хук перед push и стенд

Перед прогоном хук проверяет, что стенд отвечает (API и MongoDB). Если стенд не запущен, push останавливается с подсказкой: `docker compose up -d` в папке `C:\qa\qa-bookings-advanced`. Упавшие тесты тоже останавливают push.

Осознанно запушить без тестов (например, правку только документации): `git push --no-verify`.

### README на двух языках

`README.md` (английский) и `README.ru.md` (русский) меняются вместе:

1. Внести правку в обе версии.
2. Записать новые отпечатки: `python scripts/check_translations.py --update`.
3. Закоммитить оба файла.

Без `--update` коммит остановится: в конце `README.md` лежит комментарий с отпечатками обеих версий, и правка любой из них делает его устаревшим. Скрипт сравнивает заголовки, таблицы, фрагменты в обратных кавычках, блоки кода, адреса ссылок и числа; если они расходятся, `--update` откажется записывать отпечатки. Смысл перевода он не проверяет: это делаете вы перед `--update`.

Коды: `0` — согласовано, `1` — расхождение, `2` — ошибка запуска или формата.

### Известные дефекты (сборки 3.0.0 и 3.1.0-rc)

Часть тестов падает из-за уже заведённых issue: на 3.1.0-rc — много, на 3.0.0 — шесть (#26, вход с e-mail неверного формата, и #34–#36, одновременные запросы; все они есть и на rc). Реестр `tests/known_defects.yaml` отделяет эти «знакомые» падения от новых. Версию сборки плагин берёт из `GET /api/info`; запись действует только на сборках из её `builds`, на сборке, которой нет ни в одной записи, реестр ничего не меняет.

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
| в таблице по дефектам: `not reproduced` и строка `<тест>: #N not reproduced`; тест `PASSED` | тест прошёл, но дефект плавающий (`intermittent: true`): в этом прогоне он не проявился | одного прогона мало, ничего не делать; повторяется из прогона в прогон — проверить исправление длинным прогоном (ниже) |
| предупреждение `KnownDefectsWarning: … is not among collected tests` | в реестре node id, которого нет среди тестов (переименовали или удалили тест) | поправить node id в реестре |

В конце прогона — таблица по дефектам: сколько тестов xfailed / unexpected (причина другая) / new (новое нарушение рядом) / fixed / not reproduced.

**Плавающие дефекты (`intermittent: true`).** Гонка срабатывает не в каждом прогоне, поэтому прохождение такого теста не доказывает, что дефект исправлен: тест остаётся `passed`, сборка — зелёной. Падения проверяются так же строго, как у остальных записей: другая причина, новое нарушение контракта и ошибка замера — красные.

Ставить `intermittent` можно только дефекту, который зависит от времени, то есть от того, как совпали запросы (сейчас это #34–#36). Если тест падает то так, то иначе из-за данных, порядка тестов или стенда, надо чинить тест, а не ставить поле. Допустимы только `true` и `false`; другое значение останавливает запуск.

**Как подтвердить исправление гонки.** По умолчанию тест играет до 20 засчитанных раундов и останавливается на первом нарушении. Другое число задаёт `CONCURRENCY_ROUNDS` (целое, от 1); неверное значение останавливает запуск до тестов. Длинный прогон без реестра, чтобы видеть настоящий исход:

```
$env:CONCURRENCY_ROUNDS="100"; python -m pytest tests/test_concurrency.py --no-known-defects; Remove-Item Env:CONCURRENCY_ROUNDS
docker compose -f compose.tests.yaml run --rm -e CONCURRENCY_ROUNDS=100 tests-stable tests/test_concurrency.py --no-known-defects
```

Нужный тест прошёл все 100 раундов на каждой сборке, где дефект должен быть исправлен, — закрыть issue и убрать запись из реестра (или только исправленную сборку из `builds`). После этого любое нарушение снова красное. Все 100 раундов пяти тестов занимают около минуты; пока дефект есть, прогон кончается за секунды.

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

### Dependabot

Раз в месяц, 1-го числа в 09:00 (Asia/Jerusalem), бот проверяет версии и открывает PR; первая проверка — сразу после появления `.github/dependabot.yml` в `main`. Автомерж не включён.

| Что | Какие PR |
|---|---|
| прямые зависимости Python | минорные и исправления — один PR `chore(deps): …` на оба lock-файла; каждая мажорная — отдельно; `ruff` — всегда отдельно |
| GitHub Actions | один PR `ci(deps): …`. Actions закреплены мажорным тегом (`@v7`), поэтому PR будет только о новой мажорной версии |
| базовый образ в `Dockerfile` | `chore(deps): …`: патчи Python 3.14.x и новый digest того же тега |
| хуки `pre-commit-hooks` | `chore(deps): …` |

**Бот не обновляет, это делаем руками:**

- Python 3.14 → 3.15: `Dockerfile`, `lint.yml`, `.venv` и пересборка lock-файлов;
- образы стенда (digest в `api-tests.yml`) и Allure (`ALLURE_VERSION` + `ALLURE_SHA256`) — [github-actions.md](github-actions.md);
- `mongo:7` и всё остальное в `compose.*.yaml`;
- непрямые зависимости Python (`certifi`, `urllib3` и другие): сами по себе PR не получают, обновить — `pip-compile` с `--upgrade`;
- `rev` у `ruff-pre-commit` — см. ниже.

**Принять PR:** прочитать список изменений (у мажорных — changelog), дождаться зелёных `lint` и `api-tests`, слить. После слияния PR с Python выполнить `python -m pip install -r requirements-dev.txt`. Jenkins собирает только ветку своей job, PR бота он не проверяет.

**PR красный:**

| Где | Что делать |
|---|---|
| `lint`, `ruff versions differ` | ожидаемо для PR с ruff: в ветке PR поставить в `.pre-commit-config.yaml` версию `rev` из сообщения. Если новый ruff нашёл ошибки или иначе форматирует код — исправить там же |
| шаг «Вход в ghcr.io»: секрет пуст или `denied` | нет или просрочен `GHCR_READ_TOKEN` в разделе секретов **Dependabot** (секретов Actions бот не видит) — [github-actions.md](github-actions.md#частые-ошибки), «Частые ошибки» |
| «Упавшие тесты» | сравнить с последним прогоном `main`. Там зелёно — дело в новой версии: исправить код в этой же ветке или отказаться от версии |
| «Сбой инфраструктуры» | перезапустить job |
| конфликт с `main` | комментарий `@dependabot rebase` |

После вашего коммита в ветку бот перестаёт сам её обновлять; `@dependabot recreate` соберёт PR заново и **сотрёт** ваши правки. Отказаться от версии: `@dependabot ignore this major version` (или `minor` / `patch`), в групповом PR — `@dependabot ignore <пакет> major version`. Журнал бота: Insights → Dependency graph → Dependabot.
