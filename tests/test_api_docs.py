"""Спецификация на стенде — REQUIREMENTS.md §9: /api-docs, openapi.yaml, openapi.json.

Спецификация стенда должна описывать то же, что contracts/openapi.yaml, по которому
проверяются все ответы: иначе тесты и стенд опираются на разные контракты.
Сравниваются paths и components (info, servers, tags — описание, не контракт).
"""

import pytest
import yaml

from api.service_api import ServiceApi
from utils.contract import SPEC, describe_response
from utils.spec_diff import format_differences, spec_differences

pytestmark = pytest.mark.br("§9")


@pytest.fixture
def service_api(base_url):
    return ServiceApi(base_url)


def media_type(response):
    return response.headers.get("Content-Type", "").split(";")[0].strip().lower()


@pytest.fixture
def stand_yaml(service_api):
    """openapi.yaml стенда как объект."""
    response = service_api.openapi_yaml()
    assert response.status_code == 200, describe_response(response)
    return yaml.safe_load(response.text)


@pytest.fixture
def stand_json(service_api):
    """openapi.json стенда как объект."""
    response = service_api.openapi_json()
    assert response.status_code == 200, describe_response(response)
    assert media_type(response) == "application/json", describe_response(response)
    return response.json()


def test_api_docs_page(service_api):
    """Swagger UI: HTML-страница (после редиректа, если он есть)."""
    response = service_api.api_docs()
    where = (
        f"{response.request.url} -> {response.status_code} {response.headers.get('Content-Type')}"
    )
    assert response.status_code == 200, where
    assert media_type(response) == "text/html", where
    assert "swagger-ui" in response.text.lower(), f"Not a Swagger UI page.\n{where}"


def test_openapi_yaml_and_json_are_the_same(stand_yaml, stand_json):
    differences = spec_differences(stand_yaml, stand_json)
    assert not differences, format_differences("openapi.yaml vs openapi.json", differences)


@pytest.mark.parametrize("section", ["paths", "components"])
def test_stand_spec_matches_contract(stand_yaml, section):
    """Отличия contracts/openapi.yaml (ожидаемое) от openapi.yaml стенда."""
    assert section in stand_yaml, f"No {section!r} in the stand's openapi.yaml"
    differences = spec_differences(SPEC[section], stand_yaml[section], (section,))
    assert not differences, format_differences(
        f"contracts/openapi.yaml vs stand openapi.yaml, {section}", differences
    )
