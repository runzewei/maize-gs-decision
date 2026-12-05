#!/usr/bin/env bash
# Trial certificate for the campus IP gateway. Replace with a trusted certificate when available.
set -euo pipefail
cd "$(dirname "$0")"
ip="${1:-10.129.19.254}"
[[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo '需要 IPv4 地址' >&2; exit 2; }
mkdir -p certs
if [[ -e certs/fullchain.pem || -e certs/privkey.pem ]]; then
  echo '证书已存在；请先检查 certs/，脚本不会覆盖。' >&2
  exit 2
fi
openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 90 \
  -keyout certs/privkey.pem -out certs/fullchain.pem \
  -subj "/CN=$ip" -addext "subjectAltName=IP:$ip" \
  -addext 'extendedKeyUsage=serverAuth'
chmod 600 certs/privkey.pem
echo "已生成 $ip 的 90 天测试证书。浏览器不会自动信任自签名证书。"
openssl x509 -in certs/fullchain.pem -noout -fingerprint -sha256
