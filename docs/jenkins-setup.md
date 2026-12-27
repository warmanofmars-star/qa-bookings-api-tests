# Jenkins: настройка job

Пайплайн описан в `Jenkinsfile`, вся логика — в `ci/run.sh`. На каждую сборку поднимается свой чистый стенд из `compose.ci.yaml` (API 3.0.0, API 3.1.0-rc, mongo с данными в памяти, своя сеть проекта). Рабочий стенд `qa-bookings-advanced` сборка не трогает: у неё другое имя compose-проекта, другая сеть и нет портов хоста.

## Что нужно на Jenkins

- Docker CLI и Compose в контейнере Jenkins, доступ к Docker хоста через `/var/run/docker.sock`.
- Образы стенда в Docker хоста: `qa-bookings-advanced:3.0.0`, `qa-bookings-advanced:3.1.0-rc` (стадия Prepare проверяет). `mongo:7` при отсутствии скачивается.
- Плагины: Pipeline, Git, GitHub, JUnit, Credentials Binding, **Allure Jenkins Plugin** (`allure-jenkins-plugin`).
- Инструмент **Allure Commandline** — см. «Отчёт Allure» ниже.

Отчёты: Jenkins работает с Docker хоста, поэтому монтирование `./reports` указывало бы на папку хоста, а не на workspace. Его нет: `ci/run.sh` забирает JUnit XML и результаты Allure из контейнера тестов через `docker cp` в `reports/` workspace.

## Доступ к репозиторию

Репозиторий публичный, прочитать его можно и без токена. Токен всё равно оставлен: анонимные запросы GitHub ограничивает строже, чем запросы со входом, а если репозиторий снова закроют, job не придётся менять. Прав на запись у токена нет.

1. GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token:
   - Repository access: **Only select repositories** → этот репозиторий;
   - Permissions → Repository permissions → **Contents: Read-only** (Metadata: Read-only добавится сам);
   - срок действия — ограниченный.
2. Jenkins → Manage Jenkins → Credentials → System → Global credentials → Add Credentials:
   - Kind: **Username with password**;
   - Username: ваш логин GitHub; Password: токен;
   - ID: **`github-qa-bookings`**.

Токен вводится только в форму Jenkins: не в Jenkinsfile, не в README, не в чат и не в git.

## Создание job

1. New Item → имя, например `qa-bookings-api-tests` → **Pipeline** → OK.
2. Build Triggers: **GitHub hook trigger for GITScm polling** (то же задаёт `githubPush()` в Jenkinsfile после первой сборки).
3. Pipeline → Definition: **Pipeline script from SCM**:
   - SCM: Git; Repository URL: `https://github.com/<владелец>/qa-bookings-api-tests.git`;
   - Credentials: `github-qa-bookings`;
   - Branch Specifier: `*/main` (или нужная ветка);
   - Script Path: `Jenkinsfile`.
4. Save → **Build Now**: первая сборка регистрирует триггер из Jenkinsfile.
5. После смены Branch Specifier один раз запустить сборку вручную: при push Jenkins проверяет ветку прошлой сборки, а не новую настройку.

## Вебхук GitHub через ngrok

Jenkins доступен на хосте по порту 8081; GitHub до него не достучится без туннеля.

1. Установить ngrok и войти (`ngrok config add-authtoken …` — токен ngrok тоже никуда не записывать).
2. Запустить туннель на постоянный dev-домен аккаунта (Dashboard → Domains): `ngrok http 8081 --url https://<домен>.ngrok-free.dev`.
   Туннель общий с другими job этого Jenkins: если он уже запущен, второй не нужен — вебхуки всех репозиториев идут на тот же адрес.
3. GitHub → репозиторий → Settings → Webhooks → Add webhook:
   - Payload URL: `https://<домен>.ngrok-free.dev/github-webhook/` (со слешем в конце);
   - Content type: `application/json`;
   - Events: **Just the push event**.
4. Проверка: Recent Deliveries → ответ `200`; после push в Jenkins появляется сборка «Started by GitHub push».

Dev-домен постоянный: Payload URL настраивается один раз и после перезапуска ngrok не меняется. Пока туннель не запущен, вебхуки не доходят (в Recent Deliveries — ошибка); после запуска их можно отправить повторно (Redeliver).

## Отчёт Allure

Настройка один раз на Jenkins (общая для всех job; если отчёт Allure уже строит другая job, всё готово):

1. Manage Jenkins → Plugins → **Allure Jenkins Plugin**.
2. Manage Jenkins → Tools → **Allure** (Allure Commandline): одна установка, Install automatically, политика версии **Recommended Allure 2**. Allure 3 запускается на Node.js, которому нужна библиотека `libatomic1`; в образе Jenkins её нет.

`Jenkinsfile` не называет ни имя, ни версию инструмента: плагин берёт установку из Tools.

Как строится отчёт (стадия Allure report, выполняется и при упавших тестах):

1. `ci/run.sh report` складывает `reports/allure-results-stable/` и `reports/allure-results-rc/` в `reports/allure-results/`. Есть результаты только одной сборки — отчёт будет по ней.
2. Та же команда ищет секреты (`scripts/scan_report_secrets.py` в образе тестов, без сети). В логе — файл и вид секрета, без значения.
3. Плагин публикует только проверенную папку. Ссылка **Allure Report** — на странице сборки; в блоке Environment — обе сборки стенда и `ci.build` (имя job и номер сборки Jenkins).
4. В `post` папки результатов и `allure-report` удаляются из workspace: отчёт уже лежит в папке сборки.

Отчёт хранится у последних **10** сборок (`artifactNumToKeepStr`), сами сборки с логом и JUnit — у последних 30. Jenkins наружу отчёт не публикует: его видят только пользователи этого Jenkins. Общедоступный [живой отчёт](https://warmanofmars-star.github.io/qa-bookings-api-tests/) публикует GitHub Actions: [github-actions.md](github-actions.md#живой-отчёт-на-github-pages).

## Уведомления в Telegram

В конце сборки, после уборки, `Jenkinsfile` отправляет сообщение через `ci/notify_telegram.sh` (тот же скрипт работает в [GitHub Actions](github-actions.md#уведомления-в-telegram); там же — как создать бота и узнать id чата).

**Credentials:** Manage Jenkins → Credentials → System → Global credentials → Add Credentials, дважды, Kind: **Secret text**:

| ID | Secret |
|---|---|
| `TG_BOT_TOKEN` | токен бота от @BotFather |
| `TG_CHAT_ID` | id чата |

Значения вводятся только в форму Jenkins: не в Jenkinsfile, не в git и не в чат.

**Когда приходит:** при любом результате (`SUCCESS`, `UNSTABLE`, `FAILURE`), кроме `ABORTED`. Сборка, прерванная по таймауту 30 минут, — тоже `ABORTED`, сообщения о ней нет.

**Что внутри:** результат, причины (те же, что в описании сборки), числа по Selftests, Stable и RC, ссылка на сборку. Плагин JUnit считает xfailed вместе со skipped. Ссылка — `BUILD_URL`: её адрес задаёт Manage Jenkins → System → Jenkins URL.

**Если не пришло:** на статус сборки это не влияет, причина — в конце лога.

| В логе | Что делать |
|---|---|
| `Сборка прервана: уведомление в Telegram не отправляется` | так и задумано: результат `ABORTED` |
| `ВНИМАНИЕ: уведомление в Telegram не отправлено: … Could not find credentials entry …` | завести credentials с точными ID из таблицы, в Global, вид Secret text |
| `ВНИМАНИЕ: … No such DSL method 'withCredentials'` | поставить плагин Credentials Binding |
| `telegram: ПРЕДУПРЕЖДЕНИЕ: …` | таблица в [github-actions.md](github-actions.md#если-не-пришло); вместо `TELEGRAM_TOKEN` и `TELEGRAM_TO` — `TG_BOT_TOKEN` и `TG_CHAT_ID` |

## Стадии и статусы

| Стадия | Команда | Если не прошла |
|---|---|---|
| Prepare | `ci/run.sh prepare`: версии, имя проекта, compose-конфигурация, образы стенда | FAILURE, остальное отменяется |
| Build | `ci/run.sh build`: образ `qa-bookings-api-tests-ci:latest`, до 3 попыток | FAILURE, остальное отменяется |
| Selftests | `ci/run.sh selftests`: тесты механизма, без сети | FAILURE, следующие стадии выполняются |
| Stable 3.0.0 (gate) | `ci/run.sh stable` (с реестром известных дефектов: на 3.0.0 — #26 и #34–#36, xfailed не роняет gate) | FAILURE, RC выполняется |
| RC 3.1.0-rc | `ci/run.sh rc` (с реестром известных дефектов) | код 1 → UNSTABLE, код 2 → FAILURE |
| Allure report | `ci/run.sh report`, затем шаг `allure` | результатов нет → только сообщение; секреты, сбой проверки или плагина → FAILURE, отчёта нет |
| post always | `ci/run.sh down`, удаление папок Allure из workspace, затем [уведомление в Telegram](#уведомления-в-telegram) | только предупреждение в логе |

Коды `ci/run.sh selftests` / `stable` / `rc`:

| Код | Значение |
|---|---|
| 0 | все тесты прошли |
| 1 | тесты шли, есть упавшие: свежий отчёт получен, тестов в нём больше 0 |
| 2 | сбой инфраструктуры: нет образа, стенд не поднялся, нет отчёта, другой код pytest (4 — стенд недоступен) |

Нет результатов Allure после прогона — предупреждение в логе, код тестов прежний.

Коды `ci/run.sh report`:

| Код | Значение |
|---|---|
| 0 | секретов нет, `reports/allure-results/` можно публиковать |
| 1 | найдены секреты; общая папка удалена |
| 2 | проверка не выполнена (нет образа тестов, сбой Docker, проверены не все файлы); общая папка удалена |
| 3 | результатов Allure нет ни у одной сборки |

Итоговый статус сборки — худший из стадий. Причины пишутся в лог (`ПРИЧИНА: …`) и в описание сборки. Плагин JUnit статус не меняет (`skipMarkingBuildUnstable: true`), его задача — показать тесты.

## Уборка

`ci/run.sh down` удаляет только своё: контейнеры, сеть и тома compose-проекта сборки (`qabt-ci-<job>-<номер>`) и безымянные старые версии образа тестов с меткой `ru.qa-bookings.ci-image`. Скрипт отказывается работать с пустым именем проекта или без префикса `qabt-ci-`. Тег `qa-bookings-api-tests-ci:latest` остаётся: следующая сборка берёт слои из кэша. Локальный образ `qa-bookings-api-tests:local` сборка не трогает.

## Частые ошибки

| Сообщение | Причина | Что делать |
|---|---|---|
| `permission denied … docker.sock` | у пользователя Jenkins нет доступа к Docker | запускать контейнер Jenkins с доступом к сокету (у нас — от root) |
| `нет образа qa-bookings-advanced:…` (Prepare, код 2) | образ стенда не загружен в Docker хоста | `docker images qa-bookings-advanced`; загрузить образ |
| `COMPOSE_PROJECT_NAME='…': нужно имя с префиксом qabt-ci-` | имя проекта пустое или чужое | не переопределять `COMPOSE_PROJECT_NAME` в job |
| `dependency failed to start: container … is unhealthy` → код 2 | API не дождался mongo или не стартовал | смотреть логи API и mongo в конце стадии |
| `stand is not ready: …/ready is unavailable` → код 2 | тесты не видят API (неверный `BASE_URL`) | проверить `compose.ci.yaml` и переменные job |
| `Couldn't find any revision to build` / `Authentication failed` | GitHub не принял токен (просроченный не подходит и для публичного репозитория) или нет такой ветки | credentials `github-qa-bookings`, срок и права токена, Branch Specifier |
| вебхук: `404` или нет сборки после push | неверный Payload URL или туннель ngrok не запущен | URL `https://<домен>.ngrok-free.dev/github-webhook/`; туннель запущен (`ngrok http 8081 --url …`); триггер в job, первая сборка вручную |
| `Scripts not permitted to use method …` | песочница Groovy | Manage Jenkins → In-process Script Approval |
| `Allure: в результатах найдены секреты` | в результат теста попал токен или пароль без маскировки | в логе стадии — файл и вид; исправить `utils/masking.py` или тест. Повторить локально: [development.md](development.md#отчёт-allure), «Отчёт Allure», шаг 3 |
| `Allure: проверка на секреты не выполнена (код 2)` | нет образа тестов или сбой Docker | причина — в строке `СБОЙ ИНФРАСТРУКТУРЫ` стадии Allure report |
| `No such DSL method 'allure'` | не установлен Allure Jenkins Plugin | Manage Jenkins → Plugins |
| `Allure: отчёт не опубликован, сбой плагина или инструмента` | нет инструмента Allure Commandline или он не скачался / не запустился | лог стадии; Manage Jenkins → Tools → Allure |
| `libatomic.so.1: cannot open shared object file` | в Tools выбран Allure 3 | политика версии Recommended Allure 2 |
| у старой сборки нет ссылки Allure Report | отчёты хранятся у последних 10 сборок | так и задумано; больше — `artifactNumToKeepStr` |
| сборка висит в очереди | `disableConcurrentBuilds`: идёт другая сборка | дождаться или остановить её |
