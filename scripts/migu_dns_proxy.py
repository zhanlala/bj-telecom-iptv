#!/usr/bin/env python3
"""极简局域网 DNS 转发器（纯 Python 标准库，零依赖）。

专为 TP-Link / 华为 / 未开 SSH 小米等原厂后台无法自定义 hosts 的家用路由器设计：
  - 仅劫持 cache.ott.fifalive.itv.cmvideo.cn：
      * A 记录直接返回指定的移动异网 CDN IPv4
      * AAAA 记录返回空 NOERROR，防止北京电信双栈 IPv6 设备绕过 IPv4 hosts
  - 其他全部域名原样透明转发给上游 DNS（默认阿里 DNS 223.5.5.5）

用法示例：
  python scripts/migu_dns_proxy.py --ip 39.135.122.182
  python scripts/migu_dns_proxy.py                        # 自动通过阿里 DoH 查询移动异网 CDN IP
  python scripts/migu_dns_proxy.py --ip 39.135.122.182 --port 53 --upstream 223.5.5.5

路由器侧配置：
  在 TP-Link / 小米路由器后台的「DHCP 服务器」设置中，将「首选 DNS」改为运行本脚本的
  局域网设备 IP（例如 192.168.1.100），「备用 DNS」留空或填同一 IP，保存后电视/手机重连 Wi-Fi 即可。
"""
import argparse
import json
import socket
import struct
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

TARGET_HOST = 'cache.ott.fifalive.itv.cmvideo.cn'
CDN_DOMAIN = 'base-v4v6-cm-miguvideo.e.cdn.chinamobile.com'
FALLBACK_IP = '39.135.122.182'


def doh_first_ipv4(domain):
    url = 'https://dns.alidns.com/resolve?name=%s&type=1' % domain
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={'Accept': 'application/dns-json'})
    with opener.open(req, timeout=8) as resp:
        answers = json.load(resp).get('Answer', [])
    for a in answers:
        if a.get('type') == 1 and not str(a.get('data', '')).startswith('1.1.1.'):
            return a['data']
    return None


def parse_question(packet):
    """解析 DNS 请求的第一个 Question，返回 (qname_lower, qtype, qclass, question_end_offset)。"""
    if len(packet) < 12:
        return None
    qdcount = struct.unpack('!H', packet[4:6])[0]
    if qdcount < 1:
        return None
    labels = []
    pos = 12
    length = len(packet)
    while pos < length:
        llen = packet[pos]
        if llen == 0:
            pos += 1
            break
        if (llen & 0xC0) != 0:
            # 异常压缩指针直接透传给上游
            return None
        pos += 1
        if pos + llen > length:
            return None
        labels.append(packet[pos:pos + llen].decode('ascii', 'ignore'))
        pos += llen
    else:
        return None
    if pos + 4 > length:
        return None
    qtype, qclass = struct.unpack('!HH', packet[pos:pos + 4])
    return '.'.join(labels).lower(), qtype, qclass, pos + 4


def build_dns_response(packet, q_end, ipv4=None, ttl=300):
    """构造标准 DNS 响应；ipv4 为 None 时返回空 NOERROR（用于拦截 AAAA）。"""
    txid = packet[:2]
    req_flags = struct.unpack('!H', packet[2:4])[0]
    rd = req_flags & 0x0100
    # QR=1, Opcode=0, AA=0, TC=0, RD=req_rd, RA=1, Z=0, RCODE=0
    resp_flags = 0x8080 | rd
    question = packet[12:q_end]
    if ipv4 is None:
        header = txid + struct.pack('!HHHHH', resp_flags, 1, 0, 0, 0)
        return header + question
    header = txid + struct.pack('!HHHHH', resp_flags, 1, 1, 0, 0)
    # 指向偏移 12 的域名压缩指针 0xC00C，TYPE=A(1), CLASS=IN(1), TTL, RDLENGTH=4
    answer = struct.pack('!HHHLH', 0xC00C, 1, 1, ttl, 4) + socket.inet_aton(ipv4)
    return header + question + answer


def forward_upstream(packet, upstream_host, upstream_port, timeout=3.0):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.sendto(packet, (upstream_host, upstream_port))
        resp, _ = s.recvfrom(4096)
        return resp


def get_local_lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('223.5.5.5', 53))
            return s.getsockname()[0]
    except OSError:
        return '<本机局域网IP>'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')

    ap = argparse.ArgumentParser(description='局域网极简 DNS 转发器（仅重写咪咕 CDN 域名）')
    ap.add_argument('--ip', default=None, help='咪咕移动 CDN IPv4（不填则自动通过阿里 DoH 查询）')
    ap.add_argument('--listen', default='0.0.0.0', help='监听地址，默认 0.0.0.0')
    ap.add_argument('--port', type=int, default=53, help='监听 UDP 端口，默认 53')
    ap.add_argument('--upstream', default='223.5.5.5', help='上游 DNS 地址，默认 223.5.5.5')
    ap.add_argument('--upstream-port', type=int, default=53, help='上游 DNS 端口，默认 53')
    ap.add_argument('--ttl', type=int, default=300, help='重写记录 TTL 秒数，默认 300')
    ap.add_argument('--verbose', action='store_true', help='打印命中与转发日志')
    args = ap.parse_args()

    target_ip = args.ip
    if not target_ip:
        try:
            target_ip = doh_first_ipv4(CDN_DOMAIN)
        except Exception:
            target_ip = None
        if target_ip:
            print('自动通过阿里 DoH 获取到移动 CDN IP：%s' % target_ip)
        else:
            target_ip = FALLBACK_IP
            print('自动查询失败，回退默认 IP：%s（建议先运行 python build.py --find-ip 测速）' % target_ip)

    try:
        socket.inet_aton(target_ip)
    except OSError:
        sys.exit('无效的 IPv4 地址：%s' % target_ip)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((args.listen, args.port))
    except OSError as e:
        sys.exit('绑定 %s:%d 失败：%s\n提示：Linux/macOS 监听 53 端口需 sudo；Windows 需管理员权限且端口未被占用。' % (args.listen, args.port, e))

    lan_ip = get_local_lan_ip()
    print('DNS 转发器已启动：%s:%d -> 上游 %s:%d' % (args.listen, args.port, args.upstream, args.upstream_port))
    print('域名重写规则：%s -> %s（AAAA 返回空 NOERROR 防 IPv6 绕过）' % (TARGET_HOST, target_ip))
    if args.port == 53:
        print('路由器 DHCP 设置：首选 DNS 填 %s，备用 DNS 留空（或同填 %s）' % (lan_ip, lan_ip))
    print('按 Ctrl+C 停止。', flush=True)

    pool = ThreadPoolExecutor(max_workers=32)

    def handle(data, addr):
        parsed = parse_question(data)
        if parsed:
            qname, qtype, qclass, q_end = parsed
            if qname == TARGET_HOST and qclass == 1:
                if qtype == 1:  # A
                    resp = build_dns_response(data, q_end, ipv4=target_ip, ttl=args.ttl)
                    sock.sendto(resp, addr)
                    if args.verbose:
                        print('[HIT A]    %s -> %s (%s)' % (addr[0], target_ip, qname), flush=True)
                    return
                if qtype == 28:  # AAAA -> NODATA
                    resp = build_dns_response(data, q_end, ipv4=None, ttl=args.ttl)
                    sock.sendto(resp, addr)
                    if args.verbose:
                        print('[HIT AAAA] %s -> NODATA (%s)' % (addr[0], qname), flush=True)
                    return
        try:
            resp = forward_upstream(data, args.upstream, args.upstream_port)
            sock.sendto(resp, addr)
        except OSError as e:
            if args.verbose:
                print('[FWD ERR]  %s: %s' % (addr[0], e), flush=True)

    try:
        while True:
            data, addr = sock.recvfrom(4096)
            pool.submit(handle, data, addr)
    except KeyboardInterrupt:
        print('\n已停止。')
    finally:
        pool.shutdown(wait=False)
        sock.close()


if __name__ == '__main__':
    main()
