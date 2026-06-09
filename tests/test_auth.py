"""
Tests for authentication utilities (auth.py).
"""

import pytest

from douyin_downloader.auth import (
    create_user_token,
    generate_user_id,
    hash_password,
    is_valid_email,
    verify_password,
    verify_user_token,
)


class TestGenerateUserId:
    """User ID generation."""

    def test_generates_uuid(self):
        uid = generate_user_id()
        assert len(uid) == 36  # Standard UUID length
        assert uid.count("-") == 4

    def test_unique_ids(self):
        ids = {generate_user_id() for _ in range(100)}
        assert len(ids) == 100  # All unique


class TestJwtToken:
    """JWT token creation and verification."""

    def test_create_and_verify(self):
        token = create_user_token("test-user-123", "anonymous")
        assert isinstance(token, str)
        assert len(token) > 20

        payload = verify_user_token(token)
        assert payload is not None
        assert payload["sub"] == "test-user-123"
        assert payload["typ"] == "anonymous"
        assert "exp" in payload
        assert "iat" in payload

    def test_verify_registered_user(self):
        token = create_user_token("user-456", "registered")
        payload = verify_user_token(token)
        assert payload["typ"] == "registered"

    def test_verify_invalid_token(self):
        payload = verify_user_token("not-a-valid-jwt-token")
        assert payload is None

    def test_verify_tampered_token(self):
        token = create_user_token("user-789", "anonymous")
        # Tamper with the payload part
        parts = token.split(".")
        parts[1] = "dGFtcGVyZWQ"  # base64 of "tampered"
        tampered = ".".join(parts)
        payload = verify_user_token(tampered)
        assert payload is None

    def test_verify_empty_token(self):
        payload = verify_user_token("")
        assert payload is None

    def test_verify_none_token(self):
        payload = verify_user_token(None)
        assert payload is None

    def test_token_for_different_users(self):
        t1 = create_user_token("user-a")
        t2 = create_user_token("user-b")
        p1 = verify_user_token(t1)
        p2 = verify_user_token(t2)
        assert p1["sub"] == "user-a"
        assert p2["sub"] == "user-b"
        assert p1["sub"] != p2["sub"]


class TestPasswordHashing:
    """Password hashing and verification."""

    def test_hash_and_verify(self):
        password = "my-secure-password-123"
        hashed = hash_password(password)
        assert hashed != password
        assert hashed.startswith("$2")  # bcrypt prefix ($2a$ or $2b$)
        assert verify_password(password, hashed) is True

    def test_verify_wrong_password(self):
        hashed = hash_password("correct-password")
        assert verify_password("wrong-password", hashed) is False

    def test_verify_empty_password(self):
        hashed = hash_password("test")
        assert verify_password("", hashed) is False

    def test_hash_is_deterministic_for_verify(self):
        """Same password hash should verify (but hashes differ due to salt)."""
        pw = "my-password"
        h1 = hash_password(pw)
        h2 = hash_password(pw)
        # Different salts produce different hashes
        assert h1 != h2
        # But both verify
        assert verify_password(pw, h1) is True
        assert verify_password(pw, h2) is True

    def test_hash_empty_password(self):
        hashed = hash_password("")
        assert len(hashed) > 0
        assert verify_password("", hashed) is True

    def test_hash_long_password(self):
        """bcrypt truncates to 72 bytes, so long passwords still work."""
        pw = "x" * 72
        hashed = hash_password(pw)
        assert verify_password(pw, hashed) is True

    def test_unicode_password(self):
        pw = "中文密码测试123"
        hashed = hash_password(pw)
        assert verify_password(pw, hashed) is True


class TestEmailValidation:
    """Email format validation."""

    def test_valid_emails(self):
        assert is_valid_email("user@example.com") is True
        assert is_valid_email("test.user@domain.co") is True
        assert is_valid_email("name+tag@company.org") is True

    def test_invalid_emails(self):
        assert is_valid_email("") is False
        assert is_valid_email("not-an-email") is False
        assert is_valid_email("@domain.com") is False
        assert is_valid_email("user@") is False
        assert is_valid_email("user@.com") is False
        assert is_valid_email("user @domain.com") is False
