from django.test import SimpleTestCase, override_settings

from governance.services.crypto import EncryptionConfigurationError
from governance.services.proposed_protocol import ProposedTrivium


class ProposedTriviumKeyVersionTests(SimpleTestCase):
    @override_settings(DATA_ENCRYPTION_KEY="current-secret-" * 3, DATA_ENCRYPTION_KEY_VERSION="1")
    def test_encrypt_decrypt_round_trip_includes_key_version(self):
        plaintext = b"metadata payload"

        envelope = ProposedTrivium.encrypt(plaintext)

        self.assertEqual(envelope["key_version"], 1)
        self.assertEqual(ProposedTrivium.decrypt(envelope), plaintext)

    @override_settings(DATA_ENCRYPTION_KEY="old-secret-" * 4, DATA_ENCRYPTION_KEY_VERSION="1")
    def test_legacy_envelope_without_key_version_remains_readable_after_migration(self):
        plaintext = b"pinned legacy metadata"
        legacy_envelope = ProposedTrivium.encrypt(plaintext)
        legacy_envelope.pop("key_version")

        with override_settings(
            DATA_ENCRYPTION_KEY="new-secret-" * 4,
            DATA_ENCRYPTION_KEY_VERSION="2",
            DATA_ENCRYPTION_KEY_V1="old-secret-" * 4,
        ):
            self.assertEqual(ProposedTrivium.decrypt(legacy_envelope), plaintext)

    @override_settings(DATA_ENCRYPTION_KEY="old-secret-" * 4, DATA_ENCRYPTION_KEY_VERSION="1")
    def test_rotation_keeps_old_records_readable_and_uses_new_key_for_writes(self):
        old_envelope = ProposedTrivium.encrypt(b"older record")

        with override_settings(
            DATA_ENCRYPTION_KEY="new-secret-" * 4,
            DATA_ENCRYPTION_KEY_VERSION="2",
            DATA_ENCRYPTION_KEY_V1="old-secret-" * 4,
        ):
            self.assertEqual(ProposedTrivium.decrypt(old_envelope), b"older record")
            new_envelope = ProposedTrivium.encrypt(b"new record")
            self.assertEqual(new_envelope["key_version"], 2)
            self.assertEqual(ProposedTrivium.decrypt(new_envelope), b"new record")

    @override_settings(DATA_ENCRYPTION_KEY=None, DATA_ENCRYPTION_KEY_VERSION="2")
    def test_missing_key_fails_closed(self):
        with self.assertRaises(EncryptionConfigurationError):
            ProposedTrivium.encrypt(b"must not be stored without a key")

    @override_settings(DATA_ENCRYPTION_KEY="first-key-" * 4, DATA_ENCRYPTION_KEY_VERSION="1")
    def test_incorrect_key_fails_authentication(self):
        envelope = ProposedTrivium.encrypt(b"authenticated content")

        with override_settings(DATA_ENCRYPTION_KEY="wrong-key-" * 4):
            with self.assertRaisesRegex(ValueError, "authentication failed"):
                ProposedTrivium.decrypt(envelope)

    @override_settings(DATA_ENCRYPTION_KEY="old-file-key-" * 3, DATA_ENCRYPTION_KEY_VERSION="1")
    def test_file_round_trip_survives_key_rotation(self):
        plaintext = b"file contents"
        encrypted = ProposedTrivium.encrypt_file(plaintext)

        with override_settings(
            DATA_ENCRYPTION_KEY="new-file-key-" * 3,
            DATA_ENCRYPTION_KEY_VERSION="2",
            DATA_ENCRYPTION_KEY_V1="old-file-key-" * 3,
        ):
            decrypted = ProposedTrivium.decrypt_file(
                encrypted["ciphertext"],
                encrypted["iv"],
                encrypted["mac"],
                encrypted["key_version"],
            )
        self.assertEqual(decrypted, plaintext)

    @override_settings(DATA_ENCRYPTION_KEY="old-file-key-" * 3, DATA_ENCRYPTION_KEY_VERSION="1")
    def test_legacy_file_metadata_without_key_version_remains_readable(self):
        plaintext = b"legacy file contents"
        encrypted = ProposedTrivium.encrypt_file(plaintext)

        with override_settings(
            DATA_ENCRYPTION_KEY="new-file-key-" * 3,
            DATA_ENCRYPTION_KEY_VERSION="2",
            DATA_ENCRYPTION_KEY_V1="old-file-key-" * 3,
        ):
            decrypted = ProposedTrivium.decrypt_file(
                encrypted["ciphertext"], encrypted["iv"], encrypted["mac"]
            )
        self.assertEqual(decrypted, plaintext)

    @override_settings(DATA_ENCRYPTION_KEY="authenticated-key-" * 3, DATA_ENCRYPTION_KEY_VERSION="2")
    def test_key_version_is_authenticated(self):
        envelope = ProposedTrivium.encrypt(b"version-bound record")
        envelope["key_version"] = 3

        with override_settings(DATA_ENCRYPTION_KEY_V3="authenticated-key-" * 3):
            with self.assertRaisesRegex(ValueError, "authentication failed"):
                ProposedTrivium.decrypt(envelope)
