#!/usr/bin/env python3
"""自动聚合公开公网单播源与北京电信公网 udpxy 节点，真实分片验活并生成可直播列表。

产出文件：
  - unicast.m3u / unicast.txt           公网单播（多线路测活备份）+ 咪咕 45 台
  - udpxy-public.m3u / udpxy-public.txt 北京电信公网组播转单播（全 155 台）+ 咪咕 45 台
  - STATUS.md                           最新一次自动更新的频道与节点状态报告

仅依赖 Python 3 标准库，适配 GitHub Actions 定时运行，零全网 IP 端口扫描。
"""
import argparse
import datetime
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import build as b

HERE = os.path.dirname(os.path.abspath(__file__))
UA = 'okhttp/4.12.0'
BJT = datetime.timezone(datetime.timedelta(hours=8))

UNICAST_SOURCES = [
    ('lorisffs/hebei-telecom-iptv', 'https://raw.githubusercontent.com/lorisffs/hebei-telecom-iptv/main/hebei-telecom.m3u', 0),
    ('gchust/iptv-daily', 'https://raw.githubusercontent.com/gchust/iptv-daily/main/playlists/all.m3u', 1),
    ('adminouyang/231006', 'https://raw.githubusercontent.com/adminouyang/231006/main/py/iptv/output/ipv4/tv.m3u', 2),
    ('vbskycn/iptv', 'https://raw.githubusercontent.com/vbskycn/iptv/master/tv/iptv4.m3u', 3),
]

UDPXY_SOURCES = [
    ('Wind5170/precise', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/ip/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1_ip_precise.txt', 10),
    ('q1017673817/ip', 'https://raw.githubusercontent.com/q1017673817/iptvz/main/ip/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1_ip.txt', 10),
    ('xcpab/good_ip', 'https://raw.githubusercontent.com/xcpab/iptvzu/main/ip/good_%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1_ip.txt', 10),
    ('Wind5170/limited', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/output/limited/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1.m3u', 10),
    ('q1017673817/txt', 'https://raw.githubusercontent.com/q1017673817/iptvz/main/txt/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1.txt', 10),
    ('xcpab/txt', 'https://raw.githubusercontent.com/xcpab/iptvzu/main/txt/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1.txt', 10),
    ('adminouyang/udpxy', 'https://raw.githubusercontent.com/adminouyang/231006/main/py/udpxy/output/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1.m3u', 10),
    ('Wind5170/pool', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/ip/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1_ip.txt', 30),
]

SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE


def make_opener():
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=SSL_CTX),
    )


def fetch_text(url, timeout=12):
    opener = make_opener()
    req = urllib.request.Request(url, headers={'User-Agent': 'curl/8.0'})
    with opener.open(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'replace')


def parse_playlist(text):
    """解析 M3U 或 TXT 播放列表，返回 [(channel_name, url), ...]。"""
    items = []
    cur_name = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith('#EXTINF'):
            cur_name = line.split(',', 1)[-1].strip()
        elif line.startswith('#'):
            continue
        elif line.startswith(('http://', 'https://')):
            if cur_name:
                items.append((cur_name, line))
                cur_name = None
        elif ',' in line and not line.endswith(',#genre#'):
            name, url = line.split(',', 1)
            url = url.strip()
            if url.startswith(('http://', 'https://')):
                # 处理部分 TXT 里带 $ 线路注释的情况
                url = url.split('$', 1)[0].strip()
                items.append((name.strip(), url))
    return items


# ---------------- 频道归一化与映射 ----------------

def clean_raw_name(name):
    s = name.strip()
    s = s.replace('⁺', '+').replace('＋', '+').replace('－', '-').replace('—', '-')
    s = re.sub(r'[\[\(（【][^\]\)）】]*(?:1080p|720p|576p|480p|50fps|50p|25p|hd|sd|高清|标清|超清|hdr|sdr|ac3|ipv4|ipv6|测试|备|线路\d*)[^\]\)）】]*[\]\)）】]', '', s, flags=re.I)
    s = re.sub(r'\s+', '', s)
    return s


class ChannelMatcher:
    def __init__(self, bj_rows):
        self.by_name = {}
        self.rows_order = []
        for ch in bj_rows:
            if ch['group'] == '轮播':
                continue
            self.by_name[ch['name']] = ch
            self.rows_order.append(ch)

        # 建立 4K 映射表
        self.uhd_map = {
            'cctv4k': 'CCTV4K超高清(50P)',
            '北京卫视4k': '北京卫视4K(50P/AC3)',
            '求索纪录4k': '求索纪录4K(50P/AC3)',
            '求索记录4k': '求索纪录4K(50P/AC3)',
            '湖南卫视4k': '湖南卫视4K',
            '浙江卫视4k': '浙江卫视4K',
            '江苏卫视4k': '江苏卫视4K',
            '东方卫视4k': '东方卫视4K',
            '广东卫视4k': '广东卫视4K(50P)',
            '深圳卫视4k': '深圳卫视4K(50P)',
            '山东卫视4k': '山东卫视4K',
            '四川卫视4k': '四川卫视4K',
            '天津卫视4k': '天津卫视4K',
            '辽宁卫视4k': '辽宁卫视4K',
            '重庆卫视4k': '重庆卫视4K',
            '江西卫视4k': '江西卫视4K',
            '贵州卫视4k': '贵州卫视4K',
            '北京iptv4k': '北京IPTV4K超清',
            '爱上4k': '爱上4K',
            '华数爱上4k': '爱上4K',
        }

        # CCTV 1..17 映射
        self.cctv_num = {}
        for ch in self.rows_order:
            if ch['group'] == '央视':
                m = re.match(r'^CCTV(\d+)(?!\+)', ch['name'])
                if m and ch['name'] not in ('CCTV4欧洲', 'CCTV4美洲'):
                    self.cctv_num[int(m.group(1))] = ch['name']

        # 省卫视列表（不含 4K）
        self.weishi = {ch['name']: ch['name'] for ch in self.rows_order if ch['group'] == '卫视'}

        # 精确别名表（非 4K）
        self.aliases = {
            # 北京本地台
            '北京卫视': 'BRTV北京卫视',
            'brtv北京卫视': 'BRTV北京卫视',
            'btv北京卫视': 'BRTV北京卫视',
            'btv1': 'BRTV北京卫视',
            '北京文艺': 'BRTV文艺',
            'brtv文艺': 'BRTV文艺',
            'btv文艺': 'BRTV文艺',
            '北京纪实科教': 'BRTV纪实科教',
            'brtv纪实科教': 'BRTV纪实科教',
            'btv纪实科教': 'BRTV纪实科教',
            '北京冬奥纪实': 'BRTV纪实科教',
            '北京纪实': 'BRTV纪实科教',
            '北京纪实科教8k': 'BRTV纪实科教',
            '北京影视': 'BRTV影视',
            'brtv影视': 'BRTV影视',
            'btv影视': 'BRTV影视',
            '北京财经': 'BRTV财经',
            'brtv财经': 'BRTV财经',
            'btv财经': 'BRTV财经',
            '北京体育休闲': 'BRTV体育休闲',
            'brtv体育休闲': 'BRTV体育休闲',
            'btv体育休闲': 'BRTV体育休闲',
            '北京体育': 'BRTV体育休闲',
            '北京生活': 'BRTV生活',
            'brtv生活': 'BRTV生活',
            'btv生活': 'BRTV生活',
            '卡酷少儿': 'BRTV卡酷少儿',
            '北京卡酷少儿': 'BRTV卡酷少儿',
            'brtv卡酷少儿': 'BRTV卡酷少儿',
            'btv卡酷少儿': 'BRTV卡酷少儿',
            '卡酷动画': 'BRTV卡酷少儿',
            '北京新闻': 'BRTV新闻',
            'brtv新闻': 'BRTV新闻',
            'btv新闻': 'BRTV新闻',
            '北京国际': 'BTV国际频道',
            'btv国际': 'BTV国际频道',
            'btv国际频道': 'BTV国际频道',
            'brtv国际': 'BTV国际频道',
            '房山电视台': '房山电视台',
            '房山综合': '房山电视台',
            '朝阳融媒': '朝阳融媒',
            '密云电视台': '密云电视台',
            '密云综合': '密云电视台',
            '门头沟': '门头沟',
            '门头沟综合': '门头沟',
            '通州融媒': '通州融媒',
            '通州综合': '通州融媒',
            '平谷': '平谷',
            '平谷综合': '平谷',
            '延庆电视台': '延庆电视台',
            '延庆综合': '延庆电视台',
            # 教育与 CGTN
            'cetv1': 'CETV1',
            'cetv-1': 'CETV1',
            '中国教育1台': 'CETV1',
            '中国教育1': 'CETV1',
            '中国教育一套': 'CETV1',
            'cetv2': 'CETV2',
            'cetv-2': 'CETV2',
            '中国教育2台': 'CETV2',
            '中国教育2': 'CETV2',
            'cetv4': 'CETV4',
            'cetv-4': 'CETV4',
            '中国教育4台': 'CETV4',
            '中国教育4': 'CETV4',
            'cgtn': 'CGTN英语',
            'cgtn英语': 'CGTN英语',
            'cgtn纪录': 'CGTN英文纪录',
            'cgtn英文纪录': 'CGTN英文纪录',
            'cgtn西语': 'CGTN西班牙语',
            'cgtn西班牙语': 'CGTN西班牙语',
            'cgtn法语': 'CGTN法语',
            'cgtn阿语': 'CGTN阿拉伯语',
            'cgtn阿拉伯语': 'CGTN阿拉伯语',
            'cgtn俄语': 'CGTN俄语',
            # 特色频道
            '重温经典': '重温经典',
            '金鹰纪实': '金鹰纪实',
            '四海钓鱼': '四海钓鱼',
            '中国天气': '中国天气',
            '中国交通': '中国交通',
            '证券服务': '证券服务',
            '证券资讯': '证券服务',
            'chc动作电影': 'CHC动作电影',
            '环球旅游': '环球旅游',
            '金鹰卡通': '金鹰卡通',
            '嘉佳卡通': '嘉佳卡通',
            '山东教育': '山东教育卫视',
            '山东教育卫视': '山东教育卫视',
        }

    def match(self, raw_name):
        s = clean_raw_name(raw_name)
        sl = s.lower()
        if not sl:
            return None

        # 特殊英文写法（如 BRTV Kaku Childrens Channel）
        if 'kaku' in sl and 'brtv' in sl:
            return 'BRTV卡酷少儿'

        # 1. 4K 严格匹配（含 4k 时绝不落入普通高清）
        if '4k' in sl:
            # 归一化 CCTV-4K / CCTV4K超高清 -> cctv4k
            s_4k = re.sub(r'超高清|超清|高清|hdr|sdr|50p|25p|ac3|-', '', sl)
            for k, target in self.uhd_map.items():
                if s_4k == k or (k in s_4k and 'cctv' not in k):
                    return target
            if s_4k.startswith('cctv4k') or s_4k == 'cctv-4k':
                return 'CCTV4K超高清(50P)'
            return None

        # 2. CCTV 严格匹配（避免 CCTV1 误匹配 CCTV10..17，避免 CCTV5+ 混入 CCTV5）
        if 'cctv' in sl:
            if 'cctv5+' in sl or 'cctv-5+' in sl or 'cctv5plus' in sl:
                return 'CCTV5+体育赛事'
            if '欧洲' in s or 'eu' in sl:
                if '4' in sl:
                    return 'CCTV4欧洲'
            if '美洲' in s or 'am' in sl:
                if '4' in sl:
                    return 'CCTV4美洲'
            m = re.match(r'^cctv-?(\d{1,2})(?!\d|\+|k)', sl)
            if m:
                num = int(m.group(1))
                # 排除 CCTV16 4K 之外的奇怪后缀（如 CCTV1综合hd 正常匹配）
                if num in self.cctv_num:
                    return self.cctv_num[num]
            return None

        # 3. 精确别名表（去尾部 HD / 高清 / 标清 / 频道）
        s_trim = re.sub(r'(?:hd|sd|高清|标清|超清)$', '', sl)
        if sl in self.aliases:
            return self.aliases[sl]
        if s_trim in self.aliases:
            return self.aliases[s_trim]
        s_no_pd = re.sub(r'频道$', '', s_trim)
        if s_no_pd in self.aliases:
            return self.aliases[s_no_pd]

        # 4. 省卫视匹配（非 4K）
        for ws in self.weishi:
            if s_trim == ws.lower() or s_no_pd == ws.lower():
                return ws

        return None


# ---------------- 流媒体分片验活 ----------------

def is_valid_media_chunk(data):
    if len(data) < 4096:
        return False
    # MPEG-TS 同步字节 0x47（间隔 188 字节）
    if data[0:1] == b'G' and (len(data) < 376 or data[188:189] == b'G'):
        return True
    # 查找前 1KB 内连续两个 188 字节间隔的 0x47
    idx = data.find(b'G', 0, 512)
    while idx != -1 and idx + 188 < len(data):
        if data[idx + 188:idx + 189] == b'G':
            return True
        idx = data.find(b'G', idx + 1, 512)
    # fMP4 / AAC / ID3 / FLV
    if data[:3] in (b'FLV', b'ID3') or b'ftyp' in data[:32] or b'moof' in data[:64]:
        return True
    if data[:2] in (b'\xff\xf1', b'\xff\xf9'):
        return True
    return False


def verify_unicast_url(url, timeout=5.0):
    """验证公网单播 URL 是否真实可播，返回 (ok, latency_ms, detail)。"""
    opener = make_opener()
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'})
        with opener.open(req, timeout=timeout) as resp:
            if resp.status not in (200, 206):
                return False, 9999, f'http {resp.status}'
            final_url = resp.geturl()
            first = resp.read(65536)

        # 判断是否为 HLS m3u8 清单
        if b'#EXTM3U' in first[:512]:
            cur_url = final_url
            text = first.decode('utf-8', 'replace')
            for _ in range(2):
                if '#EXT-X-ENDLIST' in text:
                    return False, 9999, 'vod'
                uris = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith('#')]
                if not uris:
                    return False, 9999, 'empty m3u8'
                if '#EXT-X-STREAM-INF' not in text:
                    break
                cur_url = urllib.parse.urljoin(cur_url, uris[-1])
                req2 = urllib.request.Request(cur_url, headers={'User-Agent': UA, 'Accept': '*/*'})
                with opener.open(req2, timeout=timeout) as r2:
                    if r2.status not in (200, 206):
                        return False, 9999, f'sub {r2.status}'
                    cur_url = r2.geturl()
                    text = r2.read(65536).decode('utf-8', 'replace')

            if '#EXT-X-ENDLIST' in text:
                return False, 9999, 'vod'
            uris = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith('#')]
            if not uris:
                return False, 9999, 'no segs'
            seg_uri = uris[-2] if len(uris) > 1 else uris[-1]
            seg_url = urllib.parse.urljoin(cur_url, seg_uri)
            sreq = urllib.request.Request(seg_url, headers={'User-Agent': UA, 'Range': 'bytes=0-65535'})
            try:
                with opener.open(sreq, timeout=timeout) as sr:
                    if sr.status not in (200, 206):
                        return False, 9999, f'seg {sr.status}'
                    chunk = sr.read(65536)
            except urllib.error.HTTPError as he:
                if he.code == 416:
                    sreq2 = urllib.request.Request(seg_url, headers={'User-Agent': UA})
                    with opener.open(sreq2, timeout=timeout) as sr2:
                        chunk = sr2.read(65536)
                else:
                    return False, 9999, f'seg http {he.code}'
            ms = int((time.time() - t0) * 1000)
            if is_valid_media_chunk(chunk):
                return True, ms, f'hls {len(chunk)}B {ms}ms'
            return False, ms, f'bad seg {len(chunk)}B'

        # 直连流（仅接受实时 TS / FLV 流，拒绝静态 MP4 点播/占位视频）
        ms = int((time.time() - t0) * 1000)
        if len(first) >= 8192 and (first[:3] == b'FLV' or (first[0:1] == b'G' and first[188:189] == b'G')):
            return True, ms, f'stream {len(first)}B {ms}ms'
        return False, ms, f'non-live {len(first)}B'
    except Exception as e:
        return False, 9999, str(e)[:40]


def unicast_priority_score(url, src_rank):
    """越小越优先进入候选验活队列。"""
    u = url.lower()
    bonus = 0
    if any(k in u for k in ('/tsfile/live/', '/newlive/live/hls/', '/hls/', 'cmsrict.com', 'cztv.com')):
        bonus -= 2
    if '.php?' in u:
        bonus += 1
    return (src_rank + bonus, len(url))


def update_unicast(bj_rows, migu_rows, max_per_channel=3, max_cands_per_channel=8):
    matcher = ChannelMatcher(bj_rows)
    upstream_stats = []
    # channel_name -> list of (score, url, host)
    cand_map = defaultdict(list)
    seen_ch_url = defaultdict(set)

    for label, url, rank in UNICAST_SOURCES:
        try:
            text = fetch_text(url, timeout=12)
            items = parse_playlist(text)
            matched = 0
            for raw_name, stream_url in items:
                low = stream_url.lower()
                # 排除组播/udpxy/纯 IPv6 字面量/静态点播与非视频文件
                if any(bad in low for bad in ('/rtp/', '/udp/', 'rtp://', 'udp://', 'http://[', 'https://[')):
                    continue
                url_path = urllib.parse.urlsplit(low).path
                if url_path.endswith(('.mp4', '.mkv', '.avi', '.mov', '.webm', '.jpg', '.png', '.mp3', '.html')):
                    continue
                target = matcher.match(raw_name)
                if not target:
                    continue
                if stream_url in seen_ch_url[target]:
                    continue
                seen_ch_url[target].add(stream_url)
                host = urllib.parse.urlsplit(stream_url).netloc.lower()
                cand_map[target].append((unicast_priority_score(stream_url, rank), stream_url, host))
                matched += 1
            upstream_stats.append((label, 'OK', len(items), matched))
            print(f'[unicast] 上游 {label}: 解析 {len(items)} 条，匹配 {matched} 条')
        except Exception as e:
            upstream_stats.append((label, f'FAIL: {str(e)[:40]}', 0, 0))
            print(f'[unicast] 上游 {label} 拉取失败: {e}')

    # 每个频道选最多 max_cands_per_channel 个不同 host 的候选进入验活
    probe_jobs = []
    for ch_name, cands in cand_map.items():
        cands.sort(key=lambda x: x[0])
        used_hosts = set()
        picked = 0
        for _, u, h in cands:
            if h in used_hosts:
                continue
            used_hosts.add(h)
            probe_jobs.append((ch_name, u, h))
            picked += 1
            if picked >= max_cands_per_channel:
                break

    print(f'[unicast] 待验活候选共 {len(probe_jobs)} 条（覆盖 {len(cand_map)} 个频道），开始并发分片检测...')
    verified = defaultdict(list)

    def run_job(job):
        ch_name, u, h = job
        ok, ms, detail = verify_unicast_url(u, timeout=5.0)
        return ch_name, u, h, ok, ms, detail

    with ThreadPoolExecutor(max_workers=24) as pool:
        for ch_name, u, h, ok, ms, detail in pool.map(run_job, probe_jobs):
            if ok:
                verified[ch_name].append((ms, u, h, detail))

    # 每个频道按耗时升序保留最多 max_per_channel 条不同主机线路
    selected = {}
    for ch_name, ok_list in verified.items():
        ok_list.sort(key=lambda x: x[0])
        chosen = []
        hosts = set()
        for ms, u, h, detail in ok_list:
            if h in hosts:
                continue
            hosts.add(h)
            chosen.append((ms, u))
            if len(chosen) >= max_per_channel:
                break
        if chosen:
            selected[ch_name] = chosen

    passed_channels = len(selected)
    passed_routes = sum(len(v) for v in selected.values())
    print(f'[unicast] 验活完成：通过 {passed_channels} 个频道，共 {passed_routes} 条线路')

    out_m3u = os.path.join(HERE, 'unicast.m3u')
    if passed_channels < 20 and os.path.exists(out_m3u):
        print('[unicast] 警告：本轮通过频道数过少 (<20)，保留现有 unicast.m3u 不覆写！')
        return {
            'kept_old': True,
            'passed_channels': passed_channels,
            'passed_routes': passed_routes,
            'group_counts': {},
            'upstream_stats': upstream_stats,
        }

    # 按 4K -> 咪咕 -> 赛事 -> 央视 -> 北京 -> 卫视 -> 特色 顺序组装（全局 URL 去重）
    uhd_4k = []
    regular = []
    group_ch_counts = Counter()
    group_route_counts = Counter()
    global_used_urls = set()

    for ch in bj_rows:
        if ch['group'] == '轮播':
            continue
        routes = selected.get(ch['name'])
        if not routes:
            continue
        dedup_routes = []
        for ms, u in routes:
            if u in global_used_urls:
                continue
            global_used_urls.add(u)
            dedup_routes.append((ms, u))
        if not dedup_routes:
            continue
        group_ch_counts[ch['group']] += 1
        group_route_counts[ch['group']] += len(dedup_routes)
        target_bucket = uhd_4k if ch['group'] == '4K' else regular
        for _, u in dedup_routes:
            target_bucket.append({
                'group': ch['group'],
                'name': ch['name'],
                'tvg': ch['tvg'],
                'logo': ch['logo'],
                'url': u,
            })

    migu = []
    for ch in migu_rows:
        grp = b.MIGU_GROUP_MAP.get(ch['group'], ch['group'])
        group_ch_counts[grp] += 1
        group_route_counts[grp] += 1
        migu.append({
            'group': grp,
            'name': ch['name'],
            'tvg': ch['name'],
            'logo': ch['logo'],
            'url': b.MIGU_URL.format(cid=ch['cid']),
        })

    entries = uhd_4k + migu + regular
    write_playlist_pair('unicast', entries)
    return {
        'kept_old': False,
        'passed_channels': passed_channels,
        'passed_routes': passed_routes,
        'total_entries': len(entries),
        'group_ch_counts': dict(group_ch_counts),
        'group_route_counts': dict(group_route_counts),
        'upstream_stats': upstream_stats,
    }


# ---------------- 北京电信公网 udpxy 聚合与验活 ----------------

def is_public_host(host_port):
    host = host_port.split(':', 1)[0].strip().lower()
    if not host or host in ('localhost', 'ipipip'):
        return False
    if host.startswith(('10.', '127.', '192.168.', '225.', '239.', '0.', '169.254.')):
        return False
    if re.match(r'^172\.(1[6-9]|2\d|3[01])\.', host):
        return False
    return True


def probe_udpxy_host(host_port, timeout=4.0):
    """检测公开北京电信 udpxy 节点状态，返回 (tier, mode, mbps, detail)。
    tier: 1=live(实时出TS流), 2=busy_503(在线但满载/status存活), 0=dead
    """
    opener = make_opener()
    best_503 = None
    for mode in ('rtp', 'udp'):
        url = f'http://{host_port}/{mode}/225.1.8.1:8008'
        t0 = time.time()
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with opener.open(req, timeout=timeout) as r:
                data = r.read(131072)
                dt = max(time.time() - t0, 0.001)
                is_ts = len(data) >= 65536 and data[0:1] == b'G' and data[188:189] == b'G'
                if r.status == 200 and is_ts:
                    mbps = len(data) * 8 / 1e6 / dt
                    return 1, mode, mbps, f'live {mbps:.1f} Mbps'
        except urllib.error.HTTPError as he:
            if he.code == 503:
                best_503 = (2, mode, 0.0, 'busy (HTTP 503 Client limit)')
                break
            if he.code in (400, 404):
                continue
        except Exception:
            break

    if best_503:
        return best_503

    # 额外查一次 /status 确认是否是活着的 udpxy（无流量消耗）
    try:
        req = urllib.request.Request(f'http://{host_port}/status', headers={'User-Agent': UA})
        with opener.open(req, timeout=3.0) as r:
            body = r.read(4096).decode('utf-8', 'ignore')
            if r.status == 200 and ('udpxy' in body.lower() or 'multi stream daemon' in body.lower()):
                return 2, 'rtp', 0.0, 'status alive (no stream now)'
    except Exception:
        pass

    return 0, None, 0.0, 'dead'


def update_udpxy_public(bj_rows, migu_rows, max_udpxy=2):
    upstream_stats = []
    host_votes = Counter()

    for label, url, limit in UDPXY_SOURCES:
        try:
            text = fetch_text(url, timeout=12)
            found = re.findall(r'(?:https?://)?([0-9a-zA-Z.-]+:\d{2,5})', text)
            uniq = []
            seen = set()
            for hp in found:
                if hp in seen or not is_public_host(hp):
                    continue
                seen.add(hp)
                uniq.append(hp)
                if len(uniq) >= limit:
                    break
            for hp in uniq:
                host_votes[hp] += 1
            upstream_stats.append((label, 'OK', len(uniq)))
            print(f'[udpxy] 上游 {label}: 提取 {len(uniq)} 个候选节点')
        except Exception as e:
            upstream_stats.append((label, f'FAIL: {str(e)[:40]}', 0))
            print(f'[udpxy] 上游 {label} 拉取失败: {e}')

    candidates = [hp for hp, _ in host_votes.most_common()]
    print(f'[udpxy] 去重候选共 {len(candidates)} 个，开始验活...')

    probed = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(probe_udpxy_host, candidates))
    for hp, (tier, mode, mbps, detail) in zip(candidates, results):
        if tier > 0:
            probed.append((tier, -mbps, -host_votes[hp], hp, mode, mbps, detail))
            print(f'[udpxy]   Tier{tier} http://{hp}/{mode}/ ({detail}, sources={host_votes[hp]})')

    probed.sort()
    tier1 = [x for x in probed if x[0] == 1][:max_udpxy]
    chosen = list(tier1)
    if not chosen:
        chosen = [x for x in probed if x[0] == 2][:1]

    out_m3u = os.path.join(HERE, 'udpxy-public.m3u')
    if not chosen and os.path.exists(out_m3u):
        print('[udpxy] 警告：本轮未检测到可用公网北京电信 udpxy 节点，保留现有 udpxy-public.m3u 不覆写！')
        return {
            'kept_old': True,
            'nodes': [],
            'upstream_stats': upstream_stats,
        }

    if not chosen:
        print('[udpxy] 警告：无可用节点且无旧文件，跳过写出 udpxy-public.m3u')
        return {
            'kept_old': False,
            'nodes': [],
            'upstream_stats': upstream_stats,
        }

    # 按 4K -> 咪咕 -> 赛事 -> 央视 -> 北京 -> 卫视 -> 特色 -> 轮播 顺序生成
    uhd_4k = []
    regular = []
    carousel = []

    for ch in bj_rows:
        if ch['group'] == '4K':
            bucket = uhd_4k
        elif ch['group'] == '轮播':
            bucket = carousel
        else:
            bucket = regular
        for _, _, _, hp, mode, _, _ in chosen:
            bucket.append({
                'group': ch['group'],
                'name': ch['name'],
                'tvg': ch['tvg'],
                'logo': ch['logo'],
                'url': f'http://{hp}/{mode}/{ch["main"]}',
            })

    migu = []
    for ch in migu_rows:
        grp = b.MIGU_GROUP_MAP.get(ch['group'], ch['group'])
        migu.append({
            'group': grp,
            'name': ch['name'],
            'tvg': ch['name'],
            'logo': ch['logo'],
            'url': b.MIGU_URL.format(cid=ch['cid']),
        })

    entries = uhd_4k + migu + regular + carousel
    write_playlist_pair('udpxy-public', entries)

    node_summary = [
        {'host': hp, 'mode': mode, 'tier': tier, 'mbps': mbps, 'detail': detail, 'votes': host_votes[hp]}
        for tier, _, _, hp, mode, mbps, detail in chosen
    ]
    return {
        'kept_old': False,
        'nodes': node_summary,
        'total_entries': len(entries),
        'upstream_stats': upstream_stats,
    }


def write_playlist_pair(basename, entries):
    m3u = ['#EXTM3U x-tvg-url="%s"' % b.EPG_URL]
    txt, cur_group = [], None
    for item in entries:
        attrs = ['tvg-name="%s"' % item['tvg']]
        if item['logo']:
            attrs.append('tvg-logo="%s"' % item['logo'])
        attrs.append('group-title="%s"' % item['group'])
        m3u.append('#EXTINF:-1 %s,%s' % (' '.join(attrs), item['name']))
        m3u.append(item['url'])
        if item['group'] != cur_group:
            cur_group = item['group']
            txt.append('%s,#genre#' % cur_group)
        txt.append('%s,%s' % (item['name'], item['url']))
    b.write_text(basename + '.m3u', m3u)
    b.write_text(basename + '.txt', txt)
    print('已生成 %s.m3u、%s.txt：%d 条记录' % (basename, basename, len(entries)))


def write_status_md(uni_res, udp_res):
    now_str = datetime.datetime.now(BJT).strftime('%Y-%m-%d %H:%M:%S CST (UTC+8)')
    lines = [
        '# 自动更新状态报告（STATUS）',
        '',
        f'- **最近运行时间**：`{now_str}`',
        '',
    ]

    if uni_res is not None:
        lines.append('## 1. 公网单播列表（`unicast.m3u` / `unicast.txt`）')
        lines.append('')
        if uni_res.get('kept_old'):
            lines.append(f'> 本轮通过频道数过少（{uni_res["passed_channels"]} 台），已自动保留上一次可用列表。')
        else:
            lines.append(f'- 实测通过公网单播：**{uni_res["passed_channels"]} 个频道**（共 **{uni_res["passed_routes"]} 条线路**）+ **咪咕 45 台**，合计 **{uni_res["total_entries"]} 条线路**。')
            lines.append('')
            lines.append('| 分组 | 频道数 | 线路数 |')
            lines.append('|---|---:|---:|')
            for g in ('4K', '咪咕', '赛事', '央视', '北京', '卫视', '特色'):
                ch_c = uni_res['group_ch_counts'].get(g, 0)
                rt_c = uni_res['group_route_counts'].get(g, 0)
                if ch_c:
                    lines.append(f'| {g} | {ch_c} | {rt_c} |')
        lines.append('')
        lines.append('**公网单播上游拉取状态**：')
        lines.append('')
        lines.append('| 上游仓库 | 状态 | 原始条数 | 匹配条数 |')
        lines.append('|---|---|---:|---:|')
        for label, st, raw_n, mat_n in uni_res['upstream_stats']:
            lines.append(f'| `{label}` | {st} | {raw_n} | {mat_n} |')
        lines.append('')

    if udp_res is not None:
        lines.append('## 2. 北京电信公网组播转单播（`udpxy-public.m3u` / `udpxy-public.txt`）')
        lines.append('')
        if udp_res.get('kept_old'):
            lines.append('> 本轮未检测到可用公网北京电信 udpxy 节点，已自动保留上一次可用列表。')
        elif not udp_res.get('nodes'):
            lines.append('> 暂未检测到可用公网北京电信 udpxy 节点。')
        else:
            lines.append(f'- 已写入 **{len(udp_res["nodes"])} 个**北京电信公网节点 × 155 台 + 咪咕 45 台，合计 **{udp_res["total_entries"]} 条线路**。')
            lines.append('')
            lines.append('| 节点前缀 | 级别 | 实测状态 | 多源确认数 |')
            lines.append('|---|---|---|---:|')
            for n in udp_res['nodes']:
                tier_label = 'Tier1 实时出流' if n['tier'] == 1 else 'Tier2 在线/晚高峰满载'
                lines.append(f'| `http://{n["host"]}/{n["mode"]}/` | {tier_label} | {n["detail"]} | {n["votes"]} |')
        lines.append('')
        lines.append('**北京电信 udpxy 上游拉取状态**：')
        lines.append('')
        lines.append('| 上游来源 | 状态 | 提取候选数 |')
        lines.append('|---|---|---:|')
        for label, st, cnt in udp_res['upstream_stats']:
            lines.append(f'| `{label}` | {st} | {cnt} |')
        lines.append('')

    b.write_text('STATUS.md', lines)
    print('已更新 STATUS.md')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')

    ap = argparse.ArgumentParser(description='自动聚合验活公网单播与北京电信公网 udpxy 列表')
    ap.add_argument('--only', choices=('unicast', 'udpxy'), default=None, help='仅更新其中一种列表')
    ap.add_argument('--max-per-channel', type=int, default=3, help='公网单播单频道最多保留几条线路，默认 3')
    ap.add_argument('--max-udpxy', type=int, default=2, help='公网 udpxy 最多使用几个活节点，默认 2')
    ap.add_argument('--sync-migu', action='store_true', help='同步 zhanlala/migu-iptv 最新咪咕频道表')
    args = ap.parse_args()

    if args.sync_migu:
        migu_path = os.path.join(HERE, 'migu_channels.txt')
        old_migu = open(migu_path, encoding='utf-8').read() if os.path.exists(migu_path) else ''
        b.sync_migu()
        new_migu = open(migu_path, encoding='utf-8').read()
        if new_migu != old_migu:
            bj_rows_tmp = b.load_bj_channels()
            migu_rows_tmp = b.load_migu_channels()
            b.build_variant('multicast', bj_rows_tmp, migu_rows_tmp, segment='main', proxy=None)
            b.build_variant('udpxy', bj_rows_tmp, migu_rows_tmp, segment='main', proxy=b.DEFAULT_UDPXY_PREFIX)
            b.build_variant('multicast-alt', bj_rows_tmp, migu_rows_tmp, segment='alt', proxy=None)

    bj_rows = b.load_bj_channels()
    migu_rows = b.load_migu_channels()

    uni_res = None
    udp_res = None
    if args.only in (None, 'unicast'):
        uni_res = update_unicast(bj_rows, migu_rows, max_per_channel=args.max_per_channel)
    if args.only in (None, 'udpxy'):
        udp_res = update_udpxy_public(bj_rows, migu_rows, max_udpxy=args.max_udpxy)

    write_status_md(uni_res, udp_res)


if __name__ == '__main__':
    main()
