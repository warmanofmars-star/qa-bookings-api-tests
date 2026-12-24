"""Маскировка секретов в тексте отчёта Allure и поиск незамаскированных.

mask() заменяет значение секрета на «***», find_secrets() называет виды секретов,
которые ещё остались. Правила одни и те же: то, что mask() пропустит через себя,
find_secrets() считает чистым. Консоль и сами исключения pytest не меняются —
маскировка стоит только на записи файлов отчёта (tests/allure_report.py).
"""

import base64
import binascii
import re
from urllib.parse import quote

from config import ADMIN, OTHER_USER, USER

MASK = "***"

# Имена полей, значение которых — секрет. {0,30}: без перебора на длинных словах.
_PASSWORD_KEY = r"[\w-]{0,30}(?:password|passwd)[\w-]{0,30}"
_TOKEN_KEY = r"(?:access|refresh|id)_?token|(?:x-[\w-]{0,30})?api[_-]?key"
# Значение в кавычках: '…', "…" и \"…\" (JSON внутри строки). Закрывающей кавычки может
# не быть: pytest сокращает длинные repr.
_QUOTED = r"(?P<q>\\*[\"'])(?P<value>(?:(?!(?P=q))(?:\\.|[^\\\n]))*)"


def _key(name):
    """Ключ JSON / dict, аргумент или переменная: "key": , 'key': , key= , key = ."""
    return rf"(?P<key>\\*[\"']?\b(?:{name})\\*[\"']?\s*(?:==?|:)\s*)"


def _mask_value(match):
    value = match["value"]
    return match[0] if not value else f"{match['key']}{match['q']}{MASK}"


def _mask_authorization(match):
    """Схема остаётся видимой: «Bearer ***»; пустое значение («Bearer ») — не секрет."""
    value = match["value"]
    scheme = re.match(r"(?i)(?:Bearer|Basic|Digest|Token)(?=\s|$)", value)
    rest = value[scheme.end() :] if scheme else value
    if not rest.strip():
        return match[0]
    masked = f"{scheme[0]} {MASK}" if scheme else MASK
    return f"{match['key']}{match.groupdict().get('q') or ''}{masked}"


def _mask_basic(match):
    """«Basic <base64>», но не обычные слова: «Basic scheme»."""
    encoded = match["value"]
    if len(encoded) < 16:
        try:
            if b":" not in base64.b64decode(encoded, validate=True):
                return match[0]
        except (binascii.Error, ValueError):
            return match[0]
    return f"{match['key']}{MASK}"


# (вид секрета, шаблон, замена); порядок важен: сначала поля с именем, потом значения.
RULES = [
    (
        "Authorization",
        re.compile(
            rf"(?i)(?P<key>\\*[\"']?\b(?:proxy-)?authorization\\*[\"']?\s*(?:==?|:|,)\s*){_QUOTED}"
        ),
        _mask_authorization,
    ),
    (
        "Authorization",
        re.compile(
            r"(?i)(?P<key>\b(?:proxy-)?authorization:[ \t]*)(?P<value>[^\s\"'{\[(<][^\n\"']*)"
        ),
        _mask_authorization,
    ),
    ("password", re.compile(f"(?i){_key(_PASSWORD_KEY)}{_QUOTED}"), _mask_value),
    (
        "password",
        re.compile(rf"(?i)(\\*[\"']{_PASSWORD_KEY}\\*[\"']\s*:\s*)-?\d[\d.]*"),
        rf"\g<1>{MASK}",
    ),
    ("accessToken", re.compile(f"(?i){_key(_TOKEN_KEY)}{_QUOTED}"), _mask_value),
    # Хвост «...»: pytest вырезает середину длинного токена.
    ("JWT", re.compile(r"eyJ[A-Za-z0-9_-]{5,}(?:\.+[A-Za-z0-9_-]*)*"), MASK),
    (
        "Authorization",
        re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/-]{16,}=*"),
        rf"\g<1>{MASK}",
    ),
    (
        "Authorization",
        re.compile(
            r"(?i)(?P<key>\bBasic\s+)(?P<value>[A-Za-z0-9+/]{8,}={0,2})(?:\.{3}[A-Za-z0-9+/=]*)?"
        ),
        _mask_basic,
    ),
    (
        "password",
        re.compile(r"(?i)([?&](?:password|token|access_token|api_key)=)(?!\*\*\*)[^&\s\"'#]+"),
        rf"\g<1>{MASK}",
    ),
    (
        "URL credentials",
        re.compile(r"://(?!\*\*\*:)[^/\s:@\"']+:[^/\s@\"']+@"),
        f"://{MASK}:{MASK}@",
    ),
]
# Быстрый отсев: в большинстве строк отчёта секретов быть не может.
_HINT = re.compile(r"(?i)authorization|passw|token|api[_-]?key|eyJ|bearer|basic|://[^/\s]*@")
_SECRET_NAME = re.compile(f"(?i)(?:{_PASSWORD_KEY}|{_TOKEN_KEY}|(?:proxy-)?authorization)$")

MIN_SECRET_LENGTH = 6  # короче — замена портила бы обычный текст
_known = {}  # значение → вид; пароли и пары Basic, известные дословно


def remember(value, kind="known password"):
    """Запоминает секрет дословно: он маскируется в любом тексте, без имени поля рядом."""
    if isinstance(value, str) and len(value) >= MIN_SECRET_LENGTH:
        _known[value] = kind
        _known[quote(value, safe="")] = kind


for _account in (ADMIN, USER, OTHER_USER):
    remember(_account["password"])
    _pair = f"{_account['email']}:{_account['password']}".encode()
    remember(base64.b64encode(_pair).decode())


def is_secret_name(name):
    """Имя параметра, значение которого — секрет (password, accessToken, authorization)."""
    return bool(name) and bool(_SECRET_NAME.match(name))


def _process(text):
    """(замаскированный текст, виды найденных секретов)."""
    kinds = set()
    if _HINT.search(text):
        for kind, pattern, replacement in RULES:
            masked = pattern.sub(replacement, text)
            if masked != text:
                kinds.add(kind)
                text = masked
    # Длинные — первыми: один секрет может быть частью другого.
    for value in sorted((v for v in _known if v in text), key=len, reverse=True):
        kinds.add(_known[value])
        text = text.replace(value, MASK)
    return text, kinds


def mask(text):
    """Текст без секретов."""
    return _process(text)[0]


def find_secrets(text):
    """Виды незамаскированных секретов в тексте, по алфавиту; значения не возвращаются."""
    return sorted(_process(text)[1])
