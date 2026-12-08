"""Adlos Messenger E2EE cryptographic primitives.

Implements the exact Adlos protocol:
- Room ID derivation: SHA-256(sorted([idA, idB]) joined by "_" or "__")[:15]
- Room key decoding: 32-byte key from Base64Url (with Standard Base64 fallback)
- Text encryption: AES-256-CBC with PKCS7 padding, random 16-byte IV,
  formatted as "<iv_standard_base64>:<ciphertext_standard_base64>"
- Binary/file encryption: AES-256-CBC with PKCS7 padding, random 16-byte IV,
  formatted as raw bytes: iv (16 bytes) + ciphertext
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

AES_KEY_SIZE = 32
AES_BLOCK_SIZE_BYTES = 16
AES_BLOCK_SIZE_BITS = 128

_BASE64URL_RE = re.compile(r"^[A-Za-z0-9_-]+=*$")
_BASE64STD_RE = re.compile(r"^[A-Za-z0-9+/]+=*$")


class CryptoError(ValueError):
    """Raised when key decoding, encryption, or decryption fails."""


def derive_room_id(id_a: str, id_b: str) -> str:
    """Derive the primary 15-char Adlos room ID from two participant IDs.

    Sorts [id_a, id_b] lexicographically, joins with "_", computes lowercase
    SHA-256 hex digest, and returns the first 15 characters.
    """
    ordered = sorted([id_a, id_b])
    joined = f"{ordered[0]}_{ordered[1]}"
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:15]


def derive_room_id_alt(id_a: str, id_b: str) -> str:
    """Derive the alternate 15-char Adlos room ID using double underscore ("__")."""
    ordered = sorted([id_a, id_b])
    joined = f"{ordered[0]}__{ordered[1]}"
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:15]


def generate_room_key() -> str:
    """Generate a random 32-byte room key encoded as unpadded Base64Url."""
    return base64.urlsafe_b64encode(os.urandom(AES_KEY_SIZE)).rstrip(b"=").decode("ascii")


def _pad_base64(value: str) -> str:
    remainder = len(value) % 4
    if remainder == 1:
        raise CryptoError("Invalid Base64 length.")
    if remainder:
        return value + ("=" * (4 - remainder))
    return value


def decode_room_key(room_key: str | bytes) -> bytes:
    """Decode a 32-byte AES-256 room key from Base64Url (fallback: Standard Base64).

    Accepts raw 32-byte keys directly as a convenience.
    """
    if isinstance(room_key, bytes):
        if len(room_key) != AES_KEY_SIZE:
            raise CryptoError(f"Expected {AES_KEY_SIZE}-byte key, got {len(room_key)} bytes.")
        return room_key

    cleaned = room_key.strip()
    if not cleaned:
        raise CryptoError("Room key is empty.")

    decoded: bytes | None = None
    padded = _pad_base64(cleaned)

    # 1. Try Base64Url first (Adlos standard for room_key)
    if _BASE64URL_RE.match(padded):
        try:
            normalized = padded.replace("-", "+").replace("_", "/")
            decoded = base64.b64decode(normalized, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise CryptoError("Failed to decode Base64Url room key.") from exc
    # 2. Fallback to Standard Base64 with padding
    elif _BASE64STD_RE.match(padded):
        try:
            decoded = base64.b64decode(padded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise CryptoError("Failed to decode Base64 room key.") from exc
    else:
        raise CryptoError("Room key contains invalid Base64/Base64Url characters.")

    if len(decoded) != AES_KEY_SIZE:
        raise CryptoError(
            f"Decoded room key must be exactly {AES_KEY_SIZE} bytes, got {len(decoded)} bytes."
        )
    return decoded


def _aes_cbc_encrypt(plaintext: bytes, key: bytes, iv: bytes | None = None) -> tuple[bytes, bytes]:
    if len(key) != AES_KEY_SIZE:
        raise CryptoError(f"Invalid AES-256 key length: {len(key)}")
    if iv is None:
        iv = os.urandom(AES_BLOCK_SIZE_BYTES)
    elif len(iv) != AES_BLOCK_SIZE_BYTES:
        raise CryptoError(f"Invalid IV length: {len(iv)}")

    padder = padding.PKCS7(AES_BLOCK_SIZE_BITS).padder()
    padded = padder.update(plaintext) + padder.finalize()

    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    encryptor = cipher.encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    return iv, ciphertext


def _aes_cbc_decrypt(ciphertext: bytes, key: bytes, iv: bytes) -> bytes:
    if len(key) != AES_KEY_SIZE:
        raise CryptoError(f"Invalid AES-256 key length: {len(key)}")
    if len(iv) != AES_BLOCK_SIZE_BYTES:
        raise CryptoError(f"Invalid IV length: {len(iv)}")
    if not ciphertext or len(ciphertext) % AES_BLOCK_SIZE_BYTES != 0:
        raise CryptoError("Ciphertext length must be a positive multiple of 16 bytes.")

    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    decryptor = cipher.decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()

    unpadder = padding.PKCS7(AES_BLOCK_SIZE_BITS).unpadder()
    try:
        return unpadder.update(padded) + unpadder.finalize()
    except ValueError as exc:
        raise CryptoError("Decryption failed: invalid padding or wrong key.") from exc


def encrypt_text(plaintext: str, room_key: str | bytes, *, iv: bytes | None = None) -> str:
    """Encrypt UTF-8 text into Adlos format: '<iv_standard_b64>:<ciphertext_standard_b64>'."""
    key = decode_room_key(room_key)
    used_iv, ciphertext = _aes_cbc_encrypt(plaintext.encode("utf-8"), key, iv=iv)
    iv_b64 = base64.b64encode(used_iv).decode("ascii")
    ct_b64 = base64.b64encode(ciphertext).decode("ascii")
    return f"{iv_b64}:{ct_b64}"


def decrypt_text(encrypted_text: str, room_key: str | bytes) -> str:
    """Decrypt Adlos '<iv_standard_b64>:<ciphertext_standard_b64>' into UTF-8 text."""
    key = decode_room_key(room_key)
    parts = encrypted_text.strip().split(":")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise CryptoError("Invalid encrypted text format; expected '<iv_b64>:<ciphertext_b64>'.")

    try:
        iv = base64.b64decode(_pad_base64(parts[0]), validate=True)
        ciphertext = base64.b64decode(_pad_base64(parts[1]), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise CryptoError("Invalid Base64 in encrypted text payload.") from exc

    plaintext_bytes = _aes_cbc_decrypt(ciphertext, key, iv)
    try:
        return plaintext_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CryptoError("Decrypted payload is not valid UTF-8.") from exc


def encrypt_bytes(data: bytes, room_key: str | bytes, *, iv: bytes | None = None) -> bytes:
    """Encrypt binary data (image/audio/file) as raw 'iv (16 bytes) + ciphertext'."""
    key = decode_room_key(room_key)
    used_iv, ciphertext = _aes_cbc_encrypt(data, key, iv=iv)
    return used_iv + ciphertext


def decrypt_bytes(blob: bytes, room_key: str | bytes) -> bytes:
    """Decrypt Adlos binary file format: first 16 bytes = IV, remainder = AES-256-CBC ciphertext."""
    key = decode_room_key(room_key)
    if len(blob) < AES_BLOCK_SIZE_BYTES * 2:
        raise CryptoError("Encrypted binary payload is too short (minimum 32 bytes).")
    iv = blob[:AES_BLOCK_SIZE_BYTES]
    ciphertext = blob[AES_BLOCK_SIZE_BYTES:]
    return _aes_cbc_decrypt(ciphertext, key, iv)
