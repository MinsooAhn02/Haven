# db-1 TLS 적용·되돌리기 순서 (초안)

- 작성: 이민성 / 상태: 초안 (12/07), 12/08 갱신(1장 실행 결과, 2장을 #327 스크립트 기준 새 순서로), 12/10 갱신(2장·3장 18~20번 실행 결과)
- 관련 결정: A-D5 (PKI), A-D6 (DB 연결)
- 관련 시험: TLS-01, TLS-02, TLS-03, TLS-07, TLS-08
- 12/07 리뷰 반영: 신요찬(적용 순서, TLS 코드 병합 시점, 되돌리기, web-1 확인 방법, 새 deploy.sh 선배포, TLS PR migration 없음), 권혁민(유효기간 확인, CA 지문·CSR 공개키 해시 대조, serverAuth·CA:FALSE 확인)
- 1장은 12/08 db-1에서 실행했다(결과는 1장 끝). 2장은 12/09~10, 3장 18~20번은 12/10에 실행했다(결과는 각 장 끝). 21번(만료 인증서)은 권혁민과 시각을 따로 정한다.
- 0장 값은 12/07 오후 신요찬 님과 정했다.
- 실제 IP, 인스턴스 ID, 인증서 일련번호는 이 문서와 기록에 적지 않는다. 명령의 `<...>`는 자리표시다.

## 0. 정한 값

| 항목 | 값 | 정한 사람 |
|---|---|---|
| db-1 서버 인증서·키 위치 | `/etc/postgresql/tls/server.crt`, `/etc/postgresql/tls/server.key` (postgres:postgres, 600) | 이민성 + 신요찬 |
| db-1 루트 CA 위치 | `/etc/postgresql/tls/haven-ca.crt` (3주차 `ssl_ca_file`용) | 이민성 + 신요찬 |
| web-1 루트 CA 위치 | `/etc/haven/tls/haven-ca.crt` (644) | 이민성 + 신요찬 |
| 앱 환경값 | `DB_HOST=db.haven.internal`, `DB_SSLMODE=verify-full`, `DB_SSLROOTCERT=/etc/haven/tls/haven-ca.crt` | 신요찬 |
| 3주차 클라이언트 인증서·키 | ~~`/etc/haven/tls/web1-client.crt`, `/etc/haven/tls/web1-client.key`~~ **[12/08 변경, A-D6 #330]** DB 사용자별 2쌍(CN = DB 사용자 이름) `/etc/haven/tls/haven_app.crt`·`haven_app.key`, `/etc/haven/tls/haven_owner.crt`·`haven_owner.key` (키는 앱 실행 사용자 haven 소유, 600), 앱 환경값 `DB_SSLCERT`, `DB_SSLKEY` | 이민성 + 신요찬 (12/08 권혁민 동의) |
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

**12/08 실행 결과 (db-1):** 1~5번을 실행했고 모두 기대대로였다.
- CA 지문이 권혁민 님이 따로 보낸 값과 같음, `verify` OK
- `CN`·SAN `db.haven.internal`, `CA:FALSE`, serverAuth, 유효기간 90일(12/08 ~ 2027-03-08)
- 인증서와 키 공개키 해시가 같음(CSR 때 보낸 값과도 같음)
- 권한: `server.key`·`server.csr` 600, `server.crt`·`haven-ca.crt` 644, 모두 postgres 소유
- 백업 3개 `.bak-20261208` 생성, `data_directory`는 `/var/lib/postgresql/16/main`
- `timedatectl` `System clock synchronized: yes`. `postgresql.auto.conf`에는 `listen_addresses`와 접속 로그 설정만 있고 SSL 값은 없음
- web-1 시각 확인은 2장 6번(12/09)

## 2. 적용 (12/09 사전 준비, 12/10 적용. db-setup.sh·web-setup.sh·deploy.sh로)

손으로 설정 파일을 고치지 않고 스크립트로 적용한다(#327, 12/08 병합).
**단계마다 확인이 통과해야 다음으로 넘어간다.** 스크립트는 입력·인증서·지문이 틀리면 아무것도 바꾸기 전에 멈춘다.

순서를 지키는 이유 (12/08 #327 기준으로 다시 정함. 12/07 순서는 결정표 A-D6 기록에 남아 있다):
- 서버 배포는 지금 배포된 release(current) 안의 `deploy.sh`로 돈다. 새 `deploy.sh`를 쓰려면 같은 commit으로 **두 번** 배포해야 한다. 이것을 12/09에 미리 한다.
- 새 `deploy.sh`는 `DB_HOST`가 이름이면 CA 지문이 맞고 그 이름이 `DB_PRIVATE_IP`로 풀릴 때만 `DB_SSL` 두 줄을 쓰고, 아니면 멈춘다(nothing switched). 그래서 **`web-setup.sh`로 이름·IP·CA를 먼저 넣고** 배포한다.
- 신요찬 TLS 코드(#318)는 `verify-full`만 허용한다. db-1 SSL이 켜져 있지 않으면 앱이 DB에 붙지 못한다. 그래서 **db-1 SSL을 먼저 켜고**(평문은 아직 허용), #318은 `DB_SSL` 두 줄을 확인한 뒤 병합한다. 먼저 병합되면 2-2 전까지 모든 배포가 migrate에서 멈춘다(사이트는 이전 release로 유지).
- pg_hba를 `hostssl`로 먼저 잠그면 아직 평문으로 붙는 앱이 끊긴다. 그래서 **TLS-01 확인 뒤에 잠근다.**
- 정리: (12/09) 두 번 배포 → (12/10) db-1 SSL 켜기 → web-1 이름·CA → 배포(`DB_SSL` 두 줄) → #318 병합·배포(TLS-01) → db-1 잠그기(TLS-03).

### 2-0. 사전 준비 (12/09)

6. **web-1 시각 확인과 db-1에 새 스크립트 넣기** (서비스 영향 없음)
   - web-1에서도 `timedatectl`로 `System clock synchronized: yes`를 확인한다(db-1은 12/08 확인).
   - db-1에는 배포된 코드가 없어 `/root/setup/`에 붙여넣기로 넣는다(`docs/인수인계/03_서버배포_인계.md` "스크립트를 서버에 넣는 법"). `db-setup.sh`가 `site-lib.sh`를 읽으므로 세 파일이 같은 폴더에 있어야 한다.
     - 내 PC(main 최신)에서: `sha256sum 안민수/server/common.sh 안민수/server/site-lib.sh 안민수/server/db-setup.sh`
     - db-1에서 `sudo -i` → `cd /root/setup` → 바뀐 파일(`site-lib.sh`는 새 파일, `db-setup.sh`는 #327로 바뀜)을 넣는다.
     - ~~원문을 `cat > 파일 <<'EOF'`로 붙여 넣는다.~~ **[12/09 변경]** 원문을 그대로 붙여 넣으면 Session Manager 브라우저 터미널이 긴 한글 주석을 깨뜨려 sha256이 맞지 않았다(12/09 실제로 겪음). 그래서 PC에서 파일을 압축해 영문·숫자만으로 바꾼 붙여넣기 블록을 만들어 넣는다.
       - PC(Git Bash, 저장소 맨 위)에서 블록 만들기:
         ```
         f=site-lib.sh; { echo "base64 -d <<'EOF' | gunzip > $f"; gzip -9 -n -c 안민수/server/$f | base64 -w 76; echo EOF; echo "sha256sum $f"; } > paste_$f.txt
         ```
         (`db-setup.sh`도 `f=db-setup.sh`로 같게)
       - `paste_<파일>.txt`를 열어 전체 복사 → db-1 `/root/setup`에 붙여 넣기. 마지막 `sha256sum` 줄까지 함께 돈다. `paste_*.txt`는 저장소에 올리지 않고 끝나면 지운다.
       - 파일마다 클립보드를 새로 복사했는지 확인한다(같은 내용을 두 번 넣으면 두 파일 sha256이 같게 나온다).
     - `sha256sum common.sh site-lib.sh db-setup.sh`가 PC 값과 모두 같아야 한다. `common.sh`가 다르면 그것도 다시 넣는다.
7. **#327이 들어간 commit으로 두 번 배포** (web-1, 평일 09~21시)
   - 배포할 commit: main 최신 40자리. 지금 배포된 commit(`readlink /srv/haven/current`)과의 사이에 앱 코드·migration 변경이 없는지 먼저 본다(내 PC: `git log --oneline <배포된 commit>..origin/main -- 신요찬/app`이 비어 있어야 한다). #318·보호 메모 PR(migration 0003)은 아직 병합 전이어야 한다.
   ```
   sudo bash /srv/haven/current/안민수/server/deploy.sh <commit>
   sudo bash /srv/haven/current/안민수/server/deploy.sh <commit>
   sudo grep -E '^(DB_SSL|HAVEN_NOTE_KEY)' /etc/haven/haven.env
   ```
   - 첫 번째는 옛 `deploy.sh`가 새 release로 전환하고, 두 번째부터 새 `deploy.sh`가 돈다.
   - 두 번째 실행에서 `NOTE: DB TLS is not configured yet (DB_HOST is an IP)` 안내가 나와야 한다.
   - `haven.env` 기대: `HAVEN_NOTE_KEY_REGION`(값은 `site.conf`의 `AWS_REGION`) 한 줄만 새로 있고, `DB_SSL` 줄은 없다(키는 12/11 생성이라 `ACTIVE`·`VERSIONS` 줄도 없다).
   - 앱 화면(로그인, 글 조회)이 정상인지 본다.

**12/09 실행 결과:** 6·7번을 실행했고 기대대로였다.
- web-1 `timedatectl` synchronized yes
- 배포 commit은 main `9c8d036`. 현재 배포와의 사이에 `신요찬/app` 변경 없음, PC `안민수/server`가 main과 같음
- 첫 배포(옛 `deploy.sh`) OK, 두 번째 배포에서 `NOTE: DB TLS is not configured yet (DB_HOST is an IP)` 뒤 OK, 두 번 모두 migration 없음
- `haven.env`: `HAVEN_NOTE_KEY_REGION` 한 줄만 늘고 `DB_SSL` 줄 없음. 사이트 로그인·글 조회 정상
- db-1 `/root/setup`의 `common.sh`·`site-lib.sh`·`db-setup.sh` sha256이 PC와 같음(원문 붙여넣기가 깨져 6번의 base64 방법으로 다시 넣음)

### 2-1. db-1 SSL 켜기 (12/10, pg_hba는 아직 host)

8. db-1에서 `sudo -i` 뒤 실행한다. `WEB_IP`는 web-1 사설 IP(기록에 적지 않는다).
   ```
   cd /root/setup && WEB_IP=<web-1 사설 IP> DB_TLS=on bash db-setup.sh
   ```
   - 스크립트가 하는 일: 인증서·키 점검(1장 4번과 같은 내용, 만료 포함) → `postgresql.auto.conf`를 `.prev`로 보관 → `ALTER SYSTEM`으로 `ssl`, 인증서·키 경로, 최소 TLS 1.2 → reload(listen 주소가 같으므로 재시작 없음) → 실제 TLS 연결로 받은 인증서 지문을 `server.crt`와 비교 → 다르면 `postgresql.auto.conf`를 되돌리고 멈춤(pg_hba는 안 바뀜).
   - 기대: 마지막 줄 `OK  db-setup: ... (DB_TLS=on)`.
   - `SHOW ssl`이 `on`이어도 실제로 켜진 것은 아닐 수 있다(reload 오류 때 예전 설정 유지). 스크립트의 지문 비교가 그 확인이다.
   - pg_hba는 `host` 그대로라 지금 앱 접속이 그대로 된다. 앱 화면을 확인한다.

### 2-2. web-1 이름·CA 넣기, 환경값과 TLS 코드 배포

9. **CA 공개 인증서를 web-1 임시 위치에 둔다.** 1장 4번과 같은 방법(`cat > /root/haven-ca.crt <<'EOF'`)으로 받은 `haven-ca.crt`를 넣는다. CA 개인키가 아니라 공개 인증서다.
10. **`web-setup.sh` 다시 실행** (web-1, `sudo -i`). 지금 `site.conf` 값을 그대로 읽고, DB 관련 값만 바꿔 넘긴다. 값을 손으로 옮겨 적지 않는다.
    ```
    cd /root
    (set -a && . /etc/haven/site.conf && set +a
     if [[ ! $DB_HOST =~ ^[0-9]+(\.[0-9]+){3}$ ]]; then echo "STOP: DB_HOST in site.conf is not an IP"; exit 1; fi
     DB_PRIVATE_IP=$DB_HOST DB_HOST=db.haven.internal \
     DB_CA_SHA256='<권혁민 님이 따로 보낸 CA 지문>' DB_CA_FILE=/root/haven-ca.crt \
     bash /srv/haven/current/안민수/server/web-setup.sh)
    ```
    - `site.conf`의 기존 값(`ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `MAIL_FROM`, `REPO_URL`, `APP_SUBDIR` 등)은 그대로 넘어간다. 지금 `DB_HOST`의 IP가 `DB_PRIVATE_IP`가 된다(두 번째 줄은 그것이 IP인지 확인하고, 값은 출력하지 않는다).
    - 이미 `DB_HOST`가 이름으로 바뀐 뒤 다시 돌릴 때(중간에 멈춘 뒤 등)는 바꿀 값 없이 `site.conf`만 읽어 실행한다: `(set -a && . /etc/haven/site.conf && set +a && bash /srv/haven/current/안민수/server/web-setup.sh)`. CA가 이미 설치돼 있으면 `DB_CA_FILE` 없이 통과한다.
    - 스크립트가 바꾸기 전에 확인하는 것: CA 파일 지문 = `DB_CA_SHA256`, CA 파일이 CA:TRUE, IP 형식, hosts에 같은 이름을 손으로 적은 줄이 없음. 하나라도 틀리면 아무것도 바꾸지 않고 멈춘다.
    - 하는 일: `site.conf`에 `DB_HOST=db.haven.internal`·`DB_PRIVATE_IP`·`DB_CA_SHA256` 저장, CA를 `/etc/haven/tls/haven-ca.crt`(root, 644)에 두고 지문 재확인, `/etc/hosts`에 표식 붙은 한 줄(바뀔 때만, 이전 파일은 `/etc/hosts.haven-prev`), 이름이 IP로 풀리는지 확인. nginx·systemd 설정도 다시 쓴다.
    - 끝나면 확인하고 임시 파일을 지운다.
      ```
      getent hosts db.haven.internal >/dev/null && echo "name OK"
      openssl x509 -in /etc/haven/tls/haven-ca.crt -noout -fingerprint -sha256
      rm /root/haven-ca.crt
      ```
      기대: `name OK`, 지문이 권혁민 님 값과 같음. 앱 화면 정상.
11. **같은 commit으로 한 번 더 배포**하고 `DB_SSL` 두 줄을 확인한다.
    ```
    sudo bash /srv/haven/current/안민수/server/deploy.sh <7번 commit>
    sudo grep -E '^(DB_HOST|DB_SSL)' /etc/haven/haven.env
    ```
    - 기대: `DB_HOST=db.haven.internal`, `DB_SSLMODE=verify-full`, `DB_SSLROOTCERT=/etc/haven/tls/haven-ca.crt`.
    - 이때 앱은 아직 TLS 전 코드라 `DB_SSL*` 두 줄을 쓰지 않는다. 이름으로 db-1에 붙고, 2-1에서 SSL이 켜져 있어 libpq 기본값(prefer)으로 암호화 연결이 된다. 평문 규칙도 아직 있어 지금처럼 동작한다. 앱 화면을 확인한다.
12. **신요찬 님 TLS 코드 PR(#318) 병합.** 병합 직전 신요찬 님이 `makemigrations --check` 결과를 PR 댓글로 남긴다(12/07 약속). TLS 코드 PR에는 migration이 없다.
13. **#318 병합 commit으로 배포.** 11번에서 두 줄이 들어가 있으므로 첫 실행부터 TLS로 붙는다.
    ```
    sudo bash /srv/haven/current/안민수/server/deploy.sh <#318 병합 commit>
    ```
    - 실패하면 `haven.env`는 이미 새 값이다. 이전 commit으로 다시 배포하면 이전 코드와 같은 값으로 돌아간다(4장).
14. **TLS-01**: 앱 설정 그대로 암호화 접속이 되는지 확인한다. web-1에는 psql이 없으므로 앱 가상환경으로 확인한다. `haven.env`가 root:haven 640이라 `sudo -i`로 root가 된 뒤 실행한다. 앱 폴더는 `site.conf`의 `APP_SUBDIR`과 같아야 한다.
    ```
    cd /srv/haven/current/신요찬/app && set -a && source /etc/haven/haven.env && set +a && \
    runuser -u haven -- /srv/haven/venv/bin/python manage.py shell -c "from django.db import connection as c; cur=c.cursor(); cur.execute('SELECT ssl, version FROM pg_stat_ssl WHERE pid = pg_backend_pid()'); print(cur.fetchone())"
    ```
    기대: `(True, 'TLSv1.3')` 또는 `(True, 'TLSv1.2')`.
15. 앱 화면에서 로그인과 글 조회가 되는지 확인한다. db-1 PostgreSQL 로그의 접속 줄(`log_connections = on`)에 `SSL enabled (protocol=...)`가 찍히는지도 본다(IP는 가리고 기록).

### 2-3. pg_hba 잠그기 (db-1)

16. db-1에서 `sudo -i` 뒤 실행한다.
    ```
    cd /root/setup && WEB_IP=<web-1 사설 IP> DB_TLS=require bash db-setup.sh
    ```
    - web-1의 `haven_app`·`haven_owner` 줄이 `hostssl`이 되고 `host` 줄은 남지 않는다(TLS-03). 맨 아래 `host all all 0.0.0.0/0 reject`, `host all all ::/0 reject` 두 줄은 `host` 그대로다(암호화 여부와 상관없이 나머지를 거부). `local postgres peer`는 그대로.
    - SSL 확인(8번과 같음)이 통과해야만 pg_hba를 쓴다. 새 pg_hba에 오류가 있으면 이전 파일로 되돌리고 멈춘다(reload 안 함).
    - 한 번 잠근 뒤 `DB_TLS=on`·`off`로 다시 실행하면 멈춘다(실수로 평문 허용 방지). 일부러 되돌릴 때만 `ALLOW_TLS_DOWNGRADE=1`(4장).
    - 3주에 `clientcert=verify-full`을 더한다(이번 단계에서는 넣지 않는다).
    - 기대: 마지막 줄 `OK  db-setup: ... (DB_TLS=require)`.
17. 앱 화면이 계속 정상인지 확인한다. 앱은 13번부터 TLS로 붙고 있어 끊기지 않아야 한다.

**12/10 실행 결과 (8~17번, 10:00 시작):**
- 8번 첫 실행: SSL 켜기와 실제 TLS 지문 확인은 통과했지만, 마지막 pg_hba 쓰기에서 `FAIL: new pg_hba.conf had errors; previous file restored, not reloaded`로 멈췄다. 안전장치대로 이전 pg_hba를 되살렸고 reload하지 않아 사이트 영향은 없었다.
  - 원인: `site-lib.sh`의 `hba_conf`가 칸 너비만 맞추고 칸 사이 공백을 따로 넣지 않아, `/32`까지 13글자 이상인 IP에서(주소 칸 너비가 13이라 13글자면 공백이 하나도 남지 않음) 주소와 `scram-sha-256`이 붙었다(PostgreSQL: invalid CIDR mask). 기존 시험은 짧은 IP만 써서 못 잡았다.
  - 조치: 수정 PR #378(칸 사이 공백 항상 넣기, 주소 칸 18글자, 시험 B16~B18 추가, 전체 156건 통과, 실제 PostgreSQL 16 `pg_hba_file_rules` 오류 0건)을 병합한 뒤 고친 `site-lib.sh`를 6번 방법으로 db-1에 다시 넣고 같은 명령을 다시 실행해 `OK ... (DB_TLS=on)`.
- 10번 `web-setup.sh`: `OK`. 이름 풀림(`name OK`), `/etc/haven/tls/haven-ca.crt` root 644, 지문이 권혁민 님이 따로 보낸 값과 같음, `site.conf`에 DB 값 세 개. 끝에 나오는 배포 키 등록 안내는 매번 나오는 문구라 다시 등록하지 않았다.
- 11번 같은 commit(`9c8d036`) 재배포: NOTE 없이 `OK`, `haven.env`에 `DB_HOST=db.haven.internal`·`DB_SSLMODE=verify-full`·`DB_SSLROOTCERT=/etc/haven/tls/haven-ca.crt`. `deploy.sh`는 12/09 두 번 배포로 이미 새 버전이라 한 번만 했다.
  - db-1 접속 로그: 이때 앱(TLS 코드 전)이 이미 `SSL enabled (protocol=TLSv1.3, cipher=TLS_AES_256_GCM_SHA384, bits=256)`로 붙음(libpq 기본 prefer). 요청마다 연결을 닫아 `pg_stat_ssl`에는 안 보여서 로그로 확인했다.
- 12·13번: 신요찬 님 `makemigrations --check` 확인 뒤 #318 병합, 병합 commit `f5a9ac9`까지 앱 변경은 #318 커밋 하나이고 migration 없음 확인 → 배포 `No migrations to apply.` → `OK`.
- 14번 TLS-01: `(True, 'TLSv1.3')`. 15번 사이트 로그인·글 목록 정상.
- 16번 `DB_TLS=require`: `OK`. pg_hba에서 `haven_app`·`haven_owner` 두 줄이 `hostssl`, haven 계정의 `host` 줄 없음, 맨 아래 `host ... reject` 두 줄 그대로, `pg_hba_file_rules` 오류 0. 17번 사이트 정상(11:05).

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

**12/10 실행 결과 (18~20번):** 세 개 모두 `PASS`(11:07~11:08, 출력은 PASS/FAIL만이라 IP 없음).
- 18번 TLS-03 평문 거부: `PASS`
- 19번 IP로 접속 시 이름 불일치: `PASS`
- 20번 미신뢰 CA: `PASS`. 시험용 CA는 `CN = Haven Untrusted Test CA`, 지문이 우리 CA와 다른 것을 먼저 확인했고 시험 뒤 임시 파일을 지웠다.
- 21번(만료 인증서)은 사이트가 잠깐 끊기는 시험이라 12/10에는 하지 않았다. 권혁민 님과 시각을 정해 따로 공지하고 한다.

21. **TLS-02 만료**: db-1 서버 인증서를 권혁민 님이 발급한 **만료된 시험용 인증서**(같은 SAN)로 잠깐 바꿔 실패하는지 본다. 서비스가 잠깐 끊기므로 공지한 시각에 하고 바로 되돌린다(TLS-07과 같은 방식).
    1. 지금 인증서·키를 서버 안에 보관 → 만료 인증서로 교체 → reload
    2. web-1에서 두 가지로 확인한다(14번과 같은 방식으로 실행, IP는 출력하지 않는다). libpq 오류 문장에는 `certificate has expired`가 들어가지 않고 `certificate verify failed`만 나오므로(신요찬 #339 사전 시험), 접속 거부와 만료 이유를 따로 본다.
       - 앱 접속 거부: 앱 설정 그대로 접속한다. 19번처럼 host를 IP로 바꾸면 이름 불일치와 섞여 원인을 가리기 어렵다.
         ```
         runuser -u haven -- /srv/haven/venv/bin/python manage.py shell -c "
         import psycopg
         from django.db import connection as c
         p = c.get_connection_params()
         try:
             psycopg.connect(**p).close(); print('FAIL: 만료 인증서로 접속됨')
         except psycopg.OperationalError as e:
             print('PASS' if 'certificate verify failed' in str(e) else 'CHECK: 다른 이유로 실패')
         "
         ```
         기대: `PASS`.
       - 만료가 이유인지: openssl로 검증 결과 한 줄만 본다.
         ```
         openssl s_client -starttls postgres -connect db.haven.internal:5432 -CAfile /etc/haven/tls/haven-ca.crt -verify_hostname db.haven.internal </dev/null 2>/dev/null | grep "Verify return code"
         ```
         기대: `Verify return code: 10 (certificate has expired)`. 정상 인증서면 `0 (ok)`, 다른 CA면 `21`이다(신요찬 #339 사전 시험).
    3. 보관한 인증서·키 복구 → reload → 14번 TLS-01 확인
    - 만료 인증서는 운영 설정에 남기지 않는다(A-D5 "실패 시험용은 따로 발급").
22. 14번 TLS-01을 한 번 더 확인하고 앱 화면에서 로그인과 글 조회가 되는지 본다.
23. 운영기록에 남긴다. IP, 인증서 일련번호, 호스트 이름은 가린다.

## 4. 되돌리기 (TLS-07)

문제가 난 단계만 되돌린다. **여러 단계를 되돌릴 때는 거꾸로(2-3 → 2-2 → 2-1) 한다.** 2-2가 끝난 뒤 2-1(SSL)만 끄면 앱이 `verify-full`이라 바로 끊긴다.

- **2-3에서 문제**: 평문을 다시 허용한다. `hostssl`로 잠근 뒤에는 스크립트가 막으므로 일부러 푼다.
  ```
  cd /root/setup && WEB_IP=<web-1 사설 IP> DB_TLS=on ALLOW_TLS_DOWNGRADE=1 bash db-setup.sh
  ```
  스크립트가 안 되면 5번 백업(`pg_hba.conf.bak-20261208`)으로 복구 → reload → 앱 접속 확인.
- **2-1에서 문제**: 8번에서 TLS 지문 확인이 실패하면 스크립트가 `postgresql.auto.conf`를 이미 되돌리고 멈춘다(pg_hba도 안 바뀜). 그 뒤에 SSL을 끄려면 `ALTER SYSTEM RESET`으로 `ssl`, `ssl_cert_file`, `ssl_key_file`, `ssl_min_protocol_version`을 되돌리거나 5번 백업(`postgresql.auto.conf.bak-20261208`)을 복구 → reload(안 되면 재시작) → 앱 접속 확인. `DB_TLS=off`는 SSL 값을 건드리지 않는다(pg_hba만 host로).
- **2-2에서 문제**: 환경값만 예전으로 돌리면 TLS 코드가 시작을 거부한다(TLS-08). **코드와 환경값을 함께** 되돌린다.
  - TLS 코드가 들어가기 전 commit으로 `deploy.sh`를 다시 실행한다. `haven.env`도 이때 다시 쓰인다.
  - `deploy.sh`는 DB migration을 되돌리지 않는다. TLS 코드 PR에는 migration이 없다(신요찬 님 12/07 확인: `config/db_tls.py`, `config/settings.py`, 시험 파일만 변경). 되돌릴 commit과 TLS 병합 commit 사이에 migration이 있는 PR이 끼지 않아야 한다. 보호 메모 코드 PR(migration 0003)은 12/10 전에 병합하지 않는다.
  - `deploy.sh` 자동 되돌리기(health check 실패 시)는 release만 되돌리고 `haven.env`는 새 값으로 남는다. 자동 되돌리기가 일어났으면 이전 commit으로 `deploy.sh`를 한 번 더 실행해 둘을 맞춘다.
  - web-1을 IP 접속으로 되돌리려면 **TLS 코드 전 commit으로 먼저** 배포 상태를 맞춘 뒤 `web-setup.sh`를 다시 실행한다(#318 코드는 IP + TLS 없음이면 시작을 거부한다, TLS-08). `ALLOW_CLEAR=1`은 모든 값의 보호를 풀므로 `site.conf`를 읽어 나머지 값을 그대로 넘긴다.
    ```
    (set -a && . /etc/haven/site.conf && set +a && \
     DB_HOST=$DB_PRIVATE_IP DB_PRIVATE_IP= DB_CA_SHA256= ALLOW_CLEAR=1 \
     bash /srv/haven/current/안민수/server/web-setup.sh)
    ```
    그 뒤 같은 commit으로 한 번 더 배포하면 `haven.env`에서 `DB_SSL` 두 줄이 빠진다. hosts의 표식 줄은 남아도 쓰이지 않는다. 실제 IP는 문서에 적지 않는다.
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
| 환경값이 없거나 `verify-full`이 아님 | 앱이 시작을 거부 (TLS-08) | current의 `deploy.sh`가 새 버전인지 먼저 확인(7번). 옛 버전이면 같은 commit으로 한 번 더 배포한다. 이미 실패한 release가 있으면 그 폴더의 새 `deploy.sh`를 직접 실행한다(`sudo bash /srv/haven/releases/<commit>/안민수/server/deploy.sh <commit>`) |
| 옛 `deploy.sh`로 TLS 코드 배포 | migrate에서 멈춤. 같은 commit으로 다시 실행해도 같은 실패 | release 폴더 안의 새 `deploy.sh`를 직접 실행(위 줄), 또는 7번부터 다시 |
| `web-setup.sh` 재실행 때 기존 값 누락 | keep_or_die로 멈춤 (아무것도 안 바뀜). 대상: `CSRF_TRUSTED_ORIGINS`, `MAIL_FROM`, `DB_PRIVATE_IP`, `DB_CA_SHA256`, `NOTE_KEY_ACTIVE`·`VERSIONS` | 10번처럼 `site.conf`를 읽어서 실행한다. 멈춤 안내에 이전 값(IP 포함)이 찍히므로 화면을 기록에 붙이지 않는다 |
| `web-setup.sh` 재실행 때 `REPO_URL`·`APP_SUBDIR` 누락 | 멈추지 않고 기본값으로 덮어씀 | 10번처럼 `site.conf`를 읽어서 실행하면 그대로 넘어간다 |
| 8번 TLS 지문 확인 실패 | `PostgreSQL is not serving ... over TLS`로 멈춤 | 스크립트가 SSL 값을 되돌렸고 pg_hba는 그대로다. `journalctl -u postgresql@16-main`으로 원인 확인 뒤 다시 실행 |
| 8·16번 새 pg_hba에 오류 (12/10 실제로 겪음) | `new pg_hba.conf had errors; previous file restored, not reloaded`로 멈춤. 이 단계는 SSL 확인 뒤라 SSL 값은 이미 적용돼 있다 | 이전 pg_hba라 접속은 그대로다. `pg_hba_file_rules`의 `error`로 원인 확인(12/10 원인은 칸 공백 버그, #378로 해결). 고친 스크립트를 넣고 같은 명령 다시 실행 |
| `web-setup.sh`에서 CA 지문·CA:TRUE·IP 형식 불일치, hosts에 손으로 적은 같은 이름 | 바꾸기 전에 멈춤 | 권혁민 님 지문과 CA 파일을 다시 확인. 손으로 적은 hosts 줄은 지우고 다시 실행 |
| `DB_HOST`는 IP인데 `DB_CA_SHA256`이 남아 있음 | `web-setup.sh`가 멈춤(IP로는 이름 검증이 반드시 실패) | 이름으로 쓰거나, 되돌릴 때는 4장 명령(`ALLOW_CLEAR=1`) |
| 11번 배포에서 이름이 IP로 안 풀리거나 CA 지문이 다름 | `deploy.sh`가 멈춤 (nothing switched) | `getent hosts db.haven.internal`, CA 지문 확인 뒤 10번 다시 |
| 잠근 뒤 `DB_TLS=on`·`off`로 실행 | `db-setup.sh`가 바꾸기 전에 멈춤 | 정말 되돌릴 때만 `ALLOW_TLS_DOWNGRADE=1` (4장) |
| SSL 설정 백업 누락 (`postgresql.auto.conf`) | 2-1을 되돌릴 수 없음 | 5번에서 세 파일 백업. 없으면 `ALTER SYSTEM RESET`으로 되돌린다 |
| pg_hba의 `reject` 줄까지 `hostssl`로 바꿈 | 평문 접속이 `reject` 대신 다른 규칙으로 흘러갈 수 있음 | `reject` 두 줄은 `host` 그대로 |
| 확인 명령이 오류 내용을 그대로 출력 | IP가 기록에 남음 | PASS/FAIL만 출력하는 3장 명령을 쓴다. 남았으면 가린 뒤 기록 |

## 6. 지키는 것

- 서버 키, CA 개인키는 서버·혁민 님 PC 밖으로, Git과 메신저로 보내지 않는다.
- 보안 그룹 22번 포트는 열지 않는다. 접속은 기존 방식(SSM)으로 한다.
- 서버는 평일 09~21시에만 켠다. 시간 밖 작업은 조장(이민성) 허락 뒤 `ALLOW_OFFHOURS=1 bash morning.sh`, 끝나면 `night.sh`.
- 실제로 돌려 본 것만 완료로 적는다.
