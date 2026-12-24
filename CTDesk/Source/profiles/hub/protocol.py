"""Strict loading and structural validation for the CTHUB-Q4 v1 protocol."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from .canonical import (
    CanonicalizationError,
    DuplicateJsonKeyError,
    parse_json_strict,
)


CTHUB_Q4_V1_DIRECTORY = (
    Path(__file__).resolve().parents[2] / "protocols" / "cthub-q4" / "v1"
)


class ProtocolValidationError(ValueError):
    """Raised when a payload violates the CTHUB-Q4 v1 contract."""


def _read_json(path: Path) -> dict[str, Any]:
    value = parse_json_strict(path.read_bytes())
    if not isinstance(value, dict):
        raise ProtocolValidationError(f"published JSON must be an object: {path.name}")
    return value


@lru_cache(maxsize=1)
def _schemas() -> tuple[dict[str, Any], dict[str, Any], Registry]:
    manifest = _read_json(CTHUB_Q4_V1_DIRECTORY / "manifest.schema.json")
    envelope = _read_json(CTHUB_Q4_V1_DIRECTORY / "envelope.schema.json")
    registry = Registry().with_resource(
        manifest["$id"], Resource.from_contents(manifest)
    )
    Draft202012Validator.check_schema(manifest)
    Draft202012Validator.check_schema(envelope)
    return manifest, envelope, registry


def _raise_schema_errors(
    value: Mapping[str, Any], schema: Mapping[str, Any], *, registry: Registry | None = None
) -> None:
    validator = Draft202012Validator(schema, registry=registry or Registry())
    errors = sorted(validator.iter_errors(value), key=lambda item: list(item.absolute_path))
    if errors:
        error = errors[0]
        location = "/".join(str(part) for part in error.absolute_path) or "<root>"
        raise ProtocolValidationError(f"schema violation at {location}: {error.message}")


def validate_manifest(manifest: Mapping[str, Any]) -> None:
    """Validate schema plus cross-field frame coverage for one manifest."""

    manifest_schema, _, registry = _schemas()
    _raise_schema_errors(manifest, manifest_schema, registry=registry)

    number_of_frames = manifest["object"]["number_of_frames"]
    frame_numbers = [frame["frame_no"] for frame in manifest["frames"]]
    if len(frame_numbers) != number_of_frames or any(
        actual != index for index, actual in enumerate(frame_numbers, 1)
    ):
        raise ProtocolValidationError("frames must be ordered and cover exactly 1..number_of_frames")


def validate_envelope(envelope: Mapping[str, Any]) -> None:
    """Validate a decoded CTHUB-Q4 v1 envelope."""

    _, envelope_schema, registry = _schemas()
    _raise_schema_errors(envelope, envelope_schema, registry=registry)
    validate_manifest(envelope["manifest"])


def load_envelope_json(payload: bytes | str) -> dict[str, Any]:
    """Decode JSON without key loss and validate the complete envelope."""

    try:
        value = parse_json_strict(payload)
    except DuplicateJsonKeyError:
        raise
    except CanonicalizationError as exc:
        raise ProtocolValidationError(str(exc)) from exc
    if not isinstance(value, dict):
        raise ProtocolValidationError("envelope must be a JSON object")
    validate_envelope(value)
    return value


@lru_cache(maxsize=1)
def load_reason_code_registry() -> dict[str, Any]:
    """Load and structurally sanity-check the published reason-code registry."""

    registry = _read_json(CTHUB_Q4_V1_DIRECTORY / "reason-codes.json")
    statuses = registry.get("statuses")
    reasons = registry.get("reasons")
    if not isinstance(statuses, list) or not isinstance(reasons, list):
        raise ProtocolValidationError("reason registry requires statuses and reasons arrays")
    status_codes = [item.get("code") for item in statuses if isinstance(item, dict)]
    reason_codes = [item.get("code") for item in reasons if isinstance(item, dict)]
    if len(status_codes) != len(statuses) or len(set(status_codes)) != len(status_codes):
        raise ProtocolValidationError("status codes must be present and unique")
    if len(reason_codes) != len(reasons) or len(set(reason_codes)) != len(reason_codes):
        raise ProtocolValidationError("reason codes must be present and unique")
    known_statuses = set(status_codes)
    for reason in reasons:
        allowed = reason.get("allowed_statuses")
        if not isinstance(allowed, list) or not allowed or not set(allowed) <= known_statuses:
            raise ProtocolValidationError(
                f"reason {reason.get('code')} refers to an unknown status"
            )
    return registry
