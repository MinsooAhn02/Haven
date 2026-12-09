# 심화 프로젝트 권한 정책 JSON

심화 프로젝트에서 사용하는 KMS 키 정책 및 IAM 권한 정책의 기록 폴더.

- 생성 전 정책 초안과 실제 적용된 정책을 구분하여 기록한다.
- 기존 IAM 정책 변경 전·후 기록은 날짜와 적용 상태를 표시한다.
- 계정 번호는 `${ACCOUNT_ID}`, 개인 IAM 사용자 이름은 `${ADMIN_USER}`로 가리고 키 원문 및 비밀번호는 기록하지 않는다.

## 정책 적용 현황

| 파일명 | 적용 상태 |
|---|---|
| Haven-Encryption-Key-Admin.json | 12/08 적용 완료 (개인 IAM 사용자), 12/09 `ssm:PutParameter` 추가 적용 |
| KMS_운영용_키_기본정책_초안.json | 미적용 (기본 정책 참고용 보존, 실제 생성에는 수정 정책 사용) |
| KMS_운영용_키_수정정책_초안.json | 미적용 (12/11 CloudShell `create-key --policy`로 초기 정책 적용 예정, 개인 IAM 사용자 관리 권한 3개 추가, 서울 리전 및 MFA 조건 유지) |
| IAM_Web_키접근_허용정책_초안.json | 미적용 (Web 서버 IAM 역할, KMS 키 ID 확정 후 적용) |
| IAM_관리자_KMS_추가권한_초안.json | 미적용 (`kms:Encrypt`만 유지, 12/11 운영용 KMS 키 생성 후 추가 예정. 관리 권한 3개는 초기 KMS 키 정책에서 직접 허용하므로 중복 문장 제거 완료) |
| IAM_KEY01_시험용_임시권한_초안.json | 미적용 (개인 IAM 사용자, `/haven/test-key-access` 1개, 12/14~18 KEY-01 시험 직전 별도 정책으로 부여, 시험용 파라미터 삭제 및 시험 종료 후 회수 예정) |
| IAM_DB_키접근_거부정책_초안.json | 미적용 (DB 서버 IAM 역할 `haven-ec2-ssm-role`, 12/11 KMS 키 ID 확정 후 적용 예정) |

## 12/09 KMS 키 생성 방식 확정

- [PR #353 이민성님 검토 의견](https://github.com/MinsooAhn02/Haven/pull/353#issuecomment-7537693957)에 따라 수정 정책을 초기 키 정책으로 사용한다. 개인 IAM 사용자에게 해당 키의 `kms:PutKeyPolicy`, `kms:DescribeKey`, `kms:GetKeyPolicy`를 직접 허용한다.
- 관리자 IAM 추가 권한 초안의 중복 관리 문장을 제거하여 정책 수정·조회 권한 3개는 KMS 키 정책에서 직접 허용하고, IAM 추가 권한 초안에는 `kms:Encrypt`만 유지한다.
- 서울 리전과 MFA 조건을 유지한다. 실제 CloudShell 인증 상태에서 해당 조건이 충족되고 AWS 정책 안전성 검사를 통과하는지는 키 생성 시 확인한다. AWS 공식 문서에 따르면 초기 키 정책을 통해 생성자의 후속 정책 수정 권한을 확보할 수 있다. 안전성 검사는 임의로 우회하지 않는다. ([AWS CreateKey 공식 문서](https://docs.aws.amazon.com/kms/latest/APIReference/API_CreateKey.html))
