"""Password hashing and token behaviour."""

import time
import uuid

import jwt
import pytest

from app.core.config import settings
from app.core.errors import AuthenticationError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    token_fingerprint,
    verify_password,
)


def test_password_roundtrip():
    stored = hash_password("correct horse battery staple")
    assert stored.startswith("scrypt$")
    assert verify_password("correct horse battery staple", stored)
    assert not verify_password("wrong password", stored)


def test_hash_is_salted():
    first = hash_password("same-password")
    second = hash_password("same-password")
    assert first != second


def test_short_password_rejected():
    with pytest.raises(ValueError):
        hash_password("short")


def test_malformed_hash_is_rejected():
    assert not verify_password("anything", "not-a-hash")


def test_access_token_roundtrip():
    user_id = uuid.uuid4()
    token = create_access_token(user_id)
    payload = decode_token(token, expected_type="access")
    assert payload["sub"] == str(user_id)


def test_wrong_token_type_is_refused():
    token = create_access_token(uuid.uuid4())
    with pytest.raises(AuthenticationError):
        decode_token(token, expected_type="refresh")


def test_tampered_token_is_refused():
    token = create_access_token(uuid.uuid4())
    with pytest.raises(AuthenticationError):
        decode_token(token + "x", expected_type="access")


def test_expired_token_is_refused():
    expired = jwt.encode(
        {"sub": str(uuid.uuid4()), "type": "access", "exp": int(time.time()) - 10},
        settings.secret_key,
        algorithm="HS256",
    )
    with pytest.raises(AuthenticationError):
        decode_token(expired, expected_type="access")


def test_refresh_token_has_jti_and_expiry():
    token, jti, expires_at = create_refresh_token(uuid.uuid4())
    payload = decode_token(token, expected_type="refresh")
    assert payload["jti"] == jti
    assert expires_at > __import__("datetime").datetime.now(
        __import__("datetime").timezone.utc
    )


def test_fingerprint_is_stable_and_not_the_token():
    token, _, _ = create_refresh_token(uuid.uuid4())
    assert token_fingerprint(token) == token_fingerprint(token)
    assert token_fingerprint(token) != token
