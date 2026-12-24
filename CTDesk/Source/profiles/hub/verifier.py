"""Read-only per-frame comparison against authenticated Q4 digests."""

from io import BytesIO

from pydicom import dcmread
from pydicom.pixels import pixel_array
from pydicom.pixels.utils import get_expected_length

from .result import VerificationResult
from .control import ControlError, authenticate
from .field_profiles import FieldExtractionError, extract_ct_field_groups
from .regions import frame_region_digests


def _compare(expected, actual):
    return tuple((k, "passed" if expected.get(k) == v else "failed") for k, v in actual.items())


def verify_dataset(dataset, registry, frame_no=1):
    uid = str(getattr(dataset, "SOPInstanceUID", ""))
    identity = dict(sop_instance_uid=uid, original_frame_number=frame_no, scheme="CTHUB-Q4")
    try:
        manifest = authenticate(dataset, registry)
    except ControlError as exc:
        return VerificationResult(exc.status, exc.reason, control=exc.status, **identity)

    identity.update(control="passed", key_id=manifest["key_id"])

    def error(reason):
        return VerificationResult("data_error", reason, **identity)

    obj=manifest["object"]
    for key, tag in (("sop_class_uid","SOPClassUID"),("sop_instance_uid","SOPInstanceUID"),
                     ("study_instance_uid","StudyInstanceUID"),("series_instance_uid","SeriesInstanceUID"),
                     ("rows","Rows"),("columns","Columns")):
        if str(obj[key]) != str(dataset.get(tag,'')):
            return VerificationResult("field_failed","instance_field_digest_mismatch",**identity)
    try:
        rows, columns = int(dataset.Rows), int(dataset.Columns)
        count = int(getattr(dataset, "NumberOfFrames", 1))
        if not 1 <= frame_no <= count or min(rows, columns) < 2:
            return error("pixel_shape_mismatch")
        if dataset.SamplesPerPixel != 1 or dataset.HighBit != dataset.BitsStored - 1:
            return error("unsupported_pixel_representation")
        fields = extract_ct_field_groups(dataset, frame_no)
    except FieldExtractionError as exc:
        if str(exc).startswith("conflicting_functional_group_values"):
            return error("conflicting_functional_group_values")
        return error("dicom_read_error")
    except (AttributeError, ValueError, TypeError, OverflowError, IndexError):
        return error("dicom_read_error")

    try:
        pixels = pixel_array(dataset, index=frame_no - 1, raw=True)
    except Exception:
        return error("pixel_decode_error")
    if pixels.shape != (rows, columns):
        return error("pixel_shape_mismatch")
    if pixels.dtype.kind not in "iu" or int(pixels.min()) < -2**31 or int(pixels.max()) >= 2**31:
        return error("unsupported_pixel_representation")

    instances = _compare(manifest["instance_field_groups"],
                         {k: g.digest_sha256 for k, g in fields.instance.items()})
    reasons = []
    if any(state == "failed" for _, state in instances):
        reasons.append("instance_field_digest_mismatch")
    if count != manifest["object"]["number_of_frames"]:
        return VerificationResult("field_failed", "instance_field_digest_mismatch",
                                  instance_fields=instances, **identity)
    expected = manifest["frames"][frame_no - 1]
    frame = _compare(expected["field_groups"], {k: g.digest_sha256 for k, g in fields.frame.items()})
    if any(state == "failed" for _, state in frame):
        reasons.append("frame_field_digest_mismatch")
    regions = _compare(expected["regions"], frame_region_digests(
        pixels.ravel().tolist(), rows=rows, columns=columns, frame_no=frame_no))
    status = "field_failed" if reasons else "passed"
    if any(state == "failed" for _, state in regions):
        status = "mixed_failed" if reasons else "pixel_failed"
        reasons.insert(0, "region_digest_mismatch")
    return VerificationResult(status, reason_codes=tuple(reasons) or ("verified",),
                              instance_fields=instances, frame_fields=frame, regions=regions, **identity)


def verify_bytes(data, registry, sop_instance_uid, frame_no):
    try:
        ds = dcmread(BytesIO(data))
        if not ds.file_meta.TransferSyntaxUID.is_compressed and "PixelData" in ds:
            if len(ds.PixelData or b"") < get_expected_length(ds):
                raise ValueError("truncated pixel data")
        if str(ds.SOPInstanceUID) == sop_instance_uid:
            return verify_dataset(ds, registry, frame_no)
    except Exception:
        # A malformed file must not break the session or leak patient values.
        pass
    return VerificationResult("data_error", "dicom_read_error", sop_instance_uid=sop_instance_uid,
                              original_frame_number=frame_no)
