#!/bin/sh
# 小米 / 红米路由器（原厂固件已解锁 SSH）一键持久化咪咕 hosts 脚本
# 特点：
#   1. 规则落盘在可写持久分区 /data，通过 uci firewall include 实现重启不丢失
#   2. 通过 dnsmasq address=/domain/ip 生效，同时拦截 AAAA 防止 IPv6 绕过
#   3. 可选：若在 /data/bin/ 放入了对应架构的 rtp2httpd 或 udpxy，启用
#      ENABLE_MULTICAST_PROXY=1 时会自动随路由器开机启动（监听 4022 端口）
#
# 用法（先用 scp 上传到路由器 /data/xiaomi_migu_hosts.sh）：
#   sh /data/xiaomi_migu_hosts.sh 39.135.122.182
#   ENABLE_MULTICAST_PROXY=1 IPTV_IFACE=eth0.43 sh /data/xiaomi_migu_hosts.sh 39.135.122.182
#   sh /data/xiaomi_migu_hosts.sh status
#   sh /data/xiaomi_migu_hosts.sh uninstall

set -e

TARGET_HOST="cache.ott.fifalive.itv.cmvideo.cn"
BOOT_SCRIPT="/data/migu_hosts_boot.sh"
CONF_NAME="migu_iptv.conf"
PROXY_PORT="${PROXY_PORT:-4022}"
ENABLE_MULTICAST_PROXY="${ENABLE_MULTICAST_PROXY:-0}"
IPTV_IFACE="${IPTV_IFACE:-}"

is_valid_ipv4() {
    echo "$1" | awk -F. 'NF==4 && $1>=0 && $1<=255 && $2>=0 && $2<=255 && $3>=0 && $3<=255 && $4>=0 && $4<=255 && $1~/^[0-9]+$/ && $2~/^[0-9]+$/ && $3~/^[0-9]+$/ && $4~/^[0-9]+$/ {ok=1} END {exit !ok}'
}

detect_dnsmasq_dir() {
    if [ -d /etc/dnsmasq.d ]; then
        echo "/etc/dnsmasq.d"
    elif [ -d /tmp/dnsmasq.d ]; then
        echo "/tmp/dnsmasq.d"
    else
        echo ""
    fi
}

show_status() {
    echo "=== 持久化自启脚本 ==="
    if [ -f "$BOOT_SCRIPT" ]; then
        ls -l "$BOOT_SCRIPT"
        grep -E 'TARGET_IP=|ENABLE_MULTICAST_PROXY=' "$BOOT_SCRIPT" || true
    else
        echo "未安装：$BOOT_SCRIPT 不存在"
    fi
    echo "=== UCI firewall include ==="
    uci show firewall.migu_hosts 2>/dev/null || echo "未配置 firewall.migu_hosts"
    echo "=== dnsmasq 规则 ==="
    for d in /etc/dnsmasq.d /tmp/dnsmasq.d; do
        if [ -f "$d/$CONF_NAME" ]; then
            echo "$d/$CONF_NAME:"
            cat "$d/$CONF_NAME"
        fi
    done
    echo "=== 本机解析验证 ==="
    nslookup "$TARGET_HOST" 127.0.0.1 2>/dev/null || true
}

do_uninstall() {
    rm -f "$BOOT_SCRIPT" "/etc/dnsmasq.d/$CONF_NAME" "/tmp/dnsmasq.d/$CONF_NAME"
    if grep -q "# migu-iptv-managed" /etc/hosts 2>/dev/null; then
        sed -i '/# migu-iptv-managed/d' /etc/hosts 2>/dev/null || true
    fi
    uci delete firewall.migu_hosts 2>/dev/null || true
    uci commit firewall 2>/dev/null || true
    killall rtp2httpd 2>/dev/null || true
    killall udpxy 2>/dev/null || true
    /etc/init.d/dnsmasq restart 2>/dev/null || true
    echo "已卸载咪咕 hosts 持久化规则并重启 dnsmasq。"
}

do_install() {
    cdn_ip="$1"
    if ! is_valid_ipv4 "$cdn_ip"; then
        echo "错误：请提供有效的 IPv4 地址，例如：sh $0 39.135.122.182" >&2
        exit 1
    fi

    if [ ! -d /data ]; then
        echo "错误：未找到 /data 分区，请确认运行在小米/红米原厂固件（或改用标准 OpenWrt dnsmasq 配置）。" >&2
        exit 1
    fi

    cat > "$BOOT_SCRIPT" <<EOF
#!/bin/sh
TARGET_HOST="$TARGET_HOST"
TARGET_IP="$cdn_ip"
CONF_NAME="$CONF_NAME"
ENABLE_MULTICAST_PROXY="$ENABLE_MULTICAST_PROXY"
PROXY_PORT="$PROXY_PORT"
IPTV_IFACE="$IPTV_IFACE"

DNSMASQ_DIR=""
if [ -d /etc/dnsmasq.d ]; then
    DNSMASQ_DIR="/etc/dnsmasq.d"
elif [ -d /tmp/dnsmasq.d ]; then
    DNSMASQ_DIR="/tmp/dnsmasq.d"
fi

if [ -n "\$DNSMASQ_DIR" ]; then
    cat > "\$DNSMASQ_DIR/\$CONF_NAME" <<CONF
address=/\$TARGET_HOST/\$TARGET_IP
CONF
    /etc/init.d/dnsmasq restart >/dev/null 2>&1 || /etc/init.d/dnsmasq reload >/dev/null 2>&1 || true
else
    sed -i '/# migu-iptv-managed/d' /etc/hosts 2>/dev/null || true
    echo "\$TARGET_IP \$TARGET_HOST # migu-iptv-managed" >> /etc/hosts
    /etc/init.d/dnsmasq restart >/dev/null 2>&1 || true
fi

# 可选：若启用了组播转单播且已手动上传对应架构二进制到 /data/bin/
if [ "\$ENABLE_MULTICAST_PROXY" = "1" ]; then
    if [ -x /data/bin/rtp2httpd ]; then
        killall rtp2httpd 2>/dev/null || true
        if [ -n "\$IPTV_IFACE" ]; then
            /data/bin/rtp2httpd -l "\$PROXY_PORT" -u "\$IPTV_IFACE" >/tmp/rtp2httpd.log 2>&1 &
        else
            /data/bin/rtp2httpd -l "\$PROXY_PORT" >/tmp/rtp2httpd.log 2>&1 &
        fi
    elif [ -x /data/bin/udpxy ]; then
        killall udpxy 2>/dev/null || true
        if [ -n "\$IPTV_IFACE" ]; then
            /data/bin/udpxy -p "\$PROXY_PORT" -m "\$IPTV_IFACE" -B 2Mb -c 10 >/tmp/udpxy.log 2>&1 &
        else
            /data/bin/udpxy -p "\$PROXY_PORT" -B 2Mb -c 10 >/tmp/udpxy.log 2>&1 &
        fi
    fi
fi
EOF
    chmod +x "$BOOT_SCRIPT"

    # 注册小米原厂最稳定的重启自启（firewall include）
    uci set firewall.migu_hosts=include
    uci set firewall.migu_hosts.type='script'
    uci set firewall.migu_hosts.path="$BOOT_SCRIPT"
    uci set firewall.migu_hosts.enabled='1'
    uci commit firewall

    # 立即执行一次使配置生效
    sh "$BOOT_SCRIPT"

    echo "配置完成！$TARGET_HOST -> $cdn_ip"
    echo "重启路由器后仍会自动生效。查看状态：sh $0 status"
}

case "${1:-}" in
    status)
        show_status
        ;;
    uninstall|remove)
        do_uninstall
        ;;
    "")
        echo "用法："
        echo "  sh $0 <移动CDN_IP>    安装并持久化咪咕 hosts"
        echo "  sh $0 status          查看当前状态"
        echo "  sh $0 uninstall       卸载规则"
        exit 1
        ;;
    *)
        do_install "$1"
        ;;
esac
