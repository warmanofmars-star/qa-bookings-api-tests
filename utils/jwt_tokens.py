"""Разбор и порча JWT без секрета подписи (§8 Auth).

Порча меняет декодированные байты части токена, а не символ base64:
последний символ base64url может отличаться лишь «лишними» битами и давать
те же байты. Каждая функция порчи проверяет, что байты действительно изменились.
"""

import base64
import json


def b64url_decode(part):
    """Байты части токена (base64url без «=»)."""
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def b64url_encode(data):
    """base64url без «=», как в JWT."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def encode_json(data):
    return b64url_encode(json.dumps(data, separators=(",", ":")).encode())


def split(token):
    """Три части токена: header, payload, signature (строки base64url)."""
    parts = token.split(".")
    assert len(parts) == 3, f"JWT must have 3 parts, got {len(parts)}: {token!r}"
    return parts


def header(token):
    return json.loads(b64url_decode(split(token)[0]))


def payload(token):
    return json.loads(b64url_decode(split(token)[1]))


def _assert_bytes_changed(old_part, new_part, what):
    old, new = b64url_decode(old_part), b64url_decode(new_part)
    assert old != new, f"Tampering did not change the decoded {what}: {old!r}"


def with_payload(token, **changes):
    """Тот же header и СТАРАЯ подпись, в payload заменены поля changes."""
    head, body, signature = split(token)
    data = {**payload(token), **changes}
    new_body = encode_json(data)
    _assert_bytes_changed(body, new_body, "payload")
    return f"{head}.{new_body}.{signature}"


def alg_none(token):
    """header {"alg": "none"}, тот же payload, подписи нет."""
    head, body, _ = split(token)
    new_head = encode_json({**header(token), "alg": "none"})
    _assert_bytes_changed(head, new_head, "header")
    return f"{new_head}.{body}."


def with_signature_of(token, other):
    """header и payload из token, подпись из другого токена other."""
    head, body, signature = split(token)
    other_signature = split(other)[2]
    _assert_bytes_changed(signature, other_signature, "signature")
    return f"{head}.{body}.{other_signature}"


def without_signature(token):
    """header и payload без подписи: «h.p.»."""
    head, body, signature = split(token)
    assert b64url_decode(signature), "Token has no signature to remove"
    return f"{head}.{body}."
