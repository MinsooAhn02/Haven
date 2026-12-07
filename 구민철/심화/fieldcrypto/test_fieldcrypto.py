"""fieldcrypto 단위 시험 (심화 명세 8.1 ENC-04~ENC-07, 2.3 AAD).

실행: python -m unittest -v test_fieldcrypto   (이 폴더에서)
키는 시험마다 generate_key()로 새로 만든다. 고정 키를 코드에 두지 않는다.
"""

import dataclasses
import inspect
import unittest

import fieldcrypto as fc

FIELD = "protected_note"
SECRET = "가상 메모: 테스트용 문장 ✓ <b>&amp;</b>"


def make(plaintext=SECRET, *, key=None, version="v1", record_id=101, owner_id=7, field=FIELD):
    key = key or fc.generate_key()
    stored = fc.encrypt_field(
        plaintext, key=key, key_version=version,
        record_id=record_id, owner_id=owner_id, field_name=field,
    )
    return stored, key


def open_(stored, keyring, record_id=101, owner_id=7, field=FIELD):
    return fc.decrypt_field(
        stored, keyring=keyring, record_id=record_id, owner_id=owner_id, field_name=field,
    )


class RoundTrip(unittest.TestCase):
    def test_roundtrip_korean_symbols(self):
        stored, key = make()
        self.assertEqual(open_(stored, {"v1": key}), SECRET)

    def test_stored_bundle_shape(self):
        stored, _ = make()
        self.assertEqual(stored.format_version, fc.FORMAT_VERSION)
        self.assertEqual(stored.key_version, "v1")
        self.assertEqual(len(stored.nonce), fc.NONCE_BYTES)
        self.assertEqual(len(stored.ciphertext), len(SECRET.encode("utf-8")) + fc.TAG_BYTES)

    def test_ciphertext_has_no_plaintext(self):
        stored, _ = make("PLAINTEXT-MARKER-12345")
        self.assertNotIn(b"PLAINTEXT-MARKER", stored.ciphertext)

    def test_repr_hides_bytes(self):
        stored, _ = make()
        text = repr(stored)
        self.assertNotIn(stored.ciphertext.hex()[:16], text)
        self.assertIn("bytes>", text)


class ENC04WrongKeyAndTamper(unittest.TestCase):
    """ENC-04: 잘못된 키, 태그·암호문·nonce 변조 → 인증된 복호화 실패, 원문 없음."""

    def assert_fails_without_plaintext(self, stored, keyring):
        with self.assertRaises(fc.DecryptionFailed) as ctx:
            open_(stored, keyring)
        self.assertNotIn(SECRET, str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)

    def test_wrong_key(self):
        stored, _ = make()
        self.assert_fails_without_plaintext(stored, {"v1": fc.generate_key()})

    def test_tampered_tag(self):
        stored, key = make()
        ct = bytearray(stored.ciphertext)
        ct[-1] ^= 0x01
        self.assert_fails_without_plaintext(dataclasses.replace(stored, ciphertext=bytes(ct)), {"v1": key})

    def test_tampered_ciphertext_body(self):
        stored, key = make()
        ct = bytearray(stored.ciphertext)
        ct[0] ^= 0x80
        self.assert_fails_without_plaintext(dataclasses.replace(stored, ciphertext=bytes(ct)), {"v1": key})

    def test_tampered_nonce(self):
        stored, key = make()
        nonce = bytearray(stored.nonce)
        nonce[0] ^= 0x01
        self.assert_fails_without_plaintext(dataclasses.replace(stored, nonce=bytes(nonce)), {"v1": key})

    def test_key_version_swapped_to_other_key(self):
        stored, key = make()
        other = fc.generate_key()
        self.assert_fails_without_plaintext(
            dataclasses.replace(stored, key_version="v2"), {"v1": key, "v2": other},
        )


class ENC05CopyToOtherRecord(unittest.TestCase):
    """ENC-05: 다른 기록·소유자·필드로 암호문 복사 → AAD 불일치로 실패."""

    def setUp(self):
        self.stored, self.key = make(record_id=101, owner_id=7)
        self.ring = {"v1": self.key}

    def test_other_record(self):
        with self.assertRaises(fc.DecryptionFailed):
            open_(self.stored, self.ring, record_id=102)

    def test_other_owner(self):
        with self.assertRaises(fc.DecryptionFailed):
            open_(self.stored, self.ring, owner_id=8)

    def test_other_field(self):
        with self.assertRaises(fc.DecryptionFailed):
            open_(self.stored, self.ring, field="other_note")

    def test_same_record_still_ok(self):
        self.assertEqual(open_(self.stored, self.ring), SECRET)


class ENC06EmptyMalformedUnsupported(unittest.TestCase):
    """ENC-06: 빈 값·형식 누락·미지원 버전 → 손상을 정상 값으로 처리하지 않음."""

    def test_empty_and_none_not_encrypted(self):
        key = fc.generate_key()
        for value in ("", None, 123, b"bytes"):
            with self.subTest(value=value), self.assertRaises(fc.InvalidInput):
                fc.encrypt_field(value, key=key, key_version="v1", record_id=1, owner_id=1, field_name=FIELD)

    def test_lone_surrogate_rejected(self):
        with self.assertRaises(fc.InvalidInput):
            make("\ud800")

    def test_unsupported_format_version(self):
        stored, key = make()
        with self.assertRaises(fc.UnsupportedFormat):
            open_(dataclasses.replace(stored, format_version=99), {"v1": key})

    def test_empty_ciphertext(self):
        stored, key = make()
        with self.assertRaises(fc.MalformedCiphertext):
            open_(dataclasses.replace(stored, ciphertext=b""), {"v1": key})

    def test_ciphertext_shorter_than_tag(self):
        stored, key = make()
        with self.assertRaises(fc.MalformedCiphertext):
            open_(dataclasses.replace(stored, ciphertext=stored.ciphertext[:fc.TAG_BYTES]), {"v1": key})

    def test_wrong_nonce_length(self):
        stored, key = make()
        for nonce in (b"", stored.nonce[:11], stored.nonce + b"\x00"):
            with self.subTest(n=len(nonce)), self.assertRaises(fc.MalformedCiphertext):
                open_(dataclasses.replace(stored, nonce=nonce), {"v1": key})

    def test_unknown_key_version(self):
        stored, _ = make()
        with self.assertRaises(fc.UnknownKeyVersion):
            open_(stored, {"v9": fc.generate_key()})

    def test_empty_key_version(self):
        stored, key = make()
        with self.assertRaises(fc.InvalidInput):
            open_(dataclasses.replace(stored, key_version=""), {"": key})

    def test_not_a_bundle(self):
        with self.assertRaises(fc.MalformedCiphertext):
            fc.decrypt_field(b"raw", keyring={}, record_id=1, owner_id=1, field_name=FIELD)

    def test_bad_key_length(self):
        for key in (b"", b"\x00" * 16, b"\x00" * 31, "not-bytes"):
            with self.subTest(n=len(key)), self.assertRaises(fc.InvalidKey):
                fc.encrypt_field("x", key=key, key_version="v1", record_id=1, owner_id=1, field_name=FIELD)


class ENC07Nonce(unittest.TestCase):
    """ENC-07: 고정 nonce 없음, 호출자가 nonce를 넘길 수 있는 경로 없음."""

    def test_nonce_unique_in_sample(self):
        key = fc.generate_key()
        nonces = {make(key=key)[0].nonce for _ in range(2000)}
        self.assertEqual(len(nonces), 2000)

    def test_same_input_gives_different_ciphertext(self):
        key = fc.generate_key()
        a, _ = make(key=key)
        b, _ = make(key=key)
        self.assertNotEqual(a.nonce, b.nonce)
        self.assertNotEqual(a.ciphertext, b.ciphertext)

    def test_encrypt_takes_no_nonce_argument(self):
        params = inspect.signature(fc.encrypt_field).parameters
        self.assertNotIn("nonce", params)


class AADSerialization(unittest.TestCase):
    """명세 2.3: 같은 입력은 같은 bytes, 구분이 모호하지 않음."""

    def aad(self, r, o, f=FIELD, v=fc.FORMAT_VERSION):
        return fc.build_aad(record_id=r, owner_id=o, field_name=f, format_version=v)

    def test_deterministic(self):
        self.assertEqual(self.aad(101, 7), self.aad(101, 7))

    def test_no_separator_ambiguity(self):
        self.assertNotEqual(self.aad(12, 3), self.aad(1, 23))
        self.assertNotEqual(self.aad(1, 23, f="x"), self.aad (1, 2, f="3x"))

    def test_each_part_matters(self):
        base = self.aad(101, 7)
        self.assertNotEqual(base, self.aad(102, 7))
        self.assertNotEqual(base, self.aad(101, 8))
        self.assertNotEqual(base, self.aad(101, 7, f="x"))
        self.assertNotEqual(base, self.aad(101, 7, v=2))

    def test_string_ids_rejected(self):
        for rid in ("101", "3f2b8c1e-0000-4000-8000-000000000001"):
            with self.subTest(rid=rid), self.assertRaises(fc.InvalidInput):
                self.aad(rid, 7)

    def test_int_str_mixed(self):
        # 101과 "101"은 예전 방식이면 같은 AAD가 됨 -> 문자열은 거부해 한 가지 표현만 남긴다
        with self.assertRaises(fc.InvalidInput):
            self.aad(101, "7")
        with self.assertRaises(fc.InvalidInput):
            self.aad("101", 7)
        stored, key = make()
        with self.assertRaises(fc.InvalidInput):
            open_(stored, {"v1": key}, record_id="101")
    
    def test_bad_parts_rejected(self):
        for bad in ("", None, True, 1.5, "42", 0, -1):
            with self.subTest(bad=bad), self.assertRaises(fc.InvalidInput):
                self.aad(bad, 7)

    def test_known_layout(self):
        expected = b"".join(len(p).to_bytes(4, "big") + p for p in
                            (b"haven", b"1", b"101", b"7", FIELD.encode()))
        self.assertEqual(self.aad(101, 7), expected)


class Rekey(unittest.TestCase):
    """키 교체용 재암호화 함수 (명세 5장). DB 갱신은 앱 쪽이라 여기서는 함수만 본다."""

    def setUp(self):
        self.old_key, self.new_key = fc.generate_key(), fc.generate_key()
        self.stored, _ = make(key=self.old_key, version="v1")
        self.keyring = {"v1": self.old_key}

    def rekey(self, stored=None, keyring=None, record_id=101, **kw):
        args = dict(new_key=self.new_key, new_key_version="v2")
        args.update(kw)
        return fc.reencrypt_field(
            stored or self.stored, keyring=self.keyring if keyring is None else keyring,
            record_id=record_id, owner_id=7, field_name=FIELD, **args,
        )

    def test_old_to_new_keeps_plaintext(self):
        new = self.rekey()
        self.assertEqual(new.key_version, "v2")
        self.assertNotEqual(new.nonce, self.stored.nonce)
        self.assertEqual(open_(new, {"v2": self.new_key}), SECRET)

    def test_new_bundle_not_readable_with_old_key_only(self):
        new = self.rekey()
        with self.assertRaises(fc.UnknownKeyVersion):
            open_(new, {"v1": self.old_key})
        with self.assertRaises(fc.DecryptionFailed):
            open_(new, {"v2": self.old_key})

    def test_old_key_missing(self):
        with self.assertRaises(fc.UnknownKeyVersion):
            self.rekey(keyring={})

    def test_tampered_old_bundle(self):
        bad = dataclasses.replace(self.stored, ciphertext=b"\x00" + self.stored.ciphertext[1:])
        with self.assertRaises(fc.DecryptionFailed):
            self.rekey(stored=bad)

    def test_cannot_move_to_other_record(self):
        with self.assertRaises(fc.DecryptionFailed):
            self.rekey(record_id=102)

    def test_already_new_version_rejected(self):
        with self.assertRaises(fc.InvalidInput):
            self.rekey(new_key_version="v1")

    def test_bad_new_key(self):
        for bad in (b"short", "x" * 32, None):
            with self.subTest(bad=bad), self.assertRaises(fc.InvalidKey):
                self.rekey(new_key=bad)

    def test_needs_rekey(self):
        self.assertTrue(fc.needs_rekey(self.stored, active_key_version="v2"))
        self.assertFalse(fc.needs_rekey(self.stored, active_key_version="v1"))

    def test_original_bundle_unchanged(self):
        before = dataclasses.astuple(self.stored)
        self.rekey()
        self.assertEqual(dataclasses.astuple(self.stored), before)
        self.assertEqual(open_(self.stored, self.keyring), SECRET)

    def test_no_nonce_or_plaintext_in_interface(self):
        params = inspect.signature(fc.reencrypt_field).parameters
        self.assertNotIn("nonce", params)
        self.assertIsInstance(self.rekey(), fc.EncryptedField)


if __name__ == "__main__":
    unittest.main()
