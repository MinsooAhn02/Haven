#!/usr/bin/env bash
# 3주 mTLS(A-D6 12/08 변경)를 실제 PostgreSQL 16으로 확인한다. root·AWS 없이 임시 폴더에서 DB를 띄웠다가 지운다.
#   bash test-mtls-pg.sh          (PostgreSQL 16 서버 프로그램과 psql·openssl이 있는 리눅스·WSL)
#   PG_BIN=/usr/lib/postgresql/16/bin 로 위치를 바꿀 수 있다. 없으면 SKIP하고 0으로 끝난다.
# site-lib.sh의 hba_conf mtls 줄을 그대로 쓰고, 앱이 쓰는 것과 같은 libpq 설정(sslmode=verify-full + 인증서 한 쌍)으로 접속한다.
set -uo pipefail
D=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=site-lib.sh
source "$D/site-lib.sh"
PG_BIN=${PG_BIN:-/usr/lib/postgresql/16/bin}
if [[ ! -x $PG_BIN/initdb || ! -x $PG_BIN/pg_ctl ]] || ! command -v psql >/dev/null; then
  echo "SKIP  PostgreSQL 16 서버 프로그램이 없음($PG_BIN)"; exit 0
fi
if (( EUID == 0 )); then echo "SKIP  root로는 PostgreSQL을 띄울 수 없음(initdb 거부). 일반 사용자로 실행"; exit 0; fi
T=$(mktemp -d); PGPORT=$(( 20000 + RANDOM % 20000 ))
cleanup() { "$PG_BIN/pg_ctl" -D "$T/data" -m immediate stop >/dev/null 2>&1; rm -rf "$T"; }
trap cleanup EXIT
pass=0; fail=0
ok()  { pass=$((pass+1)); echo "PASS  $1"; }
bad() { fail=$((fail+1)); echo "FAIL  $1"; [[ -n ${2:-} ]] && printf '      | %s\n' "$2"; return 0; }
q() { openssl "$@" >/dev/null 2>&1; }

# 인증서: 우리 CA, 다른 CA, 서버(이름 db.haven.internal), 클라이언트 두 쌍(CN = DB 사용자), 다른 CA가 서명한 것, 만료된 것
q req -x509 -newkey rsa:2048 -nodes -keyout "$T/ca.key" -out "$T/ca.crt" -days 2 -subj "/CN=Test CA" -addext "basicConstraints=critical,CA:TRUE"
q req -x509 -newkey rsa:2048 -nodes -keyout "$T/other.key" -out "$T/other.crt" -days 2 -subj "/CN=Other CA" -addext "basicConstraints=critical,CA:TRUE"
sign() {  # sign <파일> <CN> <CA> <ext 내용> [시작 끝]
  q req -new -newkey rsa:2048 -nodes -keyout "$T/$1.key" -out "$T/$1.csr" -subj "/CN=$2"
  printf '%s\n' "$4" > "$T/$1.ext"
  if [[ -n ${5-} ]]; then
    mkdir -p "$T/db"; [[ -f $T/db/index.txt ]] || { : > "$T/db/index.txt"; echo 1000 > "$T/db/serial"; }
    printf '[ca]\ndefault_ca=t\n[t]\ndir=%s/db\ndatabase=$dir/index.txt\nnew_certs_dir=$dir\nserial=$dir/serial\ndefault_md=sha256\npolicy=p\nunique_subject=no\n[p]\ncommonName=supplied\n' "$T" > "$T/ca.cnf"
    q ca -batch -notext -config "$T/ca.cnf" -cert "$T/$3.crt" -keyfile "$T/$3.key" -in "$T/$1.csr" -out "$T/$1.crt" -startdate "$5" -enddate "$6" -extfile "$T/$1.ext"
  else
    q x509 -req -in "$T/$1.csr" -CA "$T/$3.crt" -CAkey "$T/$3.key" -CAcreateserial -out "$T/$1.crt" -days 2 -extfile "$T/$1.ext"
  fi
  chmod 600 "$T/$1.key"
}
CLI=$'basicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=clientAuth'
sign server db.haven.internal ca $'basicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:db.haven.internal'
sign haven_app haven_app ca "$CLI"
sign haven_owner haven_owner ca "$CLI"
sign app_other haven_app other "$CLI"
sign app_expired haven_app ca "$CLI" 20200101000000Z 20200102000000Z
[[ -s $T/haven_app.crt && -s $T/app_expired.crt && -s $T/server.crt ]] && ok "P0 시험용 인증서 준비" || { bad "P0 인증서를 만들지 못함"; exit 1; }

# DB: 처음에는 trust로 계정을 만들고, 그다음 hba_conf mtls 줄로 바꿔 reload 한다(db-setup.sh와 같은 순서).
"$PG_BIN/initdb" -D "$T/data" -A trust -U postgres >/dev/null 2>&1 || { bad "P0 initdb 실패"; exit 1; }
cat >> "$T/data/postgresql.conf" <<EOF
listen_addresses = '127.0.0.1'
port = $PGPORT
unix_socket_directories = '$T'
ssl = on
ssl_cert_file = '$T/server.crt'
ssl_key_file = '$T/server.key'
ssl_ca_file = '$T/ca.crt'
ssl_min_protocol_version = 'TLSv1.2'
EOF
"$PG_BIN/pg_ctl" -D "$T/data" -l "$T/pg.log" -w start >/dev/null 2>&1 || { bad "P0 PostgreSQL 시작 실패" "$(tail -5 "$T/pg.log")"; exit 1; }
psu() { psql -X -q -At -h "$T" -p "$PGPORT" -U postgres "$@"; }
{ psu -d postgres -c "CREATE ROLE haven_app LOGIN PASSWORD 'app-pw'" && psu -d postgres -c "CREATE ROLE haven_owner LOGIN PASSWORD 'owner-pw'" \
  && psu -d postgres -c "CREATE DATABASE haven OWNER haven_owner"; } || { bad "P0 계정 만들기 실패"; exit 1; }
{ hba_conf mtls haven 127.0.0.1 | sed 's/^local  all       postgres                  peer$/local  all       postgres                  trust/'; } > "$T/data/pg_hba.conf"
psu -d postgres -c "SELECT pg_reload_conf()" >/dev/null
sleep 1
errs=$(psu -d postgres -c "SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL")
[[ $errs == 0 ]] && ok "P1 hba_conf mtls 줄을 PostgreSQL 16이 오류 없이 읽음(pg_hba_file_rules)" || bad "P1" "errors=$errs"
n=$(psu -d postgres -c "SELECT count(*) FROM pg_hba_file_rules WHERE type='hostssl' AND options @> '{clientcert=verify-full}'")
[[ $n == 2 ]] && ok "P2 hostssl 두 줄에 clientcert=verify-full 적용됨" || bad "P2" "n=$n"

# 접속: 앱과 같은 libpq 인자(verify-full, CA, 인증서 한 쌍). 오류 문장은 종류만 남긴다.
conn() {  # conn <사용자> <비밀번호> <인증서 이름 또는 -> [sslmode]
  local u=$1 pw=$2 c=$3 mode=${4:-verify-full} s
  s="host=db.haven.internal hostaddr=127.0.0.1 port=$PGPORT dbname=haven user=$u sslmode=$mode sslrootcert=$T/ca.crt"
  [[ $c != - ]] && s+=" sslcert=$T/$c.crt sslkey=$T/$c.key"
  PGPASSWORD=$pw psql -X -At "$s" -c "SELECT current_user || ' ' || ssl || ' ' || coalesce(client_dn,'-') FROM pg_stat_ssl WHERE pid = pg_backend_pid()" 2>&1
}
kind() { grep -o -m1 -E 'certificate authentication failed|connection requires a valid client certificate|password authentication failed|unknown ca|certificate verify failed|certificate expired|pg_hba.conf rejects connection|no pg_hba.conf entry' <<<"$1" || echo "OTHER: $(head -c 120 <<<"$1")"; }
r=$(conn haven_app app-pw haven_app)
[[ $r == "haven_app true /CN=haven_app" ]] && ok "P3 haven_app + 자기 인증서 + 맞는 비밀번호 → 접속(TLS, 인증서 CN=haven_app)" || bad "P3" "$r"
r=$(conn haven_owner owner-pw haven_owner)
[[ $r == "haven_owner true /CN=haven_owner" ]] && ok "P4 haven_owner + 자기 인증서 → 접속(deploy.sh migrate가 쓰는 쌍)" || bad "P4" "$r"
# PostgreSQL은 CN 불일치를 접속하는 쪽에는 일반적인 인증 실패로만 알리고, 진짜 이유는 서버 로그에 남긴다.
before=$(grep -c 'certificate validation (clientcert=verify-full) failed for user "haven_owner"' "$T/pg.log")
r=$(conn haven_owner owner-pw haven_app); k=$(kind "$r"); sleep 1
after=$(grep -c 'certificate validation (clientcert=verify-full) failed for user "haven_owner"' "$T/pg.log")
[[ $k == "password authentication failed" ]] && (( after == before + 1 )) \
  && ok "P5 haven_owner가 app 인증서로(비밀번호는 맞음) → 거부, 서버 로그: clientcert=verify-full 실패. manage()가 쌍을 바꿔 끼워야 하는 이유" \
  || bad "P5" "k=$k log=$before→$after r=$r"
r=$(conn haven_app app-pw -); k=$(kind "$r")
[[ $k == "connection requires a valid client certificate" ]] && ok "P6 인증서 없이(비밀번호만) → 거부($k)" || bad "P6" "$r"
r=$(conn haven_app wrong-pw haven_app); k=$(kind "$r")
[[ $k == "password authentication failed" ]] && ok "P7 맞는 인증서 + 틀린 비밀번호 → 거부($k): 비밀번호도 계속 확인" || bad "P7" "$r"
r=$(conn haven_app app-pw app_other); k=$(kind "$r")
[[ $k == "unknown ca" || $k == "certificate verify failed" ]] && ok "P8 다른 CA가 서명한 인증서 → 거부($k)" || bad "P8" "$r"
r=$(conn haven_app app-pw app_expired); k=$(kind "$r")
[[ $k == "certificate expired" || $k == "certificate verify failed" ]] && ok "P9 만료된 클라이언트 인증서 → 거부($k)" || bad "P9" "$r"
r=$(conn haven_app app-pw haven_app disable); k=$(kind "$r")
[[ $k == "pg_hba.conf rejects connection" || $k == "no pg_hba.conf entry" ]] && ok "P10 평문(sslmode=disable) → 거부($k)" || bad "P10" "$r"
r=$(conn postgres x haven_app); k=$(kind "$r")
[[ $k == "pg_hba.conf rejects connection" || $k == "no pg_hba.conf entry" ]] && ok "P11 허용 안 된 계정(postgres) 원격 → 거부($k)" || bad "P11" "$r"

# P12: CA 경로가 틀려도 SHOW ssl_ca_file은 새 값이고 pg_hba 오류도 없다(12/14 확인). 그래서 db-setup.sh는
#      실제 TLS 연결에서 서버가 우리 CA 이름을 요구하는지(tls_asks_ca)로 확인하고, 아니면 되돌리고 멈춘다.
reload() { psu -d postgres -c "SELECT pg_reload_conf()" >/dev/null; sleep 1; }
hs() { timeout 10 openssl s_client -starttls postgres -connect "127.0.0.1:$PGPORT" </dev/null 2>/dev/null; }
tls_asks_ca "$(hs)" "$T/ca.crt"; a1=$?
tls_asks_ca "$(hs)" "$T/other.crt"; a2=$?
psu -d postgres -c "ALTER SYSTEM SET ssl_ca_file = ''" >/dev/null; reload
tls_asks_ca "$(hs)" "$T/ca.crt"; a3=$?
psu -d postgres -c "ALTER SYSTEM SET ssl_ca_file = '$T/none.crt'" >/dev/null; reload
tls_asks_ca "$(hs)" "$T/ca.crt"; a4=$?; shown=$(psu -d postgres -c "SHOW ssl_ca_file")
psu -d postgres -c "ALTER SYSTEM RESET ssl_ca_file" >/dev/null; reload
tls_asks_ca "$(hs)" "$T/ca.crt"; a5=$?
(( a1 == 0 && a2 != 0 && a3 != 0 && a4 != 0 && a5 == 0 )) && [[ $shown == "$T/none.crt" ]] \
  && ok "P12 tls_asks_ca: CA 올라옴만 통과, 다른 CA·CA 없음·경로 틀림(SHOW는 새 값으로 보임) → 실패" \
  || bad "P12" "정상=$a1 다른CA=$a2 없음=$a3 틀림=$a4 복구=$a5 show=$shown"
r=$(conn haven_app app-pw haven_app)
[[ $r == "haven_app true /CN=haven_app" ]] && ok "P13 CA를 되돌린 뒤 다시 접속됨" || bad "P13" "$r"

echo
echo "결과: PASS $pass / FAIL $fail"
(( fail == 0 ))
