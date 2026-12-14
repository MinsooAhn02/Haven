#!/usr/bin/env bash
# db-1에서 root로 실행: WEB_IP=<web-1 사설 IP> bash db-setup.sh
# PostgreSQL 16 설치, DB와 두 계정(haven_owner: 테이블 소유·migrate / haven_app: CRUD만),
# web-1에서 오는 두 계정 접속만 허용(나머지·postgres 원격 접속은 거부). 여러 번 실행해도 같은 결과.
#
# DB TLS(심화 A-D5·A-D6, TLS-03, 순서는 이민성/db1_TLS_적용순서_초안.md):
#   DB_TLS=off     (기본) SSL 설정은 건드리지 않고 web-1 두 계정을 host(평문·TLS 모두)로 허용
#   DB_TLS=on      SSL을 켠다(인증서 /etc/postgresql/tls/server.crt·key, TLS 1.2 이상). pg_hba는 아직 host 그대로(2-1)
#   DB_TLS=require SSL을 켜고 web-1 두 계정을 hostssl(TLS만)로 잠근다(2-3). 평문 접속은 맨 아래 reject로 거부
#   DB_TLS=mtls    require에 더해 비밀번호와 클라이언트 인증서를 같이 요구한다(3주, A-D6 12/08 변경).
#                  클라이언트 인증서를 확인할 CA로 /etc/postgresql/tls/haven-ca.crt를 ssl_ca_file에 넣는다.
#                  web-1에 인증서를 먼저 배포(web-setup.sh DB_MTLS=1 → deploy.sh)한 뒤에 실행한다. 거꾸로 하면 앱이 접속하지 못한다.
#   이미 hostssl로 잠긴 뒤 off·on으로, clientcert로 잠긴 뒤 off·on·require로 다시 돌리면 멈춘다(실수로 되돌림 방지).
#   되돌리기(TLS-07 등)는 ALLOW_TLS_DOWNGRADE=1.
#   SSL은 reload로 켜지만 인증서가 잘못되면 PostgreSQL은 예전 설정을 계속 쓰면서도 SHOW ssl은 on으로 보인다.
#   그래서 실제 TLS 연결로 받은 인증서 지문을 파일과 비교하고, 맞을 때만 pg_hba를 잠근다.
source "$(dirname "$0")/common.sh"
source "$(dirname "$0")/site-lib.sh"

need WEB_IP
LISTEN_IP="${LISTEN_IP:-$(hostname -I | awk '{print $1}')}"
DB_NAME="${DB_NAME:-haven}"
DB_TLS="${DB_TLS:-off}"
TLS_NAME="${TLS_NAME:-db.haven.internal}"
TLS_DIR=/etc/postgresql/tls; SSL_CRT=$TLS_DIR/server.crt; SSL_KEY=$TLS_DIR/server.key; SSL_CA=$TLS_DIR/haven-ca.crt
CONF=/etc/postgresql/16/main
is_ipv4 "$WEB_IP" || die "WEB_IP must be an IPv4 address: $WEB_IP"
is_ipv4 "$LISTEN_IP" || die "LISTEN_IP must be an IPv4 address: $LISTEN_IP"
[[ $DB_NAME =~ ^[a-z_][a-z0-9_]*$ ]] || die "bad DB_NAME: $DB_NAME"
hba_conf "$DB_TLS" "$DB_NAME" "$WEB_IP" >/dev/null || die "stopped before changing anything"
hba_downgrade_ok "$DB_TLS" "$CONF/pg_hba.conf" || die "stopped before changing anything"

# SSL을 켤 때는 아무것도 바꾸기 전에 인증서·키부터 본다(1장 4번 점검과 같은 내용).
if [[ $DB_TLS != off ]]; then
  [[ -f $SSL_CRT && -f $SSL_KEY ]] || die "$SSL_CRT and $SSL_KEY must exist (make the key and CSR on db-1, get the cert from 권혁민)"
  [[ $(stat -c '%U:%a' "$SSL_KEY") == postgres:600 ]] || die "$SSL_KEY must be owned by postgres with mode 600"
  [[ $(openssl x509 -in "$SSL_CRT" -noout -pubkey 2>/dev/null | sha256sum) == $(openssl pkey -in "$SSL_KEY" -pubout 2>/dev/null | sha256sum) ]] \
    || die "$SSL_CRT does not match $SSL_KEY"
  openssl x509 -in "$SSL_CRT" -noout -checkend 0 >/dev/null || die "$SSL_CRT is expired"
  openssl x509 -in "$SSL_CRT" -noout -ext subjectAltName 2>/dev/null | grep -q "DNS:$TLS_NAME\b" \
    || die "$SSL_CRT has no SAN DNS:$TLS_NAME"
  openssl x509 -in "$SSL_CRT" -noout -ext extendedKeyUsage 2>/dev/null | grep -q 'TLS Web Server Authentication' \
    || die "$SSL_CRT is not a server certificate (extendedKeyUsage serverAuth missing)"
fi
# mTLS: 클라이언트 인증서를 확인할 CA. 서버 인증서를 서명한 바로 그 CA여야 한다(다른 CA를 넣으면 아무 인증서나 믿게 된다).
if [[ $DB_TLS == mtls ]]; then
  [[ -f $SSL_CA ]] || die "$SSL_CA must exist (the CA certificate from 권혁민, same as web-1's haven-ca.crt)"
  [[ $(stat -c '%U' "$SSL_CA") == postgres || $(stat -c '%a' "$SSL_CA") == 644 ]] || die "$SSL_CA must be readable by postgres (owner postgres or mode 644)"
  openssl x509 -in "$SSL_CA" -noout -ext basicConstraints 2>/dev/null | grep -q 'CA:TRUE' || die "$SSL_CA is not a CA certificate (CA:TRUE missing)"
  openssl verify -CAfile "$SSL_CA" "$SSL_CRT" >/dev/null 2>&1 || die "$SSL_CRT is not signed by $SSL_CA (wrong CA file)"
fi

# Ubuntu AMI에는 aws CLI가 없다(web-setup.sh와 같은 방식으로 설치). 시험의 가짜 aws가 이 빈틈을 가렸었다.
command -v aws >/dev/null || snap install aws-cli --classic
# PostgreSQL 설치 전에 비밀값부터 읽는다: 못 읽으면 DB는 건드리지 않고 멈춘다.
OWNER_PW=$(secret db/owner_password)
APP_PW=$(secret db/app_password)

if ! command -v psql >/dev/null; then
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get install -yq postgresql-16
fi
[[ -d $CONF ]] || die "PostgreSQL 16 config not found at $CONF"
systemctl enable --now postgresql >/dev/null

psql_su() { runuser -u postgres -- psql -X -q -At -v ON_ERROR_STOP=1 -v db="$DB_NAME" "$@"; }

# 비밀번호는 환경변수로 psql에만 넘기고 \getenv로 읽는다(명령 인자에 남지 않게).
OWNER_PW="$OWNER_PW" APP_PW="$APP_PW" psql_su -d postgres <<'SQL'
\getenv owner_pw OWNER_PW
\getenv app_pw APP_PW
SELECT 'CREATE ROLE haven_owner LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'haven_owner') \gexec
SELECT 'CREATE ROLE haven_app LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'haven_app') \gexec
ALTER ROLE haven_owner PASSWORD :'owner_pw';
ALTER ROLE haven_app PASSWORD :'app_pw';
SELECT format('CREATE DATABASE %I OWNER haven_owner', :'db')
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'db') \gexec
SQL

# haven_app: 테이블을 만들거나 지울 수 없고 행 CRUD만. 새 테이블은 기본 권한으로 자동 부여.
psql_su -d "$DB_NAME" <<'SQL'
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO haven_owner, haven_app;
ALTER SCHEMA public OWNER TO haven_owner;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO haven_app;
ALTER DEFAULT PRIVILEGES FOR ROLE haven_owner IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO haven_app;
ALTER DEFAULT PRIVILEGES FOR ROLE haven_owner IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO haven_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO haven_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO haven_app;
SQL

# 1) 접속 주소와 SSL. SSL 값은 ALTER SYSTEM으로 postgresql.auto.conf에 들어간다(되돌릴 때 이 파일도 백업 대상).
if [[ $DB_TLS != off ]]; then
  # 실제 TLS 확인에 실패하면 이 사본으로 되돌린다. 안 그러면 잘못된 경로가 남아 다음 재시작 때 DB가 켜지지 않는다.
  DATA_DIR=$(psql_su -d postgres -c "SHOW data_directory")
  cp -p "$DATA_DIR/postgresql.auto.conf" "$DATA_DIR/postgresql.auto.conf.prev"
  psql_su -v crt="$SSL_CRT" -v key="$SSL_KEY" -d postgres <<'SQL'
ALTER SYSTEM SET ssl = 'on';
ALTER SYSTEM SET ssl_cert_file = :'crt';
ALTER SYSTEM SET ssl_key_file = :'key';
ALTER SYSTEM SET ssl_min_protocol_version = 'TLSv1.2';
SQL
  if [[ $DB_TLS == mtls ]]; then
    psql_su -v ca="$SSL_CA" -d postgres <<'SQL'
ALTER SYSTEM SET ssl_ca_file = :'ca';
SQL
  fi
fi
# listen_addresses는 재시작해야 적용된다: 값이 바뀔 때만 재시작, 아니면 reload(SSL 값은 reload로 적용된다).
if [[ $(psql_su -c "SHOW listen_addresses") != "$LISTEN_IP" ]]; then
  psql_su -c "ALTER SYSTEM SET listen_addresses = '$LISTEN_IP'"
  systemctl restart postgresql
else
  psql_su -c "SELECT pg_reload_conf()" >/dev/null
fi
[[ $(psql_su -c "SHOW listen_addresses") == "$LISTEN_IP" ]] || die "listen_addresses not applied"
if [[ $DB_TLS != off ]]; then
  sleep 1
  hs=$(timeout 10 openssl s_client -starttls postgres -connect "$LISTEN_IP:5432" </dev/null 2>/dev/null) || true
  live=$(openssl x509 -noout -fingerprint -sha256 2>/dev/null <<<"$hs") || live=""
  if [[ -z $live || $(sha256_norm "${live#*=}") != $(cert_sha256 "$SSL_CRT") ]]; then
    cp -p "$DATA_DIR/postgresql.auto.conf.prev" "$DATA_DIR/postgresql.auto.conf"
    psql_su -c "SELECT pg_reload_conf()" >/dev/null
    die "PostgreSQL is not serving $SSL_CRT over TLS (check: journalctl -u postgresql@16-main). SSL settings restored, pg_hba not changed"
  fi
  # mtls: CA가 실제로 올라왔는지(경로가 틀려도 SHOW는 새 값). 안 올라왔으면 잠그지 않는다(잠그면 web-1 접속이 모두 거부됨).
  if [[ $DB_TLS == mtls ]] && ! tls_asks_ca "$hs" "$SSL_CA"; then
    cp -p "$DATA_DIR/postgresql.auto.conf.prev" "$DATA_DIR/postgresql.auto.conf"
    psql_su -c "SELECT pg_reload_conf()" >/dev/null
    die "PostgreSQL did not load $SSL_CA as ssl_ca_file (check: journalctl -u postgresql@16-main). SSL settings restored, pg_hba not changed"
  fi
fi

# 2) pg_hba는 통째로 관리한다(원본은 처음 한 번 .orig로 보관). 위에서부터 첫 일치 규칙이 적용된다.
#    TLS가 실제로 동작하는 것을 본 뒤에만 쓴다. 새 파일에 오류가 있으면 이전 파일로 되돌리고 멈춘다.
cp -n "$CONF/pg_hba.conf" "$CONF/pg_hba.conf.orig"
cp -p "$CONF/pg_hba.conf" "$CONF/pg_hba.conf.prev"
hba_conf "$DB_TLS" "$DB_NAME" "$WEB_IP" > "$CONF/pg_hba.conf"
if [[ $(psql_su -c "SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL") != 0 ]]; then
  mv -f "$CONF/pg_hba.conf.prev" "$CONF/pg_hba.conf"
  die "new pg_hba.conf had errors; previous file restored, not reloaded"
fi
psql_su -c "SELECT pg_reload_conf()" >/dev/null

echo "OK  db-setup: db=$DB_NAME listen=$LISTEN_IP allow haven_app/haven_owner from $WEB_IP only (DB_TLS=$DB_TLS)"
