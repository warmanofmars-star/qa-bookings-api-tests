"""Служебные адреса — REQUIREMENTS.md §9: /health, /ready, /api/info и спецификация."""

from api.http_client import send
from utils.contract import check_response


class ServiceApi:
    def __init__(self, base_url, token=None, check_contract=True):
        """Публичные служебные адреса: токен не нужен.

        token — только для матрицы доступа; token=None — без заголовка Authorization.
        check_contract=True — ответы /health, /ready, /api/info проверяются по
        openapi.yaml (отложенно). Адресов /api-docs в спецификации нет: их ответы
        не проверяются.
        """
        self.base_url = base_url
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.check_contract = check_contract

    def _get(self, path, contract=True):
        url = f"{self.base_url}{path}"
        response = send("GET", url, headers=self.headers)
        if contract and self.check_contract:
            check_response(response, path, "get")
        return response

    def health(self):
        """Процесс жив."""
        return self._get("/health")

    def ready(self):
        """Приложение подключено к базе и готово."""
        return self._get("/ready")

    def info(self):
        """Версия, сборка, имя базы, дата сервера today."""
        return self._get("/api/info")

    def api_docs(self):
        """Swagger UI; редирект /api-docs → /api-docs/ requests проходит сам."""
        return self._get("/api-docs", contract=False)

    def openapi_yaml(self):
        """Спецификация стенда в YAML."""
        return self._get("/api-docs/openapi.yaml", contract=False)

    def openapi_json(self):
        """Спецификация стенда в JSON."""
        return self._get("/api-docs/openapi.json", contract=False)
