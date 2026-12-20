import requests

from utils.contract import assert_matches_openapi


class AuthApi:
    def __init__(self, base_url, check_contract=True):
        """check_contract=True — каждый ответ проверяется по openapi.yaml."""
        self.base_url = base_url
        self.check_contract = check_contract

    def _check(self, response, path, method):
        """Проверка ответа по контракту; path — шаблон как в спецификации."""
        if self.check_contract:
            assert_matches_openapi(response, path, method)
        return response

    def login(self, credentials):
        url = f"{self.base_url}/api/auth/login"
        response = requests.post(url, json=credentials, timeout=10)
        return self._check(response, "/api/auth/login", "post")
