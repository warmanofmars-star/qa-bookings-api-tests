# GitHub Actions: образы стенда и отчёт Allure

Workflow `api-tests.yml` поднимает на раннере GitHub свой стенд из `compose.ci.yaml`, как Jenkins. Образов стенда в Docker Hub нет: они лежат в приватном пакете `ghcr.io/warmanofmars-star/qa-bookings-advanced`. Workflow скачивает их по digest, входя в `ghcr.io` через `GITHUB_TOKEN` (`permissions: packages: read`).

**Пакет приватный и публичным не становится:** это материалы курса. Доступ у репозитория — только Read, через Actions.

| Сборка | Где задана | Ссылка |
|---|---|---|
| 3.0.0 (gate) | `STAND_IMAGE` в `api-tests.yml` | `ghcr.io/warmanofmars-star/qa-bookings-advanced@sha256:…` |
| 3.1.0-rc | `STAND_RC_IMAGE` в `api-tests.yml` | `ghcr.io/warmanofmars-star/qa-bookings-advanced@sha256:…` |

Почему digest, а не тег: тег можно перезаписать, digest — нет. Прогон всегда идёт на той сборке, что записана в workflow. Тег (`3.0.0`, `3.1.0-rc`) остаётся в пакете для людей и указан комментарием рядом с digest.

Только `linux/amd64`: раннеры `ubuntu-latest` — amd64. В workflow записан digest **манифеста amd64**, а не индекса нескольких платформ.

Jenkins берёт образы из Docker хоста по тегу (`qa-bookings-advanced:3.0.0`), ghcr.io ему не нужен.

## Отчёт Allure

После обеих job тестов job **Allure report** собирает общий отчёт одним HTML-файлом, в том числе при упавших тестах; у отменённого прогона отчёта нет.

**Скачать:** страница прогона (Actions → api-tests → прогон) → Summary → ссылка «Скачать allure-report» или раздел Artifacts → `allure-report`. Нужен вход в GitHub и доступ к репозиторию. Хранится 7 дней.

**Открыть:** распаковать zip и открыть `index.html` двойным щелчком. Веб-сервер, Java и Allure не нужны. Файл большой: браузеру нужно несколько секунд.

Отчёт никуда не публикуется: ни GitHub Pages, ни сторонних сервисов.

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

### 1. Временный токен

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

### 4. Доступ репозитория к пакету (один раз на пакет)

GitHub → профиль → Packages → `qa-bookings-advanced` → Package settings:

- Manage Actions access → Add Repository → `qa-bookings-api-tests`, Role: **Read**;
- Danger Zone → Change visibility — **не трогать**, пакет остаётся Private.

Доступ задаётся на пакет, а не на тег: новые версии в том же пакете доступны сразу.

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
| pull в Actions: `denied` / `unauthorized` | у репозитория нет доступа к пакету | Package settings → Manage Actions access → репозиторий, Role: Read; в workflow `permissions: packages: read` |
| pull: `manifest unknown` / `not found` | опечатка в digest или в workflow digest индекса, а пакет содержит только amd64 | сверить digest (шаг 3) |
| `no matching manifest for linux/amd64` | отправлен образ без amd64 | пересобрать / отправить с `--platform linux/amd64` |
| push: `denied: permission_denied … scopes` | у токена нет `write:packages` | новый classic-токен со scope `write:packages` |
| push: `unauthorized: authentication required` | не выполнен `docker login ghcr.io` или токен истёк / удалён | войти заново с действующим токеном |
| digest после push не совпал с локальным digest amd64 | push без `--platform`: отправлен индекс всех платформ | повторить push с `--platform linux/amd64`, лишнюю версию пакета удалить |
| `ci: СБОЙ ИНФРАСТРУКТУРЫ: нет образа ghcr.io/…` (код 2) | шаг pull не скачал образ | смотреть лог шага «Образ стенда по digest» |
| `Секреты в результатах Allure` | в результат теста попал токен или пароль без маскировки | файл и вид — в логе шага «Проверка результатов Allure на секреты»; исправить `utils/masking.py` или тест |
| Allure report: `Artifact not found for name: allure-results-…` | job перезапущена позже чем через день: сырые результаты уже удалены | Re-run **all** jobs |
| Allure report: `sha256sum: WARNING: … did NOT match` | сменили `ALLURE_VERSION` без `ALLURE_SHA256` или архив повреждён | обновить оба значения; если не меняли — перезапустить |
| PR из форка: pull `denied` | у `GITHUB_TOKEN` форка нет доступа к приватному пакету | запускать из веток этого репозитория |
| Storage: квота исчерпана | артефакты и пакеты делят одно хранилище | артефакты и так живут 1–7 дней; ненужные версии пакета удалить (кроме тех, что в workflow) |
