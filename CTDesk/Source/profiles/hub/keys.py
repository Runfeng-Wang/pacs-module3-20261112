"""Controlled Ed25519 trust registry for CTHUB-Q4 verification."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Iterable

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .canonical import canonicalize, decode_base64url, encode_base64url


def ed25519_key_id(raw_public_key: bytes) -> str:
    if not isinstance(raw_public_key, bytes):
        raise TypeError("raw_public_key must be bytes")
    if len(raw_public_key) != 32:
        raise ValueError("Ed25519 public key must be 32 bytes")
    return "ed25519-sha256:" + encode_base64url(hashlib.sha256(raw_public_key).digest())


class KeyRegistryError(ValueError):
    """Invalid controlled key-registry configuration."""


class KeyLookupError(LookupError):
    """Unverifiable key lookup with a stable reason code."""

    def __init__(self, code: str, key_id: str) -> None:
        super().__init__(f"{code}: {key_id}")
        self.code = code
        self.key_id = key_id


@dataclass(frozen=True, slots=True)
class TrustedKey:
    key_id: str
    raw_public_key: bytes
    state: str = "trusted"

    @classmethod
    def from_base64url(
        cls, public_key: str, *, state: str = "trusted", key_id: str | None = None
    ) -> "TrustedKey":
        raw = decode_base64url(public_key, expected_length=32)
        derived = ed25519_key_id(raw)
        if key_id is not None and key_id != derived:
            raise KeyRegistryError("configured key ID does not match public-key fingerprint")
        if state not in {"trusted", "disabled"}:
            raise KeyRegistryError("key state must be trusted or disabled")
        return cls(derived, raw, state)


class TrustedKeyRegistry:
    """Immutable validated key registry; DICOM-carried keys are never accepted."""

    def __init__(self, keys: Iterable[TrustedKey]) -> None:
        entries: dict[str, TrustedKey] = {}
        for key in keys:
            if not isinstance(key, TrustedKey):
                raise TypeError("registry entries must be TrustedKey")
            derived = ed25519_key_id(key.raw_public_key)
            if key.key_id != derived:
                raise KeyRegistryError("key ID does not match public-key fingerprint")
            if key.state not in {"trusted", "disabled"}:
                raise KeyRegistryError("key state must be trusted or disabled")
            if key.key_id in entries:
                raise KeyRegistryError(f"duplicate key ID: {key.key_id}")
            entries[key.key_id] = key
        self._keys = entries
        configuration = [
            {
                "key_id": key.key_id,
                "public_key": encode_base64url(key.raw_public_key),
                "state": key.state,
            }
            for key in sorted(entries.values(), key=lambda item: item.key_id)
        ]
        self._configuration_version = encode_base64url(
            hashlib.sha256(canonicalize(configuration)).digest()
        )

    @property
    def configuration_version(self) -> str:
        return self._configuration_version

    def resolve(self, key_id: str) -> Ed25519PublicKey:
        key = self._keys.get(key_id)
        if key is None:
            raise KeyLookupError("unknown_key", key_id)
        if key.state == "disabled":
            raise KeyLookupError("key_disabled", key_id)
        return Ed25519PublicKey.from_public_bytes(key.raw_public_key)

    def __len__(self) -> int:
        return len(self._keys)
