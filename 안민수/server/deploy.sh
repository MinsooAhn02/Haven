#!/usr/bin/env bash
# web-1에서 root로 실행: bash deploy.sh <40자리 commit SHA>
# 실제로 도는 것은 지금 배포된 release(current) 안의 이 파일이다. 이 파일이 바뀐 commit은 같은 commit으로 두 번 배포해야
# 두 번째부터 새 내용이 적용된다(첫 번째는 옛 deploy.sh가 새 release로 전환만 한다).
# 지정 commit을 releases/<sha>에 풀고 → 의존성 → migrate(haven_owner) → 전환 → /healthz 확인.
# 확인 실패 시 이전 release로 되돌린다. DB migration은 되돌리지 않는다(되돌릴 땐 백업 복원).
source "$(dirname "$0")/common.sh"
source "$(dirname "$0")/site-lib.sh"

SHA="${1:-}"
[[ $SHA =~ ^[0-9a-f]{40}$ ]] || die "usage: deploy.sh <full 40-char commit sha>"
[[ -f /etc/haven/site.conf ]] || die "/etc/haven/site.conf missing: run web-setup.sh first"
set -a; source /etc/haven/site.conf; set +a
H=/srv/haven; R=$H/releases/$SHA
as_haven() { runuser -u haven -- "$@"; }
log() { echo "$(date -Is) $SHA $*" >> "$H/deploys.log"; }

# 1) 코드: bare 저장소에 fetch 후 그 commit만 꺼낸다(작업 트리 없이, 중간 실패 시 .tmp만 남음).
[[ -d $H/repo.git ]] || as_haven git clone -q --bare "$REPO_URL" "$H/repo.git"
as_haven git --git-dir="$H/repo.git" fetch -q origin '+refs/heads/*:refs/heads/*'
as_haven git --git-dir="$H/repo.git" cat-file -e "$SHA^{commit}" 2>/dev/null || die "commit $SHA not found in $REPO_URL"
if [[ ! -d $R ]]; then
  rm -rf "$R.tmp"; as_haven mkdir "$R.tmp"
  as_haven git --git-dir="$H/repo.git" archive "$SHA" | as_haven tar -x -C "$R.tmp"
  mv "$R.tmp" "$R"
fi
[[ -f $R/$APP_SUBDIR/manage.py ]] || die "$APP_SUBDIR/manage.py not in $SHA"

# 2) 의존성(서버용 requirements는 release 안에 있어 코드와 같이 버전 관리된다).
as_haven "$H/venv/bin/pip" install -q --disable-pip-version-check -r "$R/안민수/server/requirements.txt"

# 3) 환경 파일: 비밀값을 모두 읽은 뒤에 한 번에 바꾼다(중간 실패 시 기존 파일 유지).
SECRET_KEY=$(secret django/secret_key)
APP_PW=$(secret db/app_password)
OWNER_PW=$(secret db/owner_password)
# HTTPS 도메인(https:// origin)이 있으면 앱이 ALB의 X-Forwarded-Proto를 믿고 쿠키에 Secure를 붙인다
# (요찬 #51, 앱계약 1.2.1). 없으면(로컬·HTTP 시험) 0. 값을 항상 써서 무엇으로 떴는지 파일에서 보이게 한다.
HTTPS_ON=0; [[ ${CSRF_TRUSTED_ORIGINS:-} == https://* ]] && HTTPS_ON=1
# 시험 메일(앱계약 1.2·결정 E6): site.conf에 MAIL_FROM이 있으면 ses·발신 주소·리전을 같이 쓰고, 없으면 console(보내지 않음).
# 주소 형식이 이상하면 아무것도 바꾸기 전에 멈춘다.
MAIL_LINES=$(mail_env_lines "${MAIL_FROM:-}" "$AWS_REGION") || die "MAIL_FROM in /etc/haven/site.conf is invalid (nothing switched)"
# 보호 메모 키 환경값(A-D3, 앱계약 1.2·10.5): site.conf의 NOTE_KEY_ACTIVE·VERSIONS를 옮겨 쓰고 리전은 AWS_REGION.
# 둘 다 없으면(키 생성 전) 리전 줄만. 한쪽만·형식·중복·ACTIVE 미포함이면 바꾸기 전에 멈춘다. 앱도 migrate 전에 같은 검사를 한다.
NOTE_LINES=$(note_key_env_lines "${NOTE_KEY_ACTIVE:-}" "${NOTE_KEY_VERSIONS:-}" "$AWS_REGION") \
  || die "NOTE_KEY_ACTIVE/NOTE_KEY_VERSIONS in /etc/haven/site.conf are invalid (nothing switched)"
# DB TLS(A-D6, TLS-08): DB_HOST가 이름(db.haven.internal)이면 verify-full과 CA 경로 두 줄을 쓴다.
# CA 파일 지문이 site.conf의 DB_CA_SHA256과 다르거나, 이름이 DB_PRIVATE_IP로 풀리지 않으면 바꾸기 전에 멈춘다.
# DB_HOST가 IP이고 지문이 없으면 TLS 적용 전 상태라 두 줄을 쓰지 않는다(앱 TLS 코드가 들어오면 앱이 시작을 거부해 알 수 있다).
TLS_LINES=$(tls_env_lines "$DB_HOST" /etc/haven/tls/haven-ca.crt "${DB_CA_SHA256:-}") \
  || die "DB TLS settings are not ready (nothing switched). See docs: 이민성/db1_TLS_적용순서_초안.md"
if [[ -n $TLS_LINES ]]; then
  resolves_to "$DB_HOST" "${DB_PRIVATE_IP:-}" || die "$DB_HOST does not resolve to DB_PRIVATE_IP: run web-setup.sh again (nothing switched)"
else
  is_local_db_host "$DB_HOST" || echo "NOTE: DB TLS is not configured yet (DB_HOST is an IP). haven.env gets no DB_SSL* lines"
fi
# mTLS(3주, A-D6 12/08 변경): site.conf의 DB_MTLS=1이면 두 계정 클라이언트 인증서를 모두 점검하고, haven.env에는 haven_app 한 쌍을 쓴다.
# 한 쌍이라도 틀리면(없음·키 권한·CN·clientAuth·만료·짝·우리 CA 서명) 바꾸기 전에 멈춘다. 빈 값·0이면 지금처럼 비밀번호만.
TLS_DIR=/etc/haven/tls
MTLS_LINES=$(mtls_env_lines "${DB_MTLS:-}" "$([[ -n $TLS_LINES ]] && echo 1 || echo 0)" "$TLS_DIR" "$TLS_DIR/haven-ca.crt") \
  || die "DB client certificates are not ready (nothing switched). See: 이민성/심화TODO.md 3주 mTLS"
umask 027
cat > /etc/haven/haven.env.new <<EOF
DJANGO_SECRET_KEY=$SECRET_KEY
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=$ALLOWED_HOSTS
DB_NAME=haven
DB_USER=haven_app
DB_PASSWORD=$APP_PW
DB_HOST=$DB_HOST
HAVEN_UPLOAD_DIR=$H/uploads
${CSRF_TRUSTED_ORIGINS:+DJANGO_CSRF_TRUSTED_ORIGINS=$CSRF_TRUSTED_ORIGINS}
DJANGO_HTTPS=$HTTPS_ON
$MAIL_LINES
$NOTE_LINES
$TLS_LINES
$MTLS_LINES
EOF
chgrp haven /etc/haven/haven.env.new && mv /etc/haven/haven.env.new /etc/haven/haven.env
umask 022

# 4) migrate는 haven_owner로(haven_app은 테이블을 만들 수 없다). 앱 계정 접속은 check로 확인.
# 비밀번호는 셸 변수 → 환경으로만 넘긴다(명령 인자에 남지 않게).
# mTLS가 켜져 있으면 인증서 한 쌍도 그 계정의 것으로 덮어쓴다. 안 그러면 owner가 app 인증서로 붙어 CN이 달라 거부된다.
manage() {  # manage <db 계정> <비밀번호> <manage.py 인자...>
  local u=$1 p=$2; shift 2
  [[ $u =~ ^haven_(app|owner)$ ]] || die "manage: unknown DB user $u"
  (cd "$R/$APP_SUBDIR" && set -a && source /etc/haven/haven.env && DB_USER=$u && DB_PASSWORD=$p \
    && { [[ -z $MTLS_LINES ]] || { DB_SSLCERT=$TLS_DIR/$u.crt && DB_SSLKEY=$TLS_DIR/$u.key; }; } && set +a \
    && runuser -u haven -- "$H/venv/bin/python" manage.py "$@")
}
manage haven_owner "$OWNER_PW" migrate --noinput || die "migrate failed (nothing switched)"
manage haven_app "$APP_PW" shell -c "from django.contrib.auth import get_user_model as U; U().objects.exists()" \
  || die "haven_app cannot read migrated tables (nothing switched)"

# 5) 전환 후 확인. 실패하면 이전 release로 되돌린다.
PREV=$(readlink -f "$H/current" 2>/dev/null || true)
ln -sfn "$R" "$H/current.new" && mv -T "$H/current.new" "$H/current"
systemctl restart haven
healthy() {
  local i
  for i in $(seq 15); do
    [[ $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1/healthz) == 200 ]] && return 0
    sleep 1
  done
  return 1
}
if healthy; then
  log ok; echo "OK  deployed $SHA"
else
  if [[ -n $PREV && $PREV != "$R" && -d $PREV ]]; then
    ln -sfn "$PREV" "$H/current.new" && mv -T "$H/current.new" "$H/current"
    systemctl restart haven
    if healthy; then rb="rolled back to $(basename "$PREV"), healthy"; else rb="rolled back to $(basename "$PREV") BUT IT IS ALSO UNHEALTHY"; fi
    log "FAILED, $rb"
    die "health check failed; $rb (migrations NOT reverted). See: journalctl -u haven"
  fi
  log "FAILED, no previous release"
  die "health check failed and no previous release to roll back to. See: journalctl -u haven"
fi
