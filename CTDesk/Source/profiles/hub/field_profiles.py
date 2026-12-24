"""CTHUB-CT-FIELDS-1 extraction for classic and Enhanced CT datasets."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from pydicom.dataset import Dataset
from pydicom.datadict import tag_for_keyword

from .canonical import canonicalize, encode_base64url
from .fields import normalize_field


class FieldExtractionError(ValueError):
    """Raised when effective protected fields are ambiguous or inconsistent."""


@dataclass(frozen=True, slots=True)
class FieldGroup:
    normalized: dict[str, Any]
    jcs_bytes: bytes
    digest_sha256: str


@dataclass(frozen=True, slots=True)
class ExtractedFieldGroups:
    instance: dict[str, FieldGroup]
    frame: dict[str, FieldGroup]


IDENTITY = (
    ("00080016", "SOPClassUID", "UI"),
    ("00080018", "SOPInstanceUID", "UI"),
    ("00080020", "StudyDate", "DA"),
    ("00080060", "Modality", "CS"),
    ("00100020", "PatientID", "LO"),
    ("0020000D", "StudyInstanceUID", "UI"),
    ("0020000E", "SeriesInstanceUID", "UI"),
)
PIXEL_INTERPRETATION = (
    ("00280002", "SamplesPerPixel", "US"),
    ("00280004", "PhotometricInterpretation", "CS"),
    ("00280008", "NumberOfFrames", "IS"),
    ("00280010", "Rows", "US"),
    ("00280011", "Columns", "US"),
    ("00280100", "BitsAllocated", "US"),
    ("00280101", "BitsStored", "US"),
    ("00280102", "HighBit", "US"),
    ("00280103", "PixelRepresentation", "US"),
    ("00282110", "LossyImageCompression", "CS"),
    ("00282112", "LossyImageCompressionRatio", "DS"),
    ("00282114", "LossyImageCompressionMethod", "CS"),
)
QUANTIFICATION = (
    ("00080008", "ImageType", "CS", None),
    ("00189361", "MultienergyCTAcquisition", "CS", None),
    ("00280120", "PixelPaddingValue", "SS", None),
    ("00280121", "PixelPaddingRangeLimit", "SS", None),
    ("00281052", "RescaleIntercept", "DS", "PixelValueTransformationSequence"),
    ("00281053", "RescaleSlope", "DS", "PixelValueTransformationSequence"),
    ("00281054", "RescaleType", "LO", "PixelValueTransformationSequence"),
)
GEOMETRY = (
    ("00180050", "SliceThickness", "DS", "PixelMeasuresSequence"),
    ("00180088", "SpacingBetweenSlices", "DS", "PixelMeasuresSequence"),
    ("00200032", "ImagePositionPatient", "DS", "PlanePositionSequence"),
    ("00200037", "ImageOrientationPatient", "DS", "PlaneOrientationSequence"),
    ("00200052", "FrameOfReferenceUID", "UI", None),
    ("00280030", "PixelSpacing", "DS", "PixelMeasuresSequence"),
)
ENHANCED_DIMENSIONS = (
    ("00209056", "StackID", "SH", "FrameContentSequence"),
    ("00209057", "InStackPositionNumber", "UL", "FrameContentSequence"),
    ("00209128", "TemporalPositionIndex", "UL", "FrameContentSequence"),
    ("00209157", "DimensionIndexValues", "UL", "FrameContentSequence"),
)


def _value(dataset: Dataset | None, keyword: str) -> tuple[bool, Any]:
    if dataset is None:
        return False, None
    tag = tag_for_keyword(keyword)
    if tag is None:
        raise FieldExtractionError(f"unknown DICOM keyword in profile: {keyword}")
    element = dataset.get(tag)
    if element is None:
        return False, None
    return True, element.value


def _nested_value(
    container: Dataset | None, sequence_keyword: str, keyword: str
) -> tuple[bool, Any]:
    if container is None:
        return False, None
    sequence_tag = tag_for_keyword(sequence_keyword)
    if sequence_tag is None:
        raise FieldExtractionError(
            f"unknown DICOM sequence keyword in profile: {sequence_keyword}"
        )
    element = container.get(sequence_tag)
    if element is None or not element.value:
        return False, None
    return _value(element.value[0], keyword)


def _effective_value(
    dataset: Dataset,
    shared: Dataset | None,
    per_frame: Dataset | None,
    keyword: str,
    sequence_keyword: str | None,
    vr: str,
) -> tuple[bool, Any]:
    if sequence_keyword:
        per_present, per_value = _nested_value(per_frame, sequence_keyword, keyword)
        shared_present, shared_value = _nested_value(shared, sequence_keyword, keyword)
    else:
        per_present, per_value = _value(per_frame, keyword)
        shared_present, shared_value = _value(shared, keyword)
    if per_present and shared_present:
        per_normalized = normalize_field(vr, per_value, present=True)
        shared_normalized = normalize_field(vr, shared_value, present=True)
        if per_normalized != shared_normalized:
            raise FieldExtractionError(
                f"conflicting_functional_group_values:{keyword}"
            )
    if per_present:
        return True, per_value
    if shared_present:
        return True, shared_value
    return _value(dataset, keyword)


def _entry(tag: str, vr: str, present: bool, value: Any, occurrence: int = 0) -> dict[str, Any]:
    return {"tag": tag, "occurrence": occurrence, **normalize_field(vr, value, present=present)}


def _freeze(name: str, scope: str, entries: list[dict[str, Any]], frame_no: int | None = None) -> FieldGroup:
    entries.sort(key=lambda item: (item["tag"], item["occurrence"]))
    normalized: dict[str, Any] = {
        "profile": "CTHUB-CT-FIELDS-1",
        "group": name,
        "scope": scope,
        "entries": entries,
    }
    if frame_no is not None:
        normalized["frame_no"] = frame_no
    encoded = canonicalize(normalized)
    return FieldGroup(normalized, encoded, encode_base64url(hashlib.sha256(encoded).digest()))


def _top_group(dataset: Dataset, name: str, specs) -> FieldGroup:
    entries = []
    for tag, keyword, vr in specs:
        present, value = _value(dataset, keyword)
        if keyword == "NumberOfFrames" and not present:
            present, value = True, 1
        entries.append(_entry(tag, vr, present, value))
    return _freeze(name, "instance", entries)


def _dimension_entries(dataset: Dataset, per_frame: Dataset | None) -> list[dict[str, Any]]:
    entries = []
    for tag, keyword, vr, sequence in ENHANCED_DIMENSIONS:
        present, value = _effective_value(dataset, None, per_frame, keyword, sequence, vr)
        entries.append(_entry(tag, vr, present, value))

    organization = dataset.get(tag_for_keyword("DimensionOrganizationSequence"))
    organization_values = []
    if organization is not None:
        organization_values = [
            item.DimensionOrganizationUID
            for item in organization.value
            if "DimensionOrganizationUID" in item
        ]
    entries.append(_entry("00209221", "UI", bool(organization_values), organization_values))

    indexes = dataset.get(tag_for_keyword("DimensionIndexSequence"))
    pointer_values = []
    functional_values = []
    flattened = []
    if indexes is not None:
        for item in indexes.value:
            if "DimensionIndexPointer" in item:
                pointer = item.DimensionIndexPointer
                pointer_values.append(pointer)
                flattened.append(pointer)
            if "FunctionalGroupPointer" in item:
                functional = item.FunctionalGroupPointer
                functional_values.append(functional)
                flattened.append(functional)
    entries.extend(
        [
            _entry("00209164", "UI", bool(organization_values), organization_values),
            _entry("00209165", "AT", bool(pointer_values), pointer_values),
            _entry("00209167", "AT", bool(functional_values), functional_values),
            _entry("00209222", "AT", bool(flattened), flattened),
        ]
    )
    return entries


def extract_ct_field_groups(dataset: Dataset, frame_no: int = 1) -> ExtractedFieldGroups:
    """Extract five frozen field groups for classic or Enhanced CT."""

    if not isinstance(dataset, Dataset):
        raise TypeError("dataset must be a pydicom Dataset")
    frame_count = int(getattr(dataset, "NumberOfFrames", 1) or 1)
    if not 1 <= frame_no <= frame_count:
        raise FieldExtractionError(f"frame_no must be in 1..{frame_count}")

    shared = None
    if getattr(dataset, "SharedFunctionalGroupsSequence", None):
        shared = dataset.SharedFunctionalGroupsSequence[0]
    per_frame = None
    if getattr(dataset, "PerFrameFunctionalGroupsSequence", None):
        sequence = dataset.PerFrameFunctionalGroupsSequence
        if len(sequence) != frame_count:
            raise FieldExtractionError("per-frame functional-group count mismatch")
        per_frame = sequence[frame_no - 1]

    frame_groups = {}
    for name, specs in (("quantification", QUANTIFICATION), ("geometry", GEOMETRY)):
        entries = []
        for tag, keyword, vr, sequence in specs:
            present, value = _effective_value(
                dataset, shared, per_frame, keyword, sequence, vr
            )
            entries.append(_entry(tag, vr, present, value))
        frame_groups[name] = _freeze(name, "frame", entries, frame_no)
    frame_groups["enhanced_dimensions"] = _freeze(
        "enhanced_dimensions",
        "frame",
        _dimension_entries(dataset, per_frame),
        frame_no,
    )
    return ExtractedFieldGroups(
        instance={
            "identity": _top_group(dataset, "identity", IDENTITY),
            "pixel_interpretation": _top_group(
                dataset, "pixel_interpretation", PIXEL_INTERPRETATION
            ),
        },
        frame=frame_groups,
    )
