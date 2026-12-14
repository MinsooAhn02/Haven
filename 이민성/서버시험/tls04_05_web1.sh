#!/usr/bin/env bash
# TLS-04·TLS-05 (심화 명세 8.3, A-D6 12/08 변경 mTLS) — web-1에서 root로 실행. 이민성.
#   web-1·db-1 모두 mTLS를 켠 뒤(web-setup DB_MTLS=1 → deploy → db-setup DB_TLS=mtls) 실행한다.
#   시험용 인증서 두 개(권혁민 12/14 발급)를 TEST_DIR(기본 /root/tls05)에 먼저 넣는다:
#     haven_app-expired.crt   우리 CA 서명, 이미 만료
#     haven_app-untrusted.crt 임시 미신뢰 CA 서명, 12/21까지 유효
#   bash tls04_05_web1.sh
#
# 하는 일: 앱과 같은 haven 계정·같은 libpq 설정(verify-full + 우리 CA)으로 db-1에 8번 접속해 보고 기대와 맞는지 판정한다.
#   TLS-04 정상: haven_app·haven_owner 각자 인증서 + 비밀번호 → 접속, 인증서 CN 확인
#   TLS-05 거부: 인증서 없음, 다른 CA, 만료, 주체 불일치(app 인증서로 owner), 비밀번호 틀림, 허용 안 된 DB 사용자(postgres)
# 바꾸는 것 없음: 설정·DB·인증서 파일을 고치지 않는다(시험용 인증서는 임시 폴더에 복사했다가 끝나면 지운다).
# 비밀번호는 haven.env(앱)·SSM(owner, deploy.sh와 같은 경로)에서 읽어 환경변수로만 넘기고 화면·명령 인자에 남기지 않는다.
# 출력에 IP·호스트 이름·비밀번호·키는 없다. 주체 불일치는 클라이언트에 "비밀번호 실패"로만 보이므로(PostgreSQL이 이유를 숨김)
#   마지막에 안내하는 db-1 로그 확인으로 이유(clientcert 실패)를 함께 본다.
set -uo pipefail

HAVEN_ENV=${HAVEN_ENV:-/etc/haven/haven.env}
SITE_CONF=${SITE_CONF:-/etc/haven/site.conf}
VENV_PY=${VENV_PY:-/srv/haven/venv/bin/python}
RUN_AS=${RUN_AS:-haven}
TEST_DIR=${TEST_DIR:-/root/tls05}
PROBE="$(cd "$(dirname "$0")" && pwd)/tls_probe.py"

die() { echo "STOP: $*" >&2; exit 2; }
kst() { TZ=Asia/Seoul date '+%H:%M:%S'; }
envval() { sed -n "s/^$1=//p" "$2" 2>/dev/null | tail -n 1 | tr -d '\r'; }

# ── 1) 시작 전 점검: 하나라도 틀리면 접속하지 않고 멈춘다 ──
[[ $(id -un) == "$RUN_AS" || $EUID -eq 0 ]] || die "root로 실행하세요(sudo -i)"
[[ -r $HAVEN_ENV ]] || die "$HAVEN_ENV 없음"
[[ -x $VENV_PY ]] || die "$VENV_PY 없음"
[[ -r $PROBE ]] || die "$PROBE 없음(이 스크립트와 같은 폴더)"
DB_HOST=$(envval DB_HOST "$HAVEN_ENV"); DB_NAME=$(envval DB_NAME "$HAVEN_ENV"); DB_PORT=$(envval DB_PORT "$HAVEN_ENV")
APP_PW=$(envval DB_PASSWORD "$HAVEN_ENV"); ROOTCERT=$(envval DB_SSLROOTCERT "$HAVEN_ENV")
APP_CRT=$(envval DB_SSLCERT "$HAVEN_ENV"); APP_KEY=$(envval DB_SSLKEY "$HAVEN_ENV")
[[ -n $DB_HOST && -n $DB_NAME && -n $APP_PW ]] || die "$HAVEN_ENV에 DB_HOST·DB_NAME·DB_PASSWORD가 없음"
[[ $(envval DB_SSLMODE "$HAVEN_ENV") == verify-full && -n $ROOTCERT ]] || die "web-1 DB TLS(verify-full)가 켜져 있지 않음"
[[ -n $APP_CRT && -n $APP_KEY ]] || die "web-1 mTLS가 아직 안 켜짐(haven.env에 DB_SSLCERT 없음). web-setup DB_MTLS=1 → deploy 먼저"
TLS_DIR=$(dirname "$APP_CRT")
OWNER_CRT=$TLS_DIR/haven_owner.crt; OWNER_KEY=$TLS_DIR/haven_owner.key
for f in "$ROOTCERT" "$APP_CRT" "$OWNER_CRT"; do [[ -r $f ]] || die "$f 없음"; done
EXP=$TEST_DIR/haven_app-expired.crt; UNT=$TEST_DIR/haven_app-untrusted.crt
for f in "$EXP" "$UNT"; do [[ -r $f ]] || die "$f 없음(권혁민 12/14 시험용 인증서를 $TEST_DIR에 넣기)"; done
pub() { openssl x509 -in "$1" -noout -pubkey 2>/dev/null | sha256sum; }
for f in "$EXP" "$UNT"; do
  [[ $(openssl x509 -in "$f" -noout -subject -nameopt RFC2253 2>/dev/null) == "subject=CN=haven_app" ]] || die "$(basename "$f"): CN이 haven_app이 아님"
  [[ $(pub "$f") == "$(pub "$APP_CRT")" ]] || die "$(basename "$f"): 운영 haven_app과 공개키가 다름(같은 키여야 이유가 하나로 좁혀짐)"
done
openssl x509 -in "$EXP" -noout -checkend 0 >/dev/null 2>&1 && die "haven_app-expired.crt가 아직 만료 전"
[[ $(openssl verify -CAfile "$ROOTCERT" "$EXP" 2>&1) == *"certificate has expired"* ]] || die "haven_app-expired.crt가 우리 CA 서명 + 만료가 아님"
openssl x509 -in "$UNT" -noout -checkend 0 >/dev/null 2>&1 || die "haven_app-untrusted.crt가 이미 만료(12/21 11:25 KST). 만료가 이유가 되므로 권혁민에게 재발급 요청"
nb=$(date -d "$(openssl x509 -in "$UNT" -noout -startdate 2>/dev/null | cut -d= -f2)" +%s 2>/dev/null) || die "haven_app-untrusted.crt 시작 시각을 못 읽음"
(( nb <= $(date +%s) )) || die "haven_app-untrusted.crt가 아직 유효 기간 전(이유가 '기간 전'으로 바뀜)"
openssl verify -CAfile "$ROOTCERT" "$UNT" >/dev/null 2>&1 && die "haven_app-untrusted.crt가 우리 CA로 검증됨(다른 CA여야 함)"

if [[ -n ${PROBE_OWNER_PASSWORD_FILE:-} ]]; then   # 로컬 시험 전용(서버에서는 쓰지 않음)
  OWNER_PW=$(cat "$PROBE_OWNER_PASSWORD_FILE")
else
  AWS_REGION=$(envval AWS_REGION "$SITE_CONF"); PARAM_PREFIX=$(envval PARAM_PREFIX "$SITE_CONF")
  [[ -n $AWS_REGION && -n $PARAM_PREFIX ]] || die "$SITE_CONF에 AWS_REGION·PARAM_PREFIX 없음"
  OWNER_PW=$(aws ssm get-parameter --region "$AWS_REGION" --with-decryption --name "$PARAM_PREFIX/db/owner_password" \
               --query Parameter.Value --output text 2>/dev/null) || die "SSM에서 owner 비밀번호를 못 읽음(deploy.sh와 같은 경로)"
fi
[[ -n $OWNER_PW && $OWNER_PW != None ]] || die "owner 비밀번호가 비어 있음"
WRONG_PW="wrong-$(openssl rand -hex 12)"

# 시험용 인증서는 앱 계정만 읽는 임시 폴더로 복사(키는 운영 haven_app.key를 그대로 씀, 복사하지 않음)
W=$(mktemp -d) || die "임시 폴더를 못 만듦"
trap 'rm -rf "$W"' EXIT
cp "$EXP" "$W/expired.crt"; cp "$UNT" "$W/untrusted.crt"
chown -R "$RUN_AS" "$W" 2>/dev/null; chmod 700 "$W"; chmod 600 "$W"/*.crt

as_app() { if [[ $(id -un) == "$RUN_AS" ]]; then "$@"; else runuser -u "$RUN_AS" -- "$@"; fi; }
probe() {  # probe <DB 사용자> <비밀번호> <인증서|-> <키|->
  ( export PROBE_HOST=$DB_HOST PROBE_PORT=${DB_PORT:-5432} PROBE_DB=$DB_NAME PROBE_USER=$1 PROBE_PASSWORD=$2 \
           PROBE_ROOTCERT=$ROOTCERT PROBE_CERT=${3/#-/$W/none.crt} PROBE_KEY=${4/#-/$W/none.key}
    cd "$W" && as_app "$VENV_PY" -I "$PROBE" )
}
field() { "$VENV_PY" -I -c 'import json,sys; d=json.loads(sys.argv[1]); print(d.get(sys.argv[2], ""))' "$1" "$2" 2>/dev/null; }

pass=0; fail=0; START_UTC=$(date -u '+%Y-%m-%d %H:%M:%S')
echo "번호 판정 시각(KST) | 경우 | 기대 → 결과"
case_ok() {  # case_ok <번호> <설명> <사용자> <비밀번호> <인증서> <키> <기대 CN>   통과하면 LAST_OK=1
  local t; t=$(kst); local out; out=$(probe "$3" "$4" "$5" "$6"); LAST_OK=0
  local got="거부 $(field "$out" kind): $(field "$out" detail)"
  [[ -z $out ]] && got="probe 오류(출력 없음, 위 오류 참고)"
  if [[ $(field "$out" ok) == True ]]; then got="접속 user=$(field "$out" user) ssl=$(field "$out" ssl) $(field "$out" version) dn=$(field "$out" client_dn)"; fi
  if [[ $(field "$out" ok) == True && $(field "$out" user) == "$3" && $(field "$out" ssl) == True && $(field "$out" client_dn) == "$7" ]]
  then pass=$((pass+1)); LAST_OK=1; echo "$1 PASS $t | $2 | 접속 dn=$7 → $got"
  else fail=$((fail+1)); echo "$1 FAIL $t | $2 | 접속 dn=$7 → $got"; fi
}
case_no() {  # case_no <번호> <설명> <사용자> <비밀번호> <인증서> <키> <허용 거부 분류(공백 구분)> <먼저 통과해야 할 정상 경우 결과 1|0>
  local t; t=$(kst); local out; out=$(probe "$3" "$4" "$5" "$6"); local k; k=$(field "$out" kind)
  local got="거부 $k: $(field "$out" detail)"
  [[ $(field "$out" ok) == True ]] && got="접속됨(dn=$(field "$out" client_dn))"
  [[ -z $out ]] && got="probe 오류(출력 없음, 위 오류 참고)"
  # 정상 경우(같은 서버 검증·같은 비밀번호)가 먼저 통과하지 않았으면, 거부가 와도 이유를 인증서로 좁힐 수 없다 → 판정 불가(FAIL)
  [[ $8 == 1 ]] || got="판정 불가: 정상 경우(04)가 먼저 실패 → $got"
  if [[ $8 == 1 && $(field "$out" ok) == False && " $7 " == *" $k "* ]]
  then pass=$((pass+1)); echo "$1 PASS $t | $2 | 거부($7) → $got"
  else fail=$((fail+1)); echo "$1 FAIL $t | $2 | 거부($7) → $got"; fi
}

# ── 2) TLS-04 정상 ──
case_ok "04-1" "haven_app 인증서 + 앱 비밀번호" haven_app "$APP_PW" "$APP_CRT" "$APP_KEY" "/CN=haven_app"; OK_APP=$LAST_OK
case_ok "04-2" "haven_owner 인증서 + owner 비밀번호" haven_owner "$OWNER_PW" "$OWNER_CRT" "$OWNER_KEY" "/CN=haven_owner"; OK_OWNER=$LAST_OK
# ── 3) TLS-05 거부 ──
# 허용하는 거부 분류는 서버가 보낸 거부만. "certificate verify failed"(우리 쪽이 서버 인증서를 못 믿음)는 넣지 않는다.
case_no "05-1" "인증서 없음(비밀번호만)" haven_app "$APP_PW" - - "no_client_cert" "$OK_APP"
case_no "05-2" "다른 CA(미신뢰 CA 서명, 같은 키)" haven_app "$APP_PW" "$W/untrusted.crt" "$APP_KEY" "unknown_ca" "$OK_APP"
case_no "05-3" "만료(우리 CA 서명, 같은 키)" haven_app "$APP_PW" "$W/expired.crt" "$APP_KEY" "cert_expired" "$OK_APP"
case_no "05-4" "주체 불일치(app 인증서로 owner, 비밀번호 맞음)" haven_owner "$OWNER_PW" "$APP_CRT" "$APP_KEY" "password_failed cert_auth_failed" "$OK_OWNER"
case_no "05-5" "인증서 맞음 + 비밀번호 틀림" haven_app "$WRONG_PW" "$APP_CRT" "$APP_KEY" "password_failed" "$OK_APP"
case_no "05-6" "허용 안 된 DB 사용자(postgres)" postgres "$APP_PW" "$APP_CRT" "$APP_KEY" "hba_reject hba_no_entry" "$OK_APP"
END_UTC=$(date -u '+%Y-%m-%d %H:%M:%S')

echo
echo "결과: PASS $pass / FAIL $fail  (시작 $START_UTC UTC, 끝 $END_UTC UTC)"
echo "- 05-4는 클라이언트에 비밀번호 실패로만 보인다. 04-2에서 같은 owner 비밀번호로 접속됐으므로 거부 이유는 인증서다."
echo "  db-1 로그에서 'certificate validation (clientcert=verify-full) failed for user \"haven_owner\"'가 한 줄 있어야 한다."
echo "- db-1에서 (root, IP는 <ip>로 바꿔 보여 줌. 로그 시각이 UTC가 아니면 시작 시각을 그 시간대로 바꿀 것):"
echo "  awk -v s=\"$START_UTC\" '(\$1\" \"\$2)>=s' /var/log/postgresql/postgresql-16-main.log | grep -E 'FATAL|clientcert|certificate' | sed -E 's/[0-9]{1,3}(\.[0-9]{1,3}){3}/<ip>/g' | cut -c1-200"
echo "- 시험이 끝나면 web-1의 $TEST_DIR(시험용 인증서)를 지운다: rm -rf $TEST_DIR"
(( fail == 0 ))
