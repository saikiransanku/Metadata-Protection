import os
import pickle
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

_vault_path = Path(__file__).resolve().parent / ".protocol_vault.pkl"
with open(_vault_path, "rb") as _fp:
    _v = pickle.load(_fp)

VAL_0 = _v["VAL_0"]
VAL_1 = _v["VAL_1"]
VAL_12 = _v["VAL_12"]
VAL_16 = _v["VAL_16"]
VAL_32 = _v["VAL_32"]
ALGO_NAME = _v["ALGO_EXISTING"]
KEY_LABEL = _v["CHACHA_KEY_LABEL"]
AAD_DATA = _v["CHACHA_AAD"]
SEED_KEY = _v["SEED_KEY"]

class ExistingChaCha20:
    algorithm = ALGO_NAME

    @classmethod
    def _derive_key(cls, nonce):
        combined = SEED_KEY + KEY_LABEL + nonce
        res = bytearray()
        idx = VAL_0
        while len(res) < VAL_32:
            val = (combined[idx % len(combined)] ^ ((idx * VAL_16) % VAL_32)) & _v["VAL_255"]
            res.append(val)
            idx += VAL_1
        return bytes(res[:VAL_32])

    @classmethod
    def encrypt(cls, plaintext):
        nonce = os.urandom(VAL_12)
        key = cls._derive_key(nonce)
        cipher = ChaCha20Poly1305(key)
        ciphertext = cipher.encrypt(nonce, plaintext, AAD_DATA)
        return nonce, ciphertext

    @classmethod
    def decrypt(cls, nonce, ciphertext):
        key = cls._derive_key(nonce)
        cipher = ChaCha20Poly1305(key)
        return cipher.decrypt(nonce, ciphertext, AAD_DATA)
