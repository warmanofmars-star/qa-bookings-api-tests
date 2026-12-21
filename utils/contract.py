"""Проверка ответа API по контракту contracts/openapi.yaml."""

from pathlib import Path

import jsonschema
import yaml

SPEC_FILE = Path(__file__).resolve().parent.parent / "contracts" / "openapi.yaml"
SPEC = yaml.safe_load(SPEC_FILE.read_text(encoding="utf-8"))


def _resolve(item):
    """Заменяет {"$ref": "#/components/..."} на сам объект."""
    while "$ref" in item:
        target = SPEC
        for part in item["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        item = target
    return item


def describe_response(response):
    """Метод, полный URL, статус и тело ответа: всё, что нужно для разбора падения."""
    request = response.request
    return f"{request.method} {request.url} -> {response.status_code}\nBody: {response.text}"


def _documented_responses(path, method):
    """Описанные в спецификации ответы операции; опечатка в path/method — ошибка теста."""
    try:
        return SPEC["paths"][path][method.lower()]["responses"]
    except KeyError:
        raise KeyError(f"Operation {method.upper()} {path} is not in openapi.yaml") from None


def assert_matches_openapi(response, path, method):
    """Проверяет, что ответ соответствует контракту операции.

    path — шаблон пути КАК В СПЕЦИФИКАЦИИ, например "/api/bookings/{id}".

    1. Статус-код описан для этой операции.
    2. Если тело не описано (например, 204) — тело пустое.
    3. Content-Type — один из описанных.
    4. JSON-тело соответствует схеме из контракта.

    При любом провале — AssertionError с методом, URL, статусом и телом ответа.
    """
    responses = _documented_responses(path, method)
    where = describe_response(response)
    operation = f"{method.upper()} {path}"

    # 1. Такой код ответа вообще описан в контракте?
    status = str(response.status_code)
    assert status in responses, (
        f"Contract {operation}: status {status} is not documented. "
        f"Documented: {list(responses)}\n{where}"
    )
    content = _resolve(responses[status]).get("content")

    # 2. Тело не описано (например, 204) — значит, его не должно быть.
    if not content:
        assert response.content == b"", (
            f"Contract {operation}: body must be empty for {status}.\n{where}"
        )
        return

    # 3. Формат ответа (Content-Type) такой, как описан?
    content_type = response.headers.get("Content-Type", "").split(";")[0]
    assert content_type in content, (
        f"Contract {operation}: Content-Type {content_type!r} is not documented. "
        f"Documented: {list(content)}\n{where}"
    )
    if content_type != "application/json":
        return

    # 4. JSON-тело соответствует схеме из контракта?
    try:
        body = response.json()
    except ValueError:
        raise AssertionError(f"Contract {operation}: body is not valid JSON.\n{where}") from None

    # "components" нужен, чтобы внутри схемы работали ссылки "$ref".
    schema = {
        **content["application/json"]["schema"],
        "components": SPEC["components"],
    }
    try:
        jsonschema.validate(
            instance=body,
            schema=schema,
            format_checker=jsonschema.FormatChecker(),
        )
    except jsonschema.ValidationError as error:
        # Вместо многостраничного трейсбека jsonschema — одна строка о сути.
        location = "/".join(str(part) for part in error.absolute_path) or "<root>"
        raise AssertionError(
            f"Contract {operation}: body does not match schema "
            f"at {location}: {error.message}\n{where}"
        ) from None


# --- Отложенная проверка контракта в API-клиентах -------------------------------------
#
# Принцип «сначала поведение, потом контракт»: клиент не прерывает тест на первом
# нарушении схемы, а записывает его. Тогда тест сначала сообщает о нарушенном
# бизнес-правиле (например, 200 вместо 404 по BR-08), а нарушения контракта хук
# в conftest.py показывает после — отдельной секцией или как причину падения,
# если все проверки теста прошли. Так один дефект контракта не маскирует другой дефект.

_violations = None  # список нарушений текущего теста; None — сбор не идёт


def start_collecting():
    """Начинает сбор нарушений для нового теста (старые отбрасываются)."""
    global _violations
    _violations = []


def stop_collecting():
    """Завершает сбор и возвращает накопленные нарушения."""
    global _violations
    collected, _violations = _violations or [], None
    return collected


def take_violations():
    """Забирает накопленные нарушения; сбор продолжается с пустого списка."""
    global _violations
    if _violations is None:
        return []
    collected, _violations = _violations, []
    return collected


def check_response(response, path, method):
    """Проверка ответа клиентом: в тесте — отложенная, вне pytest — сразу.

    Внутри теста нарушение записывается и не прерывает тест. Без активного
    сбора (например, в отладочном скрипте) работает как assert_matches_openapi.
    """
    if _violations is None:
        assert_matches_openapi(response, path, method)
        return
    try:
        assert_matches_openapi(response, path, method)
    except AssertionError as error:
        _violations.append(str(error))
