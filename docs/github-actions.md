# GitHub Actions: образы стенда и отчёт Allure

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
| push в `main`, ручной запуск | идут | Actions |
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

После обеих job тестов job **Allure report** собирает общий отчёт одним HTML-файлом, в том числе при упавших тестах; у отменённого прогона отчёта нет.

**Скачать:** страница прогона (Actions → api-tests → прогон) → Summary → ссылка «Скачать allure-report» или раздел Artifacts → `allure-report`. Нужен вход в GitHub; в публичном репозитории отчёт может скачать любой, кто вошёл. Хранится 7 дней.

**Открыть:** распаковать zip и открыть `index.html` двойным щелчком. Веб-сервер, Java и Allure не нужны. Файл большой: браузеру нужно несколько секунд.

На GitHub Pages и в сторонние сервисы отчёт не выкладывается.

| Шаг | Где | Что |
|---|---|---|
| 1 | job тестов | `ci/run.sh report`: проверка результатов своей сборки на секреты **до** загрузки |
| 2 | job тестов | чистые результаты → артефакт `allure-results-stable` / `allure-results-rc` на 1 день, только для следующей job |
| 3 | Allure report | `ci/run.sh report`: объединение и повторная проверка |
| 4 | Allure report | `allure generate --single-file` → артефакт `allure-report` |

Секреты найдены или проверка не выполнена хотя бы в одной сборке: результаты этой сборки не загружаются, её job и job Allure report красные, отчёта нет. У сборки нет результатов (стенд не поднялся): отчёт собирается по другой, в сводке пометка «Отчёт неполный».

**Версия Allure** закреплена в `api-tests.yml`: `ALLURE_VERSION` и `ALLURE_SHA256` (сумма zip из Maven Central). Меняются вместе: номер — со страницы [выпусков allure2](https://github.com/allure-framework/allure2/releases), сумма — `https://repo1.maven.org/maven2/io/qameta/allure/allure-commandline/<версия>/allure-commandline-<версия>.zip.sha256`. Проверить в PR: job зелёная, отчёт открывается. В Jenkins версию выбирает плагин.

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
| PR из форка: job тестов и Allure report — `skipped` | так задумано: секреты в PR из форков не передаются, образы стенда недоступны | просмотреть код и [открыть PR из ветки этого репозитория](#какие-прогоны-идут) |
| Storage: квота исчерпана | артефакты и пакеты делят одно хранилище | артефакты и так живут 1–7 дней; ненужные версии пакета удалить (кроме тех, что в workflow) |
