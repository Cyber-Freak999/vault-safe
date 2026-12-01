import base64
from typing import Any, cast

from django.contrib.auth.models import User
from rest_framework import serializers

_KDF_PARAM_RANGES: dict[str, tuple[int, int]] = {
    "memory_cost": (8, 262144),
    "iterations": (1, 10),
    "parallelism": (1, 16),
    "hash_len": (16, 64),
}


def _validate_kdf_params(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        raise serializers.ValidationError("kdf_params must be an object")
    if set(value) != set(_KDF_PARAM_RANGES):
        missing = sorted(set(_KDF_PARAM_RANGES) - set(value))
        unexpected = sorted(set(value) - set(_KDF_PARAM_RANGES))
        problems = []
        if missing:
            problems.append(f"missing {', '.join(missing)}")
        if unexpected:
            problems.append(f"unexpected {', '.join(unexpected)}")
        raise serializers.ValidationError("; ".join(problems))
    for key, (minimum, maximum) in _KDF_PARAM_RANGES.items():
        param = value[key]
        if isinstance(param, bool) or not isinstance(param, int):
            raise serializers.ValidationError(f"'{key}' must be an integer")
        if not minimum <= param <= maximum:
            raise serializers.ValidationError(f"'{key}' must be between {minimum} and {maximum}")
    return cast(dict[str, int], value)


def _b64_validator(value: str) -> None:
    try:
        base64.b64decode(value, validate=True)
    except Exception as exc:
        raise serializers.ValidationError("must be base64-encoded bytes") from exc


class PreauthSerializer(serializers.Serializer[dict[str, Any]]):
    username = serializers.CharField(max_length=150)


class RegisterSerializer(serializers.Serializer[dict[str, Any]]):
    username = serializers.CharField(max_length=150)
    kdf_salt = serializers.CharField(validators=[_b64_validator])
    verifier_salt = serializers.CharField(validators=[_b64_validator])
    verifier = serializers.CharField(validators=[_b64_validator])
    kdf_params = serializers.JSONField()

    def validate_username(self, value: str) -> str:
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("username already taken")
        return value

    def validate_kdf_params(self, value: Any) -> dict[str, int]:
        return _validate_kdf_params(value)


class LoginSerializer(serializers.Serializer[dict[str, Any]]):
    username = serializers.CharField(max_length=150)
    verifier = serializers.CharField(validators=[_b64_validator])


class ChangePasswordSerializer(serializers.Serializer[dict[str, Any]]):
    kdf_salt = serializers.CharField(validators=[_b64_validator])
    verifier_salt = serializers.CharField(validators=[_b64_validator])
    verifier = serializers.CharField(validators=[_b64_validator])
    kdf_params = serializers.JSONField()

    def validate_kdf_params(self, value: Any) -> dict[str, int]:
        return _validate_kdf_params(value)
