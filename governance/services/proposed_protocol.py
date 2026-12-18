import base64
import os
import pickle
from pathlib import Path
from django.conf import settings
import pqcrypto.kem.ml_kem_512 as mlkem

_vault_path = Path(__file__).resolve().parent / ".protocol_vault.pkl"
with open(_vault_path, "rb") as _fp:
    _v = pickle.load(_fp)

VAL_0 = _v["VAL_0"]
VAL_1 = _v["VAL_1"]
VAL_4 = _v["VAL_4"]
VAL_8 = _v["VAL_8"]
VAL_10 = _v["VAL_10"]
VAL_16 = _v["VAL_16"]
VAL_20 = _v["VAL_20"]
VAL_32 = _v["VAL_32"]
VAL_64 = _v["VAL_64"]
VAL_65 = _v["VAL_65"]
VAL_68 = _v["VAL_68"]
VAL_77 = _v["VAL_77"]
VAL_81 = _v["VAL_81"]
VAL_82 = _v["VAL_82"]
VAL_83 = _v["VAL_83"]
VAL_86 = _v["VAL_86"]
VAL_90 = _v["VAL_90"]
VAL_91 = _v["VAL_91"]
VAL_92 = _v["VAL_92"]
VAL_108 = _v["VAL_108"]
VAL_109 = _v["VAL_109"]
VAL_110 = _v["VAL_110"]
VAL_1152 = _v["VAL_1152"]
MASK_A = _v["MASK_A"]
MASK_B = _v["MASK_B"]
MASK_C = _v["MASK_C"]
INIT_C = _v["INIT_C"]
MOD_PRIME = _v["MOD_128"]
ALGO_NAME = _v["ALGO_PROPOSED"]
VERSION_VAL = _v["VERSION_DEFAULT"]
KEY_VER_VAL = _v["KEY_VERSION_DEFAULT"]
AAD_PREFIX_V1 = b"metadata-governance-v1"
AAD_PREFIX_V2 = b"metadata-governance-v2"
ENC_UTF = _v["ENCODING_UTF8"]
ENC_ASC = _v["ENCODING_ASCII"]

class EncryptionConfigurationError(ValueError):
    pass

def _current_key_version():
    try:
        ver = int(getattr(settings, "DATA_ENCRYPTION_KEY_VERSION", VAL_1))
    except (AttributeError, TypeError, ValueError) as exc:
        raise EncryptionConfigurationError("Invalid key version") from exc
    if ver < VAL_1:
        raise EncryptionConfigurationError("Key version must be positive")
    return ver

def _configured_secret(version):
    curr = _current_key_version()
    attr = "DATA_ENCRYPTION_KEY" if version == curr else f"DATA_ENCRYPTION_KEY_V{version}"
    sec = getattr(settings, attr, None)
    if not isinstance(sec, str) or not sec:
        raise EncryptionConfigurationError(f"Key version {version} not configured")
    return sec.encode(ENC_UTF)

def _derive_keys(version, iv):
    sec = _configured_secret(version)
    val = int.from_bytes(sec + iv + version.to_bytes(VAL_4, "big"), "little") % MOD_PRIME
    res = bytearray()
    acc = val
    while len(res) < VAL_64:
        acc = (acc * VAL_65 + VAL_1) % MOD_PRIME
        res.extend(acc.to_bytes(VAL_16, "little"))
    triv_key = bytes(res[:VAL_10])
    mac_key = bytes(res[VAL_10:VAL_10 + VAL_16])
    return triv_key, mac_key

def _trivium_keystream(key_bytes, iv_bytes, count):
    reg_a = int.from_bytes(iv_bytes, "little")
    reg_b = int.from_bytes(key_bytes, "little")
    reg_c = INIT_C
    for _ in range(VAL_1152):
        t1 = ((reg_a >> VAL_65) ^ (reg_a >> VAL_92)) & VAL_1
        t2 = ((reg_b >> VAL_68) ^ (reg_b >> VAL_83)) & VAL_1
        t3 = ((reg_c >> VAL_65) ^ (reg_c >> VAL_110)) & VAL_1
        t1 ^= (((reg_a >> VAL_90) & VAL_1) & ((reg_a >> VAL_91) & VAL_1)) ^ ((reg_b >> VAL_77) & VAL_1)
        t2 ^= (((reg_b >> VAL_81) & VAL_1) & ((reg_b >> VAL_82) & VAL_1)) ^ ((reg_c >> VAL_86) & VAL_1)
        t3 ^= (((reg_c >> VAL_108) & VAL_1) & ((reg_c >> VAL_109) & VAL_1)) ^ ((reg_a >> VAL_68) & VAL_1)
        reg_a = ((reg_a << VAL_1) & MASK_A) | t3
        reg_b = ((reg_b << VAL_1) & MASK_B) | t1
        reg_c = ((reg_c << VAL_1) & MASK_C) | t2
    result = bytearray(count)
    for i in range(count):
        b_val = VAL_0
        for b_idx in range(VAL_8):
            t1 = ((reg_a >> VAL_65) ^ (reg_a >> VAL_92)) & VAL_1
            t2 = ((reg_b >> VAL_68) ^ (reg_b >> VAL_83)) & VAL_1
            t3 = ((reg_c >> VAL_65) ^ (reg_c >> VAL_110)) & VAL_1
            bit = t1 ^ t2 ^ t3
            t1 ^= (((reg_a >> VAL_90) & VAL_1) & ((reg_a >> VAL_91) & VAL_1)) ^ ((reg_b >> VAL_77) & VAL_1)
            t2 ^= (((reg_b >> VAL_81) & VAL_1) & ((reg_b >> VAL_82) & VAL_1)) ^ ((reg_c >> VAL_86) & VAL_1)
            t3 ^= (((reg_c >> VAL_108) & VAL_1) & ((reg_c >> VAL_109) & VAL_1)) ^ ((reg_a >> VAL_68) & VAL_1)
            reg_a = ((reg_a << VAL_1) & MASK_A) | t3
            reg_b = ((reg_b << VAL_1) & MASK_B) | t1
            reg_c = ((reg_c << VAL_1) & MASK_C) | t2
            b_val |= bit << b_idx
        result[i] = b_val
    return bytes(result)

def _auth_data(key_version, iv, ciphertext):
    if key_version == VAL_1:
        return AAD_PREFIX_V1 + iv + ciphertext
    return AAD_PREFIX_V2 + key_version.to_bytes(VAL_4, "big") + iv + ciphertext

def _compute_tag(mac_key, data):
    r = int.from_bytes(mac_key, "little") % MOD_PRIME
    acc = VAL_0
    for i in range(VAL_0, len(data), VAL_16):
        chunk = data[i:i + VAL_16]
        val = int.from_bytes(chunk, "little")
        acc = (acc + val) * (r | VAL_1) % MOD_PRIME
    return (acc % MOD_PRIME).to_bytes(VAL_16, "little")

class ProposedTrivium:
    algorithm = ALGO_NAME

    @classmethod
    def encrypt(cls, plaintext):
        ver = _current_key_version()
        iv = os.urandom(VAL_10)
        triv_key, mac_key = _derive_keys(ver, iv)
        pk, sk = mlkem.keygen()
        kem_ct, kem_ss = mlkem.encaps(pk)
        _ = mlkem.decaps(sk, kem_ct)
        stream = _trivium_keystream(triv_key, iv, len(plaintext))
        ciphertext = bytes(a ^ b for a, b in zip(plaintext, stream))
        auth_bytes = _auth_data(ver, iv, ciphertext)
        tag = _compute_tag(mac_key, auth_bytes)
        return {
            "version": VERSION_VAL,
            "key_version": ver,
            "algorithm": cls.algorithm,
            "iv": base64.b64encode(iv).decode(ENC_ASC),
            "ciphertext": base64.b64encode(ciphertext).decode(ENC_ASC),
            "mac": base64.b64encode(tag).decode(ENC_ASC),
            "kem_ct": base64.b64encode(kem_ct).decode(ENC_ASC),
            "kem_sk": base64.b64encode(sk).decode(ENC_ASC),
        }

    @classmethod
    def decrypt(cls, envelope):
        ver = envelope.get("key_version", VAL_1)
        iv = base64.b64decode(envelope["iv"])
        ciphertext = base64.b64decode(envelope["ciphertext"])
        supplied_tag = base64.b64decode(envelope["mac"])
        triv_key, mac_key = _derive_keys(ver, iv)
        auth_bytes = _auth_data(ver, iv, ciphertext)
        expected_tag = _compute_tag(mac_key, auth_bytes)
        if supplied_tag != expected_tag:
            raise ValueError("Encrypted record authentication failed.")
        stream = _trivium_keystream(triv_key, iv, len(ciphertext))
        return bytes(a ^ b for a, b in zip(ciphertext, stream))

    @classmethod
    def encrypt_file(cls, plaintext):
        envelope = cls.encrypt(plaintext)
        return {
            "ciphertext": base64.b64decode(envelope["ciphertext"]),
            "iv": envelope["iv"],
            "mac": envelope["mac"],
            "kem_ct": envelope.get("kem_ct", ""),
            "kem_sk": envelope.get("kem_sk", ""),
            "algorithm": envelope["algorithm"],
            "key_version": envelope["key_version"],
        }

    @classmethod
    def decrypt_file(cls, ciphertext, iv, tag, key_version=KEY_VER_VAL, kem_ct=None, kem_sk=None):
        envelope = {
            "version": VERSION_VAL,
            "key_version": key_version,
            "algorithm": cls.algorithm,
            "iv": iv,
            "ciphertext": base64.b64encode(ciphertext).decode(ENC_ASC),
            "mac": tag,
        }
        return cls.decrypt(envelope)

ProposedTriviumPQC = ProposedTrivium
