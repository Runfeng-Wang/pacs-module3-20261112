# CTHUB-Q4 v1 protocol assets

This directory is the machine-readable protocol contract for source CT image
verification. It is a project-private protocol and is not a claim of standard
DICOM Digital Signatures interoperability.

- `manifest.schema.json` defines the signed manifest.
- `envelope.schema.json` defines the DICOM OB payload containing exactly one
  manifest and one unpadded Base64URL Ed25519 signature.
- `reason-codes.json` freezes terminal/non-terminal statuses and stable English
  reason codes used by the verifier, API and UI translations.

The manifest is signed as RFC 8785 JCS UTF-8 bytes. JSON is parsed strictly:
duplicate object keys and non-finite numbers are rejected before schema
validation. In addition to JSON Schema, implementations must require `frames`
to be ordered and to cover exactly `1..object.number_of_frames`.

Protocol changes require a new scheme/profile or registry version and new
frozen conformance vectors; existing v1 files must not be edited incompatibly.

## Local use

Run from the project root. The standalone signing command expects an unencrypted
Ed25519 private PEM on the signing machine. Supply a separately trusted public
PEM to the viewer machine. Never deploy the public test seed or trust its key.

```powershell
& ..\.venv\Scripts\python.exe -m scripts.sign_ct input.dcm signed.dcm --key private.pem
& ..\.venv\Scripts\python.exe -m scripts.verify_ct signed.dcm --public-key public.pem --frame 1
```

The verifier reports one original frame as JSON. Exit 0 means the protected
values match. Exit 1 covers differences, unavailable trust and data errors.
Missing signatures yield unverifiable. Only authenticated manifests can
produce region and field comparisons. The command prints the SOP Instance UID.
Keep output within the authorized environment.

For background checks pass a VerificationCache built with a TrustedKeyRegistry
as the verifier to PacsRetrieveClient or build_viewer_session. Request a frame
once on selection with session.request_verification(uid, number). Read
session.verification[(uid, number)] to poll the result and use
session.verification_summary for coverage. Close the session after use.
The acquisition completeness flag is independent of verification.

## Regression tests

Set CTHUB_TEST_SODIUM to the absolute path of a trusted libsodium shared
library to enable the two additional independent Ed25519 tests.

```powershell
& ..\.venv\Scripts\python.exe -m pytest -q -rs tests/verification
```

The original single-frame component vectors contain synthetic field hashes.
Use them for pixel, serialization and signature checks only. The file-level
tests sign actual generated DICOM datasets with extracted field hashes.
The Enhanced three-frame file also matches the frozen manifest byte for byte.
