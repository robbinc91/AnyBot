#!/bin/sh
# Renders /etc/nginx/nginx.conf from the template, setting client_max_body_size
# from MAX_UPLOAD_BYTES (preferred) or MAX_UPLOAD_MB, plus 1 MiB of overhead.
set -eu

MIB=1048576

if [ -n "${NGINX_CLIENT_MAX_BODY_SIZE:-}" ]; then
  size="${NGINX_CLIENT_MAX_BODY_SIZE}"
elif [ -n "${MAX_UPLOAD_MB:-}" ]; then
  size="$((MAX_UPLOAD_MB + 1))m"
else
  bytes="${MAX_UPLOAD_BYTES:-26214400}"
  case "$bytes" in
    ''|*[!0-9]*) echo "MAX_UPLOAD_BYTES must be an integer, got: $bytes" >&2; exit 1 ;;
  esac
  size="$(( (bytes + MIB - 1) / MIB + 1 ))m"
fi

export CLIENT_MAX_BODY_SIZE="$size"
echo "nginx: client_max_body_size=${CLIENT_MAX_BODY_SIZE}"

mkdir -p /tmp/nginx
envsubst '${CLIENT_MAX_BODY_SIZE}' \
  < /etc/nginx/nginx.conf \
  > /tmp/nginx/nginx.conf

nginx -t -c /tmp/nginx/nginx.conf
exec nginx -c /tmp/nginx/nginx.conf -g 'daemon off;'
