# QA Bookings API Tests

[English](README.md) | Русский

[![lint](https://github.com/warmanofmars-star/qa-bookings-api-tests/actions/workflows/lint.yml/badge.svg?branch=main)](https://github.com/warmanofmars-star/qa-bookings-api-tests/actions/workflows/lint.yml)
[![api-tests](https://github.com/warmanofmars-star/qa-bookings-api-tests/actions/workflows/api-tests.yml/badge.svg?branch=main)](https://github.com/warmanofmars-star/qa-bookings-api-tests/actions/workflows/api-tests.yml)

**[Живой отчёт Allure](https://warmanofmars-star.github.io/qa-bookings-api-tests/)**: результаты последнего опубликованного прогона на `main`, обе сборки.

Автотесты API для QA Bookings — системы бронирования отеля на 50 номеров.
QA Bookings — учебное приложение, а не настоящий продукт. Я начал этот проект на курсе по автоматизации тестирования, а потом продолжил его самостоятельно.
Тесты написаны по принципу чёрного ящика: ожидаемые результаты взяты из требований и контракта OpenAPI, а не из кода сервера. Документ с требованиями, `REQUIREMENTS.md`, — материал курса, поэтому его намеренно нет в этом репозитории.

## Что проверяется

| Область | Примеры проверок |
|---|---|
| Бронирования | правила полей, 1–30 ночей, вместимость номера, пересечение дат, расчёт цены на сервере, переходы статусов |
| Права доступа | аноним, владелец, другой пользователь и админ для каждой операции с бронированием; чужое бронирование возвращает `404` |
| Авторизация | регистрация, вход, повторный e-mail, поддельные и неподписанные токены |
| Номера | список номеров, фильтры, доступность на заданные даты |
| Поиск | фильтры, сортировка, пагинация, неверные параметры |
| Статистика | счётчики и выручка до и после создания, смены статуса и удаления |
| Отчёты | асинхронный отчёт CSV: заказать, дождаться, скачать, проверить строки и столбцы |
| Сервис | состояние, готовность, сведения о сборке, опубликованная спецификация API |
| База данных | созданное бронирование сохраняется в MongoDB, у изменённого верны значения и типы, удалённое — исчезает |
| Одновременные запросы | два запроса сразу на один слот, одну смену статуса или один e-mail: успешен только один |

Полная карта правил и тестов — в [docs/COVERAGE.md](docs/COVERAGE.md).

## Чем интересен проект

- **Проверка контракта внутри клиентов API.** Ответы сверяются с [контрактом OpenAPI](contracts/openapi.yaml). Тест сначала сообщает о нарушенном бизнес-правиле, а после него — о нарушениях контракта: [utils/contract.py](utils/contract.py), [tests/contract_check.py](tests/contract_check.py).
- **Реестр известных дефектов.** Тест получает `xfail`, только если падает по записанной причине. Если он падает иначе или начал проходить, прогон красный. Единственное исключение — дефекты, которые зависят от времени (#34, #35, #36): если такой тест прошёл, прогон остаётся зелёным, а в сводке написано «not reproduced»: [tests/known_defects.yaml](tests/known_defects.yaml), [tests/known_defects.py](tests/known_defects.py).
- **Две сборки, один набор тестов.** Одни и те же тесты запускаются на стабильной сборке 3.0.0 и на релиз-кандидате 3.1.0-rc: [compose.tests.yaml](compose.tests.yaml).
- **Попарное тестирование поиска.** 36 строк покрывают все пары значений 8 факторов (пользователь, фильтры, сортировка, страница). Ожидаемую страницу вычисляет небольшая модель: [data/search_pairwise.csv](data/search_pairwise.csv), [utils/search_model.py](utils/search_model.py).
- **Проверки в MongoDB.** После `DELETE` тест ищет документ в базе данных. Эта проверка ловит дефект #6. После `PATCH` и `PUT` он сравнивает значения и типы — так пойман #37: [tests/test_bookings_db.py](tests/test_bookings_db.py).
- **Одновременные запросы.** Два запроса стартуют вместе из отдельных потоков. Раунд засчитан, только если последний запрос ушёл раньше, чем пришёл первый ответ, поэтому медленный старт не сойдёт за исправный сервер. Эти тесты нашли #34, #35 и #36 на обеих сборках: [tests/test_concurrency.py](tests/test_concurrency.py), [utils/concurrency.py](utils/concurrency.py).
- **Тесты для кода тестов.** `selftests` проверяют проверку контракта, реестр, модель поиска и не только. Сервер им не нужен: [selftests/](selftests/).
- **Секреты в результатах Allure замаскированы.** Токены и пароли заменяются до записи файлов. Отдельный скрипт проверяет результаты, прежде чем CI опубликует отчёт: [utils/masking.py](utils/masking.py), [scripts/scan_report_secrets.py](scripts/scan_report_secrets.py).

## Найденные дефекты

| Issue | Что происходит | Сборка | Нарушенное правило |
|---|---|---|---|
| [#1](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/1) | `totalPrice` в `GET /api/bookings/{id}` — строка | 3.1.0-rc | BR-05 (цену считает сервер), контракт |
| [#2](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/2) | Ошибки валидации в `POST /api/bookings` не соответствуют формату `ErrorResponse` | 3.1.0-rc | BR-11 (единый формат ошибок) |
| [#3](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/3) | Принимается бронирование, где `checkOut` равен `checkIn` (0 ночей) | 3.1.0-rc | BR-02 (допустимый период) |
| [#6](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/6) | `DELETE` оставляет документ в MongoDB (мягкое удаление) | 3.1.0-rc | BR-09 (физическое удаление) |
| [#10](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/10) | Частичное пересечение дат принимается при создании, `PATCH` и `PUT` | 3.1.0-rc | BR-04 (без пересечений) |
| [#12](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/12) | Пользователь может прочитать чужое бронирование по id | 3.1.0-rc | BR-08 (доступ к данным) |
| [#13](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/13) | У элементов `GET /api/bookings` нет поля `createdAt` | 3.1.0-rc | контракт |
| [#20](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/20) | `GET /api/statistics` учитывает удалённые бронирования | 3.1.0-rc | BR-09 (физическое удаление), BR-10 (статистика) |
| [#26](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/26) | Вход с e-mail неверного формата возвращает `401` вместо `400` | 3.0.0, 3.1.0-rc | §8 (авторизация), BR-11, контракт |
| [#34](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/34) | Два одновременных запроса `POST`, `PATCH` или `PUT` бронируют один номер на одни даты | 3.0.0, 3.1.0-rc | BR-04 (без пересечений) |
| [#35](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/35) | Две одновременные регистрации с одним e-mail создают двух пользователей | 3.0.0, 3.1.0-rc | §8 (авторизация), контракт |
| [#36](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/36) | Два одновременных запроса на подтверждение одного бронирования оба возвращают `200` | 3.0.0, 3.1.0-rc | BR-06 (переходы статусов) |
| [#37](https://github.com/warmanofmars-star/qa-bookings-api-tests/issues/37) | `PATCH` сохраняет `roomNumber` и `guests` в MongoDB строками, поэтому проверка пересечений и фильтр по номеру не видят перенесённое бронирование | 3.1.0-rc | BR-04 (без пересечений), §6 (поиск) |

## Текущие результаты

Самые свежие числа — в [живом отчёте Allure](https://warmanofmars-star.github.io/qa-bookings-api-tests/). В таблице — результаты на 26 декабря 2026 года, из [docs/COVERAGE.md](docs/COVERAGE.md):

| Сборка | Тесты | Прошли | xfailed | Упали |
|---|---|---|---|---|
| 3.0.0 | 521 | 515 | 6 | 0 |
| 3.1.0-rc | 521 | 442 | 79 | 0 |

Здесь `xfailed` означает «известный дефект всё ещё на месте», а не нестабильный тест. Число `xfailed` может быть чуть меньше, если гонка (#34, #35, #36) в прогоне не воспроизвелась: такой тест считается прошедшим. Один дефект может затронуть много тестов: на один только #2 приходится 47 из 79.

## Технологии

Python 3.14, pytest, requests, jsonschema, PyMongo, Allure, Docker Compose, GitHub Actions, Jenkins, ruff, pre-commit, pip-tools, Dependabot.

## CI

```mermaid
flowchart LR
    A[pre-push hook] --> B[GitHub Actions]
    B --> C[merge to main]
    C --> D[GitHub Actions on main]
    D --> E[Allure report on GitHub Pages]
    C --> F[local Jenkins]
    F --> G[Allure report in Jenkins]
    D --> H[Telegram]
    F --> H
```

Хук pre-push запускает все API-тесты на локальной сборке 3.0.0. GitHub Actions для каждого pull request запускает линтеры, selftests и API-тесты на обеих сборках. После слияния тесты идут ещё раз на `main`, и GitHub Actions публикует отчёт Allure на GitHub Pages, в том числе при упавших тестах. Вебхук запускает те же тесты в локальном Jenkins, который хранит свой отчёт Allure у себя. Каждый прогон GitHub Actions, включая pull request, ещё и сохраняет отчёт как артефакт. Обе системы CI отправляют результаты в Telegram; для pull request сообщение приходит, только если что-то упало.

## Структура проекта

| Папка | Содержимое |
|---|---|
| `.github/` | workflows GitHub Actions и настройки Dependabot |
| `api/` | клиенты API |
| `ci/` | скрипты, общие для Jenkins и GitHub Actions |
| `contracts/` | контракт OpenAPI |
| `data/` | тестовые данные, таблица номеров, таблица попарного тестирования |
| `db/` | доступ к MongoDB |
| `docs/` | документация |
| `scripts/` | хук pre-push, поиск секретов и проверка перевода |
| `selftests/` | тесты для кода тестов |
| `tests/` | API-тесты, плагины pytest, реестр известных дефектов |
| `utils/` | проверка контракта, маскировка, модели и вспомогательные функции |

## Запуск тестов

**Docker-образы приложения приватные: это учебный материал курса. Без доступа к ним можно запустить только selftests.**

Selftests с нуля (Python 3.14):

```sh
git clone https://github.com/warmanofmars-star/qa-bookings-api-tests.git
cd qa-bookings-api-tests
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pytest selftests
```

Когда приложение запущено на `http://localhost:8080`:

```sh
python -m pytest            # все API-тесты
python -m pytest -m smoke   # быстрая проверка
```

Docker, вторая сборка и Allure описаны в [docs/development.md](docs/development.md).

## Известные ограничения

- Просроченный токен не проверяется: нужен секрет подписи или стенд с коротким сроком жизни токена.
- `/ready` при недоступной базе данных не проверяется.
- `POST /api/testing/reset` не проверяется, потому что он удаляет все данные.
- Некоторые правила в спецификации сформулированы неясно. Они собраны в списке [открытых вопросов](docs/COVERAGE.md#5-open-questions-to-the-specification).

## Как ведётся разработка

Изменения делаются в ветках и вливаются через pull request. Для нового дефекта сначала заводится issue на GitHub и только потом — запись в реестре.
Код написан с помощью ИИ-агента (Claude Code). Планирование, ревью и слияние — за мной.
Контракт API, `contracts/openapi.yaml`, написала преподавательница курса; он используется с её разрешения.

## Документация

- [Карта покрытия, открытые вопросы и дефекты](docs/COVERAGE.md)
- [Руководство по разработке](docs/development.md)
- [Настройка Jenkins](docs/jenkins-setup.md)
- [GitHub Actions: образы, отчёты и уведомления](docs/github-actions.md)

## Лицензия

Код в этом репозитории распространяется под лицензией [Apache License 2.0](LICENSE).

- `contracts/openapi.yaml` написала преподавательница курса, под эту лицензию он не попадает.
- Docker-образы приложения не публикуются.
