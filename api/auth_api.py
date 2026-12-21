import requests

from utils.contract import check_response


class AuthApi:
    def __init__(self, base_url, check_contract=True):
        """check_contract=True — каждый ответ проверяется по openapi.yaml (отложенно)."""
        self.base_url = base_url
        self.check_contract = check_contract

    def _check(self, response, path, method):
        """Проверка ответа по контракту; path — шаблон как в спецификации.

        Нарушение не прерывает тест, а откладывается до его конца (check_response).
        """
        if self.check_contract:
            check_response(response, path, method)
        return response

    def login(self, credentials):
        url = f"{self.base_url}/api/auth/login"
        response = requests.post(url, json=credentials, timeout=10)
        return self._check(response, "/api/auth/login", "post")

    def me(self, token=None):
        """Текущий пользователь по токену; token=None — без заголовка Authorization."""
        url = f"{self.base_url}/api/auth/me"
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        response = requests.get(url, headers=headers, timeout=10)
        return self._check(response, "/api/auth/me", "get")
