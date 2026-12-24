"""验证器（FR-23~27）：控制清单 → 四区 → 字段组，输出 FrameResult。"""

from __future__ import annotations

import dataclasses
import enum

from . import codec, fields, messages
from .pixels import region_pixels_hash
from .quadrant import QUADRANTS, quadrant_bounds
from .trust import TrustConfig


class VerifyState(str, enum.Enum):
    OK = "通过"
    PIXEL_FAIL = "像素失败"
    FIELD_FAIL = "字段失败"
    MIXED = "像素与字段均失败"
    CONTROL_FAIL = "控制失败"
    NO_SIGNATURE = "无签名"
    UNKNOWN_KEY = "未知密钥"
    MALFORMED = "结构损坏"
    UNVERIFIED = "未验证"


@dataclasses.dataclass
class FrameResult:
    instance_uid: str
    frame: int
    content_fingerprint: str
    trust_version: str
    state: VerifyState
    control_ok: bool = False
    regions: dict[str, bool | None] = dataclasses.field(default_factory=dict)
    fields_ok: bool | None = None
    key_id: str = ""
    reason: str = ""

    @property
    def key(self) -> tuple:
        """异步防串：结果绑定实例/帧/内容指纹/信任版本。"""
        return (self.instance_uid, self.frame, self.content_fingerprint, self.trust_version)


class SignatureVerifier:
    """验证器：verify_frame(dataset, frame, pixels, trust, content_fingerprint)。"""

    def verify_frame(self, dataset, frame: int, pixels, trust: TrustConfig,
                     content_fingerprint: str) -> FrameResult:
        base = FrameResult(
            instance_uid=str(getattr(dataset, "SOPInstanceUID", "")),
            frame=frame,
            content_fingerprint=content_fingerprint,
            trust_version=trust.version,
            state=VerifyState.UNVERIFIED,
        )

        payload = codec.read_payload(dataset)
        if payload is None:
            base.state = VerifyState.NO_SIGNATURE
            base.reason = "无课程签名"
            return base

        manifest = payload.get("manifest")
        if not isinstance(manifest, dict):
            base.state = VerifyState.MALFORMED
            base.reason = "签名结构损坏"
            return base

        key_id = str(manifest.get("key_id", ""))
        base.key_id = key_id
        if key_id != trust.key_id:
            base.state = VerifyState.UNKNOWN_KEY
            base.reason = "没有对应可信公钥，无法验证"
            return base

        control_sig = payload.get("control_sig")
        if not control_sig:
            base.state = VerifyState.MALFORMED
            base.reason = "缺少控制清单签名"
            return base
        if not messages.verify(messages.control_message(manifest), control_sig, trust.public_key):
            base.state = VerifyState.CONTROL_FAIL
            base.reason = "控制清单验证失败"
            return base
        base.control_ok = True

        try:
            rows = int(manifest["rows"])
            cols = int(manifest["columns"])
            bounds = quadrant_bounds(rows, cols)
            bits_stored = int(manifest["pixel_interpretation"]["bits_stored"])
            pixel_rep = int(manifest["pixel_interpretation"]["pixel_representation"])
        except (KeyError, TypeError, ValueError):
            base.state = VerifyState.CONTROL_FAIL
            base.reason = "控制清单分区或像素解释规则无效"
            return base

        region_sigs = payload.get("regions", {}).get(str(frame), {})
        pixels_ok = True
        for q in QUADRANTS:
            sig = region_sigs.get(q)
            if not sig:
                base.state = VerifyState.MALFORMED
                base.reason = f"缺少 {q} 区签名"
                base.regions = {qq: (qq in region_sigs) for qq in QUADRANTS}
                return base
            phash = region_pixels_hash(pixels, bounds[q], bits_stored, pixel_rep)
            msg = messages.region_message(manifest, frame, q, bounds[q], phash)
            ok = messages.verify(msg, sig, trust.public_key)
            base.regions[q] = ok
            pixels_ok = pixels_ok and ok

        fields_ok: bool | None = None
        meta_sig = payload.get("metadata_sig")
        if meta_sig:
            try:
                tags = [fields.tag_from_str(s) for s in manifest.get("field_tags", [])]
            except (ValueError, AttributeError):
                tags = []
            recs = fields.field_records(dataset, tags)
            fhash = messages.sha256_hex(messages.jcs_bytes(recs))
            msg = messages.metadata_message(manifest, fhash)
            fields_ok = messages.verify(msg, meta_sig, trust.public_key)
        base.fields_ok = fields_ok

        if not pixels_ok and fields_ok is False:
            base.state = VerifyState.MIXED
            base.reason = "像素区域与信息字段均验签失败"
        elif not pixels_ok:
            base.state = VerifyState.PIXEL_FAIL
            base.reason = "像素区域验签失败"
        elif fields_ok is False:
            base.state = VerifyState.FIELD_FAIL
            base.reason = "信息字段验签失败"
        else:
            base.state = VerifyState.OK
            base.reason = "受保护内容验签通过"
        return base
