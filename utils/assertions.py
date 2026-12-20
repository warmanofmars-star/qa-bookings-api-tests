"""Общие проверки ответов API."""

import jsonschema

from utils.contract import SPEC, _resolve

# Схема единого формата ошибки (BR-11) прямо из контракта.
# "components" нужен, чтобы внутри схемы работали ссылки "$ref".
ERROR_SCHEMA = {
    **_resolve({"$ref": "#/components/schemas/ErrorResponse"}),
    "components": SPEC["components"],
}


def _describe(response):
    """Метод, URL, статус и тело ответа: всё, что нужно для разбора падения."""
    request = response.request
    return (
        f"{request.method} {request.url} -> {response.status_code}\n"
        f"Body: {response.text}"
    )


def assert_error(response, status, code, fields=None):
    """Проверяет ответ-ошибку по контракту.

    1. Статус-код равен status.
    2. Тело соответствует схеме ErrorResponse из openapi.yaml (BR-11).
    3. error.code равен code.
    4. Если передан fields: каждое поле есть в error.details[].field.

    При любом провале в сообщении есть метод, URL, статус и тело ответа.
    """
    where = _describe(response)

    assert response.status_code == status, (
        f"Expected status {status}.\n{where}"
    )

    try:
        body = response.json()
    except ValueError:
        raise AssertionError(f"Body is not valid JSON.\n{where}") from None

    try:
        jsonschema.validate(instance=body, schema=ERROR_SCHEMA)
    except jsonschema.ValidationError as error:
        raise AssertionError(
            f"Body does not match ErrorResponse: {error.message}\n{where}"
        ) from None

    error = body["error"]
    assert error["code"] == code, (
        f"Expected error.code {code!r}, got {error['code']!r}.\n{where}"
    )

    if fields:
        actual = [detail["field"] for detail in error["details"]]
        missing = [field for field in fields if field not in actual]
        assert not missing, (
            f"Fields {missing} are not in error.details "
            f"(got {actual}).\n{where}"
        )
