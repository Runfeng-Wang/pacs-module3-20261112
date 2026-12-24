"""私有 Tag 编解码（第 7.2.1 节）：CTWS_Q4_V1 块 + OB 载荷。"""

from __future__ import annotations

import json

from pydicom.dataset import Dataset

PRIVATE_CREATOR = "CTWS_Q4_V1"
PRIVATE_GROUP = 0x7777
PAYLOAD_OFFSET = 0x01  # → 元素 (7777, 1001)


def write_payload(dataset: Dataset, payload: dict) -> None:
    block = dataset.private_block(PRIVATE_GROUP, PRIVATE_CREATOR, create=True)
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    block.add_new(PAYLOAD_OFFSET, "OB", data)


def read_payload(dataset: Dataset) -> dict | None:
    try:
        block = dataset.private_block(PRIVATE_GROUP, PRIVATE_CREATOR)
    except KeyError:
        return None
    if block is None:
        return None
    tag = block.get_tag(PAYLOAD_OFFSET)
    if tag not in dataset:
        return None
    element = dataset[tag]
    if element.value is None:
        return None
    try:
        # OB 元素按偶数长度补齐，尾部可能有 \x00，先去掉再解析
        data = bytes(element.value).rstrip(b"\x00")
        return json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
