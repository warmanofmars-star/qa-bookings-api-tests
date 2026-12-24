#!/bin/sh
# Запуск API-тестов в CI на своём чистом стенде (Jenkins, GitHub Actions).
# Только POSIX sh: в контейнере Jenkins нет bash, python и jq.
#
#   sh ci/run.sh <команда> [аргументы pytest]
#
#   prepare    версии Docker, имя проекта, наличие образов стенда
#   build      сборка образа тестов (до 3 попыток)
#   selftests  тесты механизма проверок, без сети
#   stable     тесты на 3.0.0      → reports/junit-stable.xml, reports/allure-results-stable/
#   rc         тесты на 3.1.0-rc   → reports/junit-rc.xml, reports/allure-results-rc/
#   report     результаты Allure обеих сборок (или одной) → reports/allure-results/,
#              проверка на секреты; сам отчёт строит плагин Jenkins или allure generate
#   down       убрать контейнеры, сеть и тома проекта, старые версии образа
#
# Коды выхода selftests / stable / rc:
#   0 — все тесты прошли; 1 — тесты шли, есть упавшие (отчёт есть, тестов > 0);
#   2 — сбой инфраструктуры (нет образа, стенд не поднялся, нет отчёта, иной код pytest).
# Нет результатов Allure — только предупреждение, код тестов не меняется.
#
# Коды выхода report (папка reports/allure-results/ остаётся только при 0):
#   0 — секретов нет, можно публиковать; 1 — найдены секреты;
#   2 — проверка не выполнена; 3 — результатов Allure нет.
#
# Окружение:
#   COMPOSE_PROJECT_NAME  обязательно, с префиксом qabt-ci- (уникально на сборку)
#   COMPOSE_FILE          по умолчанию compose.tests.yaml:compose.ci.yaml
#   ALLURE_CI_BUILD       необязательно: сборка CI для блока Environment отчёта
#   TESTS_CI_IMAGE, STAND_IMAGE, STAND_RC_IMAGE, MONGO_IMAGE — имена образов

set -u

PREFIX=qabt-ci-
# Метка образа тестов (build.labels в compose.ci.yaml) и контейнера selftests.
IMAGE_LABEL=ru.qa-bookings.ci-image=qa-bookings-api-tests
PROJECT_LABEL=ru.qa-bookings.ci-project
REPORTS=reports
ALLURE=allure-results

: "${COMPOSE_FILE:=compose.tests.yaml:compose.ci.yaml}"
: "${TESTS_CI_IMAGE:=qa-bookings-api-tests-ci:latest}"
: "${STAND_IMAGE:=qa-bookings-advanced:3.0.0}"
: "${STAND_RC_IMAGE:=qa-bookings-advanced:3.1.0-rc}"
export COMPOSE_FILE TESTS_CI_IMAGE STAND_IMAGE STAND_RC_IMAGE

log() { printf 'ci: %s\n' "$*"; }
infra() { printf 'ci: СБОЙ ИНФРАСТРУКТУРЫ: %s\n' "$*" >&2; }

# Имя проекта: только своё. Пустое, без префикса или с лишними символами —
# отказ до любой команды docker (down не должен удалить чужое).
check_project() {
    P=${COMPOSE_PROJECT_NAME:-}
    case $P in
        "$PREFIX"?*) ;;
        *)
            infra "COMPOSE_PROJECT_NAME='$P': нужно имя с префиксом $PREFIX"
            exit 2
            ;;
    esac
    case $P in
        *[!a-z0-9_-]*)
            infra "COMPOSE_PROJECT_NAME='$P': допустимы только a-z 0-9 _ -"
            exit 2
            ;;
    esac
}

dc() { docker compose -p "$P" "$@"; }

need_image() {
    if ! docker image inspect "$1" >/dev/null 2>&1; then
        infra "нет образа $1 ($2)"
        return 1
    fi
}

# Число тестов из JUnit XML (атрибут tests у testsuite); пусто — отчёт не тот.
report_tests() {
    sed -n 's/.*<testsuite [^>]*tests="\([0-9][0-9]*\)".*/\1/p' "$1" | head -n 1
}

# Итог прогона по коду pytest в контейнере и свежему отчёту.
# Код самого docker compose не годится: 1 он возвращает и при своих ошибках.
classify() {
    code=$1 report=$2
    if [ -z "$code" ]; then
        infra "контейнер тестов не запускался (стенд не поднялся?)"
        return 2
    fi
    if [ ! -s "$report" ]; then
        infra "нет отчёта $report (код pytest $code)"
        return 2
    fi
    total=$(report_tests "$report")
    if [ -z "$total" ] || [ "$total" -eq 0 ]; then
        infra "в отчёте $report нет тестов (код pytest $code)"
        return 2
    fi
    case $code in
        0) log "успех: тестов $total"; return 0 ;;
        1) log "есть упавшие тесты: всего $total, см. $report"; return 1 ;;
        *) infra "pytest завершился с кодом $code (4 — стенд недоступен)"; return 2 ;;
    esac
}

# Код выхода остановленного контейнера; пусто — не создан или не стартовал.
exit_code() {
    started=$(docker inspect -f '{{.State.StartedAt}}' "$1" 2>/dev/null) || return 0
    case $started in 0001-*) return 0 ;; esac
    docker inspect -f '{{.State.ExitCode}}' "$1"
}

# Отчёт из контейнера в reports/. Старый удалён заранее: он не сойдёт за новый.
fetch_report() {
    mkdir -p "$REPORTS"
    docker cp "$1:/reports/$2" "$REPORTS/$2" >/dev/null 2>&1 ||
        log "отчёт /reports/$2 в контейнере не найден"
}

# Число результатов тестов Allure в папке (0, если папки нет).
count_results() { echo $(($(find "$1" -name '*-result.json' 2>/dev/null | wc -l))); }

# Результаты Allure из контейнера в reports/. Старые удалены заранее, как у JUnit.
fetch_allure() {
    mkdir -p "$REPORTS"
    # Неполная копия хуже никакой: в отчёте не было бы части тестов.
    docker cp "$1:/reports/$2" "$REPORTS/$2" >/dev/null 2>&1 || rm -rf "${REPORTS:?}/$2"
    n=$(count_results "$REPORTS/$2")
    if [ "$n" -gt 0 ]; then
        log "результаты Allure: $n в $REPORTS/$2"
    else
        log "ПРЕДУПРЕЖДЕНИЕ: результатов Allure нет ($2), на код тестов это не влияет"
    fi
}

cmd_prepare() {
    check_project
    log "проект: $P"
    log "COMPOSE_FILE: $COMPOSE_FILE"
    docker version --format 'ci: Docker client {{.Client.Version}}, server {{.Server.Version}}' || {
        infra "Docker недоступен (docker.sock?)"
        exit 2
    }
    docker compose version
    dc --profile '*' config --quiet || {
        infra "ошибка в $COMPOSE_FILE"
        exit 2
    }
    ok=0
    need_image "$STAND_IMAGE" "стенд 3.0.0, STAND_IMAGE" || ok=2
    need_image "$STAND_RC_IMAGE" "стенд 3.1.0-rc, STAND_RC_IMAGE" || ok=2
    [ "$ok" -eq 0 ] && log "образы стенда на месте: $STAND_IMAGE, $STAND_RC_IMAGE"
    exit "$ok"
}

cmd_build() {
    check_project
    for attempt in 1 2 3; do
        log "сборка $TESTS_CI_IMAGE, попытка $attempt из 3"
        dc build tests-stable && exit 0
        [ "$attempt" -lt 3 ] && sleep $((attempt * 10))
    done
    infra "образ тестов не собрался за 3 попытки"
    exit 2
}

cmd_selftests() {
    check_project
    need_image "$TESTS_CI_IMAGE" "образ тестов: сначала build" || exit 2
    report=junit-selftests.xml
    ctr=$P-selftests
    rm -f "$REPORTS/$report"
    docker rm -f "$ctr" >/dev/null 2>&1
    # Без сети: тестам механизма стенд не нужен.
    docker run --name "$ctr" --label "$PROJECT_LABEL=$P" --network none \
        "$TESTS_CI_IMAGE" selftests "--junitxml=/reports/$report" "$@"
    code=$(exit_code "$ctr")
    [ -n "$code" ] && fetch_report "$ctr" "$report"
    docker rm -f "$ctr" >/dev/null 2>&1
    classify "$code" "$REPORTS/$report"
    exit $?
}

# Прогон на одной сборке: $1 — stable / rc, $2 — сервис API, $3 — его образ.
run_suite() {
    kind=$1 api=$2 image=$3
    shift 3
    check_project
    report=junit-$kind.xml
    results=$ALLURE-$kind
    ctr=$P-tests-$kind
    rm -f "$REPORTS/$report"
    rm -rf "${REPORTS:?}/$results"
    docker rm -f "$ctr" >/dev/null 2>&1
    ok=0
    need_image "$TESTS_CI_IMAGE" "образ тестов: сначала build" || ok=2
    need_image "$image" "стенд $kind" || ok=2
    [ "$ok" -eq 0 ] || exit 2

    log "стенд $kind ($image) и тесты, проект $P"
    # Без --rm: после выхода из контейнера забираем отчёт через docker cp.
    dc run -T --name "$ctr" "tests-$kind" "--alluredir=/reports/$results" "$@"
    code=$(exit_code "$ctr")
    if [ -n "$code" ]; then
        fetch_report "$ctr" "$report"
        fetch_allure "$ctr" "$results"
    fi
    docker rm -f "$ctr" >/dev/null 2>&1

    classify "$code" "$REPORTS/$report"
    result=$?
    if [ "$result" -eq 2 ]; then
        log "последние строки логов $api:"
        dc logs --no-color --tail 30 "$api"
        # Лог mongo — строки JSON, хватит нескольких.
        log "последние строки логов mongo:"
        dc logs --no-color --tail 10 mongo
    fi
    exit "$result"
}

# Общая папка из результатов сборок $found. Имена файлов уникальны (UUID),
# categories.json одинаковый, environment.properties объединяем.
merge_allure() {
    mkdir -p "$merged" || return 1
    for kind in $found; do
        cp -R "$REPORTS/$ALLURE-$kind/." "$merged/" || return 1
    done
    {
        for kind in $found; do
            cat "$REPORTS/$ALLURE-$kind/environment.properties" 2>/dev/null
        done
        [ -z "${ALLURE_CI_BUILD:-}" ] || printf 'ci.build=%s\n' "$ALLURE_CI_BUILD"
    } | LC_ALL=C sort -u >"$merged/environment.properties"
}

# При выходе (и при остановке сборки) контейнера не остаётся,
# а непроверенная папка не может попасть в публикацию.
clean_report() {
    docker rm -f "$ctr" >/dev/null 2>&1
    [ "$clean" = yes ] || rm -rf "$merged"
}

cmd_report() {
    check_project
    merged=$REPORTS/$ALLURE
    ctr=$P-report
    clean=no
    found=
    rm -rf "$merged"
    for kind in stable rc; do
        n=$(count_results "$REPORTS/$ALLURE-$kind")
        if [ "$n" -gt 0 ]; then
            found="$found $kind"
            log "результаты Allure $kind: $n"
        else
            log "результатов Allure $kind нет"
        fi
    done
    if [ -z "$found" ]; then
        log "ПРЕДУПРЕЖДЕНИЕ: результатов Allure нет, публиковать нечего"
        exit 3
    fi
    need_image "$TESTS_CI_IMAGE" "образ тестов: сначала build" || exit 2

    trap clean_report EXIT
    trap 'exit 2' HUP INT TERM
    docker rm -f "$ctr" >/dev/null 2>&1
    merge_allure || {
        infra "результаты Allure не объединены"
        exit 2
    }
    # Python есть только в образе тестов; папка — через docker cp, как и отчёты.
    if ! docker create --name "$ctr" --label "$PROJECT_LABEL=$P" --network none \
        --entrypoint python "$TESTS_CI_IMAGE" scripts/scan_report_secrets.py /scan >/dev/null ||
        ! docker cp "$merged" "$ctr:/scan" >/dev/null; then
        infra "проверка на секреты не запущена"
        exit 2
    fi
    docker start -a "$ctr"
    code=$(exit_code "$ctr")
    # Код 1 бывает и у аварии Python: верим коду, только если проверены все файлы.
    files=$(($(find "$merged" -type f | wc -l)))
    scanned=$(docker logs "$ctr" 2>/dev/null | sed -n 's/^\([0-9][0-9]*\) file(s) scanned, .*/\1/p')
    if [ "$scanned" != "$files" ]; then
        infra "проверка на секреты не выполнена (код ${code:-нет}, проверено файлов: ${scanned:-0} из $files)"
        exit 2
    fi
    case $code in
        0)
            clean=yes
            log "секретов нет, результаты для отчёта: $merged"
            exit 0
            ;;
        1)
            log "НАЙДЕНЫ СЕКРЕТЫ в результатах Allure (файлы и виды выше), публиковать нельзя"
            exit 1
            ;;
        *)
            infra "проверка на секреты: неожиданный код $code"
            exit 2
            ;;
    esac
}

# Удаляем только своё: всё отбирается по имени проекта (метки compose)
# или по метке своего образа. Никаких глобальных prune.
cmd_down() {
    check_project
    log "уборка проекта $P"
    dc --profile '*' down --volumes --remove-orphans --timeout 10
    # Что могло остаться мимо down (например, при ошибке в compose-файле).
    for c in $(docker ps -aq --filter "label=com.docker.compose.project=$P") \
        $(docker ps -aq --filter "label=$PROJECT_LABEL=$P"); do
        docker rm -f -v "$c" >/dev/null
    done
    for n in $(docker network ls -q --filter "label=com.docker.compose.project=$P"); do
        docker network rm "$n" >/dev/null
    done
    for v in $(docker volume ls -q --filter "label=com.docker.compose.project=$P"); do
        docker volume rm "$v" >/dev/null
    done
    # Старые безымянные версии образа тестов (после пересборки тег ушёл к новой).
    for i in $(docker images -q --filter dangling=true --filter "label=$IMAGE_LABEL"); do
        docker rmi "$i" >/dev/null && log "удалён старый образ тестов $i"
    done
    log "уборка завершена"
}

command=${1:-}
[ $# -gt 0 ] && shift
case $command in
    prepare) cmd_prepare ;;
    build) cmd_build ;;
    selftests) cmd_selftests "$@" ;;
    stable) run_suite stable api "$STAND_IMAGE" "$@" ;;
    rc) run_suite rc api-candidate "$STAND_RC_IMAGE" "$@" ;;
    report) cmd_report ;;
    down) cmd_down ;;
    *)
        echo "usage: sh ci/run.sh prepare|build|selftests|stable|rc|report|down [аргументы pytest]" >&2
        exit 2
        ;;
esac
