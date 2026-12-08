#!/bin/bash
# OpenVPN 用户名密码验证 (via-file, 凭据在 $1 临时文件: 第一行 username, 第二行 password)
# accounts.tsv: username\tpass_hash\texpire_ts\tgroup\tfixed_ip\tmax_online\tname\tenabled
AUF="$1"
if [ -z "$AUF" ] || [ ! -f "$AUF" ]; then exit 1; fi
username=$(head -1 "$AUF" | tr -d '\r\n')
password=$(sed -n '2p' "$AUF" | tr -d '\r\n')
[ -z "$username" ] && exit 1
ACCOUNTS=/etc/openvpn/accounts.tsv
[ -f "$ACCOUNTS" ] || exit 1
TAB=$(printf '\t')
line=$(grep "^${username}${TAB}" "$ACCOUNTS" | head -1)
[ -z "$line" ] && exit 1
# 停用账号(第8列 enabled=0)拒绝登录
enabled=$(echo "$line" | cut -d"$TAB" -f8)
[ "$enabled" = "0" ] && exit 1
expected=$(echo "$line" | cut -d"$TAB" -f2)
actual=$(printf '%s' "$password" | sha256sum | cut -d' ' -f1)
[ "$expected" = "$actual" ] || exit 1
expire_ts=$(echo "$line" | cut -d"$TAB" -f3)
if [ -n "$expire_ts" ] && [ "$expire_ts" != "0" ]; then
    now=$(date +%s)
    if [ "$now" -gt "$expire_ts" ]; then exit 1; fi
fi
exit 0
