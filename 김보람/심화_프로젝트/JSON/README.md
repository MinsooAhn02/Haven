# 심화 프로젝트 권한 정책 JSON

심화 프로젝트에서 사용하는 KMS 키 정책, S3 버킷 정책 및 IAM 권한 정책의 기록 폴더.

- 생성 전 정책 초안과 실제 적용된 정책을 구분하여 기록한다.
- 기존 IAM 정책 변경 전·후 기록은 날짜와 적용 상태를 표시한다.
- 계정 번호는 `${ACCOUNT_ID}`, 개인 IAM 사용자 이름은 `${ADMIN_USER}`, KMS 키 ID는 `${KMS_KEY_ID}`로 가리고 키 원문 및 비밀번호는 기록하지 않는다.

## 정책 적용 현황 (2026-12-21)

### 적용 완료 — 현재 사용 중인 정책

| 파일명 | 적용 상태 |
|---|---|
| Haven-Encryption-Key-Admin.json | **적용 완료** — 12/08 적용 완료 (개인 IAM 사용자), 12/09 `ssm:PutParameter` 추가 적용 |
| [KMS_운영용_키_실제적용정책_2026-12-11.json](KMS_운영용_키_실제적용정책_2026-12-11.json) | **적용 완료 — 마스킹 적용본**: 12/11 적용본 마스킹 보관, 키 활성화 및 실제 정책과 준비본 일치 확인 |
| [IAM_Web_키접근_허용정책_적용본_2026-12-11.json](IAM_Web_키접근_허용정책_적용본_2026-12-11.json) | **적용 완료 — 마스킹 적용본**: 사용자 제공 마스킹 사본의 구조·조건 대조본 |
| [IAM_관리자_KMS_추가권한_적용본_2026-12-11.json](IAM_관리자_KMS_추가권한_적용본_2026-12-11.json) | **적용 완료 — 마스킹 적용본**: 사용자 제공 마스킹 사본의 구조·조건 대조본 |
| [IAM_DB_키접근_거부정책_적용본_2026-12-11.json](IAM_DB_키접근_거부정책_적용본_2026-12-11.json) | **적용 완료 — 마스킹 적용본**: 사용자 제공 마스킹 사본의 구조·조건 대조본 |
| [Haven-IAM-Manager 실제 적용 JSON](https://github.com/MinsooAhn02/Haven/pull/413#issuecomment-7686584019) | **적용 완료** — 12/14 #408·#413 반영. 현재 가능한 허용·거부 시험 및 임시 인라인 정책 회수 완료. #420 변경분은 12/15 적용, 관리형 정책 연결·회수 확인 | 

### 설계 초안·참고용·시험 후 회수 기록

| 파일명 | 적용 상태 |
|---|---|
| [Haven-Minsung-CloudShell-Temporary.json](Haven-Minsung-CloudShell-Temporary.json) | **회수 완료** — 12/14 `minsung` 별도 인라인 정책, 서울·MFA 조건 및 파일 업로드 허용. 공백 제외 403자, 기존 1,242자 기준 합계 1,645자·잔여 403자(계산값). CloudShell 접속·파일 업로드 시험 PASS(12/14 16:2x, 서울, 초안 JSON 3,554바이트·내용 일치). KEY-08·09 완료 후 12/21 11:34:01 인라인 정책 삭제 및 IAM 화면 확인. [확인 댓글](https://github.com/MinsooAhn02/Haven/pull/431#issuecomment-7691025180). |
| [IAM_키복구_임시권한_KEY08_KEY09_2026-12-21.json](IAM_키복구_임시권한_KEY08_KEY09_2026-12-21.json) | **회수 완료 — 마스킹 적용본**: KEY-08·09용 관리형 정책 최종 v4. 12/21 10:44:44 연결, 11:08:07 최종 기본 버전 적용, 11:26:36 연결 해제. S3 동일 객체 버전 조회 403 확인. 정책 자체는 보존. |
| KMS_운영용_키_기본정책_초안.json | **참고용·미적용** (기본 정책 참고용 보존, 실제 생성에는 수정 정책 사용) |
| KMS_운영용_키_수정정책_초안.json | **적용 완료된 정책의 설계 초안(보존용)** — 12/11 초기 정책으로 적용 완료 (초안 보존) |
| IAM_Web_키접근_허용정책_초안.json | **적용 완료된 정책의 설계 초안(보존용)** — 12/11 인라인 정책 `Haven-Web-Encryption-Key-Access` 적용, 마스킹 사본 보관. ARN 형식 확인 완료, 12/11 Web 서버 접근 시험 PASS |
| IAM_관리자_KMS_추가권한_초안.json | **적용 완료된 정책의 설계 초안(보존용)** — 12/11 개인 IAM 인라인 정책 `Haven-Encryption-Key-Encrypt` 적용 및 표준 SecureString 시험 저장 성공. 마스킹 사본 보관 |
| IAM_KEY01_시험용_임시권한_초안.json | **회수 완료** — 12/11 개인 IAM 사용자에 인라인 정책 `Haven-KEY01-Test-Temporary`로 임시 적용. `/haven/test-key-access` 생성 및 삭제 성공, 시험 종료 후 정책 회수 및 기존 연결 정책 3개 유지 확인. 정확한 부여·회수 시각은 별도 미확인 |
| IAM_DB_키접근_거부정책_초안.json | **적용 완료된 정책의 설계 초안(보존용)** — 12/11 10:39 인라인 정책 `Haven-DB-Encryption-Key-Deny` 추가. 기존 백업 정상 확인, ARN 형식 확인 완료, 12/11 DB 서버 접근 거부 시험 PASS |
| [IAM_Minsung_Self-MFA_삭제전_2026-12-14.json](IAM_Minsung_Self-MFA_삭제전_2026-12-14.json) | **삭제 전 보존** — 중복 인라인 MFA 정책 삭제 및 재로그인 정상 확인(#418) |

### 백업·복구 정책 적용 및 회수 (12/15)

| 파일명 | 적용 상태 |
|---|---|
| [IAM_권한관리용_정책_초안.json](IAM_권한관리용_정책_초안.json) | **적용 완료** — #420 변경분 12/15 적용, 복구용 관리형 정책 연결·회수 확인 |
| [KMS_백업용_키_정책_초안.json](KMS_백업용_키_정책_초안.json) | **초기 적용 후 전환** — 12/15 백업용 KMS 생성 및 일치 확인, 후속 정책으로 전환 |
| [KMS_백업용_키_권한회수_정책_초안.json](KMS_백업용_키_권한회수_정책_초안.json) | **적용 완료** — 10:40:33 후속 정책 적용, SAME 및 안전성 검사 통과 |
| [S3_키백업_버킷정책_초안.json](S3_키백업_버킷정책_초안.json) | **적용 완료** — 버킷 정책 정규화 대조 일치 |
| [IAM_키백업_허용정책_초안.json](IAM_키백업_허용정책_초안.json) | **회수 완료** — v1·v2 백업 및 메타데이터 PASS 후 분리, v2 조회 403 |
| [IAM_키복구_임시권한_초안.json](IAM_키복구_임시권한_초안.json) | **회수 완료** — 시험 객체 지정 버전 복구 성공, 11:45:52 조회 403 |
| [IAM_백업설정용_임시권한_초안.json](IAM_백업설정용_임시권한_초안.json) | **회수 완료** — S3 설정·검증 및 후속 KMS 정책 적용 후 분리 |
| [IAM_MFA_사전시험용_임시권한_초안.json](IAM_MFA_사전시험용_임시권한_초안.json) | **회수 완료** — MFA 사전 시험·복구값 검증 후 분리 |

파일명에 초안이 남아 있는 적용 완료 정책은 설계 당시 기록이다. 실제 적용본을 우선 참조하며 보존용 초안을 다시 적용하지 않는다. 시험 후 회수된 권한은 현재 사용 중인 권한에 포함하지 않는다.

PR #405에서 분리한 KMS 자동 교체 상태 조회용 인라인 JSON은 별도 파일을 생성하지 않고 [백업·복구 절차서 3장](../암호화_키_백업_복구_절차서.md#3-백업용-kms-키-생성)에 기록한다. 12/15 조회용 인라인 정책 부여, False 확인 후 회수 완료.

## 12/09 KMS 키 생성 방식 확정

- [PR #353 이민성님 검토 의견](https://github.com/MinsooAhn02/Haven/pull/353#issuecomment-7537693957)에 따라 수정 정책을 초기 키 정책으로 사용한다. 개인 IAM 사용자에게 해당 키의 `kms:PutKeyPolicy`, `kms:DescribeKey`, `kms:GetKeyPolicy`를 직접 허용한다.
- 관리자 IAM 추가 권한 초안의 중복 관리 문장을 제거하여 정책 수정·조회 권한 3개는 KMS 키 정책에서 직접 허용하고, IAM 추가 권한 초안에는 `kms:Encrypt`만 유지한다.
- 서울 리전과 MFA 조건을 유지한다. 실제 CloudShell 인증 상태에서 해당 조건이 충족되고 AWS 정책 안전성 검사를 통과하는지는 키 생성 시 확인한다. AWS 공식 문서에 따르면 초기 키 정책을 통해 생성자의 후속 정책 수정 권한을 확보할 수 있다. 안전성 검사는 임의로 우회하지 않는다. ([AWS CreateKey 공식 문서](https://docs.aws.amazon.com/kms/latest/APIReference/API_CreateKey.html))

## 12/11 운영용 KMS 적용 확인

- 개인 IAM CloudShell에서 운영용 키 생성 성공, `describe-key` 결과 Enabled 및 KeyState Enabled 확인. `get-key-policy` 응답과 작업용 JSON의 일치 검사 성공. 실제 적용본은 계정 번호와 개인 IAM 사용자 이름을 마스킹하여 별도 보관한다.
- Encrypt 인라인 정책 생성 화면에서 경로 암호화 컨텍스트 조건 관련 경고 및 시뮬레이션 암시적 거부가 발생했으나, 기존 조건을 유지해 적용한 뒤 개인 IAM 사용자로 `/haven/encryption/permission-check` 표준 SecureString 등록에 성공(Version 1, Tier Standard). 경고 원인은 미확정이다.
- 개인 Encrypt 시험에 사용한 값은 실제 키가 아닌 가상 문자열 `permission-test`이다. 12/11 10:49경(KST, 삭제 후 화면 확인 시각 기준) 서울 리전 Parameter Store 콘솔에서 시험 파라미터를 삭제하고 목록에서 사라진 것을 확인했다. 기존 운영 파라미터 3개는 목록에 유지되어 있다. 정확한 삭제 API 시각은 별도 확인하지 않았다.
- Web Allow 및 DB Deny 인라인 정책 적용 후 계정 번호와 키 ID를 마스킹한 사본을 별도 보관했다. 기존 초안과 문장·조건의 구조는 일치한다. Web·DB 인라인 정책의 KMS 키 ARN에 불필요한 `$`가 남아 있지 않음을 콘솔에서 확인했다. 12/11 오후 서버 접근 허용·거부 시험 PASS(상세: [접근 시험 절차서 6장](../암호화_키_접근_시험_절차서.md#6-시험-결과-및-증거-기록)).
- DB Deny 10:39 적용 뒤 이민성님이 10:42 `backup.sh` 정상 작동 및 S3 업로드 영향 없음 확인(백업 `20261211T014206Z`, 표 14개). [PR #388 확인 댓글](https://github.com/MinsooAhn02/Haven/pull/388#issuecomment-7606807778). 이는 기존 기능 확인이며 KEY-02 접근 거부 시험의 통과를 의미하지 않는다.
- 12/11 10:57경(KST, 성공 화면 확인 시각 기준) 작업 절차서 7장에 따라 `/haven/encryption/v1` 등록 성공. Base64 44자 및 디코딩 후 32바이트 검증 완료, Version 1 및 Tier Standard 확인. 키 원문은 출력·기록하지 않았다. 12/11 오후 Web 서버 복호화 및 KEY-01·02 접근 시험 결과는 접근 시험 절차서 6장에 기록했다.

## 백업·복구 정책 초안 (PR #369 후속)

- [백업·복구 절차서](../암호화_키_백업_복구_절차서.md)의 3장(KMS), 4장(S3), 5장(IAM)과 연결한다. 계획서 4.2~4.6 및 5.1~5.3에 따른 설계 초안은 보존하며 12/15 적용 결과는 위 현황 및 아래 기록을 참조한다.
- `${ACCOUNT_ID}`, `${ADMIN_USER}`, `${RECOVERY_PRINCIPAL_ARN}`, `${BACKUP_BUCKET}`, `${BACKUP_KMS_ARN}`, `${OPERATING_KMS_ARN}`, `${KEY_VERSION}`, `${BACKUP_VERSION_ID}`는 실제 값으로 치환할 자리 표시자이다. 적용 전 승인된 값으로 치환하며 실제 사본은 GitHub에 올리지 않는다.
- 복구 주체의 암호화·복호화 등 데이터 사용 권한은 키 정책의 Deny 예외에만 포함되며 직접 Allow하지 않는다. 별도로 합의한 백업용 키 정책 관리·조회 권한은 직접 허용한다. 기존 IAM 정책·그룹·키 정책·Grant로 이미 권한을 보유하는지 확인하고, 복구 시 승인된 버전에 대한 IAM 임시 정책만 부여하고 회수한다. MFA 조건이 실제 CloudShell/역할 및 서비스 경유 요청에서 충족되는지 시험한다. 예외가 허용을 의미하지 않는다.
- 백업용 KMS는 서울 S3 경유, 객체 ARN 암호화 컨텍스트(`encryption/*`), S3 Bucket Key 비활성화를 전제로 한다. 현재 앱 키 객체 전용이며 IAM·KMS 정책 JSON 보관 경로/권한은 별도 검토한다.
- S3 정책은 단건 PutObject, 지정 KMS ARN 명시, If-None-Match 조건을 전제로 한다. 삭제 Deny는 관리자도 적용되므로 보존 종료 후 승인 및 정책 변경 절차가 필요하다. 수명 주기 자동 삭제 및 정책 변경 권한은 별도 점검한다.
- 백업 담당자의 GetObjectVersion은 메타데이터 조회뿐 아니라 본문 조회 API에도 적용되므로 백업용 KMS Decrypt는 부여하지 않는다. 실제 기존 권한까지 합산하여 확인한다. 목록 조회 및 S3 버킷 설정·정책 변경 권한은 이 5개 정책의 범위 밖이다.
- 실제 복구 IAM 주체·버킷 이름·키 ARN 및 설정용 임시 정책은 12/15 확정·적용하였다. KEY-08·09 분리 시험 환경은 별도 확인한다. 설정 담당자는 김보람으로 확정하였다. 모든 정책 검토 및 승인 전 실행하지 않는다.
- 근거: [S3 조건부 쓰기](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes-enforce.html), [SSE-KMS 권한 및 암호화 컨텍스트](https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingKMSEncryption.html), [S3 작업 및 조건 키](https://docs.aws.amazon.com/service-authorization/latest/reference/list_s3.html), [SSM Overwrite 조건](https://docs.aws.amazon.com/systems-manager/latest/userguide/parameter-store-policy-conditions.html).

### 백업용 KMS·S3 설정 임시 권한 (12/09 승인)

- 담당: 김보람 개인 IAM 사용자. 백업용 KMS 및 S3 버킷 생성·정책 설정을 담당한다. 비상 복구 및 최종 종료 담당은 기존대로 유지한다.
- 12/11 PR #404·#405 병합: S3 설정용·MFA 사전 시험용·키백업용은 각각 고객 관리형 정책으로 준비하고, 승인된 값이 확정되면 루트 계정에서 생성한다. 관리용 계정이 필요한 시점에 개인 IAM 사용자에게 연결·회수한다. KMS 자동 교체 상태 조회는 키 생성 후 해당 ARN에 한정한 별도 인라인 정책으로 부여하고 조회 직후 회수한다. 서울 리전·MFA 조건은 유지한다. 백업은 12/15 완료(v1·v2 포함).
- [12/10 조장 합의](https://github.com/MinsooAhn02/Haven/pull/377#issuecomment-7577102867): 김보람이 백업용 키·버킷 설정을 완료하면 이민성님이 후속 키 정책으로 직접 수정 권한을 회수한다. 정책 안전성 검사를 우회하지 않는다.
- JSON 초안 작성 완료: 기존 `KMS_백업용_키_정책_초안.json`은 초기 정책으로 수정하여 김보람과 이민성 각각에게 `PutKeyPolicy`, `GetKeyPolicy`, `DescribeKey`를 서울·MFA 조건으로 직접 허용한다. 별도 후속 정책 파일 `KMS_백업용_키_권한회수_정책_초안.json`은 김보람의 초기 관리 Allow를 제거하고 `Principal: "*"`, `Action: "kms:PutKeyPolicy"`, `Effect: "Deny"`, `Resource: "*"`, `Condition: ArnNotEquals / aws:PrincipalArn`으로 이민성 IAM 사용자 ARN 및 계정 root ARN 외 주체를 거부하는 문장을 추가했다. 기존 `DenyServerRoles` 및 백업·복구 사용 제한은 두 정책 모두 유지한다. `${RECOVERY_PRINCIPAL_ARN}`은 이민성 IAM 사용자 ARN으로 확인 후 사용한다.
- 두 JSON은 구문 검사 및 기존 거부 문장 동일 여부를 대조했다. 실제 이민성 IAM 사용자 ARN, 연결 정책, MFA 및 정책 안전성 검사 확인과 조장 승인 전 적용하지 않는다. 키 정책의 `Resource: "*"`는 해당 정책이 붙은 키를 의미한다. 두 정책은 한 번에 병합하여 적용하는 것이 아니라 초기 키 생성과 설정 후 회수 시 각각 적용한다. 설정용 IAM 임시 정책은 별도 회수한다. 12/15 초기·후속 정책 적용 및 사전 시험 완료.
- 남는 위험: IAM 관리자에 의한 이민성 사용자 변경 가능성과 이민성님의 정책 수정·복구 역할 겸임. 이후 정책 변경은 김보람과 협의하고 CloudTrail `PutKeyPolicy` 기록으로 확인한다.
- 종료 권한 확정: A-D7 승인 및 백업 버킷 삭제 후 이민성님이 백업용 KMS 키 삭제 예약을 담당한다. 해당 키에 한정한 `kms:ScheduleKeyDeletion` 임시 권한(서울·MFA)을 부여하고 작업 완료 후 회수한다. 권한 부여 주체와 세부 정책은 종료 전 승인한다.
- 12/15 정책 변경·부여·회수 완료. 실제 값이 들어간 정책은 GitHub에 올리지 않는다.

| 기록 항목 | 기록 내용 |
|---|---|
| 설정용 임시 정책 이름 | `Haven-Backup-Setup-Temporary` (12/15 생성·연결·회수) |
| 부여 시각 (KST) | 12/15 10:00:47 (CloudTrail 이벤트 상세 정책명·대상 확인) |
| 회수 시각 (KST) | 12/15 10:42:48 (CloudTrail 이벤트 상세 정책명·대상 확인) |
| 회수 결과 | 정책 분리 및 기존 3개 유지 확인. KMS·S3 정책 변경 권한 잔존 여부 별도 거부 시험 미확인 |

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

## 12/15 적용·회수 결과

| 정책 | 대상 | 결과 |
|---|---|---|
| Haven-Backup-Setup-Temporary | boram | 설정 후 회수 |
| Haven-Backup-Key-Rotation-Check-Temporary (인라인) | boram | 자동 교체 False 확인 후 회수 |
| Haven-MFA-Pretest-Temporary | boram | 시험용 키 백업·복구값 일치 확인 후 회수 |
| Haven-Key-Recovery-Temporary | minsung | 11:41:18 지정 시험 객체 복구·SSM 재등록 성공, 회수 후 11:45:52 같은 객체 조회 403 |
| Haven-Key-Backup-Temporary | boram | 실제 v1·v2 백업·메타데이터 검증 후 회수, v2 조회 403 |

- 이민성님 5번 비밀번호 변경 창·MFA 재로그인 정상(실제 변경 미실행), 9-2번 10:40:33 후속 키 정책 SAME(안전성 검사 우회 없음), 16번 11:41:18 복구 성공, 17번 11:45:52 권한 회수 검증 및 18·19번 결과 확인.
- CloudTrail IAM 이벤트(12/15 KST) 대조: 설정용 10:00:47/10:42:48, 자동 교체 조회용 10:19:24/10:20:58, 사전 시험용 10:50:36/11:44:16, 복구용 11:16:38/11:44:39, 실제 백업용 11:46:15/11:58:18 (부여/회수, 이벤트 상세 requestParameters의 정책명·대상 사용자 대조 완료. 연결·회수 상태 및 시험 결과 확인). `Haven-Minsung-CloudShell-Temporary`는 12/15 당시 KEY-08·09 완료 후 회수 예정으로 유지하였다.
- 관리용 정책 v3 생성·기본값 적용 09:30:51(root), IAM 버전 목록 v1·v2 보존 및 v3 기본값 확인(총 3개). 변경 직전 기본 버전은 별도 미확인.
- CloudShell 작업용 초기 KMS(7개 Statement)·S3(8개 Statement) JSON의 마스킹된 내용과 기존 승인 초안을 대조하여 식별값 치환 외 권한·조건 차이 없음 확인. 가려진 값 자체는 이 대조에서 검증하지 않았으며 오전 AWS 일치 검증 결과를 참조한다. 중복 JSON을 생성하지 않고 기존 초안을 마스킹 참고본으로 활용하는 방안을 제안한다(민성님 확인 및 실제 작업용 파일 정리 전 보관 요건 확인 필요). 후속 KMS 정책은 민성님 SAME 확인 결과를 참조한다.
- 상세: [12/15 일일 업무 기록](../일일_업무_기록/2026-12-15.md). 초안 JSON은 보존하고 실제 값 대입본은 공개하지 않는다.

## 12/21 KEY-08·09 적용·회수 결과

| 정책 | 대상 | 부여·최종 수정·회수 (KST) | 결과 |
|---|---|---|---|
| Haven-Key-Recovery-Temporary (관리형) | minsung | 10:44:44 연결 / 11:08:07 v4 기본값 적용 / 11:26:36 연결 해제 | KEY-08·09 PASS, 시험용 키 삭제 후 같은 S3 객체 버전 조회 403 |
| Haven-Minsung-CloudShell-Temporary (인라인) | minsung | 12/14 부여 / 12/21 11:34:01 삭제 | IAM 사용자 권한 화면에서 제거 확인 |

- CloudTrail 최종 v4 정책 문서와 마스킹 보관 JSON의 구조·권한·조건 대조 완료. 실제 계정 번호·버킷 이름·KMS ARN·객체 버전 ID는 자리표시자로 대체. 12/21 정책 수정 이벤트 3건 및 대상 사용자·회수 정책 대조는 [일일 업무 기록](../일일_업무_기록/2026-12-21.md) 참조.
- `ssm:Overwrite` 조건에 `StringEquals` 적용. S3 객체 버전 ID 및 KMS 암호화 컨텍스트 ARN 중복 오류 수정 후 복구 성공. 기존 KMS 키 정책 변경 없이 시험 완료. 위 12/15 초안은 당시 설계 기록으로 보존하고 오늘 정책은 별도 JSON으로 참조한다.
- CloudTrail 이벤트의 전체 오류 필드는 별도 확인하지 않았으며 실제 권한 제거 화면과 회수 후 403 결과로 회수 상태를 확인하였다.
