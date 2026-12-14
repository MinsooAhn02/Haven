#!/usr/bin/env bash
# web-1에서 root로 실행: DB_HOST=<db-1 사설 IP> ALLOWED_HOSTS=<도메인 또는 ALB 이름[,..]> bash web-setup.sh
#   선택: CSRF_TRUSTED_ORIGINS=https://<도메인>  MAIL_FROM=<SES 인증 발신 주소>(시험 메일, 비우면 보내지 않음)
#   DB TLS(심화 A-D5·A-D6, 12/10부터): DB_HOST=db.haven.internal DB_PRIVATE_IP=<db-1 사설 IP>
#        DB_CA_SHA256=<권혁민이 따로 보낸 CA 지문> DB_CA_FILE=<받은 CA 공개 인증서 경로(처음·교체 때만)>
#        → CA를 /etc/haven/tls/haven-ca.crt에 두고, /etc/hosts에 이름 한 줄을 넣는다.
#   보호 메모 키(A-D3, 키를 만든 뒤): NOTE_KEY_ACTIVE=v1 NOTE_KEY_VERSIONS=v1 (교체 중에는 v2 / v1,v2)
#        지금 site.conf의 NOTE_KEY_VERSIONS에 있던 버전을 빼면 멈춘다(그 버전 메모가 500). note_rekey 뒤 일부러 뺄 때만 ALLOW_KEY_DROP=1
#        키 교체를 되돌릴 때(v1,v2 → v1)도 같다: v2로 저장된 메모가 없을 때만 ALLOW_KEY_DROP=1로 되돌린다
#   mTLS(3주, A-D6 12/08 변경): DB_MTLS=1 → /etc/haven/tls의 haven_app·haven_owner 인증서 한 쌍씩을 점검하고 site.conf에 남긴다.
#        인증서(.crt)는 먼저 root:haven 644로 넣어 둔다(키는 web-1에서 만들어 haven:600으로 이미 있음). 끄려면 DB_MTLS=0
#        (db-1을 먼저 DB_TLS=require로 되돌린 뒤. 순서는 이민성/심화TODO.md 3주 mTLS)
#   다시 실행할 때 기존 site.conf에 있던 CSRF_TRUSTED_ORIGINS·MAIL_FROM·DB_PRIVATE_IP·DB_CA_SHA256·NOTE_KEY_*·DB_MTLS를
#   빠뜨리면 멈춘다(지우려면 ALLOW_CLEAR=1). REPO_URL·APP_SUBDIR·STATIC_SUBDIR는 빠뜨리면 기본값으로 덮이니 쓰던 값을 넘긴다.
# Python venv, 비root 실행 계정 haven, Gunicorn(systemd, 127.0.0.1:8000), Nginx(:80) 준비.
# 앱 코드는 넣지 않는다(deploy.sh가 함). 여러 번 실행해도 같은 결과.
source "$(dirname "$0")/common.sh"
source "$(dirname "$0")/site-lib.sh"

need DB_HOST
need ALLOWED_HOSTS
REPO_URL="${REPO_URL:-git@github.com:MinsooAhn02/Haven.git}"
APP_SUBDIR="${APP_SUBDIR:-신요찬/app}"
STATIC_SUBDIR="${STATIC_SUBDIR:-노푸른/static}"
HEALTH_HOST="${ALLOWED_HOSTS%%,*}"   # ALB 상태 검사는 Host가 서버 IP라 Django가 400을 낸다. 첫 허용 Host로 바꿔 넘긴다.
[[ $HEALTH_HOST =~ ^[A-Za-z0-9.-]+$ ]] || die "first ALLOWED_HOSTS entry is not a host name: $HEALTH_HOST"
H=/srv/haven
MAIL_FROM="${MAIL_FROM:-}"
# 아무것도 설치·변경하기 전에 입력부터 확인한다.
mail_env_lines "$MAIL_FROM" "$AWS_REGION" >/dev/null || die "MAIL_FROM is not a valid address: $MAIL_FROM"
keep_or_die CSRF_TRUSTED_ORIGINS "${CSRF_TRUSTED_ORIGINS:-}" /etc/haven/site.conf || die "stopped before changing anything"
keep_or_die MAIL_FROM "$MAIL_FROM" /etc/haven/site.conf || die "stopped before changing anything"
DB_PRIVATE_IP="${DB_PRIVATE_IP:-}"; DB_CA_SHA256="${DB_CA_SHA256:-}"; DB_CA_FILE="${DB_CA_FILE:-}"
NOTE_KEY_ACTIVE="${NOTE_KEY_ACTIVE:-}"; NOTE_KEY_VERSIONS="${NOTE_KEY_VERSIONS:-}"; DB_MTLS="${DB_MTLS:-}"
CA_DST=/etc/haven/tls/haven-ca.crt
for k in DB_PRIVATE_IP DB_CA_SHA256 NOTE_KEY_ACTIVE NOTE_KEY_VERSIONS DB_MTLS; do
  keep_or_die "$k" "${!k}" /etc/haven/site.conf || die "stopped before changing anything"
done
note_key_env_lines "$NOTE_KEY_ACTIVE" "$NOTE_KEY_VERSIONS" "$AWS_REGION" >/dev/null || die "stopped before changing anything"
note_key_versions_keep "$NOTE_KEY_VERSIONS" /etc/haven/site.conf || die "stopped before changing anything"
[[ -z $DB_PRIVATE_IP ]] || is_ipv4 "$DB_PRIVATE_IP" || die "DB_PRIVATE_IP is not an IPv4 address: $DB_PRIVATE_IP"
if [[ -n $DB_CA_SHA256 ]]; then
  DB_CA_SHA256=$(sha256_norm "$DB_CA_SHA256") || die "stopped before changing anything"
fi
if [[ -n $DB_CA_FILE ]]; then
  # 받은 CA는 따로 받은 지문과 대조하고, CA 인증서(CA:TRUE)인지 본다. 다르면 아무것도 바꾸지 않는다.
  [[ -n $DB_CA_SHA256 ]] || die "DB_CA_FILE needs DB_CA_SHA256 (the fingerprint 권혁민 sent separately)"
  [[ $(cert_sha256 "$DB_CA_FILE") == "$DB_CA_SHA256" ]] || die "DB_CA_FILE fingerprint does not match DB_CA_SHA256 (stopped before changing anything)"
  openssl x509 -in "$DB_CA_FILE" -noout -ext basicConstraints 2>/dev/null | grep -q 'CA:TRUE' \
    || die "DB_CA_FILE is not a CA certificate (basicConstraints CA:TRUE missing)"
fi
if is_host_name "$DB_HOST"; then
  # 이름으로 접속하면 TLS다(tls_env_lines). 이름을 풀 IP와 CA가 모두 있어야 한다.
  [[ -n $DB_PRIVATE_IP && -n $DB_CA_SHA256 ]] || die "DB_HOST=$DB_HOST needs DB_PRIVATE_IP and DB_CA_SHA256"
  [[ -n $DB_CA_FILE ]] || [[ $(cert_sha256 "$CA_DST" 2>/dev/null) == "$DB_CA_SHA256" ]] \
    || die "no DB_CA_FILE given and $CA_DST is missing or does not match DB_CA_SHA256"
  hosts_render /etc/hosts "$DB_HOST" "$DB_PRIVATE_IP" >/dev/null || die "stopped before changing anything"
elif ! is_ipv4 "$DB_HOST"; then
  die "DB_HOST must be db-1's IPv4 address or its certificate name (db.haven.internal): $DB_HOST"
elif [[ -n $DB_CA_SHA256 ]]; then
  # IP로는 인증서 이름 검증이 반드시 실패한다. TLS를 일부러 되돌릴 때는 DB_CA_SHA256= ALLOW_CLEAR=1 로 지운다.
  die "DB_HOST is an IP but DB_CA_SHA256 is set. Use DB_HOST=db.haven.internal, or clear it with DB_CA_SHA256= ALLOW_CLEAR=1 to roll back"
fi
# mTLS: DB TLS(이름 접속)일 때만, 두 계정 인증서가 모두 맞을 때만 켠다. deploy.sh도 배포 때 같은 검사를 다시 한다.
mtls_env_lines "$DB_MTLS" "$(is_host_name "$DB_HOST" && echo 1 || echo 0)" /etc/haven/tls "${DB_CA_FILE:-$CA_DST}" >/dev/null \
  || die "stopped before changing anything"

apt-get update -q
DEBIAN_FRONTEND=noninteractive apt-get install -yq python3-venv nginx git curl
command -v aws >/dev/null || snap install aws-cli --classic

id haven >/dev/null 2>&1 || useradd --system --home-dir "$H" --shell /usr/sbin/nologin haven
install -d -o haven -g haven -m 755 "$H" "$H/releases"   # 755: nginx(www-data)가 static을 읽어야 함
install -d -o haven -g haven -m 700 "$H/.ssh"
# 첨부 원본(3회차, 앱계약 HAVEN_UPLOAD_DIR). Nginx는 직접 제공하지 않는다: 다운로드는 앱이 권한 확인 후.
install -d -o haven -g haven -m 750 "$H/uploads"
install -d -o root -g haven -m 750 /etc/haven
[[ -x $H/venv/bin/python ]] || runuser -u haven -- python3 -m venv "$H/venv"

# 읽기 전용 deploy key. 개인키는 이 서버 밖으로 나가지 않는다. 공개키만 GitHub에 등록.
[[ -f $H/.ssh/id_ed25519 ]] || runuser -u haven -- ssh-keygen -q -t ed25519 -N '' \
  -C "haven web-1 deploy key (read-only)" -f "$H/.ssh/id_ed25519"
# GitHub 공식 호스트 키를 고정한다(처음 접속 때 가짜 서버를 믿지 않게). 틀리면 git이 접속을 거부한다.
echo 'github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl' \
  | install -o haven -g haven -m 644 /dev/stdin "$H/.ssh/known_hosts"
# sg-web outbound는 80·443만 연다(민성 설계 4.2). GitHub SSH를 443(ssh.github.com)으로 돌린다.
# 22로 가면 연결 시간 초과. 호스트 키는 같아서 HostKeyAlias로 위 known_hosts 줄을 그대로 쓴다.
printf 'Host github.com\n  HostName ssh.github.com\n  Port 443\n  HostKeyAlias github.com\n' \
  | install -o haven -g haven -m 600 /dev/stdin "$H/.ssh/config"

# deploy.sh가 읽는 비밀 아닌 설정. 비밀값은 deploy.sh가 배포 때 SSM에서 읽어 haven.env에 쓴다.
cat > /etc/haven/site.conf <<EOF
DB_HOST=$DB_HOST
ALLOWED_HOSTS=$ALLOWED_HOSTS
REPO_URL=$REPO_URL
APP_SUBDIR=$APP_SUBDIR
PARAM_PREFIX=$PARAM_PREFIX
CSRF_TRUSTED_ORIGINS=${CSRF_TRUSTED_ORIGINS:-}
AWS_REGION=$AWS_REGION
MAIL_FROM=$MAIL_FROM
DB_PRIVATE_IP=$DB_PRIVATE_IP
DB_CA_SHA256=$DB_CA_SHA256
NOTE_KEY_ACTIVE=$NOTE_KEY_ACTIVE
NOTE_KEY_VERSIONS=$NOTE_KEY_VERSIONS
DB_MTLS=$DB_MTLS
EOF
chmod 640 /etc/haven/site.conf; chgrp haven /etc/haven/site.conf

# DB TLS 신뢰 CA(공개 인증서). 앱 실행 계정 haven이 읽는다. CA 개인키는 이 서버에 두지 않는다(A-D5).
install -d -o root -g haven -m 750 /etc/haven/tls
if [[ -n $DB_CA_FILE ]]; then
  install -o root -g root -m 644 "$DB_CA_FILE" "$CA_DST.new" && mv -f "$CA_DST.new" "$CA_DST"
  [[ $(cert_sha256 "$CA_DST") == "$DB_CA_SHA256" ]] || die "installed $CA_DST does not match DB_CA_SHA256"
fi
# db-1 내부 이름(A-D5): 우리 표식이 붙은 한 줄만 관리한다. 바뀐 게 있을 때만 쓰고, 이전 파일은 .haven-prev로 남긴다.
if is_host_name "$DB_HOST"; then
  HOSTS_NEW=$(mktemp)
  hosts_render /etc/hosts "$DB_HOST" "$DB_PRIVATE_IP" > "$HOSTS_NEW" || die "hosts update failed"
  if ! cmp -s "$HOSTS_NEW" /etc/hosts; then
    cp -p /etc/hosts /etc/hosts.haven-prev && cat "$HOSTS_NEW" > /etc/hosts
  fi
  rm -f "$HOSTS_NEW"
  resolves_to "$DB_HOST" "$DB_PRIVATE_IP" || die "/etc/hosts updated but $DB_HOST still does not resolve to DB_PRIVATE_IP"
fi

cat > /etc/systemd/system/haven.service <<EOF
[Unit]
Description=Haven Django (Gunicorn)
After=network-online.target
Wants=network-online.target

[Service]
User=haven
Group=haven
WorkingDirectory=$H/current/$APP_SUBDIR
EnvironmentFile=/etc/haven/haven.env
ExecStart=$H/venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 3 --access-logfile -
Restart=on-failure
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=$H/uploads

[Install]
WantedBy=multi-user.target
EOF
# 첨부 정리(앱계약 E4): 끊긴 업로드 예약·삭제 대기·남은 임시 파일을 하루 한 번 정리. 실패가 남으면 명령이 1을 내서 journal에 남는다.
cat > /etc/systemd/system/haven-cleanup.service <<EOF
[Unit]
Description=Haven attachment cleanup
ConditionPathExists=$H/current

[Service]
Type=oneshot
User=haven
Group=haven
WorkingDirectory=$H/current/$APP_SUBDIR
EnvironmentFile=/etc/haven/haven.env
ExecStart=$H/venv/bin/python manage.py cleanup_attachments
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=$H/uploads
EOF
cat > /etc/systemd/system/haven-cleanup.timer <<EOF
[Unit]
Description=Run Haven attachment cleanup daily

[Timer]
OnCalendar=*-*-* 04:00:00
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable haven >/dev/null   # 시작은 첫 deploy 때
systemctl enable --now haven-cleanup.timer >/dev/null

# 본문 한도(앱계약 E3): 정확한 한도는 앱이 건다(글 8,192 / 첨부 업로드 2,162,688바이트 → 413 + 요청 로그).
# Nginx는 그보다 조금 크게 잡아 경계값 요청은 앱까지 보내고(혁민 APP-11 시험·로그 대조), 훨씬 큰 요청만 앱 앞에서 끊는다.
#
# 접근 로그 요청 식별자(조장 결정 11/13, 혁민 방안): WAF·ALB ↔ Nginx ↔ 앱 로그를 같은 요청으로 잇는다.
#   trace=  X-Amzn-Trace-Id의 Root(ALB가 붙임, WAF 로그의 같은 값과 대조)
#   rid=    앱이 돌려주는 X-Request-ID(앱 로그 request_id와 같음). Nginx가 직접 끊은 요청(큰 413·static)은 -
#   cid=/run= X-Haven-Request-ID / X-Haven-Run-ID(혁민 CLI). 클라이언트가 마음대로 넣는 값이라 앱과 같은 형식만 남기고 나머지는 -
#   client= X-Forwarded-For의 마지막 값 = ALB가 본 실제 접속 IP(앞 값들은 클라이언트가 위조할 수 있어 남기지 않음)
# 앞부분은 기본 combined 형식 그대로라 기존 조회(CloudWatch /haven/web nginx-access)는 그대로 읽힌다.
# 헤더 값의 따옴표·제어 문자는 Nginx가 \xHH로 바꿔 쓰므로 줄 바꿈 등으로 로그를 위조할 수 없다.
NGX=/etc/nginx/sites-available/haven
NGX_NEW=$(mktemp)
cat > "$NGX_NEW" <<'EOF'
map $http_x_amzn_trace_id $haven_trace {
    "~*(?:^|;)\s*Root=(?<haven_root>1-[0-9a-f]{8}-[0-9a-f]{24})\s*(?:;|$)" $haven_root;
    default "-";
}
map $http_x_haven_request_id $haven_cid {
    "~^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$" $http_x_haven_request_id;
    default "-";
}
map $http_x_haven_run_id $haven_run {
    "~^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$" $http_x_haven_run_id;
    default "-";
}
map $http_x_forwarded_for $haven_client {
    "~(?:^|,)\s*(?<haven_xff_last>[0-9A-Fa-f.:]{2,45})\s*$" $haven_xff_last;
    default "-";
}
log_format haven '$remote_addr - $remote_user [$time_local] "$request" $status $body_bytes_sent '
                 '"$http_referer" "$http_user_agent" '
                 'trace=$haven_trace rid=$upstream_http_x_request_id cid=$haven_cid run=$haven_run '
                 'client=$haven_client rt=$request_time';
EOF
cat >> "$NGX_NEW" <<EOF
server {
    listen 80 default_server;
    server_name _;
    server_tokens off;
    client_max_body_size 16k;
    access_log /var/log/nginx/access.log haven;

    location /static/ { alias $H/current/$STATIC_SUBDIR/; }

    location ~ ^/posts/[0-9]+/attachments/\$ {
        client_max_body_size 3m;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$http_x_forwarded_proto;
    }

    location = /healthz {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $HEALTH_HOST;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$http_x_forwarded_proto;
    }
}
EOF
# test-wsl.sh 전용: 일부러 깨진 설정을 넣어 아래 되돌리기를 시험한다(운영에서는 쓰지 않음).
[[ ${NGINX_BREAK_FOR_TEST:-} == 1 ]] && echo 'haven_broken_directive_for_test on;' >> "$NGX_NEW"
# 새 설정이 nginx -t를 통과할 때만 바꾼다. 실패하면 이전 파일로 되돌려, 다음 reload·재부팅 때 Nginx가 못 뜨는 일을 막는다.
[[ -f $NGX ]] && cp -p "$NGX" "$NGX.prev"
install -m 644 "$NGX_NEW" "$NGX"; rm -f "$NGX_NEW"
ln -sfn "$NGX" /etc/nginx/sites-enabled/haven
rm -f /etc/nginx/sites-enabled/default
if ! nginx -t -q; then
  if [[ -f $NGX.prev ]]; then mv -f "$NGX.prev" "$NGX"; die "nginx config test failed (previous config restored, nginx not reloaded)"; fi
  rm -f "$NGX" /etc/nginx/sites-enabled/haven   # 처음 설치였으면 깨진 새 파일을 남기지 않는다
  die "nginx config test failed"
fi
rm -f "$NGX.prev"
systemctl enable --now nginx >/dev/null
systemctl reload nginx

echo "OK  web-setup: next, add this public key to GitHub > Settings > Deploy keys (read-only), then run deploy.sh <commit>"
cat "$H/.ssh/id_ed25519.pub"
