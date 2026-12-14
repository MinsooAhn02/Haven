#!/usr/bin/env bash
# tls04_05_web1.sh 로컬 시험: PostgreSQL 16을 임시로 띄우고(#417 hba_conf mtls 줄 그대로) web-1과 같은 모양의
# haven.env·인증서·시험용 인증서(같은 키로 만료·미신뢰)를 만들어 스크립트를 돌린다. 일반 사용자로 실행(PostgreSQL은 root 거부).
#   bash test-tls04_05.sh            (저장소 안에서. 다른 곳의 site-lib.sh를 쓰려면 그 폴더를 인자로)
set -uo pipefail
D=$(cd "$(dirname "$0")" && pwd); S=${1:-$D/../../안민수/server}
source "$S/site-lib.sh"
PG_BIN=${PG_BIN:-/usr/lib/postgresql/16/bin}
(( EUID != 0 )) || { echo "SKIP root"; exit 0; }
T=$(mktemp -d); P=$(( 20000 + RANDOM % 20000 ))
trap '"$PG_BIN/pg_ctl" -D "$T/data" -m immediate stop >/dev/null 2>&1; rm -rf "$T"' EXIT
pass=0; fail=0
ok()  { pass=$((pass+1)); echo "PASS  $1"; }
bad() { fail=$((fail+1)); echo "FAIL  $1"; [[ -n ${2:-} ]] && printf '%s\n' "$2" | sed 's/^/      | /'; return 0; }
q() { openssl "$@" >/dev/null 2>&1; }

mkdir -p "$T/tls" "$T/tls05" "$T/db"; : > "$T/db/index.txt"; echo 1000 > "$T/db/serial"
printf '[ca]\ndefault_ca=t\n[t]\ndir=%s/db\ndatabase=$dir/index.txt\nnew_certs_dir=$dir\nserial=$dir/serial\ndefault_md=sha256\npolicy=p\nunique_subject=no\n[p]\ncommonName=supplied\n' "$T" > "$T/ca.cnf"
q req -x509 -newkey rsa:2048 -nodes -keyout "$T/ca.key" -out "$T/tls/haven-ca.crt" -days 2 -subj "/CN=Haven Internal Root CA" -addext "basicConstraints=critical,CA:TRUE"
q req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -keyout "$T/unt.key" -out "$T/unt.crt" -days 2 -subj "/CN=Haven Untrusted Test CA (TLS-05)" -addext "basicConstraints=critical,CA:TRUE"
CLI=$'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=clientAuth'
printf '%s\n' "$CLI" > "$T/cli.ext"
# sign <csr> <out> <CA crt> <CA key> [start end]
sign() {
  if [[ -n ${5-} ]]; then q ca -batch -notext -config "$T/ca.cnf" -cert "$3" -keyfile "$4" -in "$1" -out "$2" -startdate "$5" -enddate "$6" -extfile "$T/cli.ext"
  else q x509 -req -in "$1" -CA "$3" -CAkey "$4" -CAcreateserial -out "$2" -days 2 -extfile "$T/cli.ext"; fi
}
for u in haven_app haven_owner; do
  q req -new -newkey rsa:2048 -nodes -keyout "$T/tls/$u.key" -out "$T/$u.csr" -subj "/CN=$u"; chmod 600 "$T/tls/$u.key"
  sign "$T/$u.csr" "$T/tls/$u.crt" "$T/tls/haven-ca.crt" "$T/ca.key"
done
sign "$T/haven_app.csr" "$T/tls05/haven_app-expired.crt" "$T/tls/haven-ca.crt" "$T/ca.key" 20261101000000Z 20261115000000Z
sign "$T/haven_app.csr" "$T/tls05/haven_app-untrusted.crt" "$T/unt.crt" "$T/unt.key"
q req -new -newkey rsa:2048 -nodes -keyout "$T/server.key" -out "$T/server.csr" -subj "/CN=localhost"
printf 'basicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost\n' > "$T/srv.ext"
q x509 -req -in "$T/server.csr" -CA "$T/tls/haven-ca.crt" -CAkey "$T/ca.key" -CAcreateserial -out "$T/server.crt" -days 2 -extfile "$T/srv.ext"; chmod 600 "$T/server.key"
[[ -s $T/tls05/haven_app-expired.crt && -s $T/tls05/haven_app-untrusted.crt && -s $T/server.crt ]] && ok "R0 인증서 준비" || { bad "R0"; exit 1; }

"$PG_BIN/initdb" -D "$T/data" -A trust -U postgres >/dev/null 2>&1 || { bad "R0 initdb"; exit 1; }
printf "listen_addresses='127.0.0.1'\nport=$P\nunix_socket_directories='$T'\nssl=on\nssl_cert_file='$T/server.crt'\nssl_key_file='$T/server.key'\nssl_ca_file='$T/tls/haven-ca.crt'\n" >> "$T/data/postgresql.conf"
"$PG_BIN/pg_ctl" -D "$T/data" -l "$T/pg.log" -w start >/dev/null 2>&1 || { bad "R0 start"; exit 1; }
psu() { psql -X -q -At -h "$T" -p "$P" -U postgres "$@"; }
psu -d postgres -c "CREATE ROLE haven_app LOGIN PASSWORD 'app-pw'" && psu -d postgres -c "CREATE ROLE haven_owner LOGIN PASSWORD 'owner-pw'" \
  && psu -d postgres -c "CREATE DATABASE haven OWNER haven_owner" || { bad "R0 roles"; exit 1; }
set_hba() { { hba_conf "$1" haven 127.0.0.1 | sed 's/postgres                  peer$/postgres                  trust/'; } > "$T/data/pg_hba.conf"; psu -d postgres -c "SELECT pg_reload_conf()" >/dev/null; sleep 1; }
echo -n 'owner-pw' > "$T/owner_pw"; chmod 600 "$T/owner_pw"
write_env() {  # write_env [mtls 줄 넣기 1|0]
  { printf 'DB_NAME=haven\nDB_USER=haven_app\nDB_PASSWORD=app-pw\nDB_HOST=localhost\nDB_PORT=%s\n' "$P"
    printf 'DB_SSLMODE=verify-full\nDB_SSLROOTCERT=%s\n' "$T/tls/haven-ca.crt"
    [[ ${1:-1} == 1 ]] && printf 'DB_SSLCERT=%s\nDB_SSLKEY=%s\n' "$T/tls/haven_app.crt" "$T/tls/haven_app.key"; } > "$T/haven.env"
}
run() { HAVEN_ENV=$T/haven.env SITE_CONF=$T/none VENV_PY=$(command -v python3) RUN_AS=$(id -un) TEST_DIR=$T/tls05 \
        PROBE_OWNER_PASSWORD_FILE=$T/owner_pw bash "$D/tls04_05_web1.sh" 2>&1; }

# R1: 정상(양쪽 mTLS) → 8개 PASS, 종료 0
write_env 1; set_hba mtls
out=$(run); rc=$?
[[ $rc == 0 && $(grep -c '^0[45]-[0-9] PASS ' <<<"$out") == 8 && $out == *"결과: PASS 8 / FAIL 0"* ]] && ok "R1 db-1·web-1 모두 mTLS → 8/8 PASS, 종료 0" || bad "R1 rc=$rc" "$out"
grep -q '^05-2 PASS .*→ 거부 unknown_ca' <<<"$out" && grep -q '^05-3 PASS .*→ 거부 cert_expired' <<<"$out" && grep -q '^05-1 PASS .*→ 거부 no_client_cert' <<<"$out" \
  && ok "R2 다른 CA=unknown_ca, 만료=cert_expired, 인증서 없음=no_client_cert로 분류" || bad "R2" "$out"
n=$(grep -c 'certificate validation (clientcert=verify-full) failed for user "haven_owner"' "$T/pg.log")
[[ $n == 1 ]] && ok "R3 05-4 서버 로그에 clientcert 실패 정확히 1줄(클라이언트는 비밀번호 실패로만 봄)" || bad "R3" "n=$n"
grep -Eq '127\.0\.0\.1|app-pw|owner-pw|BEGIN|PRIVATE' <<<"$out" && bad "R4 출력에 IP·비밀번호·키가 나옴" "$out" || ok "R4 출력에 IP·비밀번호·키 없음"
log_cmd=$(grep -o "awk -v s=.*" <<<"$out"); s=$(sed -n 's/.*시작 \(.*\) UTC, 끝.*/\1/p' <<<"$out")
[[ -n $s && $log_cmd == *"$s"* ]] && ok "R5 db-1 로그 확인 명령에 시작 시각(UTC)이 들어감" || bad "R5" "$log_cmd"

# R7: db-1이 아직 require(mTLS 전) → 인증서 없음 접속이 돼서 FAIL, 종료 1
set_hba require; out=$(run); rc=$?
[[ $rc == 1 ]] && grep -q '^05-1 FAIL .*→ 접속됨' <<<"$out" && ok "R7 db-1 mTLS 전에 돌리면 05-1 FAIL(인증서 없이 접속됨), 종료 1" || bad "R7 rc=$rc" "$out"
set_hba mtls

# R8: web-1 haven.env에 인증서 줄 없음 → 접속 전에 STOP(종료 2)
write_env 0; out=$(run); rc=$?
[[ $rc == 2 && $out == *"web-1 mTLS가 아직 안 켜짐"* && $out != *PASS* ]] && ok "R8 haven.env에 DB_SSLCERT 없음 → 접속 없이 STOP" || bad "R8 rc=$rc" "$out"
write_env 1

# R9: 시험용 인증서 문제 → STOP
cp "$T/tls05/haven_app-untrusted.crt" "$T/keep_unt.crt"
cp "$T/tls05/haven_app-expired.crt" "$T/tls05/haven_app-untrusted.crt"; out=$(run); rc=$?
[[ $rc == 2 && $out == *"untrusted.crt가 이미 만료"* ]] && ok "R9 미신뢰 인증서가 만료됨(12/21 뒤) → STOP(이유가 만료로 바뀌므로)" || bad "R9 rc=$rc" "$out"
sign "$T/haven_owner.csr" "$T/tls05/haven_app-untrusted.crt" "$T/unt.crt" "$T/unt.key"; out=$(run); rc=$?
[[ $rc == 2 && $out == *"CN이 haven_app이 아님"* ]] && ok "R10 시험용 인증서 CN이 다름 → STOP" || bad "R10 rc=$rc" "$out"
cp "$T/keep_unt.crt" "$T/tls05/haven_app-expired.crt"; cp "$T/keep_unt.crt" "$T/tls05/haven_app-untrusted.crt"; out=$(run); rc=$?
[[ $rc == 2 && $out == *"expired.crt가 아직 만료 전"* ]] && ok "R11 만료용 인증서가 만료 전 → STOP" || bad "R11 rc=$rc" "$out"
rm -f "$T/tls05/haven_app-expired.crt"; out=$(run); rc=$?
[[ $rc == 2 && $out == *"시험용 인증서를"* ]] && ok "R12 시험용 인증서 없음 → STOP" || bad "R12 rc=$rc" "$out"
sign "$T/haven_app.csr" "$T/tls05/haven_app-expired.crt" "$T/tls/haven-ca.crt" "$T/ca.key" 20261101000000Z 20261115000000Z
q req -new -newkey rsa:2048 -nodes -keyout "$T/other.key" -out "$T/other.csr" -subj "/CN=haven_app"
sign "$T/other.csr" "$T/tls05/haven_app-untrusted.crt" "$T/unt.crt" "$T/unt.key"; out=$(run); rc=$?
[[ $rc == 2 && $out == *"공개키가 다름"* ]] && ok "R13 시험용 인증서가 다른 키 → STOP(이유를 하나로 좁히지 못함)" || bad "R13 rc=$rc" "$out"
cp "$T/keep_unt.crt" "$T/tls05/haven_app-untrusted.crt"
out=$(run); rc=$?; [[ $rc == 0 ]] && ok "R14 되돌린 뒤 다시 8/8" || bad "R14 rc=$rc" "$out"

# R15: 정상 경우가 실패하면(DB에 닿지 못함) 거부 시험이 PASS로 잘못 나오지 않는다
sed -i "s/^DB_PORT=.*/DB_PORT=1/" "$T/haven.env"; out=$(run); rc=$?
[[ $rc == 1 && $(grep -c '^0[45]-[0-9] PASS ' <<<"$out") == 0 && $(grep -c '^05-[0-9] FAIL .*판정 불가' <<<"$out") == 6 ]] \
  && ok "R15 정상 경우(04) 실패 → 05 여섯 개 모두 '판정 불가' FAIL, PASS 0" || bad "R15 rc=$rc" "$out"
write_env 1
# R16: 끝에 안내하는 db-1 로그 명령을 로컬 로그에 그대로 돌리면 clientcert 줄이 나오고 IP는 가려짐
out=$(run); cmd=$(grep -o "awk -v s=.*" <<<"$out" | sed "s#/var/log/postgresql/postgresql-16-main.log#$T/pg.log#")
lg=$(bash -c "$cmd")
[[ $lg == *'clientcert=verify-full) failed for user "haven_owner"'* && $lg != *127.0.0.1* ]] && ok "R16 db-1 로그 명령: clientcert 실패 줄이 보이고 IP는 <ip>" || bad "R16" "$lg"
# R17: 미신뢰 인증서가 아직 유효 기간 전 → STOP
cp "$T/tls05/haven_app-untrusted.crt" "$T/keep_unt.crt"
sign "$T/haven_app.csr" "$T/tls05/haven_app-untrusted.crt" "$T/unt.crt" "$T/unt.key" 20991231000000Z 21000101000000Z; out=$(run); rc=$?
[[ $rc == 2 && $out == *"아직 유효 기간 전"* ]] && ok "R17 미신뢰 인증서가 유효 기간 전 → STOP" || bad "R17 rc=$rc" "$out"
cp "$T/keep_unt.crt" "$T/tls05/haven_app-untrusted.crt"
# R18: owner 비밀번호가 틀리게 들어오면(SSM 값 문제) 04-2가 실패하고, 05-4가 "비밀번호 실패"로 PASS 되지 않는다
echo -n 'not-owner-pw' > "$T/owner_pw"; out=$(run); rc=$?
[[ $rc == 1 ]] && grep -q '^04-2 FAIL' <<<"$out" && grep -q '^05-4 FAIL .*판정 불가' <<<"$out" && grep -q '^05-1 PASS' <<<"$out" \
  && ok "R18 owner 비밀번호가 틀리면 04-2 FAIL, 05-4는 판정 불가(비밀번호 실패를 인증서 거부로 오인하지 않음)" || bad "R18 rc=$rc" "$out"
echo -n 'owner-pw' > "$T/owner_pw"

echo; echo "결과: PASS $pass / FAIL $fail"; (( fail == 0 ))
