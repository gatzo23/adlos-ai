"""Unit tests for Adlos Messenger E2EE cryptographic compatibility."""

from __future__ import annotations

import base64
import hashlib
import os

import pytest

from adlos_ai.crypto import (
    CryptoError,
    decode_room_key,
    decrypt_bytes,
    decrypt_text,
    derive_room_id,
    derive_room_id_alt,
    encrypt_bytes,
    encrypt_text,
    generate_room_key,
)


def test_derive_room_id_matches_adlos_spec() -> None:
    # Lexicographical sort: "alice_123" < "bot_999"
    expected_primary = hashlib.sha256(b"alice_123_bot_999").hexdigest()[:15]
    expected_alt = hashlib.sha256(b"alice_123__bot_999").hexdigest()[:15]

    assert derive_room_id("alice_123", "bot_999") == expected_primary
    assert derive_room_id("bot_999", "alice_123") == expected_primary
    assert len(derive_room_id("alice_123", "bot_999")) == 15
    assert derive_room_id("alice_123", "bot_999").islower()

    assert derive_room_id_alt("alice_123", "bot_999") == expected_alt
    assert derive_room_id_alt("bot_999", "alice_123") == expected_alt
    assert expected_primary != expected_alt


def test_derive_room_id_lexicographical_ordering_case_sensitive() -> None:
    # ASCII / Unicode code point order: "Alice" (65) < "bob" (98)
    expected = hashlib.sha256(b"Alice_bob").hexdigest()[:15]
    assert derive_room_id("bob", "Alice") == expected


def test_decode_room_key_base64url_and_standard_base64() -> None:
    raw_key = bytes(range(32))
    # Force characters that differ between Base64Url (-, _) and Standard Base64 (+, /)
    raw_key_special = b"\xfb\xff\xfe" + os.urandom(29)

    b64url_no_pad = base64.urlsafe_b64encode(raw_key_special).rstrip(b"=").decode("ascii")
    b64url_padded = base64.urlsafe_b64encode(raw_key_special).decode("ascii")
    b64std_padded = base64.b64encode(raw_key_special).decode("ascii")

    assert decode_room_key(b64url_no_pad) == raw_key_special
    assert decode_room_key(b64url_padded) == raw_key_special
    assert decode_room_key(b64std_padded) == raw_key_special
    assert decode_room_key(raw_key) == raw_key


@pytest.mark.parametrize(
    "bad_key",
    [
        "",
        "   ",
        "not-valid-length",
        base64.urlsafe_b64encode(b"short_key_16byte").decode("ascii"),
        "!!!invalid-chars!!!",
    ],
)
def test_decode_room_key_rejects_invalid_keys(bad_key: str) -> None:
    with pytest.raises(CryptoError):
        decode_room_key(bad_key)


@pytest.mark.parametrize(
    "plaintext",
    [
        "",
        "Hello Adlos!",
        "A" * 16,  # Exact AES block boundary (tests full-block PKCS7 padding)
        "B" * 32,
        "Grüße aus Deutschland! 🚀🔐\nMehrzeilige Nachricht.",
        "x" * 10_000,
    ],
)
def test_text_encrypt_decrypt_roundtrip_and_format(plaintext: str) -> None:
    room_key = generate_room_key()
    encrypted = encrypt_text(plaintext, room_key)

    # Verify wire format: <iv_standard_base64>:<ciphertext_standard_base64>
    parts = encrypted.split(":")
    assert len(parts) == 2
    iv = base64.b64decode(parts[0], validate=True)
    ct = base64.b64decode(parts[1], validate=True)
    assert len(iv) == 16
    assert len(ct) >= 16 and len(ct) % 16 == 0

    assert decrypt_text(encrypted, room_key) == plaintext


def test_text_encryption_uses_random_iv() -> None:
    room_key = generate_room_key()
    c1 = encrypt_text("same message", room_key)
    c2 = encrypt_text("same message", room_key)
    assert c1 != c2
    assert c1.split(":")[0] != c2.split(":")[0]


def test_text_decrypt_fails_with_wrong_key_or_malformed_format() -> None:
    key1 = generate_room_key()
    key2 = generate_room_key()
    encrypted = encrypt_text("secret payload", key1)

    with pytest.raises(CryptoError):
        decrypt_text(encrypted, key2)

    with pytest.raises(CryptoError):
        decrypt_text("missing_colon_separator", key1)


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"\x89PNG\r\n\x1a\n" + os.urandom(1024),
        b"\xff\xd8\xff" + os.urandom(13),  # 16 bytes exact
        os.urandom(65_537),
    ],
)
def test_binary_file_encrypt_decrypt_roundtrip(payload: bytes) -> None:
    room_key = generate_room_key()
    blob = encrypt_bytes(payload, room_key)

    # First 16 bytes = IV, remainder = ciphertext (multiple of 16)
    assert len(blob) >= 32
    assert (len(blob) - 16) % 16 == 0

    decrypted = decrypt_bytes(blob, room_key)
    assert decrypted == payload


def test_binary_decrypt_rejects_short_or_wrong_key() -> None:
    key1 = generate_room_key()
    key2 = generate_room_key()
    blob = encrypt_bytes(b"binary audio data", key1)

    with pytest.raises(CryptoError):
        decrypt_bytes(b"too short", key1)

    with pytest.raises(CryptoError):
        decrypt_bytes(blob, key2)
