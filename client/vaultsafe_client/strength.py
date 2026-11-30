from __future__ import annotations

import re
import string
from dataclasses import dataclass

MIN_LENGTH = 12
MIN_CLASSES = 3
_REPEAT = re.compile(r"^(.)\1+$")
_SEQUENCE = re.compile(r"^(?:0123456789|1234567890|abcdefgh|hgfedcba).*$")


@dataclass(frozen=True)
class StrengthResult:
    ok: bool
    score: int
    issues: list[str]


def _char_classes_present(password: str) -> int:
    groups = (
        string.ascii_lowercase,
        string.ascii_uppercase,
        string.digits,
        string.punctuation,
    )
    return sum(1 for group in groups if any(c in group for c in password))


def check_strength(password: str, username: str = "") -> StrengthResult:
    issues: list[str] = []
    score = 0

    if len(password) >= MIN_LENGTH:
        score += 1
    else:
        issues.append(f"password too short (minimum {MIN_LENGTH} characters)")

    if username and username.lower() in password.lower():
        issues.append("password must not match the username")
    else:
        score += 1

    if _REPEAT.match(password) or _SEQUENCE.match(password):
        issues.append("password is too simple or repetitive")
    else:
        score += 1

    if _char_classes_present(password) >= MIN_CLASSES:
        score += 1
    else:
        issues.append("password needs more character variety (lower, upper, digit, symbol)")

    return StrengthResult(ok=score == 4, score=score, issues=issues)
