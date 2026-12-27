# GitHub Actions: образы стенда, отчёт Allure, уведомления

Workflow `api-tests.yml` поднимает на раннере GitHub свой стенд из `compose.ci.yaml`, как Jenkins. Образов стенда в Docker Hub нет: они лежат в приватном пакете `ghcr.io/warmanofmars-star/qa-bookings-advanced`. Workflow скачивает их по digest, входя в `ghcr.io` отдельным токеном из секрета `GHCR_READ_TOKEN` ([ниже](#доступ-к-образам-ghcr_read_token)).

**Пакет приватный и публичным не становится:** это материалы курса. Репозиторию доступ к пакету тоже не выдаётся: вместе с публичным репозиторием его могли бы получить и форки.

| Сборка | Где задана | Ссылка |
|---|---|---|
| 3.0.0 (gate) | `STAND_IMAGE` в `api-tests.yml` | `ghcr.io/warmanofmars-star/qa-bookings-advanced@sha256:…` |
| 3.1.0-rc | `STAND_RC_IMAGE` в `api-tests.yml` | `ghcr.io/warmanofmars-star/qa-bookings-advanced@sha256:…` |

Почему digest, а не тег: тег можно перезаписать, digest — нет. Прогон всегда идёт на той сборке, что записана в workflow. Тег (`3.0.0`, `3.1.0-rc`) остаётся в пакете для людей и указан комментарием рядом с digest.

Только `linux/amd64`: раннеры `ubuntu-latest` — amd64. В workflow записан digest **манифеста amd64**, а не индекса нескольких платформ.

Jenkins берёт образы из Docker хоста по тегу (`qa-bookings-advanced:3.0.0`), ghcr.io ему не нужен.

## Доступ к образам: `GHCR_READ_TOKEN`

Секрет хранит классический токен владельца пакета с единственным правом `read:packages`. Его видит только шаг «Вход в ghcr.io»; после входа Docker хранит данные для входа на одноразовом раннере до `docker logout` в шаге «Уборка».

### Почему репозиторию не выдаётся доступ к пакету

По [документации GitHub](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility), если публичному репозиторию выдан доступ к приватному пакету, доступ могут получить и его форки. Секреты же GitHub в PR из форков не передаёт. Поэтому в Package settings пакета (GitHub → профиль → Packages → `qa-bookings-advanced`):

- **Manage Actions access** — репозитория `qa-bookings-api-tests` в списке нет;
- если пакет связан с репозиторием, наследование доступа от репозитория выключено;
- **Danger Zone → Change visibility** — не трогать, пакет остаётся Private.

### Какие прогоны идут

| Событие | Тесты и Allure report | Откуда секрет |
|---|---|---|
| push в `main`, ручной запуск | идут; на `main` ещё и [публикация](#живой-отчёт-на-github-pages) | Actions |
| PR из ветки этого репозитория | идут | Actions |
| PR Dependabot | идут | **Dependabot** |
| PR из форка | пропускаются (`skipped`), `lint.yml` работает | секретов нет |

Проверить PR из форка на стенде: просмотреть изменения, **включая `.github/`, `ci/` и `Dockerfile`**, перенести коммиты в ветку этого репозитория и открыть PR из неё. С этого момента код PR выполняется в прогоне, где есть секрет.

### Создать токен

GitHub → Settings → Developer settings → Personal access tokens → **Tokens (classic)** → Generate new token (classic), под учётной записью владельца пакета:

- Note: например, `ghcr read qa-bookings CI`; Expiration: срок обязательно ограничить, например **90 days**;
- scopes: только **`read:packages`**. Право действует на все пакеты, доступные владельцу, а не на один этот.

### Положить в секреты

В репозитории: Settings → Secrets and variables. Одно и то же значение, имя `GHCR_READ_TOKEN`, в **двух** разделах:

1. **Actions** → New repository secret;
2. **Dependabot** → New repository secret: прогоны от имени Dependabot секретов Actions не видят.

Значение вводится только в форму секрета: не в файлы, не в git и не в чат.

### Заменить по истечении срока

1. Создать новый токен, как выше.
2. Обновить `GHCR_READ_TOKEN` в **обоих** разделах: Actions и Dependabot.
3. Проверить: Actions → api-tests → Run workflow. Секрет Dependabot проверит только прогон PR от бота: перезапустить job в открытом PR или дождаться следующего.
4. Удалить старый токен: Settings → Developer settings → Tokens (classic) → **Delete**.

## Отчёт Allure

После обеих job тестов job **Allure report** собирает общий отчёт одним HTML-файлом, в том числе при упавших тестах; у отменённого прогона отчёта нет. На `main` тот же отчёт ещё и [публикуется на GitHub Pages](#живой-отчёт-на-github-pages): https://warmanofmars-star.github.io/qa-bookings-api-tests/

**Скачать:** страница прогона (Actions → api-tests → прогон) → Summary → ссылка «Скачать allure-report» или раздел Artifacts → `allure-report`. Нужен вход в GitHub; в публичном репозитории отчёт может скачать любой, кто вошёл. Хранится 7 дней.

**Открыть:** распаковать zip и открыть `index.html` двойным щелчком. Веб-сервер, Java и Allure не нужны. Файл большой: браузеру нужно несколько секунд.

| Шаг | Где | Что |
|---|---|---|
| 1 | job тестов | `ci/run.sh report`: проверка результатов своей сборки на секреты **до** загрузки |
| 2 | job тестов | чистые результаты → артефакт `allure-results-stable` / `allure-results-rc` на 1 день, только для следующей job |
| 3 | Allure report | `ci/run.sh report`: объединение и повторная проверка |
| 4 | Allure report | `allure generate --single-file` → артефакт `allure-report` |
| 5 | Allure report, только `main` | проверенные результаты → артефакт `allure-results-checked` на 1 день, только для следующей job |
| 6 | Publish to GitHub Pages, только `main` | history с сайта, `allure generate` (многофайловый), публикация |

Секреты найдены или проверка не выполнена хотя бы в одной сборке: результаты этой сборки не загружаются, её job и job Allure report красные, отчёта нет. У сборки нет результатов (стенд не поднялся): отчёт собирается по другой, в сводке пометка «Отчёт неполный».

**Версия Allure** закреплена в `api-tests.yml`: `ALLURE_VERSION` и `ALLURE_SHA256` (сумма zip из Maven Central). Меняются вместе: номер — со страницы [выпусков allure2](https://github.com/allure-framework/allure2/releases), сумма — `https://repo1.maven.org/maven2/io/qameta/allure/allure-commandline/<версия>/allure-commandline-<версия>.zip.sha256`. Проверить в PR: job зелёная, отчёт открывается. В Jenkins версию выбирает плагин.

## Живой отчёт на GitHub Pages

Адрес: https://warmanofmars-star.github.io/qa-bookings-api-tests/. Вход в GitHub не нужен. Отчёт многофайловый (около 9 тысяч небольших файлов, 20 МБ), поэтому страница открывается быстро: браузер загружает только нужное.

Публикует отдельная job **Publish to GitHub Pages** после Allure report. Права `pages: write` и `id-token: write` есть только у неё, окружение — `github-pages`.

| Событие | Публикуется | Почему |
|---|---|---|
| push в `main` (слияние PR), ручной запуск на `main` | да | |
| то же, но есть упавшие тесты | да | отчёт и нужен, чтобы их увидеть; прогон остаётся красным |
| ручной запуск на другой ветке | нет | не `main` |
| PR: из ветки, от Dependabot, из форка | нет | не `main` |
| у одной из сборок нет результатов или прогон оборвался (код тестов `2`) | нет | отчёт был бы неполным |
| найдены секреты или проверка на секреты не выполнена | нет | job Allure report красная |
| на сайте уже отчёт более нового прогона | нет | старый прогон (долгий или перезапущенный) не заменяет свежий отчёт |

Не публикуется — на сайте остаётся прошлый отчёт.

**Очередь.** Публикации идут по одной, начатая не отменяется. Ждать может только одна: если за это время пришла ещё одна, ожидавшая отменяется, а её прогон помечается `cancelled`. Отчёт в артефакте у него есть.

**График Trend.** Перед сборкой job скачивает с сайта папку `history` и добавляет к ней новый прогон. Точка графика ведёт на страницу своего прогона в GitHub Actions: на сайте лежит только последний отчёт. Нет history (первая публикация, сайт недоступен) — предупреждение, отчёт собирается без неё, и график начинается заново.

**Счётчик.** Allure добавляет в `index.html` Google Analytics. Для сайта он выключен: `ALLURE_NO_ANALYTICS`.

### Включить Pages (один раз)

1. Репозиторий → Settings → Pages → Build and deployment → Source: **GitHub Actions**.
2. Settings → Environments → `github-pages` (появляется вместе с Pages) → Deployment branches and tags: разрешён `main`. Обязательных проверяющих не добавлять: публикация будет ждать подтверждения.
3. Actions → api-tests → Run workflow на `main`. Ссылка на отчёт — в сводке прогона и у job Publish to GitHub Pages.

Убрать отчёт из сети: Settings → Pages → меню у адреса сайта → **Unpublish site**. Следующий прогон на `main` опубликует его снова.

## Уведомления в Telegram

Последняя job прогона, **Telegram notification**, отправляет сообщение через `ci/notify_telegram.sh` (тот же скрипт работает в [Jenkins](jenkins-setup.md#уведомления-в-telegram)). На результат прогона она не влияет, в обязательные проверки её не добавлять.

### Секреты

Settings → Secrets and variables → **Actions** → New repository secret:

| Секрет | Значение |
|---|---|
| `TELEGRAM_TOKEN` | токен бота от [@BotFather](https://t.me/BotFather) (`/newbot`) |
| `TELEGRAM_TO` | id чата: число, у группы — отрицательное |

Id чата: написать боту любое сообщение (в группу бота сначала добавить), затем открыть `https://api.telegram.org/bot<токен>/getUpdates` и взять `chat.id`. Адрес с токеном остаётся в истории браузера: открывать в приватном окне. Без первого сообщения бот писать человеку не может.

Значения вводятся только в форму секрета: не в файлы, не в git и не в чат. В раздел Dependabot их добавлять не нужно. Токен попал в чужие руки — `/revoke` у @BotFather и новое значение секрета.

### Когда приходит

| Событие | Сообщение |
|---|---|
| push в `main`, ручной запуск на любой ветке | всегда |
| PR из ветки этого репозитория | только если какая-нибудь job этого workflow упала или прервана по таймауту |
| PR Dependabot, PR из форка | нет |
| отменённый прогон (например, новый push в PR) | нет |

В сообщении: итог; ветка или PR; passed / xfailed / failed каждой сборки; ссылка на прогон. «Упавшие тесты» — тесты шли и нашли проблему; «сбой инфраструктуры» — тесты не дали результата. «Результатов нет» — не ноль тестов, а неизвестный результат. Ссылка на живой отчёт есть, только если этот прогон его опубликовал.

### Если не пришло

1. По таблице выше: должно ли было прийти.
2. Страница прогона → Annotations: предупреждение **Telegram** с причиной; текст сообщения — в логе шага «Текст сообщения».

| Предупреждение | Что делать |
|---|---|
| `уведомление пропущено: не задан …` | завести секрет в разделе Actions |
| `уведомление пропущено: в TG_BOT_TOKEN лишние символы` | ввести `TELEGRAM_TOKEN` заново, без пробелов и перевода строки |
| `HTTP 401 … Unauthorized` или `HTTP 404 … Not Found` | токен неверный или отозван: обновить `TELEGRAM_TOKEN` |
| `HTTP 400 … chat not found` | неверный `TELEGRAM_TO`, или боту ещё не писали |
| `HTTP 403 … bot was blocked` / `kicked` | разблокировать бота или вернуть его в группу |
| `HTTP 000, код выхода curl 6 / 7 / 28` | Telegram недоступен (DNS, соединение, таймаут 20 с): перезапустить job |

Предупреждения нет, а job красная — смотреть её лог; job `skipped` — сработало условие из таблицы «Когда приходит».

## Новая версия образа стенда

Пример — сборка `3.2.0`; локально она уже есть: `docker images qa-bookings-advanced`.

### 1. Временный токен для push

Это другой токен, не `GHCR_READ_TOKEN`: тому право записи не нужно.

GitHub → Settings → Developer settings → Personal access tokens → **Tokens (classic)** → Generate new token (classic):

- Note: например, `ghcr push qa-bookings`; Expiration: **7 days**;
- scopes: только **`write:packages`** (`read:packages` отметится сам);
- **`repo` не нужен:** если GitHub отметил его вместе с `write:packages`, снимите галочку.

Нужен именно классический токен: fine-grained токены (на момент написания) не дают доступа к ghcr.io. Токен вводится только в запрос пароля `docker login`: не в команду, не в файлы, не в git и не в чат.

### 2. Вход и push только amd64

```powershell
docker login ghcr.io -u <ваш логин GitHub>    # Password: вставить токен
docker tag qa-bookings-advanced:3.2.0 ghcr.io/warmanofmars-star/qa-bookings-advanced:3.2.0
docker push --platform linux/amd64 ghcr.io/warmanofmars-star/qa-bookings-advanced:3.2.0
```

`--platform linux/amd64` обязателен: без него Docker отправит индекс со всеми платформами образа, и digest будет другим.

### 3. Digest манифеста amd64

Последняя строка push: `3.2.0: digest: sha256:… size: …`. Сверка с локальным образом — должно совпасть:

```powershell
docker image inspect --platform linux/amd64 qa-bookings-advanced:3.2.0 --format '{{.Descriptor.Digest}}'
```

`docker images --digests` и `IMAGE ID` показывают digest **индекса** — для workflow он не подходит.

### 4. Доступ к новой версии

Ничего делать не нужно: `GHCR_READ_TOKEN` читает весь пакет, новые версии доступны сразу. Репозиторий в Manage Actions access **не добавлять** ([почему](#почему-репозиторию-не-выдаётся-доступ-к-пакету)).

### 5. Обновить workflow

В `api-tests.yml` заменить digest в `STAND_IMAGE` или `STAND_RC_IMAGE` и версию в комментарии над ним. Проверить в PR: job нужной сборки зелёная, в сводке ожидаемое число тестов. Реестр известных дефектов (`tests/known_defects.yaml`) действует только на версиях из `builds` записи: у новой версии (`3.2.0`) записей нет — известные падения будут красными, пока их не проверят и не добавят версию в `builds` нужных записей.

### 6. Выход и удаление токена

```powershell
docker logout ghcr.io
```

GitHub → Settings → Developer settings → Tokens (classic) → токен → **Delete**. Не ждать окончания срока.

## Частые ошибки

| Сообщение | Причина | Что делать |
|---|---|---|
| `секрет GHCR_READ_TOKEN пуст или не заведён` | секрета нет в нужном разделе; для PR Dependabot это раздел Dependabot, а не Actions | [завести секрет](#положить-в-секреты) в обоих разделах |
| шаг «Вход в ghcr.io»: `denied` | токен просрочен, удалён или без `read:packages` | [заменить токен](#заменить-по-истечении-срока) в обоих разделах |
| вход прошёл, а pull: `denied` / `unauthorized` | токен создан под учётной записью, которой пакет недоступен, или у него нет `read:packages` | создать токен под учётной записью владельца пакета; репозиторию доступ не выдавать |
| pull: `manifest unknown` / `not found` | опечатка в digest или в workflow digest индекса, а пакет содержит только amd64 | сверить digest (шаг 3) |
| `no matching manifest for linux/amd64` | отправлен образ без amd64 | пересобрать / отправить с `--platform linux/amd64` |
| push: `denied: permission_denied … scopes` | у токена нет `write:packages` | новый classic-токен со scope `write:packages` |
| push: `unauthorized: authentication required` | не выполнен `docker login ghcr.io` или токен истёк / удалён | войти заново с действующим токеном |
| digest после push не совпал с локальным digest amd64 | push без `--platform`: отправлен индекс всех платформ | повторить push с `--platform linux/amd64`, лишнюю версию пакета удалить |
| `ci: СБОЙ ИНФРАСТРУКТУРЫ: нет образа ghcr.io/…` (код 2) | шаг pull не скачал образ | смотреть лог шага «Образ стенда по digest» |
| `Секреты в результатах Allure` | в результат теста попал токен или пароль без маскировки | файл и вид — в логе шага «Проверка результатов Allure на секреты»; исправить `utils/masking.py` или тест |
| Allure report: `Artifact not found for name: allure-results-…` | job перезапущена позже чем через день: сырые результаты уже удалены | Re-run **all** jobs |
| Allure report: `sha256sum: WARNING: … did NOT match` | сменили `ALLURE_VERSION` без `ALLURE_SHA256` или архив повреждён | обновить оба значения; если не меняли — перезапустить |
| Публикация: `Failed to create deployment (status: 404)` … `Ensure GitHub Pages has been enabled` | Pages не включены или источник не GitHub Actions | [включить Pages](#включить-pages-один-раз), затем Re-run failed jobs |
| `Branch "…" is not allowed to deploy to github-pages` | правило окружения не пускает `main` | Settings → Environments → `github-pages` → разрешить `main` |
| Публикация: `Artifact not found for name: allure-results-checked` | job перезапущена позже чем через день | Re-run **all** jobs или новый ручной запуск на `main` |
| `истории на сайте нет …, график Trend начнётся заново` | первая публикация или сайт был недоступен | ничего: отчёт опубликован, следующий прогон продолжит график |
| `нет полных результатов обеих сборок, на сайте остаётся прошлый отчёт` | стенд или тесты одной из сборок не дали результата | смотреть job этой сборки, затем перезапустить |
| `на сайте уже отчёт более нового прогона` | перезапущен старый прогон | ничего; нужен свежий отчёт — новый ручной запуск на `main`. Если переименовали файл workflow, номера прогонов начались с 1: Unpublish site, затем новый запуск |
| прогон прошёл, а на странице старые числа | кэш GitHub Pages и браузера, до 10 минут | подождать или обновить с Ctrl+F5 |
| PR из форка: job тестов и Allure report — `skipped` | так задумано: секреты в PR из форков не передаются, образы стенда недоступны | просмотреть код и [открыть PR из ветки этого репозитория](#какие-прогоны-идут) |
| Storage: квота исчерпана | артефакты и пакеты делят одно хранилище | артефакты и так живут 1–7 дней; ненужные версии пакета удалить (кроме тех, что в workflow) |
