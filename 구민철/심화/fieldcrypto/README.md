# 보호 필드 암호화 함수 (심화 1-1)

작성 구민철 · 연결 신요찬 · 기준 [심화 구현 명세](../../../docs/구현명세/심화프로젝트_구현명세.md) 2장, 8.1

Django와 분리된 암호화·복호화 함수입니다. 키를 어디서 읽을지(A-D3)와 DB 저장(모델·migration)은 앱 쪽에서 정하고, 이 모듈은 받은 키로 잠그고 푸는 일만 합니다.

## 파일

| 파일 | 내용 |
|---|---|
| `fieldcrypto.py` | `encrypt_field`, `decrypt_field`, `reencrypt_field`, `needs_rekey`, `build_aad`, `generate_key`, 예외 |
| `test_fieldcrypto.py` | 단위 시험 (ENC-04~07, AAD 직렬화, 재암호화) |
| `requirements.txt` | 고정 버전 `cryptography==50.0.2` |

## 앱에서 쓰는 법 (요찬님 확인 필요)

```python
from fieldcrypto import encrypt_field, decrypt_field, EncryptedField

# 저장: 활성 쓰기 키 하나를 골라 그 버전으로 암호화
stored = encrypt_field(text, key=active_key, key_version="v1",
                       record_id=record.pk, owner_id=record.owner_id,
                       field_name="protected_note")
# DB에 네 값 저장: stored.format_version, stored.key_version, stored.nonce, stored.ciphertext

# 조회: 행에 적힌 버전의 키로 복호화 (소유자 확인은 앱이 먼저)
text = decrypt_field(EncryptedField(fv, kv, nonce, ct), keyring={"v1": key},
                     record_id=record.pk, owner_id=record.owner_id,
                     field_name="protected_note")
```

- `record_id`는 암호화 전에 정해져 있어야 합니다(명세 2.3). 새 기록이면 같은 트랜잭션 안에서 기록을 먼저 만들고 보호 필드를 저장합니다.
- `record_id`·`owner_id`는 1 이상의 정수만 받습니다(`record.pk`, `record.owner_id`). 문자열을 넘기면 `InvalidInput`입니다.
- 빈 값과 `None`은 암호화하지 않습니다(`InvalidInput`). "보호 필드 없음"은 앱이 NULL로 저장합니다(A-D1).
- 실패는 모두 `FieldCryptoError`의 하위 예외입니다. 메시지에 원문·키·암호문을 넣지 않으니, 앱은 예외를 아래 범주(`action`)로 바꿔 로그에 남기고 사용자에게는 일반 오류 화면을 보여 줍니다.

앱 요청 로그 `action` 대응 (신요찬 결정, 앱계약 10.3, #311):

| 예외 | `action` |
|---|---|
| `DecryptionFailed` | `note_auth_failed` |
| `UnknownKeyVersion` | `note_key_unknown` |
| `UnsupportedFormat`, `MalformedCiphertext` | `note_format_unknown` |
| `InvalidKey` | `note_key_unavailable` |
| `InvalidInput` | 복호화 때 `note_format_unknown`. 암호화 때는 앱 결함으로 보고 범주 없이 일반 500 |

## 키 교체 때 재암호화 (명세 5장, A-D4 확정 전 초안)

```python
from fieldcrypto import needs_rekey, reencrypt_field

if needs_rekey(stored, active_key_version="v2"):      # 이미 v2면 건너뜀으로 셈
    new = reencrypt_field(stored, keyring={"v1": old_key},
                          new_key=new_key, new_key_version="v2",
                          record_id=record.pk, owner_id=record.owner_id,
                          field_name="protected_note")
    # 앱이 원래 key_version을 조건으로 네 값을 한 번에 갱신 (명세 5.2)
```

- 원문은 돌려주지 않고 새 저장 묶음만 돌려줍니다. 같은 기록·소유자·필드로만 옮길 수 있습니다.
- 실패하면 예외만 나고 새 묶음은 없습니다. 앱은 그 행을 그대로 두고 실패로 셉니다.
- 대상 범위, 묶음 크기, 조건부 갱신, 실행 ID, `대상 / 성공 / 실패 / 충돌 / 건너뜀 / 남은 구 버전` 기록은 앱 쪽(요찬님, A-D4)이 맡습니다.

## 시험 실행

`cryptography`는 **50.0.2로 고정**합니다(A-D2, 12/03 결정). 앱 의존성 파일에는 요찬님이 같은 버전을 적습니다.

```bash
cd 구민철/심화/fieldcrypto
pip install -r requirements.txt
python -m unittest -v test_fieldcrypto
```

키는 시험마다 새로 만듭니다. 고정 키는 코드에 없습니다.
