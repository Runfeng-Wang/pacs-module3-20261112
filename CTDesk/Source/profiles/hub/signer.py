"""Independent read-source/write-copy CTHUB-Q4 signing tool."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from tempfile import TemporaryDirectory
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydicom import dcmread

from .canonical import canonicalize, encode_base64url
from .field_profiles import extract_ct_field_groups
from .keys import ed25519_key_id
from .protocol import validate_manifest
from .pixels import normalize_stored_values
from .regions import frame_region_digests
from .transport import PRIVATE_CREATOR, PRIVATE_GROUP


@dataclass(frozen=True, slots=True)
class SigningReceipt:
    input_path: Path = field(repr=False)
    output_path: Path = field(repr=False)
    key_id: str
    sop_instance_uid: str
    frame_count: int


def _required_text(dataset, keyword: str) -> str:
    value = str(getattr(dataset, keyword, "")).strip()
    if not value:
        raise ValueError(f"source DICOM is missing {keyword}")
    return value


def build_manifest(dataset, key_id: str) -> dict:
    """Build one signed manifest from decoded pixels and protected fields."""

    rows = int(dataset.Rows)
    columns = int(dataset.Columns)
    frame_count = int(getattr(dataset, "NumberOfFrames", 1) or 1)
    if dataset.HighBit != dataset.BitsStored - 1 or dataset.SamplesPerPixel != 1:
        raise ValueError("unsupported pixel representation")
    pixels = dataset.pixel_array
    expected_shape = (rows, columns) if frame_count == 1 else (frame_count, rows, columns)
    if pixels.shape != expected_shape or pixels.dtype.kind not in "iu":
        raise ValueError("invalid pixel data")
    if frame_count == 1:
        pixel_frames = [pixels.reshape(-1).tolist()]
    else:
        if pixels.shape[0] != frame_count:
            raise ValueError("decoded pixel shape does not match Number of Frames")
        pixel_frames = [pixels[index].reshape(-1).tolist() for index in range(frame_count)]

    extracted_first = extract_ct_field_groups(dataset, 1)
    frames = []
    for frame_no, raw_values in enumerate(pixel_frames, 1):
        values = normalize_stored_values(
            raw_values,
            bits_stored=int(dataset.BitsStored),
            high_bit=int(dataset.HighBit),
            pixel_representation=int(dataset.PixelRepresentation),
        )
        extracted = extracted_first if frame_no == 1 else extract_ct_field_groups(dataset, frame_no)
        frames.append(
            {
                "frame_no": frame_no,
                "regions": frame_region_digests(
                    values,
                    frame_no=frame_no,
                    rows=rows,
                    columns=columns,
                ),
                "field_groups": {
                    name: group.digest_sha256 for name, group in extracted.frame.items()
                },
            }
        )
    return {
        "scheme": "CTHUB-Q4",
        "scheme_version": 1,
        "signature_algorithm": "Ed25519",
        "digest_algorithm": "SHA-256",
        "key_id": key_id,
        "profiles": {
            "json_canonicalization": "RFC8785-JCS",
            "pixel_canonicalization": "CTHUB-STORED-INT32LE-1",
            "partition": "CTHUB-Q4-FLOOR-BR-1",
            "protected_fields": "CTHUB-CT-FIELDS-1",
        },
        "object": {
            "sop_class_uid": _required_text(dataset, "SOPClassUID"),
            "sop_instance_uid": _required_text(dataset, "SOPInstanceUID"),
            "study_instance_uid": _required_text(dataset, "StudyInstanceUID"),
            "series_instance_uid": _required_text(dataset, "SeriesInstanceUID"),
            "rows": rows,
            "columns": columns,
            "number_of_frames": frame_count,
        },
        "instance_field_groups": {
            name: group.digest_sha256
            for name, group in extracted_first.instance.items()
        },
        "frames": frames,
    }


def sign_dicom_copy(
    input_path: str | Path,
    output_path: str | Path,
    private_key: Ed25519PrivateKey,
) -> SigningReceipt:
    """Create a signed DICOM copy while never modifying or overwriting input."""

    source = Path(input_path).resolve()
    destination = Path(output_path).absolute()
    if source == destination:
        raise ValueError("output path must differ from input path")
    if not source.is_file():
        raise FileNotFoundError(source)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if not isinstance(private_key, Ed25519PrivateKey):
        raise TypeError("private_key must be Ed25519PrivateKey")

    dataset = dcmread(source)
    if PRIVATE_CREATOR in dataset.private_creators(PRIVATE_GROUP):
        raise ValueError("source already reserves the signing block")
    public_raw = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    key_id = ed25519_key_id(public_raw)
    manifest = build_manifest(dataset, key_id)
    validate_manifest(manifest)
    manifest_bytes = canonicalize(manifest)
    signature = encode_base64url(private_key.sign(manifest_bytes))
    envelope = canonicalize({"manifest": manifest, "signature": signature})

    block = dataset.private_block(PRIVATE_GROUP, PRIVATE_CREATOR, create=True)
    block.add_new(0x01, "OB", envelope)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as staging:
        partial = Path(staging) / "signed.dcm"
        dataset.save_as(partial, enforce_file_format=True)
        # Publish atomically without replacing a concurrent writer's file.
        if os.name == "nt":
            os.rename(partial, destination)
        else:
            os.link(partial, destination)
    return SigningReceipt(
        source,
        destination,
        key_id,
        manifest["object"]["sop_instance_uid"],
        manifest["object"]["number_of_frames"],
    )
