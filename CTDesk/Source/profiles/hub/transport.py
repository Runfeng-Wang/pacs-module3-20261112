"""DICOM private transport for the CTHUB-Q4 signed envelope."""

from __future__ import annotations

from dataclasses import dataclass

from pydicom.dataset import Dataset
from pydicom.tag import Tag

from .protocol import ProtocolValidationError, load_envelope_json


PRIVATE_GROUP = 0x0099
PRIVATE_CREATOR = "CTHUB_Q4_SIG"
PAYLOAD_OFFSET = 0x01


class PrivatePayloadError(ValueError):
    """A stable transport failure with a verifier reason code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class LocatedPrivatePayload:
    creator_tag: Tag
    payload_tag: Tag
    payload: bytes


def _creator_text(value) -> str:
    return str(value).rstrip("\x00 ")


def locate_private_payload(dataset: Dataset) -> LocatedPrivatePayload:
    """Locate logical (0099,xx01) from its Private Creator reservation."""

    if not isinstance(dataset, Dataset):
        raise TypeError("dataset must be a pydicom Dataset")
    matches = []
    for element_number in range(0x0010, 0x0100):
        creator_tag = Tag(PRIVATE_GROUP, element_number)
        element = dataset.get(creator_tag)
        if element is not None and _creator_text(element.value) == PRIVATE_CREATOR:
            matches.append(creator_tag)
    if not matches:
        raise PrivatePayloadError("signature_missing", "CTHUB-Q4 Private Creator is absent")
    if len(matches) != 1:
        raise PrivatePayloadError("malformed_payload", "CTHUB-Q4 Private Creator is duplicated")

    creator_tag = matches[0]
    block = creator_tag.element & 0xFF
    payload_tag = Tag(PRIVATE_GROUP, (block << 8) | PAYLOAD_OFFSET)
    element = dataset.get(payload_tag)
    if element is None:
        raise PrivatePayloadError("signature_missing", "CTHUB-Q4 OB payload is absent")
    implicit_unknown = element.VR == "UN" and dataset.original_encoding[0] is True
    if (element.VR != "OB" and not implicit_unknown) or not isinstance(element.value, bytes):
        raise PrivatePayloadError("malformed_payload", "CTHUB-Q4 payload must use OB bytes")
    payload = element.value
    if not payload:
        raise PrivatePayloadError("malformed_payload", "CTHUB-Q4 payload is empty")
    if payload.endswith(b"\x00"):
        payload = payload[:-1]
    return LocatedPrivatePayload(creator_tag, payload_tag, payload)


def load_private_envelope(dataset: Dataset) -> dict:
    """Locate, remove at most one legal OB pad byte, and validate the envelope."""

    located = locate_private_payload(dataset)
    try:
        return load_envelope_json(located.payload)
    except ProtocolValidationError as exc:
        raise PrivatePayloadError("malformed_payload", str(exc)) from exc
