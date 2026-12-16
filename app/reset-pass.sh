#!/bin/sh
# Reset the OpenVPN web manager administrator password.
# Usage: sh /etc/openvpn/reset-pass.sh <new-password>
if [ -z "$1" ]; then
  echo "用法: sh /etc/openvpn/reset-pass.sh 新密码"
  exit 1
fi
exec python3 /app/app.py reset-password "$1"
