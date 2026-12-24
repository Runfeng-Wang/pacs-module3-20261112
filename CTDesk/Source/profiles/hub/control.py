"""Authenticate the Q4 manifest before disclosing any localization."""

from cryptography.exceptions import InvalidSignature

from .canonical import (
    Base64UrlError, DuplicateJsonKeyError, canonicalize, decode_base64url, parse_json_strict,
)
from .keys import KeyLookupError, TrustedKeyRegistry
from .protocol import _schemas, validate_envelope
from .transport import PrivatePayloadError, locate_private_payload


class ControlError(ValueError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason
        self.status = "control_failed" if reason == "manifest_signature_invalid" else "unverifiable"


def _check_profiles(manifest):
    schema = _schemas()[0]
    for name in ("scheme", "scheme_version", "signature_algorithm", "digest_algorithm"):
        if name in manifest and manifest[name] != schema["properties"][name]["const"]:
            raise ControlError("unsupported_" + name)
    profiles = manifest["profiles"]
    for name, label in (("json_canonicalization", "json"), ("pixel_canonicalization", "pixel"),
                        ("partition", "partition"), ("protected_fields", "field")):
        if name in profiles and profiles[name] != schema["$defs"]["profiles"]["properties"][name]["const"]:
            raise ControlError(f"unsupported_{label}_profile")


def authenticate(dataset, registry: TrustedKeyRegistry) -> dict:
    try:
        envelope = parse_json_strict(locate_private_payload(dataset).payload)
        manifest = envelope["manifest"]
        _check_profiles(manifest)
        signature = decode_base64url(envelope["signature"], expected_length=64)
        validate_envelope(envelope)
        decode_base64url(manifest["key_id"].split(":")[1], expected_length=32)
        groups = [manifest["instance_field_groups"]]
        for frame in manifest["frames"]:
            groups.extend((frame["regions"], frame["field_groups"]))
        for group in groups:
            for digest in group.values():
                decode_base64url(digest, expected_length=32)
        registry.resolve(manifest["key_id"]).verify(signature, canonicalize(manifest))
        return manifest
    except ControlError:
        raise
    except (PrivatePayloadError, KeyLookupError) as exc:
        raise ControlError(exc.code) from None
    except DuplicateJsonKeyError:
        raise ControlError("duplicate_json_key") from None
    except Base64UrlError:
        raise ControlError("invalid_base64url") from None
    except InvalidSignature:
        raise ControlError("manifest_signature_invalid") from None
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        raise ControlError("malformed_payload") from None
