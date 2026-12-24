"""签名辅助工具（FR-29、IF-08）：生成签名副本，不覆盖输入，私钥不进工作站包。"""

from __future__ import annotations

from pathlib import Path

from pydicom import dcmread, dcmwrite

from . import codec, fields, messages
from .pixels import region_pixels_hash
from .quadrant import quadrant_bounds


class SigningTool:
    def __init__(self, private_key, key_id: str, config_version: str = "CTWS-Q4-1"):
        self.private_key = private_key
        self.key_id = key_id
        self.config_version = config_version

    def build_manifest(self, dataset) -> dict:
        rows = int(dataset.Rows)
        cols = int(dataset.Columns)
        return {
            "config_version": self.config_version,
            "algorithm": "Ed25519",
            "digest": "SHA-256",
            "key_id": self.key_id,
            "sop_class_uid": str(getattr(dataset, "SOPClassUID", "")),
            "sop_instance_uid": str(getattr(dataset, "SOPInstanceUID", "")),
            "study_uid": str(getattr(dataset, "StudyInstanceUID", "")),
            "series_uid": str(getattr(dataset, "SeriesInstanceUID", "")),
            "rows": rows,
            "columns": cols,
            "frames": 1,
            "frame_rule": "1-based",
            "pixel_interpretation": {
                "bits_allocated": int(getattr(dataset, "BitsAllocated", 0) or 0),
                "bits_stored": int(getattr(dataset, "BitsStored", 0) or 0),
                "high_bit": int(getattr(dataset, "HighBit", 0) or 0),
                "pixel_representation": int(getattr(dataset, "PixelRepresentation", 0) or 0),
                "samples_per_pixel": int(getattr(dataset, "SamplesPerPixel", 1) or 1),
                "photometric_interpretation": str(getattr(dataset, "PhotometricInterpretation", "")),
            },
            "field_tags": [fields.tag_to_str(t) for t in fields.PROTECTED_FIELD_TAGS],
        }

    def sign(self, dataset, pixels=None) -> dict:
        """就地写入签名私有块；返回 payload（供测试向量记录）。"""
        manifest = self.build_manifest(dataset)
        bounds = quadrant_bounds(manifest["rows"], manifest["columns"])
        if pixels is None:
            pixels = dataset.pixel_array
        bits_stored = manifest["pixel_interpretation"]["bits_stored"]
        pixel_rep = manifest["pixel_interpretation"]["pixel_representation"]

        payload: dict = {
            "version": 1,
            "manifest": manifest,
            "control_sig": messages.sign(messages.control_message(manifest), self.private_key),
            "regions": {},
            "metadata_sig": None,
        }

        frame = 1
        region_sigs = {}
        for q, b in bounds.items():
            phash = region_pixels_hash(pixels, b, bits_stored, pixel_rep)
            region_sigs[q] = messages.sign(
                messages.region_message(manifest, frame, q, b, phash), self.private_key
            )
        payload["regions"][str(frame)] = region_sigs

        recs = fields.field_records(dataset, fields.PROTECTED_FIELD_TAGS)
        fhash = messages.sha256_hex(messages.jcs_bytes(recs))
        payload["metadata_sig"] = messages.sign(
            messages.metadata_message(manifest, fhash), self.private_key
        )

        codec.write_payload(dataset, payload)
        return payload

    def sign_file(self, src: Path, dst: Path) -> Path:
        """读取 src，签名后写到 dst（不覆盖输入）。"""
        ds = dcmread(src)
        self.sign(ds)
        dcmwrite(dst, ds, enforce_file_format=True)
        return dst
