"""Ed25519 signing and verification for critical GreenCorridor payloads."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

DEFAULT_KEY_DIR = Path("secrets/ed25519")


def ensure_keypair(
    key_dir: str | Path = DEFAULT_KEY_DIR,
) -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    folder = Path(key_dir)
    folder.mkdir(parents=True, exist_ok=True)
    priv_path = folder / "coordinator_private.pem"
    pub_path = folder / "coordinator_public.pem"

    if priv_path.exists() and pub_path.exists():
        priv = serialization.load_pem_private_key(priv_path.read_bytes(), password=None)
        pub = serialization.load_pem_public_key(pub_path.read_bytes())
        assert isinstance(priv, Ed25519PrivateKey) and isinstance(pub, Ed25519PublicKey)
        return priv, pub

    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_path.write_bytes(
        priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    pub_path.write_bytes(
        pub.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    return priv, pub


def canonical_bytes(payload: dict[str, Any]) -> bytes:
    filtered = {k: v for k, v in payload.items() if k != "signature"}
    return json.dumps(filtered, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_payload(payload: dict[str, Any], private_key: Ed25519PrivateKey) -> str:
    sig = private_key.sign(canonical_bytes(payload))
    return base64.b64encode(sig).decode("ascii")


def verify_payload(
    payload: dict[str, Any],
    signature_b64: str,
    public_key: Ed25519PublicKey,
) -> bool:
    try:
        sig = base64.b64decode(signature_b64.encode("ascii"))
        public_key.verify(sig, canonical_bytes(payload))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False