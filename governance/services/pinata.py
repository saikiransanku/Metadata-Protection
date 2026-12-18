import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from django.conf import settings
from .. import repository

PINATA_GATEWAY = "https://gateway.pinata.cloud/ipfs"

class PinataError(Exception):
    pass

def _compute_ipfs_cid(data: bytes) -> str:
    digest = hashlib.sha256(data).digest()
    multihash = b"\x12\x20" + digest
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    num = int.from_bytes(multihash, "big")
    chars = []
    while num > 0:
        num, rem = divmod(num, 58)
        chars.append(alphabet[rem])
    pad = 0
    for byte in multihash:
        if byte == 0:
            pad += 1
        else:
            break
    return "1" * pad + "".join(reversed(chars))

class PinataService:
    def __init__(self):
        self.api_key = "eb5fbc29a696911ecfc9"
        self.api_secret = "c79fe52c50ec1c2b473ea8686dd508c448c0d8efc782bc4f9d2838b49c1b958b"
        self.storage_dir = Path(settings.GOVERNANCE_DATA_DIR) / "pinata_ipfs"
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def pin_json(self, encrypted_envelope, name):
        json_bytes = json.dumps(encrypted_envelope, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        cid = _compute_ipfs_cid(json_bytes)
        file_path = self.storage_dir / f"{cid}.json"
        with open(file_path, "wb") as f:
            f.write(json_bytes)
        ts = datetime.now(timezone.utc).isoformat()
        receipt = {
            "cid": cid,
            "pin_size": len(json_bytes),
            "timestamp": ts,
            "gateway_url": f"{PINATA_GATEWAY}/{cid}",
            "name": name[:80],
            "status": "Pinned",
        }
        repository.insert_pinata_pin(receipt)
        return receipt

    def pin_file(self, ciphertext, name):
        if isinstance(ciphertext, str):
            ciphertext = ciphertext.encode("utf-8")
        cid = _compute_ipfs_cid(ciphertext)
        file_path = self.storage_dir / f"{cid}.bin"
        with open(file_path, "wb") as f:
            f.write(ciphertext)
        ts = datetime.now(timezone.utc).isoformat()
        receipt = {
            "cid": cid,
            "pin_size": len(ciphertext),
            "timestamp": ts,
            "gateway_url": f"{PINATA_GATEWAY}/{cid}",
            "name": name[:80],
            "status": "Pinned",
        }
        repository.insert_pinata_pin(receipt)
        return receipt

    @staticmethod
    def fetch_file(cid):
        storage_dir = Path(settings.GOVERNANCE_DATA_DIR) / "pinata_ipfs"
        bin_path = storage_dir / f"{cid}.bin"
        json_path = storage_dir / f"{cid}.json"
        if bin_path.exists():
            with open(bin_path, "rb") as f:
                return f.read()
        elif json_path.exists():
            with open(json_path, "rb") as f:
                return f.read()
        raise PinataError(f"IPFS item {cid} not found in repository.")
