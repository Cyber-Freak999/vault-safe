import base64
import json

import httpx
import pytest

from vaultsafe_client.client import RotationError, VaultApiError, VaultClient
from vaultsafe_client.envelope import Envelope, build_envelope, unseal_envelope
from vaultsafe_client.kdf import DefaultParams, KdfParams, derive_kek

FAST = KdfParams(memory_cost=8, iterations=1, parallelism=1)


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _challenge() -> dict:
    return {
        "kdf_salt": _b64(b"a" * 16),
        "verifier_salt": _b64(b"c" * 16),
        "kdf_params": FAST.to_dict(),
    }


def _make_client(handler) -> VaultClient:
    return VaultClient(
        "http://testserver",
        transport=httpx.MockTransport(handler),
    )


def _item(item_id: int, vault_id: int, service: str, secret: dict, kek: bytes) -> dict:
    return {
        "id": item_id,
        "vault": vault_id,
        "service": service,
        "tags": [],
        "envelope": build_envelope(secret, kek).to_dict(),
    }


class _VaultStub:
    def __init__(
        self,
        *,
        vaults: list[dict] | None = None,
        items: dict[int, dict] | None = None,
    ) -> None:
        self.vaults: list[dict] = vaults or []
        self.items: dict[int, dict] = items or {}
        self.calls: list[tuple[str, str]] = []
        self.patch_attempts: list[int] = []
        self.patches: list[tuple[int, dict]] = []
        self.password_changes: list[dict] = []
        self.password_change_attempted = False
        self.fail_change_password = False
        self.fail_rollback_ids: set[int] = set()

    def handler(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        self.calls.append((method, path))
        if path == "/api/auth/preauth":
            return httpx.Response(200, json=_challenge())
        if path == "/api/auth/login":
            return httpx.Response(200, json={"token": "tok123"})
        if method == "GET" and path == "/api/vaults":
            return httpx.Response(200, json=self.vaults)
        if method == "POST" and path == "/api/auth/change-password":
            self.password_change_attempted = True
            if self.fail_change_password:
                return httpx.Response(
                    500, json={"error": {"code": "internal_error", "message": "boom"}}
                )
            self.password_changes.append(json.loads(request.content))
            return httpx.Response(204)
        parts = path.strip("/").split("/")
        if method == "GET" and len(parts) == 4 and parts[:2] == ["api", "vaults"]:
            vault_id = int(parts[2])
            return httpx.Response(
                200,
                json=[item for item in self.items.values() if item["vault"] == vault_id],
            )
        if len(parts) == 3 and parts[:2] == ["api", "items"]:
            item_id = int(parts[2])
            if method == "GET":
                return httpx.Response(200, json=self.items[item_id])
            if method == "PATCH":
                body = json.loads(request.content)
                self.patch_attempts.append(item_id)
                if item_id in self.fail_rollback_ids and self.password_change_attempted:
                    return httpx.Response(
                        500, json={"error": {"code": "internal_error", "message": "patch boom"}}
                    )
                self.items[item_id]["envelope"] = body["envelope"]
                self.patches.append((item_id, body["envelope"]))
                return httpx.Response(200, json=self.items[item_id])
        raise AssertionError(f"unexpected {method} {path}")


def test_login_sets_token_and_kek():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/preauth":
            return httpx.Response(200, json=_challenge())
        if request.url.path == "/api/auth/login":
            assert "verifier" in json.loads(request.content)
            return httpx.Response(200, json={"token": "tok123"})
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client = _make_client(handler)
    client.login("alice", "hunter2")
    assert client._token == "tok123"
    assert client._kek == derive_kek("hunter2", b"a" * 16, FAST)


def test_authed_requests_send_token_header():
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/preauth":
            return httpx.Response(200, json=_challenge())
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "tok123"})
        if request.url.path == "/api/me":
            seen["auth"] = request.headers.get("Authorization", "")
            return httpx.Response(200, json={"username": "alice"})
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client = _make_client(handler)
    client.login("alice", "hunter2")
    assert client.me() == {"username": "alice"}
    assert seen["auth"] == "Token tok123"


def test_api_error_surfaces_code_and_message():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/preauth":
            return httpx.Response(200, json=_challenge())
        if request.url.path == "/api/auth/login":
            return httpx.Response(
                400,
                json={"error": {"code": "invalid_credentials", "message": "nope"}},
            )
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client = _make_client(handler)
    with pytest.raises(VaultApiError) as exc:
        client.login("alice", "wrong")
    assert exc.value.code == "invalid_credentials"
    assert exc.value.status == 400


def test_create_item_and_get_secret_round_trip():
    stored: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/preauth":
            return httpx.Response(200, json=_challenge())
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "tok123"})
        if request.method == "POST" and request.url.path == "/api/vaults/1/items":
            body = json.loads(request.content)
            stored.update(body)
            return httpx.Response(
                201,
                json={
                    "id": 7,
                    "created_at": "2026-01-01T00:00:00Z",
                    "updated_at": "2026-01-01T00:00:00Z",
                    "last_accessed_at": None,
                    **body,
                },
            )
        if request.method == "GET" and request.url.path == "/api/items/7":
            return httpx.Response(200, json=stored)
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client = _make_client(handler)
    client.login("alice", "master")
    client.create_item(1, "github", {"password": "s3cret"}, tags=["work"])
    assert stored["service"] == "github"
    assert stored["tags"] == ["work"]
    assert "ciphertext" in stored["envelope"]
    assert client.get_secret(7)["password"] == "s3cret"
    assert "s3cret" not in stored["envelope"]["ciphertext"]


def test_works_before_unlock_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/preauth":
            return httpx.Response(200, json=_challenge())
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "tok123"})
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client = _make_client(handler)
    assert client._kek is None
    try:
        client.create_item(1, "github", {"password": "x"})
    except VaultApiError as exc:
        assert exc.code == "not_unlocked"
    else:
        raise AssertionError("expected not_unlocked error")


def test_non_json_success_response_is_mapped():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/preauth":
            return httpx.Response(200, json=_challenge())
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "tok123"})
        if request.url.path == "/api/me":
            return httpx.Response(200, text="not-json")
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client = _make_client(handler)
    client.login("alice", "hunter2")
    with pytest.raises(VaultApiError) as exc:
        client.me()
    assert exc.value.code == "unexpected_response"


def test_change_password_posts_base64_salts_verifier_and_params():
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/auth/change-password"
        seen.update(json.loads(request.content))
        return httpx.Response(204)

    client = _make_client(handler)
    client.change_password(
        kdf_salt=b"a" * 16,
        verifier_salt=b"b" * 16,
        verifier=b"c" * 32,
        kdf_params=DefaultParams,
    )

    assert seen == {
        "kdf_salt": _b64(b"a" * 16),
        "verifier_salt": _b64(b"b" * 16),
        "verifier": _b64(b"c" * 32),
        "kdf_params": DefaultParams.to_dict(),
    }


def test_rotate_master_password_rewraps_and_changes_verifier():
    old_kek = derive_kek("master", b"a" * 16, FAST)
    secrets = {7: {"password": "s3cret"}, 9: {"password": "work"}}
    stub = _VaultStub(
        vaults=[{"id": 1, "name": "personal"}, {"id": 2, "name": "work"}],
        items={
            7: _item(7, 1, "github", secrets[7], old_kek),
            9: _item(9, 2, "wiki", secrets[9], old_kek),
        },
    )
    client = _make_client(stub.handler)
    client.login("alice", "master")

    client.rotate_master_password("NewP@ssword1234", params=FAST)

    assert len(stub.password_changes) == 1
    payload = stub.password_changes[0]
    assert payload["kdf_params"] == FAST.to_dict()
    new_kek = derive_kek("NewP@ssword1234", base64.b64decode(payload["kdf_salt"]), FAST)
    assert len(stub.patches) == 2
    for item_id, envelope in stub.patches:
        assert unseal_envelope(Envelope.from_dict(envelope), new_kek) == secrets[item_id]
    assert client.get_secret(7) == secrets[7]
    assert client.get_secret(9) == secrets[9]


def test_rotate_with_no_items_still_changes_verifier():
    stub = _VaultStub()
    client = _make_client(stub.handler)
    client.login("alice", "master")

    client.rotate_master_password("NewP@ssword1234", params=FAST)

    assert len(stub.password_changes) == 1
    assert stub.patches == []


def test_rotate_verifier_failure_restores_old_kek():
    old_kek = derive_kek("master", b"a" * 16, FAST)
    secrets = {7: {"password": "s3cret"}, 9: {"password": "work"}}
    stub = _VaultStub(
        vaults=[{"id": 1, "name": "personal"}, {"id": 2, "name": "work"}],
        items={
            7: _item(7, 1, "github", secrets[7], old_kek),
            9: _item(9, 2, "wiki", secrets[9], old_kek),
        },
    )
    stub.fail_change_password = True
    client = _make_client(stub.handler)
    client.login("alice", "master")

    with pytest.raises(RotationError) as exc:
        client.rotate_master_password("NewP@ssword1234", params=FAST)

    assert exc.value.rollback_failed is False
    assert len(stub.patches) == 4
    for item_id in (7, 9):
        stored = Envelope.from_dict(stub.items[item_id]["envelope"])
        assert unseal_envelope(stored, old_kek) == secrets[item_id]
    assert client.get_secret(7) == secrets[7]
    assert client.get_secret(9) == secrets[9]


def test_rotate_rollback_failure_is_reported():
    old_kek = derive_kek("master", b"a" * 16, FAST)
    secrets = {7: {"password": "s3cret"}, 9: {"password": "work"}}
    stub = _VaultStub(
        vaults=[{"id": 1, "name": "personal"}, {"id": 2, "name": "work"}],
        items={
            7: _item(7, 1, "github", secrets[7], old_kek),
            9: _item(9, 2, "wiki", secrets[9], old_kek),
        },
    )
    stub.fail_change_password = True
    stub.fail_rollback_ids = {7}
    client = _make_client(stub.handler)
    client.login("alice", "master")

    with pytest.raises(RotationError) as exc:
        client.rotate_master_password("NewP@ssword1234", params=FAST)

    assert exc.value.rollback_failed is True
    assert "rollback failed" in str(exc.value)
    assert stub.patch_attempts == [7, 9, 7, 9]
    stored = Envelope.from_dict(stub.items[9]["envelope"])
    assert unseal_envelope(stored, old_kek) == secrets[9]


def test_rotate_before_login_raises_not_unlocked():
    stub = _VaultStub()
    client = _make_client(stub.handler)

    with pytest.raises(VaultApiError) as exc:
        client.rotate_master_password("NewP@ssword1234", params=FAST)

    assert exc.value.code == "not_unlocked"
    assert stub.calls == []


def test_register_rejects_weak_password():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client = _make_client(handler)
    with pytest.raises(VaultApiError) as exc:
        client.register("alice", "weak")
    assert exc.value.code == "weak_password"
    assert calls == []
