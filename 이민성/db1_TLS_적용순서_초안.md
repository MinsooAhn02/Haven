# db-1 TLS 적용·되돌리기 순서 (초안)

- 작성: 이민성 / 상태: 초안 (12/07)
- 관련 결정: A-D5 (PKI), A-D6 (DB 연결)
- 관련 시험: TLS-01, TLS-02, TLS-03, TLS-07, TLS-08
- 12/07 리뷰 반영: 신요찬(적용 순서, TLS 코드 병합 시점, 되돌리기, web-1 확인 방법, 새 deploy.sh 선배포, TLS PR migration 없음), 권혁민(유효기간 확인, CA 지문·CSR 공개키 해시 대조, serverAuth·CA:FALSE 확인)
- 명령은 아직 서버에서 실행하지 않았다. 12/09~10에 실행한 뒤 결과로 고친다.
- 0장 값은 12/07 오후 신요찬 님과 정했다.
- 실제 IP, 인스턴스 ID, 인증서 일련번호는 이 문서와 기록에 적지 않는다. 명령의 `<...>`는 자리표시다.

## 0. 정한 값

| 항목 | 값 | 정한 사람 |
|---|---|---|
| db-1 서버 인증서·키 위치 | `/etc/postgresql/tls/server.crt`, `/etc/postgresql/tls/server.key` (postgres:postgres, 600) | 이민성 + 신요찬 |
| db-1 루트 CA 위치 | `/etc/postgresql/tls/haven-ca.crt` (3주차 `ssl_ca_file`용) | 이민성 + 신요찬 |
| web-1 루트 CA 위치 | `/etc/haven/tls/haven-ca.crt` (644) | 이민성 + 신요찬 |
| 앱 환경값 | `DB_HOST=db.haven.internal`, `DB_SSLMODE=verify-full`, `DB_SSLROOTCERT=/etc/haven/tls/haven-ca.crt` | 신요찬 |
| 3주차 클라이언트 인증서·키 | `/etc/haven/tls/web1-client.crt`, `/etc/haven/tls/web1-client.key` (키는 앱 실행 사용자 haven 소유, 600), 앱 환경값 `DB_SSLCERT`, `DB_SSLKEY` | 이민성 + 신요찬 |
| DB 이름 | `haven` | 기존 설정 (`deploy.sh`) |

## 1. 준비 (12/08~09)

1. **db-1에 postgres 전용 폴더를 만들고, 그 안에서 postgres 사용자로 키와 CSR 만들기**
   (키가 홈 폴더에 생기거나, 권한을 바꾸기 전 잠깐이라도 남이 읽을 수 있게 생기지 않도록)
   ```
   sudo install -d -o postgres -g postgres -m 700 /etc/postgresql/tls
   sudo -u postgres sh -c 'cd /etc/postgresql/tls && umask 077 && \
     openssl req -new -newkey rsa:2048 -nodes \
       -keyout server.key -out server.csr \
       -subj "/CN=db.haven.internal" \
       -addext "subjectAltName=DNS:db.haven.internal"'
   ```
   - `-nodes`: 키에 암호를 걸지 않는다. 암호가 있으면 reload로 인증서를 바꿀 수 없다.
   - 키는 서버 밖으로 내보내지 않는다. 다른 위치에 사본을 만들지 않는다.
2. **키 권한 확인**
   ```
   sudo ls -l /etc/postgresql/tls
   ```
   기대: `server.key`가 `-rw-------`, 소유자 postgres.
3. **CSR만 권혁민 님께 전달** (CSR은 공개 정보라 전달해도 된다. 키는 보내지 않는다)
   ```
   sudo cat /etc/postgresql/tls/server.csr
   sudo openssl req -in /etc/postgresql/tls/server.csr -noout -pubkey | sha256sum
   ```
   - CSR과 함께 공개키 해시(두 번째 명령 결과)를 보낸다. 권혁민 님이 서명 전에 받은 CSR이 깨지거나 바뀌지 않았는지 대조한다.
   - 서명할 때 SAN `DNS:db.haven.internal`이 인증서에 들어가는지 확인 요청.
     (CSR에 SAN이 있어도 서명 설정에 따라 빠질 수 있다.)
4. **받은 인증서 점검** (적용 전, 하나라도 틀리면 적용하지 않는다)
   - 먼저 서버 시각을 확인한다(db-1, web-1 모두). 시각이 틀리면 정상 인증서도 만료·아직 유효하지 않음으로 판정된다(명세 6.1). `timedatectl`에서 `System clock synchronized: yes`가 아니면 적용하지 않고 원인부터 확인한다.
   - 받은 `server.crt`와 `haven-ca.crt`(공개 파일)를 postgres 소유, 644로 둔다. (폴더가 postgres 전용이라 `cd`로 들어갈 수 없으므로 전체 경로를 쓴다.)
   ```
   sudo install -o postgres -g postgres -m 644 server.crt haven-ca.crt /etc/postgresql/tls/
   sudo openssl x509 -in /etc/postgresql/tls/haven-ca.crt -noout -fingerprint -sha256
   sudo openssl x509 -in /etc/postgresql/tls/server.crt -noout -subject -dates -ext subjectAltName,basicConstraints,extendedKeyUsage
   sudo openssl verify -CAfile /etc/postgresql/tls/haven-ca.crt /etc/postgresql/tls/server.crt
   ```
   - **CA 지문을 먼저 대조한다.** 권혁민 님이 따로 보내 준 SHA-256 지문과 첫 번째 명령 결과가 같아야 한다. CA 파일이 바뀌면 `verify`는 가짜 인증서도 `OK`로 내므로, 지문이 다르면 아래 확인을 하지 않고 멈춘다.
   - 이름(CN)과 SAN이 `db.haven.internal`인지
   - `CA:FALSE`이고 용도(extendedKeyUsage)에 `TLS Web Server Authentication`(serverAuth)이 있는지 (권혁민 님이 서명 때 넣는다)
   - 발급일(notBefore)과 만료일(notAfter)이 90일 차이인지
   - `verify` 결과가 `OK`인지
   - 인증서와 키가 짝인지 (두 값이 같아야 한다)
     ```
     sudo openssl x509 -in /etc/postgresql/tls/server.crt -noout -pubkey | sha256sum
     sudo openssl pkey -in /etc/postgresql/tls/server.key -pubout | sha256sum
     ```
5. **현재 설정 백업** (서버 안에 보관, Git에 올리지 않는다)
   - `ALTER SYSTEM`으로 바꾼 값은 `postgresql.conf`가 아니라 데이터 폴더의 `postgresql.auto.conf`에 저장되므로 세 파일을 모두 백업한다.
   ```
   sudo cp -p /etc/postgresql/16/main/postgresql.conf /etc/postgresql/16/main/postgresql.conf.bak-<날짜>
   sudo cp -p /etc/postgresql/16/main/pg_hba.conf /etc/postgresql/16/main/pg_hba.conf.bak-<날짜>
   sudo cp -p /var/lib/postgresql/16/main/postgresql.auto.conf /var/lib/postgresql/16/main/postgresql.auto.conf.bak-<날짜>
   ```

## 2. 적용 (12/10, db-setup.sh·web-setup.sh·deploy.sh로)

손으로 설정 파일을 고치지 않고 스크립트로 적용한다.
**아래 세 단계를 차례로 하고, 각 단계 확인이 통과해야 다음으로 넘어간다.**

순서를 지키는 이유:
- 신요찬 님 TLS 코드와 `verify-full` 환경값을 서버 SSL보다 먼저 배포하면, 앱이 DB 접속 검증에 실패한다. `deploy.sh`는 migrate 단계에서 멈추고 전환하지 않는다(nothing switched). 단, `haven.env`는 migrate 전에 이미 새 값으로 바뀐다.
- TLS 코드만 들어가고 환경값이 없으면 앱이 시작을 거부한다(TLS-08). 그래서 TLS 코드 PR은 2-2 바로 직전에 main에 병합한다. 먼저 병합되면 2-2 전까지 모든 배포가 migrate에서 멈춘다(사이트는 이전 release로 유지).
- pg_hba를 `hostssl`로 먼저 잠그면, 앱이 암호화 없이 접속하는 설정일 때 접속이 끊긴다.
- 그래서 **db-1 SSL 켜기 → TLS 코드·환경값 배포 → pg_hba 잠그기** 순서로 한다.

> **12/10 스크립트 수정 필요 (조장)** — 지금 스크립트로는 아래 단계를 그대로 할 수 없다.
> - `db-setup.sh`: pg_hba를 실행할 때마다 `host` 줄로 통째로 다시 쓴다. 2-1과 2-3을 나누려면 단계 선택 옵션이 필요하다(예: `HBA_SSL_ONLY=1`일 때만 web-1 줄을 `hostssl`로). SSL 설정(`ssl`, 인증서·키 경로, 최소 TLS 1.2)도 기존 `listen_addresses`처럼 `ALTER SYSTEM`으로 넣고 reload한다.
> - `site.conf`·hosts: `DB_HOST`를 이름으로 바꾸면 hosts에 넣을 IP가 남지 않는다. IP를 따로 두는 값(예: `DB_PRIVATE_IP`, 이름은 12/10 확정)을 만들고, 스크립트가 그 값으로 hosts를 넣는다. 중복 줄은 만들지 않고, IP가 바뀌면 고치고, IP 형식이 틀리면 멈추고, 넣은 뒤 `getent`로 확인한다.
> - `deploy.sh`: `haven.env`에 `DB_SSLMODE`, `DB_SSLROOTCERT` 두 줄을 쓴다.

### 2-1. db-1 SSL 켜기 (pg_hba는 아직 그대로)

6. 1장에서 서버 인증서·키·루트 CA가 `/etc/postgresql/tls/`에 있는지 확인한다. 키는 postgres 소유, 600.
7. SSL 설정 (`db-setup.sh`가 `ALTER SYSTEM`으로 넣는다. pg_hba는 `host` 그대로)
   - `ssl = on`
   - `ssl_cert_file = '/etc/postgresql/tls/server.crt'`
   - `ssl_key_file = '/etc/postgresql/tls/server.key'`
   - `ssl_min_protocol_version = 'TLSv1.2'`
8. **reload** (안 되면 재시작)
   ```
   sudo systemctl reload postgresql
   ```
   - SSL이 켜졌는지, PostgreSQL 로그에 오류가 없는지 본다.
     ```
     sudo -u postgres psql -c "SHOW ssl;"
     ```
     기대: `on`.
   - 이 단계에서는 `host` 줄이 남아 있어 기존 앱 접속이 그대로 된다. 앱 화면이 정상인지 확인한다.

### 2-2. web-1 TLS 코드·환경값 배포

9. web-1에 루트 CA를 `/etc/haven/tls/haven-ca.crt`(644)로 두고, 지문이 권혁민 님이 보내 준 값과 같은지 확인한다.
    ```
    openssl x509 -in /etc/haven/tls/haven-ca.crt -noout -fingerprint -sha256
    ```
10. web-1 hosts에 `db.haven.internal`을 스크립트로 넣고(손으로 고치지 않음, 2장 머리 "스크립트 수정 필요" 참고) 확인한다.
    ```
    getent hosts db.haven.internal
    ```
    기대: db-1 사설 IP 한 줄. 결과는 기록에 남기지 않는다.
11. `site.conf`의 `DB_HOST`를 `db.haven.internal`로 바꾼다. 손으로 고치지 않고 `web-setup.sh`를 다시 실행한다.
    - 실행 전에 지금 값을 확인한다: `sudo cat /etc/haven/site.conf` (IP가 들어 있으므로 기록·채팅에 붙이지 않는다).
    - 필수: `DB_HOST=db.haven.internal`, `ALLOWED_HOSTS`(빠뜨리면 멈춘다).
    - 기존 값 그대로: `CSRF_TRUSTED_ORIGINS`, `MAIL_FROM`(빠뜨리면 keep_or_die로 멈춘다).
    - `REPO_URL`, `APP_SUBDIR`를 기본값이 아닌 값으로 쓰고 있었다면 그것도 넘긴다. 안 넘기면 **멈추지 않고 기본값으로 덮어쓴다.**
    - `web-setup.sh`는 nginx·systemd 설정도 다시 쓴다. 끝난 뒤 앱 화면이 정상인지 확인한다.
    - 10번(hosts)이 먼저 되어 있어야 한다. 이름을 못 찾으면 다음 배포가 migrate에서 멈춘다.
12. **새 `deploy.sh`를 TLS 코드보다 먼저 web-1에 배포한다.**
    - 서버 배포는 `bash /srv/haven/current/안민수/server/deploy.sh <commit>`이라, **지금 배포된 release(current) 안의 `deploy.sh`**가 실행된다. main에 병합만 하고 web-1에 배포하지 않으면 옛 `deploy.sh`가 돈다.
    - 옛 `deploy.sh`로 TLS 코드를 배포하면 `haven.env`에 두 줄이 없어 TLS 코드가 시작을 거부하고 migrate에서 멈춘다. current가 그대로라 같은 commit으로 다시 실행해도 같은 실패가 난다.
    - 순서:
      1. 12/10 스크립트 PR(`haven.env`에 `DB_SSLMODE=verify-full`, `DB_SSLROOTCERT=/etc/haven/tls/haven-ca.crt` 두 줄)을 TLS 코드 PR보다 **먼저** main에 병합한다. 환경값 이름은 신요찬 님 코드 PR(앱계약 1.2)의 이름과 같아야 한다.
      2. 그 commit으로 평소처럼 **두 번** 배포한다. 첫 실행(옛 `deploy.sh`)이 새 release로 전환하고, 두 번째 실행부터 새 `deploy.sh`가 돈다.
         ```
         sudo bash /srv/haven/current/안민수/server/deploy.sh <스크립트 PR 병합 commit SHA>
         sudo bash /srv/haven/current/안민수/server/deploy.sh <스크립트 PR 병합 commit SHA>
         ```
      3. current의 `deploy.sh`가 새 버전인지, `haven.env`에 두 줄이 들어갔는지 확인한다 (값만 보고 비밀값 줄은 출력하지 않는다).
         ```
         sudo grep -c 'DB_SSL' /srv/haven/current/안민수/server/deploy.sh
         sudo grep -E '^DB_SSL(MODE|ROOTCERT)=' /etc/haven/haven.env
         ```
    - 이때 앱은 아직 TLS 전 코드라 `DB_SSL*` 두 줄을 무시하고, 2-3 전이라 평문 규칙도 남아 있어 지금처럼 동작한다.
    - 새 `deploy.sh`가 CA 파일이 있는지 검사한다면 9번(CA 배치)을 이 전에 끝내 둔다.
13. 신요찬 님 TLS 코드 PR을 main에 병합하고, 병합된 commit으로 배포한다. 12번을 마쳤으므로 첫 실행부터 두 줄이 들어간다.
    ```
    sudo bash /srv/haven/current/안민수/server/deploy.sh <TLS 코드 PR 병합 commit SHA>
    ```
    - 이미 옛 `deploy.sh`로 한 번 실패했다면, 그 release 폴더가 풀려 있으므로 새 `deploy.sh`를 직접 실행한다.
      ```
      sudo bash /srv/haven/releases/<TLS commit>/안민수/server/deploy.sh <TLS commit>
      ```
14. **TLS-01**: 앱 설정 그대로 암호화 접속이 되는지 확인한다. web-1에는 psql이 없으므로 앱 가상환경으로 확인한다. `haven.env`가 root:haven 640이라 `sudo -i`로 root가 된 뒤 실행한다. 앱 폴더는 `site.conf`의 `APP_SUBDIR`과 같아야 한다.
    ```
    cd /srv/haven/current/신요찬/app && set -a && source /etc/haven/haven.env && set +a && \
    runuser -u haven -- /srv/haven/venv/bin/python manage.py shell -c "from django.db import connection as c; cur=c.cursor(); cur.execute('SELECT ssl, version FROM pg_stat_ssl WHERE pid = pg_backend_pid()'); print(cur.fetchone())"
    ```
    기대: `(True, 'TLSv1.3')` 또는 `(True, 'TLSv1.2')`.
15. 앱 화면에서 로그인과 글 조회가 되는지 확인한다.

### 2-3. pg_hba 잠그기 (db-setup.sh)

16. pg_hba.conf
    - web-1 IP의 haven_app, haven_owner 줄을 `hostssl`로 바꾼다.
    - web-1의 haven_app, haven_owner `host` 줄은 남기지 않는다 (TLS-03).
    - 맨 아래 `host all all 0.0.0.0/0 reject`, `host all all ::/0 reject` 두 줄은 `host` 그대로 둔다 (암호화 여부와 상관없이 나머지를 거부하는 줄).
    - `local postgres peer`는 그대로 둔다.
    - 3주차에 `clientcert=verify-full`을 추가한다 (이번 단계에서는 넣지 않는다).
17. **reload** (안 되면 재시작) 뒤 앱 화면이 계속 정상인지 확인한다.

## 3. 확인

아래 명령은 14번과 같은 방식(`sudo -i` 뒤, 앱 폴더에서 `haven.env`를 읽고 haven 사용자로 실행)으로 돌린다.
**오류 내용 전체를 출력하지 않는다.** psycopg 오류 문장에는 db-1·web-1 IP가 들어가므로, 결과는 PASS/FAIL만 출력한다.

18. **TLS-03**: 암호화 없이 접속하면 거부되는지
    ```
    runuser -u haven -- /srv/haven/venv/bin/python manage.py shell -c "
    import psycopg
    from django.db import connection as c
    p = c.get_connection_params(); p['sslmode'] = 'disable'
    try:
        psycopg.connect(**p).close(); print('FAIL: 평문 접속됨')
    except psycopg.OperationalError as e:
        print('PASS' if 'no encryption' in str(e) else 'CHECK: 다른 이유로 실패')
    "
    ```
    기대: `PASS`. 평문 접속은 pg_hba 맨 아래 `host ... reject` 줄에 걸려 `pg_hba.conf rejects connection ... no encryption`으로 거부된다(오류 문장은 출력하지 않고 `no encryption` 포함 여부로만 판정).
19. **이름 확인**: IP로 `verify-full` 접속하면 이름 불일치로 실패하는지 (SAN이 이름만 갖고 있으므로). IP는 명령에 적지 않고 hosts에서 읽는다.
    ```
    runuser -u haven -- /srv/haven/venv/bin/python manage.py shell -c "
    import psycopg, socket
    from django.db import connection as c
    p = c.get_connection_params(); p['host'] = socket.gethostbyname('db.haven.internal')
    try:
        psycopg.connect(**p).close(); print('FAIL: 이름 검증 없이 접속됨')
    except psycopg.OperationalError as e:
        print('PASS' if 'does not match' in str(e) else 'CHECK: 다른 이유로 실패')
    "
    ```
    기대: `PASS`.
20. **TLS-02 미신뢰 CA**: 다른 CA 파일로 검증하면 실패하는지 (서비스 영향 없음). 권혁민 님이 실패 시험용으로 만든 다른 CA의 공개 인증서를 web-1의 임시 위치에 둔다.
    ```
    runuser -u haven -- /srv/haven/venv/bin/python manage.py shell -c "
    import psycopg
    from django.db import connection as c
    p = c.get_connection_params(); p['sslrootcert'] = '<다른 CA 공개 인증서 임시 경로>'
    try:
        psycopg.connect(**p).close(); print('FAIL: 미신뢰 CA로 접속됨')
    except psycopg.OperationalError as e:
        print('PASS' if 'certificate verify failed' in str(e) else 'CHECK: 다른 이유로 실패')
    "
    ```
    기대: `PASS`. 끝나면 임시 CA 파일을 지운다.
21. **TLS-02 만료**: db-1 서버 인증서를 권혁민 님이 발급한 **만료된 시험용 인증서**(같은 SAN)로 잠깐 바꿔 실패하는지 본다. 서비스가 잠깐 끊기므로 공지한 시각에 하고 바로 되돌린다(TLS-07과 같은 방식).
    1. 지금 인증서·키를 서버 안에 보관 → 만료 인증서로 교체 → reload
    2. web-1에서 19번과 같은 방식으로 접속 시도. 판정 문구는 `certificate has expired`
    3. 보관한 인증서·키 복구 → reload → 14번 TLS-01 확인
    - 만료 인증서는 운영 설정에 남기지 않는다(A-D5 "실패 시험용은 따로 발급").
22. 14번 TLS-01을 한 번 더 확인하고 앱 화면에서 로그인과 글 조회가 되는지 본다.
23. 운영기록에 남긴다. IP, 인증서 일련번호, 호스트 이름은 가린다.

## 4. 되돌리기 (TLS-07)

문제가 난 단계만 되돌린다. **여러 단계를 되돌릴 때는 거꾸로(2-3 → 2-2 → 2-1) 한다.** 2-2가 끝난 뒤 2-1(SSL)만 끄면 앱이 `verify-full`이라 바로 끊긴다.

- **2-3에서 문제**: 5번 백업으로 pg_hba.conf 복구 → reload → 앱 접속 확인.
- **2-1에서 문제**: 5번 백업으로 `postgresql.auto.conf`(와 postgresql.conf) 복구, 또는 `ALTER SYSTEM RESET`으로 SSL 값 되돌리기 → reload(안 되면 재시작) → 앱 접속 확인.
- **2-2에서 문제**: 환경값만 예전으로 돌리면 TLS 코드가 시작을 거부한다(TLS-08). **코드와 환경값을 함께** 되돌린다.
  - TLS 코드가 들어가기 전 commit으로 `deploy.sh`를 다시 실행한다. `haven.env`도 이때 다시 쓰인다.
  - `deploy.sh`는 DB migration을 되돌리지 않는다. TLS 코드 PR에는 migration이 없다(신요찬 님 12/07 확인: `config/db_tls.py`, `config/settings.py`, 시험 파일만 변경). 되돌릴 commit과 TLS 병합 commit 사이에 migration이 있는 PR이 끼지 않아야 한다. 보호 메모 코드 PR(migration 0003)은 12/10 전에 병합하지 않는다.
  - `deploy.sh` 자동 되돌리기(health check 실패 시)는 release만 되돌리고 `haven.env`는 새 값으로 남는다. 자동 되돌리기가 일어났으면 이전 commit으로 `deploy.sh`를 한 번 더 실행해 둘을 맞춘다.
  - hosts나 이름 문제라면 `web-setup.sh`를 이전 `DB_HOST`로 다시 실행한다. 실제 IP는 문서에 적지 않는다.
- 마지막으로 원인과 되돌린 시각을 운영기록에 남긴다.

## 5. 예외 상황

| 상황 | 증상 | 대응 |
|---|---|---|
| 키 권한·소유자가 틀림 | 로그에 키 권한 오류, SSL이 켜지지 않음 | postgres 소유, 600으로 고치고 reload |
| 인증서와 키 짝이 안 맞음 | 로그에 키 불일치 오류 | 4번 짝 확인부터 다시. 키를 새로 만들었다면 CSR도 다시 보낸다 |
| SAN이 다르거나 없음 | 이름 불일치로 접속 실패 | 권혁민 님께 재서명 요청 |
| web-1에 `db.haven.internal`이 없음 | 이름을 찾지 못해 migrate에서 멈춤 | `getent hosts db.haven.internal`로 확인, hosts 항목 점검 |
| web-1 루트 CA 파일이 다름 | 인증서 검증 실패 | web-1 CA 파일이 권혁민 님 루트 CA인지 확인 |
| CA 지문이 권혁민 님 값과 다름 | 가짜 CA일 수 있음 (`verify`는 OK로 나올 수 있다) | 적용하지 않고 멈춘다. 권혁민 님께 CA 파일을 다시 받는다 |
| CSR 공개키 해시가 권혁민 님 쪽 값과 다름 | 전달 중 CSR이 깨지거나 바뀜 | CSR을 다시 보낸다. 키는 다시 만들지 않는다 |
| 인증서 만료 | 검증 실패 | 새 인증서 받아 교체 후 reload |
| reload 중 인증서 파일 오류 | 새 SSL 설정이 들어가지 않음 | PostgreSQL은 reload 오류 시 예전 SSL 설정을 유지한다. 로그 확인 뒤 고쳐서 다시 reload |
| 재시작 때 인증서 오류 | DB가 켜지지 않음 | 4장 되돌리기를 바로 진행 |
| TLS 코드가 2-2보다 먼저 main에 병합됨 | 모든 배포가 migrate에서 멈춤 (사이트는 이전 release 유지) | 2-2를 바로 진행하거나, 병합을 되돌리는 PR을 올린다 |
| 서버 SSL 전에 TLS 코드·환경값 배포 | 접속 검증 실패, migrate에서 멈춤 (nothing switched) | 2-1부터 다시. `haven.env`는 이미 새 값이므로 이전 commit으로 `deploy.sh`를 다시 실행해 맞춘다 |
| 환경값이 없거나 `verify-full`이 아님 | 앱이 시작을 거부 (TLS-08) | current의 `deploy.sh`가 새 버전인지 먼저 확인(12번). 옛 버전이면 같은 commit으로 다시 배포해도 풀리지 않으므로 12번 순서대로 하거나, 풀려 있는 release의 새 `deploy.sh`를 직접 실행한다 |
| 옛 `deploy.sh`로 TLS 코드 배포 | migrate에서 멈춤. 같은 commit으로 다시 실행해도 같은 실패 | 13번의 release 폴더 안 `deploy.sh` 직접 실행, 또는 12번부터 다시 |
| `web-setup.sh` 재실행 때 기존 값 누락 | keep_or_die로 멈춤 (아무것도 안 바뀜) | 기존 `CSRF_TRUSTED_ORIGINS`, `MAIL_FROM`을 같이 넘겨 다시 실행 |
| `web-setup.sh` 재실행 때 `REPO_URL`·`APP_SUBDIR` 누락 | 멈추지 않고 기본값으로 덮어씀 | 11번에서 지금 `site.conf` 값을 확인하고 그대로 넘긴다 |
| SSL 설정 백업 누락 (`postgresql.auto.conf`) | 2-1을 되돌릴 수 없음 | 5번에서 세 파일 백업. 없으면 `ALTER SYSTEM RESET`으로 되돌린다 |
| pg_hba의 `reject` 줄까지 `hostssl`로 바꿈 | 평문 접속이 `reject` 대신 다른 규칙으로 흘러갈 수 있음 | `reject` 두 줄은 `host` 그대로 |
| 확인 명령이 오류 내용을 그대로 출력 | IP가 기록에 남음 | PASS/FAIL만 출력하는 3장 명령을 쓴다. 남았으면 가린 뒤 기록 |

## 6. 지키는 것

- 서버 키, CA 개인키는 서버·혁민 님 PC 밖으로, Git과 메신저로 보내지 않는다.
- 보안 그룹 22번 포트는 열지 않는다. 접속은 기존 방식(SSM)으로 한다.
- 서버는 평일 09~21시에만 켠다. 시간 밖 작업은 조장(이민성) 허락 뒤 `ALLOW_OFFHOURS=1 bash morning.sh`, 끝나면 `night.sh`.
- 실제로 돌려 본 것만 완료로 적는다.
