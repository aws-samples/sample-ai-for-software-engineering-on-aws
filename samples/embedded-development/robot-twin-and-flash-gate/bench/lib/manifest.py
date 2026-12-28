# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The flash manifest: a plain JSON file with a subset of the information model of RFC 9124 (scenario page, "Action
gate"). It is not SUIT's CBOR encoding.

    {"manifest": {"manifest-version": 1,                                  RFC 9124 §3.1  Version ID
                  "sequence-number": 2,                                    §3.2  Monotonic Sequence Number
                  "class-id": "<UUID>",                                    §3.4  Class ID
                  "payload-digest": {"algorithm": "sha-256", "value": ...}, §3.13 Payload Digests
                  "payload-size": 262144,                                  §3.14 Size
                  "build-digest": {"algorithm": "sha-256", "value": ...}},  no RFC element (see below)
     "signature": {"algorithm": "ES256", "key-id": ..., "value": ...}}    §3.15 Signature (an envelope element)

- The payload is the file the gate writes into the secondary slot: the signed image as `imgtool sign --pad` gives it,
  the whole 256 KiB slot.
- The sequence number is the build number in the image's MCUboot header (`--version 1.0.0+<sequence>`). The gate
  refuses an image whose header version is not 1.0.0 (gate.HEADER_VERSION): MCUboot compares major.minor.revision
  before the build number, the gate only the sequence number.
- The class ID is a version 5 UUID in the name space of the vendor ID, as §3.3 and §3.4 recommend; the bench compares
  it with its own (CLASS_ID) as an opaque value. The vendor ID itself is not a field.
- The build digest is the SHA-256 of `rb1_fw.bin`, the controller image `checks/build.sh` recorded for the source
  commit the checks passed. RFC 9124 has no element for it: it is what binds the payload to the checks.
- The signature is ECDSA P-256 with SHA-256 over the manifest's canonical form (keys sorted, no spaces), kept beside
  the manifest because §3.15 cannot put it inside what it signs. The key ID is the SHA-256 of the public key's DER.
  "ES256" names the algorithm only: the value is the DER encoding of (r, s), as `cryptography` gives it, not JOSE's
  64-byte r || s. The signature has exactly algorithm, key-id and value.
- `manifest-sha256` (what the gate records) is the SHA-256 of the file as read, not of the signed content: the same
  signed manifest written with other spacing has another.

Signing belongs to the `build` server's signing step (build plan item 6); until then the tests sign with the bench's
test key (`sign`). The gate only verifies (`load`). Uses `cryptography`, which imgtool already needs.
"""
import base64
import hashlib
import json
import pathlib
import uuid

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

VERSION = 1
VENDOR_ID = uuid.uuid5(uuid.NAMESPACE_DNS, "rb1.example.invalid")
# The emulated controller board of build plan item 4: RB-1's controller layout with MCUboot 2.5.0, swap using scratch.
CLASS_ID = str(uuid.uuid5(VENDOR_ID, "RB-1 controller, emulated mps2-an385, MCUboot 2.5.0 swap-scratch"))
PAYLOAD_SIZE = 0x40000
FIELDS = {"manifest-version": int, "sequence-number": int, "class-id": str, "payload-digest": dict,
          "payload-size": int, "build-digest": dict}


class ManifestError(Exception):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def canonical(manifest):
    return json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()


def key_id(public_key):
    return sha256(public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))


def public_key(path):
    """The public key manifests are verified with. A private key is refused: the verifying side never needs it."""
    data = pathlib.Path(path).read_bytes()
    if b"PRIVATE KEY" in data:
        raise ManifestError(f"{path} is a private key; the gate takes the public key only")
    try:
        key = serialization.load_pem_public_key(data)
    except ValueError:
        raise ManifestError(f"{path} is not a PEM public key") from None
    if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != "secp256r1":
        raise ManifestError(f"{path} is not an ECDSA P-256 key")
    return key


def build(payload, build_bin, sequence, class_id=CLASS_ID):
    """The manifest of a signed slot image (payload, bytes) built from build_bin (the bytes of rb1_fw.bin)."""
    return {"manifest-version": VERSION, "sequence-number": int(sequence), "class-id": class_id,
            "payload-digest": {"algorithm": "sha-256", "value": sha256(payload)}, "payload-size": len(payload),
            "build-digest": {"algorithm": "sha-256", "value": sha256(build_bin)}}


def sign(manifest, private_key_path):
    """The envelope: the manifest and its signature. Stands in for the build server's signing step (item 6)."""
    key = serialization.load_pem_private_key(pathlib.Path(private_key_path).read_bytes(), password=None)
    sig = key.sign(canonical(manifest), ec.ECDSA(hashes.SHA256()))
    return {"manifest": manifest,
            "signature": {"algorithm": "ES256", "key-id": key_id(key.public_key()),
                          "value": base64.b64encode(sig).decode()}}


def _digest(m, name):
    d = m[name]
    if set(d) != {"algorithm", "value"}:
        raise ManifestError(f"{name} has fields other than algorithm and value")
    if d.get("algorithm") != "sha-256" or not isinstance(d.get("value"), str) or len(d["value"]) != 64:
        raise ManifestError(f"{name} is not a SHA-256 digest")
    return d["value"].lower()


def load(path, trusted_key, class_id=CLASS_ID):
    """The verified manifest of an envelope file; raises ManifestError for a bad signature, a missing, unknown or
    malformed field, or another device class. The file is read once: what is verified is what is hashed and shown."""
    try:
        raw = pathlib.Path(path).read_bytes()
        env = json.loads(raw)
    except (OSError, ValueError) as e:
        raise ManifestError(f"the manifest is not readable JSON: {e}") from None
    if not isinstance(env, dict) or not isinstance(env.get("manifest"), dict) or not isinstance(env.get("signature"),
                                                                                              dict):
        raise ManifestError("the file is not a manifest envelope (manifest and signature)")
    if set(env) != {"manifest", "signature"}:
        raise ManifestError(f"the envelope has fields other than manifest and signature: {sorted(set(env))}")
    m, sig = env["manifest"], env["signature"]
    if set(sig) != {"algorithm", "key-id", "value"}:
        raise ManifestError(f"the signature has fields other than algorithm, key-id and value: {sorted(set(sig))}")
    key = public_key(trusted_key)
    if sig.get("algorithm") != "ES256":
        raise ManifestError(f"signature algorithm {sig.get('algorithm')!r}, not ES256")
    if sig.get("key-id") != key_id(key):
        raise ManifestError("the manifest is signed by another key than the bench trusts")
    try:
        key.verify(base64.b64decode(sig.get("value", ""), validate=True), canonical(m), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        raise ManifestError("the manifest's signature does not verify") from None
    # Unknown fields are refused, not ignored: a signed field the gate does not read would still look approved
    # (RFC 9124 THREAT.MFST.OVERRIDE), and the console shows the whole manifest.
    extra = sorted(set(m) - set(FIELDS))
    if extra:
        raise ManifestError(f"the manifest has fields the gate does not read: {', '.join(extra)}")
    for name, kind in FIELDS.items():
        if name not in m:
            raise ManifestError(f"the manifest has no {name}")
        if not isinstance(m[name], kind) or (kind is int and isinstance(m[name], bool)):
            raise ManifestError(f"{name} is not a {kind.__name__}")
    if m["manifest-version"] != VERSION:
        raise ManifestError(f"manifest-version {m['manifest-version']}, the bench reads {VERSION}")
    if m["class-id"] != class_id:
        raise ManifestError(f"class-id {m['class-id']} is not this device's ({class_id})")
    if m["payload-size"] != PAYLOAD_SIZE:
        raise ManifestError(f"payload-size {m['payload-size']}, a slot image is {PAYLOAD_SIZE}")
    if m["sequence-number"] < 0:
        raise ManifestError("sequence-number is negative")
    return {**m, "payload-digest": _digest(m, "payload-digest"), "build-digest": _digest(m, "build-digest"),
            "manifest-sha256": sha256(raw), "manifest": m}
