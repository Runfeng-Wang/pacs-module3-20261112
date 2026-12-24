"""Frame-bound verification outcomes independent of the acquisition source."""

from collections import Counter
from dataclasses import asdict, dataclass


@dataclass(frozen=True, slots=True)
class VerificationResult:
    status: str
    reason: str | None = None
    scheme: str | None = None
    key_id: str | None = None
    sop_instance_uid: str = ""
    original_frame_number: int = 1
    control: str = "unchecked"
    instance_fields: tuple[tuple[str, str], ...] = ()
    frame_fields: tuple[tuple[str, str], ...] = ()
    regions: tuple[tuple[str, str], ...] = ()
    reason_codes: tuple[str, ...] = ()

    def __post_init__(self):
        if self.status not in {"pending", "passed", "failed", "unverifiable", "control_failed",
                               "pixel_failed", "field_failed", "mixed_failed", "data_error"}:
            raise ValueError("invalid verification status")
        if type(self.original_frame_number) is not int or self.original_frame_number < 1:
            raise ValueError("original_frame_number must be one-based")
        for name in ("instance_fields", "frame_fields", "regions"):
            pairs = tuple((k, v) for k, v in getattr(self, name))
            if pairs and self.control != "passed":
                raise ValueError("localization requires authenticated control")
            object.__setattr__(self, name, pairs)
        codes = tuple(self.reason_codes) or ((self.reason,) if self.reason else ())
        object.__setattr__(self, "reason_codes", codes)
        object.__setattr__(self, "reason", codes[0] if codes else None)

    def to_dict(self):
        data = asdict(self)
        for name in ("instance_fields", "frame_fields", "regions"):
            data[name] = dict(data[name])
        data["reason_codes"] = list(self.reason_codes)
        return data


@dataclass(frozen=True, slots=True)
class VerificationSummary:
    total: int
    completed: int
    pending: int
    passed: int
    failed: int
    unverifiable: int
    data_error: int

    @classmethod
    def from_results(cls, results):
        counts = Counter(result.status for result in results)
        total = counts.total()
        failed = sum(n for status, n in counts.items() if status.endswith("failed"))
        return cls(total, total - counts["pending"], counts["pending"], counts["passed"],
                   failed, counts["unverifiable"], counts["data_error"])

    def to_dict(self):
        return asdict(self)
