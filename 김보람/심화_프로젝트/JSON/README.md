# 심화 프로젝트 권한 정책 JSON

심화 프로젝트에서 사용하는 KMS 키 정책, S3 버킷 정책 및 IAM 권한 정책의 기록 폴더.

- 생성 전 정책 초안과 실제 적용된 정책을 구분하여 기록한다.
- 기존 IAM 정책 변경 전·후 기록은 날짜와 적용 상태를 표시한다.
- 계정 번호는 `${ACCOUNT_ID}`, 개인 IAM 사용자 이름은 `${ADMIN_USER}`로 가리고 키 원문 및 비밀번호는 기록하지 않는다.

## 정책 적용 현황

| 파일명 | 적용 상태 |
|---|---|
| Haven-Encryption-Key-Admin.json | 12/08 적용 완료 (개인 IAM 사용자), 12/09 `ssm:PutParameter` 추가 적용 |
| KMS_운영용_키_기본정책_초안.json | 미적용 (기본 정책 참고용 보존, 실제 생성에는 수정 정책 사용) |
| KMS_운영용_키_수정정책_초안.json | 12/11 초기 정책으로 적용 완료 (초안 보존) |
| [KMS_운영용_키_실제적용정책_2026-12-11.json](KMS_운영용_키_실제적용정책_2026-12-11.json) | 12/11 적용본 마스킹 보관, 키 활성화 및 실제 정책과 준비본 일치 확인 |
| IAM_Web_키접근_허용정책_초안.json | 12/11 인라인 정책 `Haven-Web-Encryption-Key-Access` 추가, ARN 수정 후 마스킹 사본 제출. 실제 ARN 최종 대조 및 Web 서버 접근 시험 필요 |
| [IAM_Web_키접근_허용정책_적용본_2026-12-11.json](IAM_Web_키접근_허용정책_적용본_2026-12-11.json) | 사용자 제공 마스킹 사본의 구조·조건 대조본 |
| IAM_관리자_KMS_추가권한_초안.json | 12/11 개인 IAM 인라인 정책 `Haven-Encryption-Key-Encrypt` 적용 및 표준 SecureString 시험 저장 성공. 마스킹 사본 보관 |
| [IAM_관리자_KMS_추가권한_적용본_2026-12-11.json](IAM_관리자_KMS_추가권한_적용본_2026-12-11.json) | 사용자 제공 마스킹 사본의 구조·조건 대조본 |
| IAM_KEY01_시험용_임시권한_초안.json | 미적용 (개인 IAM 사용자, `/haven/test-key-access` 1개, 12/14~18 KEY-01 시험 직전 별도 정책으로 부여, 시험용 파라미터 삭제 및 시험 종료 후 회수 예정) |
| IAM_DB_키접근_거부정책_초안.json | 12/11 10:39 인라인 정책 `Haven-DB-Encryption-Key-Deny` 추가. 기존 백업 정상 확인, 실제 ARN 최종 대조 및 접근 거부 시험 필요 |
| [IAM_DB_키접근_거부정책_적용본_2026-12-11.json](IAM_DB_키접근_거부정책_적용본_2026-12-11.json) | 사용자 제공 마스킹 사본의 구조·조건 대조본 |
| [KMS_백업용_키_정책_초안.json](KMS_백업용_키_정책_초안.json) | 미적용 (12/10 합의 반영, 최초 키 생성용) |
| [KMS_백업용_키_권한회수_정책_초안.json](KMS_백업용_키_권한회수_정책_초안.json) | 미적용 (12/10 합의 반영, 설정 후 권한 회수용) |
| [S3_키백업_버킷정책_초안.json](S3_키백업_버킷정책_초안.json) | 미적용 (검토용 초안, 백업 전용 S3 버킷 정책) |
| [IAM_키백업_허용정책_초안.json](IAM_키백업_허용정책_초안.json) | 미적용 (검토용 초안, 김보람 백업 및 메타데이터 확인 권한) |
| [IAM_키복구_임시권한_초안.json](IAM_키복구_임시권한_초안.json) | 미적용 (검토용 초안, 승인된 복구 주체에 한시 부여, 회수 필요) |

## 12/09 KMS 키 생성 방식 확정

- [PR #353 이민성님 검토 의견](https://github.com/MinsooAhn02/Haven/pull/353#issuecomment-7537693957)에 따라 수정 정책을 초기 키 정책으로 사용한다. 개인 IAM 사용자에게 해당 키의 `kms:PutKeyPolicy`, `kms:DescribeKey`, `kms:GetKeyPolicy`를 직접 허용한다.
- 관리자 IAM 추가 권한 초안의 중복 관리 문장을 제거하여 정책 수정·조회 권한 3개는 KMS 키 정책에서 직접 허용하고, IAM 추가 권한 초안에는 `kms:Encrypt`만 유지한다.
- 서울 리전과 MFA 조건을 유지한다. 실제 CloudShell 인증 상태에서 해당 조건이 충족되고 AWS 정책 안전성 검사를 통과하는지는 키 생성 시 확인한다. AWS 공식 문서에 따르면 초기 키 정책을 통해 생성자의 후속 정책 수정 권한을 확보할 수 있다. 안전성 검사는 임의로 우회하지 않는다. ([AWS CreateKey 공식 문서](https://docs.aws.amazon.com/kms/latest/APIReference/API_CreateKey.html))

## 12/11 운영용 KMS 적용 확인

- 개인 IAM CloudShell에서 운영용 키 생성 성공, `describe-key` 결과 Enabled 및 KeyState Enabled 확인. `get-key-policy` 응답과 작업용 JSON의 일치 검사 성공. 실제 적용본은 계정 번호와 개인 IAM 사용자 이름을 마스킹하여 별도 보관한다.
- Encrypt 인라인 정책 생성 화면에서 경로 암호화 컨텍스트 조건 관련 경고 및 시뮬레이션 암시적 거부가 발생했으나, 기존 조건을 유지해 적용한 뒤 개인 IAM 사용자로 `/haven/encryption/permission-check` 표준 SecureString 등록에 성공(Version 1, Tier Standard). 경고 원인은 미확정이며 시험 파라미터 정리는 미완료이다.
- 개인 Encrypt 시험에 사용한 값은 실제 키가 아닌 가상 문자열 `permission-test`이다. 시험 파라미터 삭제 및 삭제 시각 기록은 미완료이다.
- Web Allow 및 DB Deny 인라인 정책 추가 후 사용자가 제공한 계정 번호·키 ID 제거본에 자리 표시자를 복원하여 별도 보관했다. 기존 초안과 문장·조건의 구조는 일치한다. Web 정책에서 키 ID 앞 `# 심화 프로젝트 권한 정책 JSON

심화 프로젝트에서 사용하는 KMS 키 정책, S3 버킷 정책 및 IAM 권한 정책의 기록 폴더.

- 생성 전 정책 초안과 실제 적용된 정책을 구분하여 기록한다.
- 기존 IAM 정책 변경 전·후 기록은 날짜와 적용 상태를 표시한다.
- 계정 번호는 `${ACCOUNT_ID}`, 개인 IAM 사용자 이름은 `${ADMIN_USER}`로 가리고 키 원문 및 비밀번호는 기록하지 않는다.

## 정책 적용 현황

| 파일명 | 적용 상태 |
|---|---|
| Haven-Encryption-Key-Admin.json | 12/08 적용 완료 (개인 IAM 사용자), 12/09 `ssm:PutParameter` 추가 적용 |
| KMS_운영용_키_기본정책_초안.json | 미적용 (기본 정책 참고용 보존, 실제 생성에는 수정 정책 사용) |
| KMS_운영용_키_수정정책_초안.json | 12/11 초기 정책으로 적용 완료 (초안 보존) |
| [KMS_운영용_키_실제적용정책_2026-12-11.json](KMS_운영용_키_실제적용정책_2026-12-11.json) | 12/11 적용본 마스킹 보관, 키 활성화 및 실제 정책과 준비본 일치 확인 |
| IAM_Web_키접근_허용정책_초안.json | 12/11 인라인 정책 `Haven-Web-Encryption-Key-Access` 추가, ARN 수정 후 마스킹 사본 제출. 실제 ARN 최종 대조 및 Web 서버 접근 시험 필요 |
| [IAM_Web_키접근_허용정책_적용본_2026-12-11.json](IAM_Web_키접근_허용정책_적용본_2026-12-11.json) | 사용자 제공 마스킹 사본의 구조·조건 대조본 |
| IAM_관리자_KMS_추가권한_초안.json | 12/11 개인 IAM 인라인 정책 `Haven-Encryption-Key-Encrypt` 적용 및 표준 SecureString 시험 저장 성공. 마스킹 사본 보관 |
| [IAM_관리자_KMS_추가권한_적용본_2026-12-11.json](IAM_관리자_KMS_추가권한_적용본_2026-12-11.json) | 사용자 제공 마스킹 사본의 구조·조건 대조본 |
| IAM_KEY01_시험용_임시권한_초안.json | 미적용 (개인 IAM 사용자, `/haven/test-key-access` 1개, 12/14~18 KEY-01 시험 직전 별도 정책으로 부여, 시험용 파라미터 삭제 및 시험 종료 후 회수 예정) |
| IAM_DB_키접근_거부정책_초안.json | 12/11 10:39 인라인 정책 `Haven-DB-Encryption-Key-Deny` 추가. 기존 백업 정상 확인, 실제 ARN 최종 대조 및 접근 거부 시험 필요 |
| [IAM_DB_키접근_거부정책_적용본_2026-12-11.json](IAM_DB_키접근_거부정책_적용본_2026-12-11.json) | 사용자 제공 마스킹 사본의 구조·조건 대조본 |
| [KMS_백업용_키_정책_초안.json](KMS_백업용_키_정책_초안.json) | 미적용 (12/10 합의 반영, 최초 키 생성용) |
| [KMS_백업용_키_권한회수_정책_초안.json](KMS_백업용_키_권한회수_정책_초안.json) | 미적용 (12/10 합의 반영, 설정 후 권한 회수용) |
| [S3_키백업_버킷정책_초안.json](S3_키백업_버킷정책_초안.json) | 미적용 (검토용 초안, 백업 전용 S3 버킷 정책) |
| [IAM_키백업_허용정책_초안.json](IAM_키백업_허용정책_초안.json) | 미적용 (검토용 초안, 김보람 백업 및 메타데이터 확인 권한) |
| [IAM_키복구_임시권한_초안.json](IAM_키복구_임시권한_초안.json) | 미적용 (검토용 초안, 승인된 복구 주체에 한시 부여, 회수 필요) |

## 12/09 KMS 키 생성 방식 확정

- [PR #353 이민성님 검토 의견](https://github.com/MinsooAhn02/Haven/pull/353#issuecomment-7537693957)에 따라 수정 정책을 초기 키 정책으로 사용한다. 개인 IAM 사용자에게 해당 키의 `kms:PutKeyPolicy`, `kms:DescribeKey`, `kms:GetKeyPolicy`를 직접 허용한다.
- 관리자 IAM 추가 권한 초안의 중복 관리 문장을 제거하여 정책 수정·조회 권한 3개는 KMS 키 정책에서 직접 허용하고, IAM 추가 권한 초안에는 `kms:Encrypt`만 유지한다.
- 서울 리전과 MFA 조건을 유지한다. 실제 CloudShell 인증 상태에서 해당 조건이 충족되고 AWS 정책 안전성 검사를 통과하는지는 키 생성 시 확인한다. AWS 공식 문서에 따르면 초기 키 정책을 통해 생성자의 후속 정책 수정 권한을 확보할 수 있다. 안전성 검사는 임의로 우회하지 않는다. ([AWS CreateKey 공식 문서](https://docs.aws.amazon.com/kms/latest/APIReference/API_CreateKey.html))

## 12/11 운영용 KMS 적용 확인

- 개인 IAM CloudShell에서 운영용 키 생성 성공, `describe-key` 결과 Enabled 및 KeyState Enabled 확인. `get-key-policy` 응답과 작업용 JSON의 일치 검사 성공. 실제 적용본은 계정 번호와 개인 IAM 사용자 이름을 마스킹하여 별도 보관한다.
- Encrypt 인라인 정책 생성 화면에서 경로 암호화 컨텍스트 조건 관련 경고 및 시뮬레이션 암시적 거부가 발생했으나, 기존 조건을 유지해 적용한 뒤 개인 IAM 사용자로 `/haven/encryption/permission-check` 표준 SecureString 등록에 성공(Version 1, Tier Standard). 경고 원인은 미확정이며 시험 파라미터 정리는 미완료이다.
가 남은 오류가 발견되어 수정 안내했으며, 가린 ARN의 실제 값 및 최종 수정 여부는 이 사본만으로 독립 검증할 수 없다. Web·DB 실제 ARN의 정확한 값과 역할 연결 상태는 최종 확인 필요하다.
- DB Deny 10:39 적용 뒤 이민성님이 10:42 `backup.sh` 정상 작동 및 S3 업로드 영향 없음 확인(백업 `20261211T014206Z`, 표 14개). [PR #388 확인 댓글](https://github.com/MinsooAhn02/Haven/pull/388#issuecomment-7606807778). 이는 기존 기능 확인이며 KEY-02 접근 거부 시험의 통과를 의미하지 않는다.
- v1 등록 및 KEY-01·02 정식 시험은 아직 미실행이다.

## 백업·복구 정책 초안 (PR #369 후속)

- [백업·복구 절차서](../암호화_키_백업_복구_절차서.md)의 3장(KMS), 4장(S3), 5장(IAM)과 연결한다. 계획서 4.2~4.6 및 5.1~5.3에 따른 사전 검토용이며 실제 적용하지 않았다.
- `${ACCOUNT_ID}`, `${ADMIN_USER}`, `${RECOVERY_PRINCIPAL_ARN}`, `${BACKUP_BUCKET}`, `${BACKUP_KMS_ARN}`, `${OPERATING_KMS_ARN}`, `${KEY_VERSION}`, `${BACKUP_VERSION_ID}`는 실제 값으로 치환할 자리 표시자이다. 적용 전 승인된 값으로 치환하며 실제 사본은 GitHub에 올리지 않는다.
- 복구 주체는 키 정책의 Deny 예외에만 포함되며 직접 Allow하지 않는다. 기존 IAM 정책·그룹·키 정책·Grant로 이미 권한을 보유하는지 확인하고, 복구 시 승인된 버전에 대한 IAM 임시 정책만 부여하고 회수한다. MFA 조건이 실제 CloudShell/역할 및 서비스 경유 요청에서 충족되는지 시험한다. 예외가 허용을 의미하지 않는다.
- 백업용 KMS는 서울 S3 경유, 객체 ARN 암호화 컨텍스트(`encryption/*`), S3 Bucket Key 비활성화를 전제로 한다. 현재 앱 키 객체 전용이며 IAM·KMS 정책 JSON 보관 경로/권한은 별도 검토한다.
- S3 정책은 단건 PutObject, 지정 KMS ARN 명시, If-None-Match 조건을 전제로 한다. 삭제 Deny는 관리자도 적용되므로 보존 종료 후 승인 및 정책 변경 절차가 필요하다. 수명 주기 자동 삭제 및 정책 변경 권한은 별도 점검한다.
- 백업 담당자의 GetObjectVersion은 메타데이터 조회뿐 아니라 본문 조회 API에도 적용되므로 백업용 KMS Decrypt는 부여하지 않는다. 실제 기존 권한까지 합산하여 확인한다. 목록 조회 및 S3 버킷 설정·정책 변경 권한은 이 5개 정책의 범위 밖이다.
- 실제 복구 IAM 주체·버킷 이름·키 ARN, 설정용 임시 정책의 세부 권한, KEY-08·09 분리 시험 환경은 미확정이다. 설정 담당자는 김보람으로 확정하였다. 모든 정책 검토 및 승인 전 실행하지 않는다.
- 근거: [S3 조건부 쓰기](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes-enforce.html), [SSE-KMS 권한 및 암호화 컨텍스트](https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingKMSEncryption.html), [S3 작업 및 조건 키](https://docs.aws.amazon.com/service-authorization/latest/reference/list_s3.html), [SSM Overwrite 조건](https://docs.aws.amazon.com/systems-manager/latest/userguide/parameter-store-policy-conditions.html).

### 백업용 KMS·S3 설정 임시 권한 (12/09 승인)

- 담당: 김보람 개인 IAM 사용자. 백업용 KMS 및 S3 버킷 생성·정책 설정을 담당한다. 비상 복구 및 최종 종료 담당은 기존대로 유지한다.
- 승인된 백업 버킷과 백업용 KMS 키에 한정한 별도 임시 정책을 기존 IAM 정책과 분리하여 부여한다. 서울 리전·MFA 조건을 유지하고 12/21~24 백업 작업 직전 부여, 설정 및 확인 종료 후 회수한다.
- [12/10 조장 합의](https://github.com/MinsooAhn02/Haven/pull/377#issuecomment-7577102867): 김보람이 백업용 키·버킷 설정을 완료하면 이민성님이 후속 키 정책으로 직접 수정 권한을 회수한다. 정책 안전성 검사를 우회하지 않는다.
- JSON 초안 작성 완료: 기존 `KMS_백업용_키_정책_초안.json`은 초기 정책으로 수정하여 김보람과 이민성 각각에게 `PutKeyPolicy`, `GetKeyPolicy`, `DescribeKey`를 서울·MFA 조건으로 직접 허용한다. 별도 후속 정책 파일 `KMS_백업용_키_권한회수_정책_초안.json`은 김보람의 초기 관리 Allow를 제거하고 `Principal: "*"`, `Action: "kms:PutKeyPolicy"`, `Effect: "Deny"`, `Resource: "*"`, `Condition: ArnNotEquals / aws:PrincipalArn`으로 이민성 IAM 사용자 ARN 및 계정 root ARN 외 주체를 거부하는 문장을 추가했다. 기존 `DenyServerRoles` 및 백업·복구 사용 제한은 두 정책 모두 유지한다. `${RECOVERY_PRINCIPAL_ARN}`은 이민성 IAM 사용자 ARN으로 확인 후 사용한다.
- 두 JSON은 구문 검사 및 기존 거부 문장 동일 여부를 대조했다. 실제 이민성 IAM 사용자 ARN, 연결 정책, MFA 및 정책 안전성 검사 확인과 조장 승인 전 적용하지 않는다. 키 정책의 `Resource: "*"`는 해당 정책이 붙은 키를 의미한다. 두 정책은 한 번에 병합하여 적용하는 것이 아니라 초기 키 생성과 설정 후 회수 시 각각 적용한다. 설정용 IAM 임시 정책은 별도 회수한다. 실제 AWS 실행·권한 시험은 미실행이다.
- 남는 위험: IAM 관리자에 의한 이민성 사용자 변경 가능성과 이민성님의 정책 수정·복구 역할 겸임. 이후 정책 변경은 김보람과 협의하고 CloudTrail `PutKeyPolicy` 기록으로 확인한다.
- 종료 권한 검토안: A-D7 승인·백업 버킷 삭제 후 이민성님이 해당 백업용 키에 한정한 `kms:ScheduleKeyDeletion` 임시 권한(서울·MFA)으로 삭제 예약하고 회수하는 방식. 종료 담당·권한 부여 주체는 별도 승인한다.
- 실제 정책 변경·부여·회수는 미실행. 실제 값이 들어간 정책은 GitHub에 올리지 않는다.

| 기록 항목 | 기록 내용 |
|---|---|
| 설정용 임시 정책 이름 | 미확정 (승인 후 기록) |
| 부여 시각 (KST) | 미실행 |
| 회수 시각 (KST) | 미실행 |
| 회수 결과 | 미실행 — IAM 정책 분리 및 KMS·S3 정책 변경 권한 잔존 여부, 기존 권한 유지 확인 |

근거: [PR #370 이민성님 승인](https://github.com/MinsooAhn02/Haven/pull/370#issuecomment-7547001686). 상세 절차는 [백업·복구 절차서 5장](../암호화_키_백업_복구_절차서.md)을 따른다.

### 백업·복구 정책 자리 표시자 치환

| 치환 변수 | 실제 대입할 값 |
|---|---|
| `${ACCOUNT_ID}` | AWS 계정 번호 |
| `${ADMIN_USER}` | 김보람 IAM 사용자 이름 |
| `${RECOVERY_PRINCIPAL_ARN}` | 이민성 IAM 사용자 ARN |
| `${BACKUP_BUCKET}` | 백업 전용 S3 버킷 이름 |
| `${OPERATING_KMS_ARN}` | 운영용 KMS 키 ARN |
| `${BACKUP_KMS_ARN}` | 백업용 KMS 키 ARN |
| `${KEY_VERSION}` | 앱 암호화 키 버전 |
| `${BACKUP_VERSION_ID}` | S3 백업 객체 버전 ID |

**치환 시 주의 사항**

- 정책 적용 전 해당 JSON의 모든 자리 표시자를 실제 값으로 치환한다.
- 미치환 변수가 남아 있는지 확인한 후 적용한다.
- 실제 값이 포함된 JSON은 GitHub에 올리지 않는다.

**근거:** [PR #370 이민성님 검토 의견 3번](https://github.com/MinsooAhn02/Haven/pull/370#issuecomment-7544534414)
