from app.core.security import (
    generate_confirmation_id,
    generate_token,
    hash_password,
    hash_token,
    redact,
    verify_password,
)


def test_password_roundtrip():
    h = hash_password("correct horse battery staple")
    assert h != "correct horse battery staple"
    assert verify_password("correct horse battery staple", h)
    assert not verify_password("wrong", h)


def test_verify_password_handles_garbage_hash():
    assert not verify_password("x", "not-a-hash")


def test_tokens_are_unique_and_high_entropy():
    tokens = {generate_token() for _ in range(1000)}
    assert len(tokens) == 1000
    assert all(t.startswith("tg_") and len(t) >= 40 for t in tokens)


def test_confirmation_ids_unique():
    ids = {generate_confirmation_id() for _ in range(1000)}
    assert len(ids) == 1000


def test_token_hash_is_deterministic_and_not_raw():
    t = generate_token()
    assert hash_token(t) == hash_token(t)
    assert t not in hash_token(t)


def test_redact_never_returns_full_token():
    t = generate_token()
    assert t not in redact(t)
    assert redact(None) == "<none>"
