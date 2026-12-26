from functools import partial

from api.http_client import Call, send
from utils.contract import check_response


class CreatedIds:
    """Реестр id созданных броней для уборки. Дубли не добавляются:
    повторный DELETE дал бы 404 и ложный провал уборки."""

    def __init__(self):
        self._ids = []

    def add(self, booking_id):
        if booking_id not in self._ids:
            self._ids.append(booking_id)

    def discard(self, booking_id):
        """Убирает id из реестра (бронь уже удалена); неизвестный id — без ошибки."""
        if booking_id in self._ids:
            self._ids.remove(booking_id)

    def __iter__(self):
        return iter(list(self._ids))

    def __len__(self):
        return len(self._ids)


class BookingsApi:
    def __init__(
        self, base_url, token=None, check_contract=True, created_ids=None, authorization=None
    ):
        """token=None — анонимный клиент: заголовок Authorization не отправляется.

        authorization — значение заголовка Authorization целиком, вместо token
        (схема Basic, токен без слова Bearer…; тесты §8).

        check_contract=True — каждый ответ проверяется по openapi.yaml (отложенно).
        created_ids — реестр CreatedIds: id каждой созданной брони (201)
        попадает туда ДО проверки контракта, чтобы уборка сработала
        даже при дефекте в теле ответа.
        """
        self.base_url = base_url
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        if authorization is not None:
            self.headers = {"Authorization": authorization}
        self.check_contract = check_contract
        self.created_ids = created_ids

    def _check(self, response, path, method):
        """Проверка ответа по контракту; path — шаблон как в спецификации.

        Нарушение не прерывает тест, а откладывается до его конца (check_response).
        """
        if self.check_contract:
            check_response(response, path, method)
        return response

    def _register_created(self, response):
        """Запоминает id созданной брони. Не падает, если тело не JSON или без id:
        понятную ошибку потом даст проверка контракта."""
        if self.created_ids is None or response.status_code != 201:
            return
        try:
            booking_id = response.json().get("id")
        except (ValueError, AttributeError):
            return
        if booking_id:
            self.created_ids.add(booking_id)

    # Методы *_call описывают запрос, но не отправляют его: они нужны для
    # одновременных запросов (utils/concurrency.py).

    def create_call(self, payload):
        return Call(
            "POST",
            f"{self.base_url}/api/bookings",
            {"json": payload, "headers": self.headers},
            check=partial(self._check, path="/api/bookings", method="post"),
            register=self._register_created,
        )

    def create(self, payload):
        return self.create_call(payload).send()

    def delete(self, booking_id):
        """Удаление брони (BR-09). При 204 id уходит из реестра:
        уборка не должна получать 404 на бронь, которую тест уже удалил."""
        url = f"{self.base_url}/api/bookings/{booking_id}"
        response = send("DELETE", url, headers=self.headers)
        if self.created_ids is not None and response.status_code == 204:
            self.created_ids.discard(booking_id)
        return self._check(response, "/api/bookings/{id}", "delete")

    def get(self, booking_id):
        url = f"{self.base_url}/api/bookings/{booking_id}"
        response = send("GET", url, headers=self.headers)
        return self._check(response, "/api/bookings/{id}", "get")

    def list(self, **params):
        """Поиск броней; params — query-параметры (status, page, limit, sort…)."""
        url = f"{self.base_url}/api/bookings"
        response = send("GET", url, params=params, headers=self.headers)
        return self._check(response, "/api/bookings", "get")

    def replace_call(self, booking_id, payload):
        return Call(
            "PUT",
            f"{self.base_url}/api/bookings/{booking_id}",
            {"json": payload, "headers": self.headers},
            check=partial(self._check, path="/api/bookings/{id}", method="put"),
        )

    def replace(self, booking_id, payload):
        """Полная замена брони (PUT): payload — все обязательные поля."""
        return self.replace_call(booking_id, payload).send()

    def update_call(self, booking_id, fields):
        return Call(
            "PATCH",
            f"{self.base_url}/api/bookings/{booking_id}",
            {"json": fields, "headers": self.headers},
            check=partial(self._check, path="/api/bookings/{id}", method="patch"),
        )

    def update(self, booking_id, fields):
        """Частичное изменение брони (PATCH): только переданные поля."""
        return self.update_call(booking_id, fields).send()

    def change_status_call(self, booking_id, status_or_body):
        """Строка "confirmed" отправляется как {"status": "confirmed"};
        словарь отправляется как есть — для негативных тестов, например {}.
        """
        if isinstance(status_or_body, str):
            body = {"status": status_or_body}
        else:
            body = status_or_body
        return Call(
            "PATCH",
            f"{self.base_url}/api/bookings/{booking_id}/status",
            {"json": body, "headers": self.headers},
            check=partial(self._check, path="/api/bookings/{id}/status", method="patch"),
        )

    def change_status(self, booking_id, status_or_body):
        """Смена статуса (BR-06); тело — как в change_status_call."""
        return self.change_status_call(booking_id, status_or_body).send()
