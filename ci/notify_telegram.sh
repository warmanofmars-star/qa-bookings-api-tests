#!/bin/sh
# Отправка сообщения в Telegram: общий скрипт для GitHub Actions и Jenkins.
# Только POSIX sh и curl: в контейнере Jenkins нет bash, python и jq.
#
#   TG_BOT_TOKEN=... TG_CHAT_ID=... TG_TEXT=... sh ci/notify_telegram.sh
#
# Окружение:
#   TG_BOT_TOKEN  токен бота; TG_CHAT_ID — чат. Нет любого из них — отправки нет.
#   TG_TEXT       текст сообщения, без разметки (до 4096 символов — предел Telegram)
#
# Код выхода всегда 0: уведомление не меняет результат сборки. О сбое — предупреждение
# в логе, в GitHub Actions ещё и аннотация прогона.
#
# Токен не печатается и не попадает в аргументы процессов (их видно в ps): адрес с ним
# curl читает из stdin. Временных файлов нет: ответ целиком остаётся в переменной.

# set +x: при запуске через sh -x токен иначе попал бы в лог.
set +x
set -u

token=${TG_BOT_TOKEN:-}
chat=${TG_CHAT_ID:-}
text=${TG_TEXT:-}
nl='
'

warn() {
    message=$*
    # Страховка: токена в тексте предупреждения быть не должно ни при каком ответе.
    if [ -n "$token" ]; then
        case $message in
            *"$token"*) message='сбой отправки; подробности скрыты: в них оказался токен' ;;
        esac
    fi
    if [ "${GITHUB_ACTIONS:-}" = true ]; then
        # Знак % в командах workflow служебный.
        printf '::warning title=Telegram::%s\n' "$(printf '%s\n' "$message" | sed 's/%/%25/g')"
    else
        printf 'telegram: ПРЕДУПРЕЖДЕНИЕ: %s\n' "$message"
    fi
}

skip() {
    warn "уведомление пропущено: $*"
    exit 0
}

[ -n "$token" ] || [ -n "$chat" ] || skip "не заданы TG_BOT_TOKEN и TG_CHAT_ID"
[ -n "$token" ] || skip "не задан TG_BOT_TOKEN"
[ -n "$chat" ] || skip "не задан TG_CHAT_ID"
[ -n "$text" ] || skip "пустой текст (TG_TEXT)"
# Кавычка или перевод строки в токене сломали бы конфигурацию curl.
case $token in
    *[!A-Za-z0-9:_-]*) skip "в TG_BOT_TOKEN лишние символы (пробел, кавычка, перевод строки?)" ;;
esac
command -v curl >/dev/null 2>&1 || skip "не найден curl"

# printf — встроенная команда sh, отдельного процесса с токеном в аргументах нет.
# -q: без ~/.curlrc, где может быть включён подробный вывод. Последняя строка — HTTP-код.
response=$(
    printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$token" |
        curl -q --silent --max-time 20 --config - \
            --data-urlencode "chat_id=$chat" \
            --data-urlencode "text=$text" \
            --write-out '\n%{http_code}' 2>/dev/null
)
curl_code=$?
http=${response##*"$nl"}
body=$(printf '%s\n' "${response%"$nl"*}" | tr '\r\n' '  ')

if [ "$curl_code" -eq 0 ] && [ "$http" = 200 ] &&
    printf '%s\n' "$body" | LC_ALL=C grep -q '"ok" *: *true'; then
    echo "telegram: уведомление отправлено"
    exit 0
fi

description=$(printf '%s\n' "$body" |
    LC_ALL=C sed -n 's/.*"description" *: *"\([^"]*\)".*/\1/p')
warn "уведомление не отправлено: HTTP ${http:-000}, код выхода curl $curl_code," \
    "ответ Telegram: ${description:-нет описания}"
exit 0
