"""JCS 消息构造与 Ed25519/SHA-256 签名（第 7.2 节）。"""

from __future__ import annotations

import base64
import hashlib

import jcs
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

DOMAIN_CONTROL = "CTWS-Q4-1/CONTROL"
DOMAIN_PIXEL = "CTWS-Q4-1/PIXEL"
DOMAIN_META = "CTWS-Q4-1/META"


def jcs_bytes(obj) -> bytes:
    """RFC8785 JCS 规范化字节。"""
    return jcs.canonicalize(obj)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_hash(manifest: dict) -> str:
    return sha256_hex(jcs_bytes(manifest))


def control_message(manifest: dict) -> dict:
    return {"domain": DOMAIN_CONTROL, "manifest": manifest}


def region_message(manifest: dict, frame: int, quadrant: str, bounds, pixels_hash: str) -> dict:
    return {
        "domain": DOMAIN_PIXEL,
        "manifestHash": manifest_hash(manifest),
        "frame": frame,
        "quadrant": quadrant,
        "bounds": bounds,
        "pixelsHash": pixels_hash,
    }


def metadata_message(manifest: dict, fields_hash: str) -> dict:
    return {
        "domain": DOMAIN_META,
        "manifestHash": manifest_hash(manifest),
        "fieldsHash": fields_hash,
    }


def sign(obj, private_key: Ed25519PrivateKey) -> str:
    """对 JCS 字节做 Ed25519 签名，返回 base64。"""
    return base64.b64encode(private_key.sign(jcs_bytes(obj))).decode("ascii")


def verify(obj, signature_b64: str, public_key: Ed25519PublicKey) -> bool:
    """验证签名；无效/异常返回 False。"""
    try:
        public_key.verify(base64.b64decode(signature_b64), jcs_bytes(obj))
        return True
    except Exception:  # noqa: BLE001
        return False
