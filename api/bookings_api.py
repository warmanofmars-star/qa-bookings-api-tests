import requests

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

    def create(self, payload):
        url = f"{self.base_url}/api/bookings"
        response = requests.post(url, json=payload, headers=self.headers, timeout=10)
        self._register_created(response)
        return self._check(response, "/api/bookings", "post")

    def delete(self, booking_id):
        """Удаление брони (BR-09). При 204 id уходит из реестра:
        уборка не должна получать 404 на бронь, которую тест уже удалил."""
        url = f"{self.base_url}/api/bookings/{booking_id}"
        response = requests.delete(url, headers=self.headers, timeout=10)
        if self.created_ids is not None and response.status_code == 204:
            self.created_ids.discard(booking_id)
        return self._check(response, "/api/bookings/{id}", "delete")

    def get(self, booking_id):
        url = f"{self.base_url}/api/bookings/{booking_id}"
        response = requests.get(url, headers=self.headers, timeout=10)
        return self._check(response, "/api/bookings/{id}", "get")

    def list(self, **params):
        """Поиск броней; params — query-параметры (status, page, limit, sort…)."""
        url = f"{self.base_url}/api/bookings"
        response = requests.get(url, params=params, headers=self.headers, timeout=10)
        return self._check(response, "/api/bookings", "get")

    def replace(self, booking_id, payload):
        """Полная замена брони (PUT): payload — все обязательные поля."""
        url = f"{self.base_url}/api/bookings/{booking_id}"
        response = requests.put(url, json=payload, headers=self.headers, timeout=10)
        return self._check(response, "/api/bookings/{id}", "put")

    def update(self, booking_id, fields):
        """Частичное изменение брони (PATCH): только переданные поля."""
        url = f"{self.base_url}/api/bookings/{booking_id}"
        response = requests.patch(url, json=fields, headers=self.headers, timeout=10)
        return self._check(response, "/api/bookings/{id}", "patch")

    def change_status(self, booking_id, status_or_body):
        """Смена статуса (BR-06).

        Строка "confirmed" отправляется как {"status": "confirmed"};
        словарь отправляется как есть — для негативных тестов, например {}.
        """
        if isinstance(status_or_body, str):
            body = {"status": status_or_body}
        else:
            body = status_or_body
        url = f"{self.base_url}/api/bookings/{booking_id}/status"
        response = requests.patch(url, json=body, headers=self.headers, timeout=10)
        return self._check(response, "/api/bookings/{id}/status", "patch")
