"""受保护字段组规范化（第 7.3 节）：缺失与空值严格区分。"""

from __future__ import annotations

import base64

from pydicom.dataset import Dataset

# 本期受保护字段清单（需求定义 7.3 最低清单）
PROTECTED_FIELD_TAGS: list[tuple[int, int]] = [
    # 患者与检查关联
    (0x0010, 0x0010),  # Patient Name
    (0x0010, 0x0020),  # Patient ID
    (0x0008, 0x0020),  # Study Date
    (0x0008, 0x0050),  # Accession Number
    # 实例身份与类型
    (0x0008, 0x0016),  # SOP Class UID
    (0x0008, 0x0018),  # SOP Instance UID
    (0x0020, 0x000D),  # Study Instance UID
    (0x0020, 0x000E),  # Series Instance UID
    (0x0008, 0x0060),  # Modality
    (0x0008, 0x0008),  # Image Type
    # 像素解释
    (0x0028, 0x0010),  # Rows
    (0x0028, 0x0011),  # Columns
    (0x0028, 0x0002),  # Samples per Pixel
    (0x0028, 0x0004),  # Photometric Interpretation
    (0x0028, 0x0100),  # Bits Allocated
    (0x0028, 0x0101),  # Bits Stored
    (0x0028, 0x0102),  # High Bit
    (0x0028, 0x0103),  # Pixel Representation
    # CT 定量
    (0x0028, 0x1052),  # Rescale Intercept
    (0x0028, 0x1053),  # Rescale Slope
    (0x0028, 0x1054),  # Rescale Type
    (0x0028, 0x0120),  # Pixel Padding Value
    (0x0028, 0x0121),  # Pixel Padding Range Limit
    # 几何与排序
    (0x0028, 0x0030),  # Pixel Spacing
    (0x0020, 0x0032),  # Image Position (Patient)
    (0x0020, 0x0037),  # Image Orientation (Patient)
    (0x0018, 0x0050),  # Slice Thickness
    (0x0020, 0x0013),  # Instance Number
    # 默认显示
    (0x0028, 0x1050),  # Window Center
    (0x0028, 0x1051),  # Window Width
    (0x0028, 0x1056),  # VOI LUT Function
    (0x0008, 0x0005),  # Specific Character Set
]


def tag_to_str(tag: tuple[int, int]) -> str:
    return f"{tag[0]:04X},{tag[1]:04X}"


def tag_from_str(s: str) -> tuple[int, int]:
    g, e = s.split(",")
    return (int(g, 16), int(e, 16))


def _canonical_value(v) -> str:
    if isinstance(v, bytes):
        return "b64:" + base64.b64encode(v).decode("ascii")
    return str(v)


def field_record(dataset: Dataset, tag: tuple[int, int]) -> dict:
    """产出 {path, present, empty, values}；缺失与空值分离。"""
    path = tag_to_str(tag)
    if tag not in dataset:
        return {"path": path, "present": False, "empty": True, "values": []}
    value = dataset[tag].value
    if value is None or value == "":
        return {"path": path, "present": True, "empty": True, "values": []}
    if isinstance(value, (list, tuple)):
        values = [_canonical_value(v) for v in value]
    else:
        values = [_canonical_value(value)]
    return {"path": path, "present": True, "empty": False, "values": values}


def field_records(dataset: Dataset, tags: list[tuple[int, int]]) -> list[dict]:
    return [field_record(dataset, t) for t in tags]
