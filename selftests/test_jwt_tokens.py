"""Порча JWT (utils/jwt_tokens.py): меняются декодированные байты, без стенда."""

import pytest

from utils import jwt_tokens

HEADER = jwt_tokens.encode_json({"alg": "HS256", "typ": "JWT"})
PAYLOAD = jwt_tokens.encode_json({"sub": "a" * 24, "role": "user", "iat": 1, "exp": 3601})
# 32 байта подписи → 43 символа base64url: у последнего символа 2 «лишних» бита.
SIGNATURE = jwt_tokens.b64url_encode(bytes(range(32)))
TOKEN = f"{HEADER}.{PAYLOAD}.{SIGNATURE}"


def test_payload_change_keeps_header_and_signature():
    forged = jwt_tokens.with_payload(TOKEN, role="admin")

    head, _, signature = forged.split(".")
    assert (head, signature) == (HEADER, SIGNATURE)
    assert jwt_tokens.payload(forged) == {**jwt_tokens.payload(TOKEN), "role": "admin"}


def test_payload_change_to_the_same_value_is_refused():
    with pytest.raises(AssertionError, match="did not change the decoded payload"):
        jwt_tokens.with_payload(TOKEN, role="user")


def test_alg_none_has_no_signature():
    forged = jwt_tokens.alg_none(TOKEN)

    assert jwt_tokens.header(forged)["alg"] == "none"
    assert forged.endswith(".") and forged.split(".")[1] == PAYLOAD


def test_signature_of_other_token():
    other = f"{HEADER}.{PAYLOAD}.{jwt_tokens.b64url_encode(bytes(range(1, 33)))}"

    forged = jwt_tokens.with_signature_of(TOKEN, other)

    assert forged.split(".")[2] == other.split(".")[2]


def test_last_base64_char_with_same_bytes_is_not_tampering():
    """Замена последнего символа только в «лишних» битах — те же байты, порчи нет."""
    last = SIGNATURE[-1]
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    same_bytes = alphabet[alphabet.index(last) ^ 1]  # младший бит из 6 — за краем 32 байт
    lookalike = f"{HEADER}.{PAYLOAD}.{SIGNATURE[:-1]}{same_bytes}"
    assert lookalike != TOKEN
    assert jwt_tokens.b64url_decode(lookalike.split(".")[2]) == bytes(range(32))

    with pytest.raises(AssertionError, match="did not change the decoded signature"):
        jwt_tokens.with_signature_of(TOKEN, lookalike)


def test_without_signature():
    assert jwt_tokens.without_signature(TOKEN) == f"{HEADER}.{PAYLOAD}."


@pytest.mark.parametrize("token", ["a.b", "a.b.c.d", ""])
def test_not_three_parts(token):
    with pytest.raises(AssertionError, match="3 parts"):
        jwt_tokens.split(token)
