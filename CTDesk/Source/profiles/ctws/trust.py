"""可信公钥配置（IF-07、FR-35）：版本 + key_id + 公钥，换钥即换版本。"""

from __future__ import annotations

import dataclasses

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


@dataclasses.dataclass(frozen=True)
class TrustConfig:
    version: str
    key_id: str
    public_key: Ed25519PublicKey

    @classmethod
    def from_pem(cls, version: str, key_id: str, pem: bytes) -> "TrustConfig":
        key = serialization.load_pem_public_key(pem)
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError("公钥不是 Ed25519")
        return cls(version=version, key_id=key_id, public_key=key)


def cache_key(trust: TrustConfig, instance_uid: str, frame: int,
              content_fingerprint: str) -> tuple:
    """验证缓存键：换钥（version 变化）使旧缓存整体失效。"""
    return (trust.version, trust.key_id, instance_uid, frame, content_fingerprint)
