#!/usr/bin/env python3
"""由 bj_channels.txt 和 migu_channels.txt 生成北京电信 IPTV + 咪咕整合列表。

常用命令：
    python build.py
        生成全部默认列表：multicast / udpxy / multicast-alt（各含 .m3u 与 .txt）
    python build.py --proxy http://192.168.2.1:10000/udp/ -o my-iptv
        按自家路由器 udpxy / rtp2httpd 地址生成 my-iptv.m3u 与 my-iptv.txt
    python build.py --proxy http://192.168.1.1:4022/rtp/ --no-carousel -o my-live
        仅输出直播频道 + 咪咕（不含 33 个轮播台）
    python build.py --segment alt --proxy http://192.168.1.1:4022/rtp/ -o my-alt
        使用 225.1.0-1.x 备用网段生成列表
    python build.py --sync-migu
        从 zhanlala/migu-iptv 同步最新咪咕频道表后重新生成默认列表
    python build.py --find-ip
        查当前北京电信/非移动网络该用的最快移动 CDN IP（咪咕频道 hosts 用）
    python build.py --check-migu [--ip 39.135.122.182] [频道名...]
        检查咪咕频道能不能播（不依赖本机 hosts）

仅使用 Python 标准库。
"""
import argparse
import http.client
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))

EPG_URL = 'https://epg.112114.xyz/pp.xml.gz,http://epg.51zmt.top:8000/e.xml.gz'
DEFAULT_UDPXY_PREFIX = 'http://192.168.1.1:4022/rtp/'

MIGU_URL = (
    'http://gslbserv.itv.cmvideo.cn/index.m3u8?channel-id=FifastbLive'
    '&Contentid={cid}&livemode=1&stbId=iptv'
)
MIGU_GROUP_MAP = {
    '咪咕赛事': '赛事',
}
MIGU_SYNC_URLS = (
    'https://raw.githubusercontent.com/zhanlala/migu-iptv/main/channels.txt',
    'https://edgeone.gh-proxy.org/https://raw.githubusercontent.com/zhanlala/migu-iptv/main/channels.txt',
)
CDN_IP = '39.135.122.182'
UA = 'okhttp/4.12.0'
CACHE_HOST = 'cache.ott.fifalive.itv.cmvideo.cn'
CDN_DOMAIN = 'base-v4v6-cm-miguvideo.e.cdn.chinamobile.com'


def load_bj_channels():
    rows = []
    path = os.path.join(HERE, 'bj_channels.txt')
    with open(path, encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = line.split('|')
            if len(parts) != 6 or not parts[3]:
                sys.exit('bj_channels.txt 第 %d 行格式不对：%s' % (n, line))
            rows.append(dict(zip(('group', 'name', 'tvg', 'main', 'alt', 'logo'), parts)))
    return rows


def load_migu_channels():
    rows = []
    path = os.path.join(HERE, 'migu_channels.txt')
    with open(path, encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = line.split('|')
            if len(parts) != 4 or not parts[2].isdigit():
                sys.exit('migu_channels.txt 第 %d 行格式不对：%s' % (n, line))
            rows.append(dict(zip(('group', 'name', 'cid', 'logo'), parts)))
    return rows


def write_text(filename, lines):
    path = os.path.join(HERE, filename)
    with open(path + '.tmp', 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines) + '\n')
    os.replace(path + '.tmp', path)


def normalize_proxy(prefix):
    if not prefix:
        return None
    p = prefix.strip()
    if not p.endswith('/'):
        p += '/'
    return p


def assemble_entries(bj_rows, migu_rows, segment='main', proxy=None, include_carousel=True, include_migu=True):
    proxy = normalize_proxy(proxy)
    uhd_4k = []
    regular = []
    carousel = []

    for ch in bj_rows:
        addr = ch['main'] if segment == 'main' else (ch['alt'] or ch['main'])
        url = (proxy + addr) if proxy else ('rtp://' + addr)
        item = {
            'group': ch['group'],
            'name': ch['name'],
            'tvg': ch['tvg'],
            'logo': ch['logo'],
            'url': url,
        }
        if ch['group'] == '4K':
            uhd_4k.append(item)
        elif ch['group'] == '轮播':
            if include_carousel:
                carousel.append(item)
        else:
            regular.append(item)

    migu = []
    if include_migu:
        for ch in migu_rows:
            migu.append({
                'group': MIGU_GROUP_MAP.get(ch['group'], ch['group']),
                'name': ch['name'],
                'tvg': ch['name'],
                'logo': ch['logo'],
                'url': MIGU_URL.format(cid=ch['cid']),
            })

    return uhd_4k + migu + regular + carousel


def build_variant(basename, bj_rows, migu_rows, segment='main', proxy=None, include_carousel=True, include_migu=True):
    entries = assemble_entries(
        bj_rows,
        migu_rows,
        segment=segment,
        proxy=proxy,
        include_carousel=include_carousel,
        include_migu=include_migu,
    )
    m3u = ['#EXTM3U x-tvg-url="%s"' % EPG_URL]
    txt, current_group = [], None

    for item in entries:
        attrs = ['tvg-name="%s"' % item['tvg']]
        if item['logo']:
            attrs.append('tvg-logo="%s"' % item['logo'])
        attrs.append('group-title="%s"' % item['group'])
        m3u.append('#EXTINF:-1 %s,%s' % (' '.join(attrs), item['name']))
        m3u.append(item['url'])

        if item['group'] != current_group:
            current_group = item['group']
            txt.append('%s,#genre#' % current_group)
        txt.append('%s,%s' % (item['name'], item['url']))

    write_text(basename + '.m3u', m3u)
    write_text(basename + '.txt', txt)
    print('已生成 %s.m3u、%s.txt：%d 个频道' % (basename, basename, len(entries)))
    return len(entries)


def sync_migu():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    content = None
    source = None
    for url in MIGU_SYNC_URLS:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'curl/8.0'})
            with opener.open(req, timeout=10) as resp:
                if resp.status == 200:
                    text = resp.read().decode('utf-8')
                    if '30000000' in text:
                        content = text
                        source = url
                        break
        except Exception:
            continue

    if content is None:
        local_sibling = os.path.normpath(os.path.join(HERE, '..', 'migu-iptv', 'channels.txt'))
        if os.path.exists(local_sibling):
            with open(local_sibling, encoding='utf-8') as f:
                content = f.read()
            source = local_sibling

    if content is None:
        sys.exit('同步咪咕频道表失败：无法访问上游 URL 且未找到本地 ../migu-iptv/channels.txt')

    dest = os.path.join(HERE, 'migu_channels.txt')
    lines = [l.rstrip('\r') for l in content.splitlines()]
    with open(dest + '.tmp', 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines) + '\n')
    os.replace(dest + '.tmp', dest)
    print('已同步 migu_channels.txt（来源：%s）' % source)


# ---------------- 咪咕 CDN 测速与频道可用性检查（源自 zhanlala/migu-iptv） ----------------

def http_get(url, connect=None, limit=None):
    u = urllib.parse.urlsplit(url)
    conn = http.client.HTTPConnection(connect or u.hostname, u.port or 80, timeout=10)
    try:
        conn.request(
            'GET',
            u.path + ('?' + u.query if u.query else ''),
            headers={'Host': u.netloc, 'User-Agent': UA, 'Accept': '*/*'},
        )
        resp = conn.getresponse()
        return resp.status, resp.getheader('Location'), resp.read(limit) if limit else resp.read()
    finally:
        conn.close()


def check_migu_once(ch, ip):
    status, loc, _ = http_get(MIGU_URL.format(cid=ch['cid']))
    if status not in (301, 302, 303, 307, 308) or not loc:
        return False, 'gslbserv 返回 %s' % status
    url = urllib.parse.urljoin(MIGU_URL, loc)
    for _ in range(2):
        status, _, body = http_get(url, ip)
        text = body.decode('utf-8', 'replace')
        if status != 200 or '#EXTM3U' not in text:
            return False, '%s 清单 %s' % (urllib.parse.urlsplit(url).hostname, status)
        uris = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith('#')]
        if not uris:
            return False, '清单是空的'
        if '#EXT-X-STREAM-INF' not in text:
            break
        url = urllib.parse.urljoin(url, uris[-1])
    status, _, data = http_get(urllib.parse.urljoin(url, uris[-1]), ip, limit=188 * 1024)
    if status != 200 or data[:1] != b'G':
        return False, '分片 %s' % status
    return True, '%s 清单 %d 片，分片正常' % (urllib.parse.urlsplit(url).hostname, len(uris))


def check_migu(ch, ip):
    for _ in range(2):
        try:
            ok, msg = check_migu_once(ch, ip)
        except OSError as e:
            ok, msg = False, '%s %s' % (type(e).__name__, e)
        if ok:
            break
        time.sleep(2)
    return ok, msg


def doh(name):
    url = 'https://dns.alidns.com/resolve?name=%s&type=1' % name
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={'Accept': 'application/dns-json'})
    with opener.open(req, timeout=10) as resp:
        answer = json.load(resp).get('Answer', [])
    return [a['data'] for a in answer if a.get('type') == 1]


def speed_test(ip, loc):
    t = time.time()
    status, _, body = http_get(loc, ip)
    text = body.decode('utf-8', 'replace')
    uris = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith('#')]
    if status != 200 or not uris:
        return False, 0, '清单 %s' % status
    seg = uris[-2] if len(uris) > 1 else uris[-1]
    status, _, data = http_get(urllib.parse.urljoin(loc, seg), ip, limit=8 * 1024 * 1024)
    dt = time.time() - t
    if status != 200 or data[:1] != b'G':
        return False, 0, '分片 %s' % status
    mbps = len(data) * 8 / 1e6 / dt
    return True, mbps, '%.1f 秒取到 %.1f MB' % (dt, len(data) / 1e6)


def find_ip(migu_rows):
    print('用阿里 DNS 按本机网络查询（开着代理时请确保 dns.alidns.com 直连）')
    direct = [ip for ip in doh(CACHE_HOST) if not ip.startswith('1.1.1.')]
    if direct:
        print('%s 在当前网络可直接解析到移动 CDN：%s' % (CACHE_HOST, '、'.join(direct)))
        print('移动网络通常无需设置 hosts，以下仍测速供参考。')
    else:
        print('%s 被解析为 1.1.1.1（电信/联通等非移动网络均如此），需设置 hosts。' % CACHE_HOST)
    cands = list(dict.fromkeys(direct + doh(CDN_DOMAIN))) or [CDN_IP]
    ch = next((r for r in migu_rows if '4K' in r['name']), migu_rows[0])
    status, loc, _ = http_get(MIGU_URL.format(cid=ch['cid']))
    if not loc:
        sys.exit('gslbserv 返回 %s，取不到播放地址' % status)
    loc = urllib.parse.urljoin(MIGU_URL, loc)
    print('候选 IP %d 个，用“%s”逐个测速：' % (len(cands), ch['name']))
    results = []
    for ip in cands:
        try:
            ok, mbps, msg = speed_test(ip, loc)
        except OSError as e:
            ok, mbps, msg = False, 0, '%s %s' % (type(e).__name__, e)
        results.append((ok, mbps, ip))
        print('  %-16s %s' % (ip, ('%.0f Mbps（%s）' % (mbps, msg)) if ok else '不能用：' + msg))
    good = sorted((r for r in results if r[0]), key=lambda r: -r[1])
    if not good:
        sys.exit('候选 IP 均不可用，请稍后重试或指定 --ip 测试。')
    best = good[0][2]
    print('\n推荐（最快节点）：\n  %s %s' % (best, CACHE_HOST))
    if good[0][1] < 40:
        print('提示：4K 频道约 31 Mbps，单次测速有波动，可多测几次确认。')


def main():
    ap = argparse.ArgumentParser(description='生成北京电信 IPTV + 咪咕整合播放列表')
    ap.add_argument('--proxy', default=None, help='自定义 udpxy / rtp2httpd 前缀，如 http://192.168.2.1:10000/udp/')
    ap.add_argument('--segment', choices=('main', 'alt'), default=None, help='组播网段：main (225.1.8.x) 或 alt (225.1.0-1.x)')
    ap.add_argument('--no-carousel', action='store_true', help='不包含 33 个轮播频道')
    ap.add_argument('--no-migu', action='store_true', help='不包含咪咕 45 个频道')
    ap.add_argument('-o', '--output', default=None, help='自定义输出文件名前缀（不含扩展名），搭配 --proxy 等参数使用')
    ap.add_argument('--sync-migu', action='store_true', help='从 zhanlala/migu-iptv 同步最新咪咕频道表')
    ap.add_argument('--find-ip', action='store_true', help='查当前网络该用的最快移动 CDN IP 并测速')
    ap.add_argument('--check-migu', action='store_true', help='检查咪咕频道能不能播')
    ap.add_argument('--ip', default=CDN_IP, help='--check-migu 时直连的移动 CDN IP，默认 %s' % CDN_IP)
    ap.add_argument('names', nargs='*', help='--check-migu 时仅检查指定频道名')
    args = ap.parse_args()

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')

    if args.sync_migu:
        sync_migu()

    bj_rows = load_bj_channels()
    migu_rows = load_migu_channels()

    if args.find_ip:
        find_ip(migu_rows)
        return

    if args.check_migu:
        todo = [ch for ch in migu_rows if not args.names or ch['name'] in args.names]
        print('检查 %d 个咪咕频道（CDN %s）' % (len(todo), args.ip))
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda ch: check_migu(ch, args.ip), todo))
        for ch, (ok, msg) in zip(todo, results):
            print('%s %s：%s' % ('OK  ' if ok else '失败', ch['name'], msg))
        bad = sum(1 for ok, _ in results if not ok)
        print('能播 %d 个，失败 %d 个' % (len(todo) - bad, bad))
        sys.exit(1 if bad else 0)

    custom_mode = any([
        args.proxy is not None,
        args.segment is not None,
        args.no_carousel,
        args.no_migu,
        args.output is not None,
    ])

    if custom_mode:
        out_name = args.output or 'custom'
        build_variant(
            out_name,
            bj_rows,
            migu_rows,
            segment=args.segment or 'main',
            proxy=args.proxy,
            include_carousel=not args.no_carousel,
            include_migu=not args.no_migu,
        )
    else:
        build_variant('multicast', bj_rows, migu_rows, segment='main', proxy=None)
        build_variant('udpxy', bj_rows, migu_rows, segment='main', proxy=DEFAULT_UDPXY_PREFIX)
        build_variant('multicast-alt', bj_rows, migu_rows, segment='alt', proxy=None)


if __name__ == '__main__':
    main()
