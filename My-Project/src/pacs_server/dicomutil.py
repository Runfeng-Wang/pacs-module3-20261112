"""DICOM 辅助：File Meta 生成、解析、像素与元数据快照哈希、层级字段提取。

“原样保存”的边界：
- 服务器保存的是 C-STORE 中收到的**网络数据集字节**（pynetdicom ``encoded_dataset(include_meta=False)``）。
- 库内 Part-10 文件 = 128 字节前导 + "DICM" + **服务器生成的 File Meta** + 原样数据集字节。
- 服务器没有、也不声称收到了设备源 Part-10 文件的 File Meta 或前导；若 SCU 为传输做了语法转换，
  网络字节本来就与设备文件不同。

三个哈希（dataset / pixel / meta）是实例的普通索引字段，只用于重复实例判定与验收比对
（reduce-scope-week11-review D2），不是完整性基线。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from io import BytesIO

from pydicom import dcmread
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.tag import Tag
from pydicom.uid import UID
from pynetdicom.dsutils import encode_file_meta

from . import __version__
from .util import canonical_json, sha256_hex

# 服务器的实现 UID（2.25 + 由固定名称导出的 UUID，稳定、不依赖注册根）
IMPLEMENTATION_CLASS_UID = UID("2.25." + str(uuid.uuid5(uuid.NAMESPACE_URL,
                                                       "urn:pacs-b-prototype").int))
IMPLEMENTATION_VERSION_NAME = ("PACS_B_" + __version__.replace(".", "_"))[:16]

PIXEL_TAGS = {Tag(0x7FE0, 0x0010), Tag(0x7FE0, 0x0008), Tag(0x7FE0, 0x0009)}

# 索引字段 -> 元数据快照中的标签
PATIENT_FIELDS = {"patient_name": "00100010", "birth_date": "00100030", "sex": "00100040"}
STUDY_FIELDS = {"study_date": "00080020", "study_time": "00080030", "accession": "00080050",
                "study_id": "00200010", "description": "00081030", "referring": "00080090"}
SERIES_FIELDS = {"modality": "00080060", "series_number": "00200011",
                 "description": "0008103E"}


def build_file_bytes(raw_dataset: bytes, sop_class: str, sop_instance: str,
                     transfer_syntax: str, source_ae: str) -> tuple[bytes, int]:
    """返回 (Part-10 文件字节, 数据集起始偏移)。File Meta 由服务器生成。"""
    meta = FileMetaDataset()
    meta.FileMetaInformationVersion = b"\x00\x01"
    meta.MediaStorageSOPClassUID = UID(sop_class)
    meta.MediaStorageSOPInstanceUID = UID(sop_instance)
    meta.TransferSyntaxUID = UID(transfer_syntax)
    meta.ImplementationClassUID = IMPLEMENTATION_CLASS_UID
    meta.ImplementationVersionName = IMPLEMENTATION_VERSION_NAME
    if source_ae:
        meta.SourceApplicationEntityTitle = source_ae[:16]
    head = b"\x00" * 128 + b"DICM" + encode_file_meta(meta)
    return head + raw_dataset, len(head)


def parse_file_bytes(file_bytes: bytes) -> Dataset:
    return dcmread(BytesIO(file_bytes), force=False)


def is_compressed(transfer_syntax: str) -> bool:
    try:
        return UID(transfer_syntax).is_compressed
    except Exception:
        return True


def pixel_bytes(ds: Dataset) -> bytes:
    for t in (Tag(0x7FE0, 0x0010), Tag(0x7FE0, 0x0008), Tag(0x7FE0, 0x0009)):
        if t in ds:
            v = ds[t].value
            return bytes(v) if v is not None else b""
    return b""


def _value_repr(elem):
    if elem.VR == "SQ":
        items = [meta_snapshot(item) for item in elem.value]
        return {"sq": len(items), "sha256": sha256_hex(canonical_json(items).encode())}
    v = elem.value
    if isinstance(v, (bytes, bytearray)):
        b = bytes(v)
        return "hex:" + b.hex() if len(b) <= 64 else "sha256:" + sha256_hex(b)
    if v is None:
        return ""
    try:
        from pydicom.multival import MultiValue
        if isinstance(v, (MultiValue, list, tuple)):
            return [str(x) for x in v]
    except Exception:
        pass
    return str(v)


def meta_snapshot(ds: Dataset) -> dict:
    """非像素元数据快照：{"GGGGEEEE": {"kw", "vr", "v"}}，不含 File Meta 与像素数据。"""
    out: dict[str, dict] = {}
    for elem in ds:
        tag = elem.tag
        if tag.group == 0x0002 or tag in PIXEL_TAGS:
            continue
        out[f"{tag.group:04X}{tag.element:04X}"] = {
            "kw": elem.keyword or "", "vr": str(elem.VR), "v": _value_repr(elem)}
    return out


def meta_hash(snapshot: dict) -> str:
    """只对 (keyword, value) 求哈希；VR 仅用于展示（Implicit/Explicit VR 下 VR 推断可能不同）。"""
    core = {k: {"kw": v.get("kw", ""), "v": v.get("v")} for k, v in snapshot.items()}
    return sha256_hex(canonical_json(core).encode("utf-8"))


def snap_value(snap: dict, tag: str) -> str:
    v = snap.get(tag, {}).get("v", "")
    if isinstance(v, list):
        return "\\".join(v)
    return "" if v is None else str(v)


@dataclass
class Hashes:
    file_sha256: str       # 库内文件（含服务器 File Meta），只用于读回校验
    dataset_sha256: str    # 收到的网络数据集字节
    pixel_sha256: str      # 像素数据元素的值
    meta_sha256: str       # 非像素元数据快照
    snapshot: dict


def compute_hashes(raw_dataset: bytes, ds: Dataset, file_bytes: bytes) -> Hashes:
    px = pixel_bytes(ds)
    snap = meta_snapshot(ds)
    return Hashes(file_sha256=sha256_hex(file_bytes), dataset_sha256=sha256_hex(raw_dataset),
                  pixel_sha256=sha256_hex(px) if px else "", meta_sha256=meta_hash(snap),
                  snapshot=snap)
