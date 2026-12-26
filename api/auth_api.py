import uuid
from dataclasses import dataclass, field
from functools import partial

from api.bookings_api import CreatedIds
from api.http_client import Call, send
from utils.contract import check_response

# Домен e-mail пользователей, которых создают тесты. Уборка удаляет из базы
# только документ с e-mail на этом домене и с меткой своего теста.
TEST_DOMAIN = "auth.autotest.qa"


@dataclass
class CreatedUser:
    """Пользователь из ответа 201: id, отправленные e-mail и пароль, брони для уборки."""

    id: str
    email: object
    password: object
    bookings: CreatedIds = field(default_factory=CreatedIds)


class CreatedUsers:
    """Реестр пользователей, созданных в одном тесте; label — метка теста в e-mail."""

    def __init__(self, label=None):
        self.label = label or uuid.uuid4().hex[:12]
        self._users = {}
        self._emails = 0

    def email(self):
        """Новый e-mail теста: u<n>.<метка>@auth.autotest.qa."""
        self._emails += 1
        return f"u{self._emails}.{self.label}@{TEST_DOMAIN}"

    def add(self, user_id, email, password):
        return self._users.setdefault(user_id, CreatedUser(user_id, email, password))

    def get(self, user_id):
        return self._users[user_id]

    def __iter__(self):
        return iter(list(self._users.values()))

    def __len__(self):
        return len(self._users)


class AuthApi:
    def __init__(self, base_url, check_contract=True, created_users=None):
        """check_contract=True — каждый ответ проверяется по openapi.yaml (отложенно).

        created_users — реестр CreatedUsers: id каждого созданного пользователя (201)
        попадает туда до проверки контракта, даже если тест ждал 400 или 409.
        """
        self.base_url = base_url
        self.check_contract = check_contract
        self.created_users = created_users

    def _check(self, response, path, method):
        """Проверка ответа по контракту; path — шаблон как в спецификации.

        Нарушение не прерывает тест, а откладывается до его конца (check_response).
        """
        if self.check_contract:
            check_response(response, path, method)
        return response

    def _register_created(self, response, body):
        """Запоминает id пользователя из 201; тело не JSON или без id — без ошибки."""
        if self.created_users is None or response.status_code != 201:
            return
        try:
            user_id = response.json().get("id")
        except (ValueError, AttributeError):
            return
        if user_id:
            sent = body if isinstance(body, dict) else {}
            self.created_users.add(user_id, sent.get("email"), sent.get("password"))

    def register_call(self, body):
        """Запрос регистрации без отправки: для одновременных запросов (utils/concurrency.py)."""
        return Call(
            "POST",
            f"{self.base_url}/api/auth/register",
            {"json": body},
            check=partial(self._check, path="/api/auth/register", method="post"),
            register=partial(self._register_created, body=body),
        )

    def register(self, body):
        """POST /api/auth/register; body отправляется как есть (для негативных тестов)."""
        return self.register_call(body).send()

    def login(self, credentials):
        url = f"{self.base_url}/api/auth/login"
        response = send("POST", url, json=credentials)
        return self._check(response, "/api/auth/login", "post")

    def me(self, token=None, authorization=None):
        """Текущий пользователь по токену; token=None — без заголовка Authorization.

        authorization — значение заголовка целиком (схема Basic, токен без Bearer…).
        """
        url = f"{self.base_url}/api/auth/me"
        if authorization is not None:
            headers = {"Authorization": authorization}
        else:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
        response = send("GET", url, headers=headers)
        return self._check(response, "/api/auth/me", "get")
