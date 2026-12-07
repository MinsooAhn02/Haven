# db-1 TLS 적용·되돌리기 순서 (초안)

- 작성: 이민성 / 상태: 초안 (12/07)
- 관련 결정: A-D5 (PKI), A-D6 (DB 연결)
- 관련 시험: TLS-01, TLS-03, TLS-07, TLS-08
- 0장 값은 12/07 오후 신요찬 님과 정했다.
- 실제 IP, 인스턴스 ID, 인증서 일련번호는 이 문서와 기록에 적지 않는다. 명령의 `<...>`는 자리표시다.

## 0. 정해야 할 값

| 항목 | 값 | 정한 사람 |
|---|---|---|
| db-1 서버 인증서·키 위치 | `/etc/postgresql/tls/server.crt`, `/etc/postgresql/tls/server.key` (postgres:postgres, 600) | 이민성 + 신요찬 |
| db-1 루트 CA 위치 | `/etc/postgresql/tls/haven-ca.crt` (3주차 `ssl_ca_file`용) | 이민성 + 신요찬 |
| web-1 루트 CA 위치 | `/etc/haven/tls/haven-ca.crt` (644) | 이민성 + 신요찬 |
| 앱 환경값 | `DB_HOST=db.haven.internal`, `DB_SSLMODE=verify-full`, `DB_SSLROOTCERT=/etc/haven/tls/haven-ca.crt` | 신요찬 |
| 3주차 클라이언트 인증서·키 | `/etc/haven/tls/web1-client.crt`, `/etc/haven/tls/web1-client.key` (키는 앱 실행 사용자 haven 소유, 600), 앱 환경값 `DB_SSLCERT`, `DB_SSLKEY` | 이민성 + 신요찬 |
| DB 이름 | `<DB이름>` | 기존 설정 확인 |

## 1. 준비 (12/08~09)

1. **db-1에서 서버 키와 CSR 만들기** (키는 서버 밖으로 내보내지 않는다)
   ```
   openssl req -new -newkey rsa:2048 -nodes \
     -keyout server.key -out server.csr \
     -subj "/CN=db.haven.internal" \
     -addext "subjectAltName=DNS:db.haven.internal"
   ```
   - `-nodes`: 키에 암호를 걸지 않는다. 암호가 있으면 reload로 인증서를 바꿀 수 없다.
2. **키 권한 맞추기**
   ```
   sudo chown postgres:postgres server.key
   sudo chmod 600 server.key
   ```
3. **CSR만 권혁민 님께 전달**
   - 서명할 때 SAN `DNS:db.haven.internal`이 인증서에 들어가는지 확인 요청.
     (CSR에 SAN이 있어도 서명 설정에 따라 빠질 수 있다.)
4. **받은 인증서 점검** (적용 전, 하나라도 틀리면 적용하지 않는다)
   ```
   openssl x509 -in server.crt -noout -subject -enddate -ext subjectAltName
   openssl verify -CAfile haven-ca.crt server.crt
   ```
   - 이름(CN)과 SAN이 `db.haven.internal`인지
   - 만료일이 발급일로부터 90일인지
   - `verify` 결과가 `OK`인지
   - 인증서와 키가 짝인지 (두 값이 같아야 한다)
     ```
     openssl x509 -in server.crt -noout -pubkey | sha256sum
     sudo openssl pkey -in server.key -pubout | sha256sum
     ```
5. **현재 설정 백업** (서버 안에 보관, Git에 올리지 않는다)
   ```
   sudo cp -p <postgresql.conf 경로> <postgresql.conf 경로>.bak-<날짜>
   sudo cp -p <pg_hba.conf 경로> <pg_hba.conf 경로>.bak-<날짜>
   ```

## 2. 적용 (12/10, db-setup.sh·deploy.sh로)

손으로 설정 파일을 고치지 않고 스크립트에 반영해서 적용한다.
**순서가 중요하다. 아래 세 단계를 차례로 하고, 각 단계 확인이 통과해야 다음으로 넘어간다.**

- 앱 환경값(`verify-full`)을 서버 SSL보다 먼저 배포하면: 서버가 아직 TLS를 안 받으므로 앱이 시작을 거부한다(TLS-08).
- pg_hba를 `hostssl`로 앱 환경값보다 먼저 바꾸면: 앱이 암호화 없이 접속하는 설정일 때 접속이 끊긴다.
- 그래서 **서버 SSL 켜기 → 앱 환경값 배포 → pg_hba 잠그기** 순서로 한다.

### 2-1. db-1 SSL 켜기 (pg_hba는 아직 그대로)

6. 서버 인증서·키·루트 CA를 `/etc/postgresql/tls/`에 둔다. 키는 postgres 소유, 600.
7. postgresql.conf 설정
   - `ssl = on`
   - `ssl_cert_file = '/etc/postgresql/tls/server.crt'`
   - `ssl_key_file = '/etc/postgresql/tls/server.key'`
   - `ssl_min_protocol_version = 'TLSv1.2'`
8. **reload** (안 되면 재시작)
   ```
   sudo systemctl reload postgresql
   ```
   - `SHOW ssl;` 결과가 `on`인지, PostgreSQL 로그에 오류가 없는지 본다.
   - 이 단계에서는 `host` 줄이 남아 있어 기존 앱 접속이 그대로 된다. 앱 화면이 정상인지 확인한다.

### 2-2. web-1 앱 환경값 배포 (deploy.sh)

9. web-1에 루트 CA를 `/etc/haven/tls/haven-ca.crt`(644)로 둔다.
10. web-1 hosts에 `db.haven.internal`이 있는지 `getent hosts db.haven.internal`로 확인한다.
11. 앱 환경값을 배포하고 앱을 다시 시작한다.
    - `DB_HOST=db.haven.internal`, `DB_SSLMODE=verify-full`, `DB_SSLROOTCERT=/etc/haven/tls/haven-ca.crt`
    - 환경값 이름은 신요찬 님 코드 PR(앱계약)에 들어간 이름과 같은지 먼저 확인한다.
12. **TLS-01**: web-1에서 `verify-full`로 접속되고 암호화되는지
    ```
    psql "host=db.haven.internal dbname=<DB이름> user=haven_app sslmode=verify-full sslrootcert=/etc/haven/tls/haven-ca.crt" \
      -c "SELECT ssl, version FROM pg_stat_ssl WHERE pid = pg_backend_pid();"
    ```
    기대: `ssl = t`, `version`이 TLSv1.2 이상.
13. 앱 화면에서 로그인과 글 조회가 되는지 확인한다.

### 2-3. pg_hba 잠그기 (db-setup.sh)

14. pg_hba.conf
    - web-1 IP의 haven_app, haven_owner 줄을 `hostssl`로 바꾼다.
    - 같은 대상의 `host` 줄은 남기지 않는다 (TLS-03).
    - `local postgres peer`는 그대로 둔다.
    - 3주차에 `clientcert=verify-full`을 추가한다 (이번 단계에서는 넣지 않는다).
15. **reload** (안 되면 재시작) 뒤 앱 화면이 계속 정상인지 확인한다.

## 3. 확인

16. **TLS-03**: 암호화 없이 접속하면 거부되는지
    ```
    psql "host=db.haven.internal dbname=<DB이름> user=haven_app sslmode=disable"
    ```
    기대: `no pg_hba.conf entry ... no encryption` 거부.
17. **이름 확인**: IP로 `verify-full` 접속하면 이름 불일치로 실패하는지 (SAN이 이름만 갖고 있으므로)
18. TLS-01을 한 번 더 확인하고 앱 화면에서 로그인과 글 조회가 되는지 본다.
19. 운영기록에 남긴다. IP, 인증서 일련번호, 호스트 이름은 가린다.

## 4. 되돌리기 (TLS-07)

- 문제가 난 단계만 되돌린다. 2-3에서 문제가 나면 pg_hba만, 2-2에서 문제가 나면 앱 환경값만 이전 값으로 돌린다.

1. 5번 백업으로 postgresql.conf, pg_hba.conf 복구 (앱 환경값은 이전 배포로)
2. reload (안 되면 재시작)
3. web-1에서 앱 접속 확인
4. 원인과 되돌린 시각을 운영기록에 남긴다

## 5. 예외 상황

| 상황 | 증상 | 대응 |
|---|---|---|
| 키 권한·소유자가 틀림 | 로그에 키 권한 오류, SSL이 켜지지 않음 | postgres 소유, 600으로 고치고 reload |
| 인증서와 키 짝이 안 맞음 | 로그에 키 불일치 오류 | 4번 짝 확인부터 다시. 키를 새로 만들었다면 CSR도 다시 보낸다 |
| SAN이 다르거나 없음 | web-1 접속 시 이름 불일치 오류 | 권혁민 님께 재서명 요청 |
| web-1에 `db.haven.internal`이 없음 | 이름을 찾지 못함 | `getent hosts db.haven.internal`로 확인, deploy.sh hosts 항목 점검 |
| web-1 루트 CA 파일이 다름 | 인증서 검증 실패 | web-1 CA 파일이 권혁민 님 루트 CA인지 확인 |
| 인증서 만료 | 검증 실패 | 새 인증서 받아 교체 후 reload |
| reload 중 인증서 파일 오류 | 새 SSL 설정이 들어가지 않음 | PostgreSQL은 reload 오류 시 예전 SSL 설정을 유지한다. 로그 확인 뒤 고쳐서 다시 reload |
| 재시작 때 인증서 오류 | DB가 켜지지 않음 | 4번 되돌리기 1~3을 바로 진행 |
| 앱이 `verify-full` 없이 접속 | 검증 없이 연결될 위험 | 앱 설정은 fail closed (TLS-08). 값이 없거나 틀리면 연결하지 않아야 한다 |

## 6. 지키는 것

- 서버 키, CA 개인키는 서버·혁민 님 PC 밖으로, Git과 메신저로 보내지 않는다.
- 보안 그룹 22번 포트는 열지 않는다. 접속은 기존 방식(SSM)으로 한다.
- 서버는 평일 09~21시에만 켠다. 시간 밖 작업은 조장(이민성) 허락 뒤 `ALLOW_OFFHOURS=1 bash morning.sh`, 끝나면 `night.sh`.
- 실제로 돌려 본 것만 완료로 적는다.
