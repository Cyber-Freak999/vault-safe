import base64

import pytest
from vaultsafe_client.kdf import KdfParams, derive_kek, derive_verifier

FAST = KdfParams(memory_cost=8, iterations=1, parallelism=1)


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _register_payload(
    username: str = "alice", password: str = "correct horse battery staple"
) -> dict:
    kdf_salt = b"a" * 16
    verifier_salt = b"b" * 16
    kek = derive_kek(password, kdf_salt, FAST)
    verifier = derive_verifier(kek, verifier_salt, FAST)
    return {
        "username": username,
        "kdf_salt": _b64(kdf_salt),
        "verifier_salt": _b64(verifier_salt),
        "verifier": _b64(verifier),
        "kdf_params": FAST.to_dict(),
    }


def _register_and_login(api_client) -> None:
    payload = _register_payload()
    assert api_client.post("/api/auth/register", payload, format="json").status_code == 201
    token = api_client.post(
        "/api/auth/login",
        {"username": "alice", "verifier": payload["verifier"]},
        format="json",
    ).json()["token"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token}")


def _change_password_payload() -> dict:
    new_salt = b"c" * 16
    new_verifier_salt = b"d" * 16
    kek = derive_kek("new password", new_salt, FAST)
    verifier = derive_verifier(kek, new_verifier_salt, FAST)
    return {
        "kdf_salt": _b64(new_salt),
        "verifier_salt": _b64(new_verifier_salt),
        "verifier": _b64(verifier),
        "kdf_params": FAST.to_dict(),
    }


def _profile_snapshot() -> tuple[bytes, bytes, bytes, dict]:
    from accounts.models import VaultUserProfile

    profile = VaultUserProfile.objects.get(user__username="alice")
    return (
        bytes(profile.kdf_salt),
        bytes(profile.verifier_salt),
        bytes(profile.verifier),
        profile.kdf_params,
    )


def test_register_creates_user_and_profile(api_client, django_db):
    res = api_client.post("/api/auth/register", _register_payload(), format="json")
    assert res.status_code == 201
    assert res.json()["username"] == "alice"


def test_register_rejects_duplicate_username(api_client, django_db):
    api_client.post("/api/auth/register", _register_payload(), format="json")
    res = api_client.post("/api/auth/register", _register_payload(), format="json")
    assert res.status_code == 400


def test_register_rejects_bad_base64(api_client, django_db):
    payload = _register_payload()
    payload["verifier"] = "!!!not-base64!!!"
    res = api_client.post("/api/auth/register", payload, format="json")
    assert res.status_code == 400


def test_register_stores_no_plaintext_password(api_client, django_db):
    from django.contrib.auth.models import User

    api_client.post("/api/auth/register", _register_payload(), format="json")
    user = User.objects.get(username="alice")
    assert user.has_usable_password() is False


def test_preauth_returns_kdf_material(api_client, django_db):
    api_client.post("/api/auth/register", _register_payload(), format="json")
    res = api_client.get("/api/auth/preauth", {"username": "alice"})
    assert res.status_code == 200
    body = res.json()
    assert body["kdf_params"] == FAST.to_dict()
    assert body["kdf_salt"] == _b64(b"a" * 16)


def test_preauth_unknown_user_404(api_client, django_db):
    res = api_client.get("/api/auth/preauth", {"username": "ghost"})
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "user_not_found"


def test_login_returns_token(api_client, django_db):
    received = api_client.post("/api/auth/register", _register_payload(), format="json")
    assert received.status_code == 201
    payload = _register_payload()
    res = api_client.post(
        "/api/auth/login",
        {"username": "alice", "verifier": payload["verifier"]},
        format="json",
    )
    assert res.status_code == 200
    assert res.json()["token"]


def test_login_rejects_wrong_verifier(api_client, django_db):
    api_client.post("/api/auth/register", _register_payload(), format="json")
    res = api_client.post(
        "/api/auth/login",
        {"username": "alice", "verifier": _b64(b"\x00" * 32)},
        format="json",
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "invalid_credentials"


def test_me_requires_token_and_returns_username(api_client, django_db):
    api_client.post("/api/auth/register", _register_payload(), format="json")
    payload = _register_payload()
    token = api_client.post(
        "/api/auth/login",
        {"username": "alice", "verifier": payload["verifier"]},
        format="json",
    ).json()["token"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    res = api_client.get("/api/me")
    assert res.status_code == 200
    assert res.json()["username"] == "alice"


def test_logout_deletes_token(api_client, django_db):
    api_client.post("/api/auth/register", _register_payload(), format="json")
    payload = _register_payload()
    token = api_client.post(
        "/api/auth/login",
        {"username": "alice", "verifier": payload["verifier"]},
        format="json",
    ).json()["token"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    assert api_client.post("/api/auth/logout").status_code == 204
    api_client.credentials()
    res = api_client.get("/api/me", HTTP_AUTHORIZATION=f"Token {token}")
    assert res.status_code == 401


def test_login_locks_after_max_failures(api_client, django_db):
    api_client.post("/api/auth/register", _register_payload(), format="json")
    res = None
    for _ in range(5):
        res = api_client.post(
            "/api/auth/login",
            {"username": "alice", "verifier": _b64(b"\x00" * 32)},
            format="json",
        )
    assert res.status_code == 400
    payload = _register_payload()
    res = api_client.post(
        "/api/auth/login",
        {"username": "alice", "verifier": payload["verifier"]},
        format="json",
    )
    assert res.status_code == 429
    assert res.json()["error"]["code"] == "account_locked"


def test_change_password_requires_token(api_client, django_db):
    res = api_client.post("/api/auth/change-password", {}, format="json")
    assert res.status_code == 401


def test_change_password_updates_profile(api_client, django_db):
    from accounts.models import VaultUserProfile

    reg = _register_payload()
    api_client.post("/api/auth/register", reg, format="json")
    token = api_client.post(
        "/api/auth/login",
        {"username": "alice", "verifier": reg["verifier"]},
        format="json",
    ).json()["token"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    new_salt = b"c" * 16
    new_verifier_salt = b"d" * 16
    kek = derive_kek("new password", new_salt, FAST)
    verifier = derive_verifier(kek, new_verifier_salt, FAST)
    res = api_client.post(
        "/api/auth/change-password",
        {
            "kdf_salt": _b64(new_salt),
            "verifier_salt": _b64(new_verifier_salt),
            "verifier": _b64(verifier),
            "kdf_params": FAST.to_dict(),
        },
        format="json",
    )
    assert res.status_code == 204

    profile = VaultUserProfile.objects.get(user__username="alice")
    assert bytes(profile.kdf_salt) == new_salt
    assert bytes(profile.verifier_salt) == new_verifier_salt
    assert bytes(profile.verifier) == verifier
    assert profile.kdf_params == FAST.to_dict()

    # old verifier no longer valid
    api_client.credentials()
    res = api_client.post(
        "/api/auth/login",
        {"username": "alice", "verifier": reg["verifier"]},
        format="json",
    )
    assert res.status_code == 400


@pytest.mark.parametrize(
    "overrides",
    [
        {"memory_cost": 262145},
        {"iterations": 11},
        {"parallelism": 17},
        {"hash_len": 65},
        {"memory_cost": 7},
        {"iterations": 0},
        {"parallelism": 0},
        {"hash_len": 15},
    ],
)
def test_change_password_rejects_out_of_range_kdf_params(api_client, django_db, overrides):
    _register_and_login(api_client)
    before = _profile_snapshot()
    payload = _change_password_payload()
    payload["kdf_params"] = {**FAST.to_dict(), **overrides}

    res = api_client.post("/api/auth/change-password", payload, format="json")

    assert res.status_code == 400
    assert _profile_snapshot() == before


@pytest.mark.parametrize(
    "overrides",
    [
        {"memory_cost": "8"},
        {"iterations": True},
        {"parallelism": 1.0},
        {"hash_len": None},
    ],
)
def test_change_password_rejects_non_int_kdf_params(api_client, django_db, overrides):
    _register_and_login(api_client)
    before = _profile_snapshot()
    payload = _change_password_payload()
    payload["kdf_params"] = {**FAST.to_dict(), **overrides}

    res = api_client.post("/api/auth/change-password", payload, format="json")

    assert res.status_code == 400
    assert _profile_snapshot() == before


@pytest.mark.parametrize(
    "bad_params",
    [
        {k: v for k, v in FAST.to_dict().items() if k != "hash_len"},
        {**FAST.to_dict(), "extra": 1},
        "not-a-dict",
    ],
)
def test_change_password_rejects_missing_or_extra_kdf_params(api_client, django_db, bad_params):
    _register_and_login(api_client)
    before = _profile_snapshot()
    payload = _change_password_payload()
    payload["kdf_params"] = bad_params

    res = api_client.post("/api/auth/change-password", payload, format="json")

    assert res.status_code == 400
    assert _profile_snapshot() == before


@pytest.mark.parametrize(
    "bad_params",
    [
        {**FAST.to_dict(), "memory_cost": 262145},
        {**FAST.to_dict(), "iterations": True},
        {k: v for k, v in FAST.to_dict().items() if k != "hash_len"},
    ],
)
def test_register_rejects_invalid_kdf_params(api_client, django_db, bad_params):
    from accounts.models import VaultUserProfile

    payload = _register_payload()
    payload["kdf_params"] = bad_params

    res = api_client.post("/api/auth/register", payload, format="json")

    assert res.status_code == 400
    assert not VaultUserProfile.objects.filter(user__username="alice").exists()


def test_change_password_records_audit_entry(api_client, django_db):
    _register_and_login(api_client)

    res = api_client.post("/api/auth/change-password", _change_password_payload(), format="json")

    assert res.status_code == 204
    actions = [entry["action"] for entry in api_client.get("/api/audit").json()]
    assert "change_password" in actions
