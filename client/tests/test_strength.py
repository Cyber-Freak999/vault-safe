from __future__ import annotations

from vaultsafe_client.strength import StrengthResult, check_strength


def test_strong_password_is_ok():
    result = check_strength("CorrectHorseBattery7!")
    assert isinstance(result, StrengthResult)
    assert result.ok is True
    assert result.score == 4
    assert result.issues == []


def test_too_short_rejected():
    result = check_strength("Abcdefg1!")
    assert result.ok is False
    assert "too short" in result.issues[0].lower()


def test_missing_char_classes_rejected():
    result = check_strength("alllowercase123456")
    assert result.ok is False
    assert "character" in result.issues[0].lower()


def test_matches_username_rejected():
    result = check_strength("AlicePass12345!", username="alice")
    assert result.ok is False
    assert "username" in result.issues[0].lower()


def test_trivial_repeat_rejected():
    result = check_strength("aaaaaaaaaaaaaa")
    assert result.ok is False
    assert "repet" in result.issues[0].lower() or "simple" in result.issues[0].lower()


def test_score_range():
    for pw in ("a", "Ab1!", "Abcdefg1!", "CorrectHorseBattery7!"):
        result = check_strength(pw)
        assert 0 <= result.score <= 4
