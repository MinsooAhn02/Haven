"""보호 메모 암호화 연결 (심화 1-1, A-D2).

암호화·복호화는 구민철님 함수(posts.fieldcrypto, 원본 `구민철/심화/fieldcrypto/fieldcrypto.py`의 복사본)가 한다.
이 파일은 그 함수를 앱이 쓰는 모양으로 감싸고, 예외 6개를 앱이 아는 실패로 묶기만 한다(앱계약 10.3).

  encrypt(원문, record_id, owner_id, key_version, key) -> Sealed(형식 버전, 키 버전, nonce, 암호문)
  decrypt(Sealed, record_id, owner_id, key) -> 원문
  rekey(Sealed, record_id, owner_id, old_key, new_key_version, new_key) -> 새 Sealed (원문은 돌려주지 않음, A-D4)

예외 묶음 (앱계약 10.3 표):
  DecryptionFailed                                 -> AuthFailed     (note_auth_failed)
  UnsupportedFormat, MalformedCiphertext            -> UnknownFormat  (note_format_unknown)
  InvalidInput (복호화 때: 행 값이 이상함)           -> UnknownFormat  (note_format_unknown)
  UnknownKeyVersion                                -> KeyVersionMissing (note_key_unknown)
  InvalidKey                                       -> BadKey         (note_key_unavailable)
  InvalidInput (암호화 때: 앱이 잘못된 값을 넘김)    -> 그대로 올림     (앱 결함, 일반 500)

fieldcrypto(와 cryptography)는 실제로 암호화·복호화할 때만 불러온다. 메모와 무관한 화면은 그 전에 뜬다.
"""
from dataclasses import dataclass

FIELD_NAME = "protected_note"
KEY_BYTES = 32  # fieldcrypto.KEY_BYTES와 같다(시험으로 확인)


class CipherError(Exception):
    """앱이 받는 암호화 실패. 메시지에 원문·키·암호문을 넣지 않는다."""


class AuthFailed(CipherError):
    """잘못된 키, 암호문·nonce·태그 변조, AAD 불일치(다른 기록·소유자로 복사)."""


class UnknownFormat(CipherError):
    """지원하지 않는 형식 버전, 손상된 묶음, 이상한 행 값."""


class KeyVersionMissing(CipherError):
    """행의 키 버전에 맞는 키를 받지 못함."""


class BadKey(CipherError):
    """키 길이·형식이 맞지 않음."""


@dataclass(frozen=True)
class Sealed:
    format_version: int
    key_version: str
    nonce: bytes
    ciphertext: bytes

    def __repr__(self):  # 로그·오류에 bytes가 찍히지 않게 한다
        return f"Sealed(format_version={self.format_version}, key_version={self.key_version!r})"


def _fc():
    from . import fieldcrypto

    return fieldcrypto


def encrypt(plaintext, *, record_id, owner_id, key_version, key):
    fc = _fc()
    try:
        stored = fc.encrypt_field(
            plaintext,
            key=key,
            key_version=key_version,
            record_id=record_id,
            owner_id=owner_id,
            field_name=FIELD_NAME,
        )
    except fc.InvalidKey:
        raise BadKey("bad note key") from None
    # InvalidInput은 앱이 빈 값·잘못된 ID를 넘긴 결함이라 그대로 올린다(일반 500, 앱계약 10.3).
    return Sealed(stored.format_version, stored.key_version, stored.nonce, stored.ciphertext)


def decrypt(sealed, *, record_id, owner_id, key):
    fc = _fc()
    stored = fc.EncryptedField(
        sealed.format_version, sealed.key_version, bytes(sealed.nonce), bytes(sealed.ciphertext)
    )
    try:
        return fc.decrypt_field(
            stored,
            keyring={sealed.key_version: key},
            record_id=record_id,
            owner_id=owner_id,
            field_name=FIELD_NAME,
        )
    except fc.DecryptionFailed:
        raise AuthFailed("authentication failed") from None
    except (fc.UnsupportedFormat, fc.MalformedCiphertext, fc.InvalidInput):
        raise UnknownFormat("unknown or damaged note format") from None
    except fc.UnknownKeyVersion:
        raise KeyVersionMissing("no key for this version") from None
    except fc.InvalidKey:
        raise BadKey("bad note key") from None


def rekey(sealed, *, record_id, owner_id, old_key, new_key_version, new_key):
    """옛 키로 풀고 새 키로 다시 잠근 묶음을 돌려준다(구민철 reencrypt_field, A-D4). 원문은 돌려주지 않는다.

    실패하면 새 묶음을 만들지 않고 예외만 낸다(부른 쪽은 행을 그대로 둔다). 예외 묶음은 decrypt와 같고,
    새 키 길이가 틀리면 BadKey다.
    """
    fc = _fc()
    stored = fc.EncryptedField(
        sealed.format_version, sealed.key_version, bytes(sealed.nonce), bytes(sealed.ciphertext)
    )
    try:
        new = fc.reencrypt_field(
            stored,
            keyring={sealed.key_version: old_key},
            new_key=new_key,
            new_key_version=new_key_version,
            record_id=record_id,
            owner_id=owner_id,
            field_name=FIELD_NAME,
        )
    except fc.DecryptionFailed:
        raise AuthFailed("authentication failed") from None
    except (fc.UnsupportedFormat, fc.MalformedCiphertext, fc.InvalidInput):
        raise UnknownFormat("unknown or damaged note format") from None
    except fc.UnknownKeyVersion:
        raise KeyVersionMissing("no key for this version") from None
    except fc.InvalidKey:
        raise BadKey("bad note key") from None
    return Sealed(new.format_version, new.key_version, new.nonce, new.ciphertext)
