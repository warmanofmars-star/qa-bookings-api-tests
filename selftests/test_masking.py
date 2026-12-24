"""Маскировка секретов (utils/masking.py) и коды scripts/scan_report_secrets.py."""

import base64
import json

import pytest

from config import ADMIN, OTHER_USER, USER
from scripts.scan_report_secrets import main
from selftests.fakes import JWT
from utils.masking import find_secrets, mask, remember

BASIC = base64.b64encode(b"selftest@example.com:Hidden-pass-1").decode()

# id: (текст, что не должно остаться, вид для скрипта проверки, что должно остаться)
SECRETS = {
    "header-bearer": (
        "Authorization: Bearer opaque-1",
        "opaque-1",
        "Authorization",
        "Bearer ***",
    ),
    "header-basic": (f"Authorization: Basic {BASIC}", BASIC, "Authorization", "Basic ***"),
    "header-no-scheme": ("Authorization: opaque-1", "opaque-1", "Authorization", ": ***"),
    "header-dict": ("{'Authorization': 'Bearer op-1'}", "op-1", "Authorization", "'Bearer ***'}"),
    "header-json": (
        '{"authorization": "op-1"}',
        "op-1",
        "Authorization",
        '"authorization": "***"}',
    ),
    "argument": ("authorization = 'Basic op-1'", "op-1", "Authorization", "'Basic ***'"),
    "bearer-in-text": (
        "sent Bearer abcdefgh-12345678",
        "abcdefgh-12345678",
        "Authorization",
        "sent Bearer ***",
    ),
    "basic-in-text": (f"sent Basic {BASIC}", BASIC, "Authorization", "sent Basic ***"),
    "password-json": ('{"password": "pa\\"ss, 1"}', "ss, 1", "password", '{"password": "***"}'),
    "password-escaped-json": (r'"{\"password\":\"pass-1\"}"', "pass-1", "password", "***"),
    "password-dict": ("{'password': 'pass-1', 'a': 1}", "pass-1", "password", "'a': 1"),
    "password-number": ('{"password": 12345678}', "12345678", "password", '"password": ***'),
    "password-repr": ("User(id=1, password='pass-1')", "pass-1", "password", "User(id=1, "),
    "password-cut-by-pytest": ("{'password': 'pass-1...", "pass-1", "password", "'password': '***"),
    "password-query": ("GET /login?password=pass-1&a=1", "pass-1", "password", "&a=1"),
    "access-token": (
        '{"accessToken":"opaque-1"}',
        "opaque-1",
        "accessToken",
        '{"accessToken":"***"}',
    ),
    "jwt": (f"token {JWT} is rejected", JWT, "JWT", "token *** is rejected"),
    "jwt-no-signature": (JWT.rpartition(".")[0] + ".", "eyJ", "JWT", "***"),
    "jwt-cut-by-pytest": (f"token = '{JWT[:30]}...{JWT[-20:]}'", JWT[-20:], "JWT", "token = '***'"),
    "url": (
        "mongodb://root:pass-1@localhost:27018",
        "pass-1",
        "URL credentials",
        "@localhost:27018",
    ),
    "admin-password": (f"got {ADMIN['password']}", ADMIN["password"], "known password", "got ***"),
    "anna-password": (f"got {USER['password']}", USER["password"], "known password", "got ***"),
    "mark-password": (f"got {OTHER_USER['password']}", "Mark123", "known password", "got ***"),
}


@pytest.mark.parametrize(("text", "secret", "kind", "kept"), SECRETS.values(), ids=SECRETS.keys())
def test_secret_is_masked_and_reported(text, secret, kind, kept):
    masked = mask(text)

    assert secret not in masked
    assert kept in masked
    assert kind in find_secrets(text)
    assert find_secrets(masked) == []
    assert mask(masked) == masked


@pytest.mark.parametrize(
    "text",
    [
        "Authorization: Bearer ",
        "The Basic scheme and Basic authorization are rejected, Bearer token is required",
        "Fields ['password'] are not in error.details (got ['email']).",
        '{"field": "password", "message": "must be 8-64 characters"}',
        '{"password": null}',
        '{"tokenType": "Bearer", "expiresIn": 3600}',
        '"Authorization": f"Bearer {token}"',
        "GET http://localhost:8080/api/bookings?page=1 -> 200",
    ],
)
def test_ordinary_text_is_not_changed(text):
    assert mask(text) == text
    assert find_secrets(text) == []


def test_password_of_a_request_is_masked_without_its_field():
    remember("Runtime-secret-1")
    assert mask("leaked: Runtime-secret-1!") == "leaked: ***!"


# --- Скрипт проверки ---------------------------------------------------------------------


def write_results(folder, message="clean", attachment="clean"):
    result = {"name": "test", "statusDetails": {"message": message}}
    (folder / "1-result.json").write_text(json.dumps(result), encoding="utf-8")
    (folder / "1-attachment.txt").write_text(attachment, encoding="utf-8")


def test_scan_of_clean_folder_is_0(tmp_path):
    write_results(tmp_path, attachment=mask(f"Authorization: Bearer {JWT}"))
    assert main([str(tmp_path)]) == 0


@pytest.mark.parametrize("place", ["message", "attachment"])
@pytest.mark.parametrize(
    ("text", "secret", "kind"), [case[:3] for case in SECRETS.values()], ids=SECRETS.keys()
)
def test_scan_finds_secret_and_does_not_print_it(tmp_path, capsys, text, secret, kind, place):
    write_results(tmp_path, **{place: text})

    assert main([str(tmp_path)]) == 1

    output = capsys.readouterr().out
    name = "1-result.json" if place == "message" else "1-attachment.txt"
    assert f"{name}: {kind}" in output
    assert secret not in output


def test_scan_finds_secret_parameter(tmp_path):
    parameter = {"name": "password", "value": "'pass-1'"}
    (tmp_path / "1-result.json").write_text(json.dumps({"parameters": [parameter]}), "utf-8")
    assert main([str(tmp_path)]) == 1


def test_scan_of_missing_or_empty_folder_is_2(tmp_path):
    assert main([str(tmp_path)]) == 2
    assert main([str(tmp_path / "missing")]) == 2
