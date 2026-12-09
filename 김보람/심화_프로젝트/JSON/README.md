# 심화 프로젝트 권한 정책 JSON

심화 프로젝트에서 사용하는 KMS 키 정책 및 IAM 권한 정책의 기록 폴더.

- 생성 전 정책 초안과 실제 적용된 정책을 구분하여 기록한다.
- 기존 IAM 정책 변경 전·후 기록은 날짜와 적용 상태를 표시한다.
- 계정 번호는 `${ACCOUNT_ID}`로 가리고 키 원문 및 비밀번호는 기록하지 않는다.

## 정책 적용 현황

| 파일명 | 적용 상태 |
|---|---|
| Haven-Encryption-Key-Admin.json | 12/08 적용 완료 (개인 IAM 사용자), 12/09 `ssm:PutParameter` 추가 적용 |
| KMS_운영용_키_기본정책_초안.json | 미적용 |
| KMS_운영용_키_수정정책_초안.json | 미적용 |
| IAM_Web_키접근_허용정책_초안.json | 미적용 (Web 서버 IAM 역할, KMS 키 ID 확정 후 적용) |
| IAM_관리자_KMS_추가권한_초안.json | 미적용 (`kms:Encrypt`: 12/11 운영용 KMS 키 생성 후 추가 예정, `kms:PutKeyPolicy`: 검토용 초안, 키 생성 전 권한 부여 방식 확인 후 결정, `kms:DescribeKey`·`kms:GetKeyPolicy`: 키 생성 후 결과 확인용으로 추가 예정) |
| IAM_KEY01_시험용_임시권한_초안.json | 미적용 (개인 IAM 사용자, `/haven/test-key-access` 1개, 12/14~18 KEY-01 시험 직전 별도 정책으로 부여, 시험용 파라미터 삭제 및 시험 종료 후 회수 예정) |
| IAM_DB_키접근_거부정책_초안.json | 미적용 (DB 서버 IAM 역할 `haven-ec2-ssm-role`, 12/11 KMS 키 ID 확정 후 적용 예정) |
