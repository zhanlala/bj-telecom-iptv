#!/usr/bin/env python3
"""纯运营商原盘组播转单播（udpxy）每日严选引擎（ffprobe 分辨率/帧率 + MPEG-TS PCR 码率 + 连接测速）。

特点：
  - 彻底摒弃画质参差不齐的野鸡公网单播，100% 采用运营商 IPTV 原盘组播转单播 + 咪咕 45 台
  - 零全网 IP 端口扫描：仅聚合每日活跃更新的公开 GitHub 仓库已发布的运营商 udpxy 节点与模板
  - 两阶段实测质检：
      1) 节点级测速初筛：实测 TTFB 延迟、下载吞吐、MPEG-TS PCR 原盘码率、实时比与 ffprobe 分辨率
      2) 频道级画质严选：4K 分组强制真 4K（height>=2000 / 码率>=12Mbps），高清分组淘汰低码标清
  - 每主机严格 Semaphore(2) 并发，避免触发公网 udpxy 并发上限（503 Client limit）

产出文件：
  - live.m3u / live.txt                 主推：多区域运营商原盘严选（每台最多 3 条高码高速线路）+ 咪咕 45 台
  - udpxy-public.m3u / udpxy-public.txt 纯北京电信公网全量 155 台（含新开 5 省 4K 与区县台）+ 咪咕 45 台
  - STATUS.md                           每日实测质检报告（分辨率/帧率/编码/码率/延迟/速度透明可查）
"""
import argparse
import datetime
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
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
FFPROBE_BIN = shutil.which('ffprobe')

SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE
HTTP_PROXY_URL = None


def make_opener(use_proxy=True):
    if use_proxy and HTTP_PROXY_URL:
        ph = urllib.request.ProxyHandler({'http': HTTP_PROXY_URL, 'https': HTTP_PROXY_URL})
    else:
        ph = urllib.request.ProxyHandler({})
    return urllib.request.build_opener(
        ph,
        urllib.request.HTTPSHandler(context=SSL_CTX),
    )


def detect_exit_isp():
    try:
        opener = make_opener(use_proxy=True)
        req = urllib.request.Request('https://myip.ipip.net', headers={'User-Agent': 'curl/8.0'})
        txt = opener.open(req, timeout=4).read().decode('utf-8', 'replace').strip()
        return txt.splitlines()[0][:100]
    except Exception:
        return '云端/未知出口'

# 8 大高质运营商原盘区域池（按北京电信用户亲和度排序：全国纯电信同网优先，北京联通兜底北京本地台）
REGIONS = [
    {
        'name': '北京电信',
        'priority': 0,
        'use_local_bj_template': True,
        'template_urls': [],
        'node_urls': [
            ('Wind5170/precise', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/ip/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1_ip_precise.txt', 10),
            ('q1017673817/ip', 'https://raw.githubusercontent.com/q1017673817/iptvz/main/ip/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1_ip.txt', 10),
            ('xcpab/good', 'https://raw.githubusercontent.com/xcpab/iptvzu/main/ip/good_%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1_ip.txt', 10),
            ('Wind5170/limited', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/output/limited/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1.m3u', 10),
            ('adminouyang/udpxy', 'https://raw.githubusercontent.com/adminouyang/231006/main/py/udpxy/output/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1.m3u', 10),
            ('Wind5170/pool', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/ip/%E5%8C%97%E4%BA%AC%E7%94%B5%E4%BF%A1_ip.txt', 15),
        ],
    },
    {
        'name': '河北电信',
        'priority': 1,
        'use_local_bj_template': False,
        'template_urls': [
            'https://raw.githubusercontent.com/Wind5170/IPTV/main/output/limited/%E6%B2%B3%E5%8C%97%E7%94%B5%E4%BF%A1.m3u',
            'https://raw.githubusercontent.com/q1017673817/iptvz/main/txt/%E6%B2%B3%E5%8C%97%E7%94%B5%E4%BF%A1.txt',
            'https://raw.githubusercontent.com/xcpab/iptvzu/main/txt/%E6%B2%B3%E5%8C%97%E7%94%B5%E4%BF%A1.txt',
        ],
        'node_urls': [
            ('Wind5170/precise', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/ip/%E6%B2%B3%E5%8C%97%E7%94%B5%E4%BF%A1_ip_precise.txt', 8),
            ('q1017673817/ip', 'https://raw.githubusercontent.com/q1017673817/iptvz/main/ip/%E6%B2%B3%E5%8C%97%E7%94%B5%E4%BF%A1_ip.txt', 8),
            ('xcpab/good', 'https://raw.githubusercontent.com/xcpab/iptvzu/main/ip/good_%E6%B2%B3%E5%8C%97%E7%94%B5%E4%BF%A1_ip.txt', 8),
        ],
    },
    {
        'name': '上海电信',
        'priority': 2,
        'use_local_bj_template': False,
        'template_urls': [
            'https://raw.githubusercontent.com/Wind5170/IPTV/main/output/limited/%E4%B8%8A%E6%B5%B7%E7%94%B5%E4%BF%A1.m3u',
            'https://raw.githubusercontent.com/q1017673817/iptvz/main/txt/%E4%B8%8A%E6%B5%B7%E7%94%B5%E4%BF%A1.txt',
            'https://raw.githubusercontent.com/xcpab/iptvzu/main/txt/%E4%B8%8A%E6%B5%B7%E7%94%B5%E4%BF%A1.txt',
        ],
        'node_urls': [
            ('Wind5170/precise', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/ip/%E4%B8%8A%E6%B5%B7%E7%94%B5%E4%BF%A1_ip_precise.txt', 8),
            ('q1017673817/ip', 'https://raw.githubusercontent.com/q1017673817/iptvz/main/ip/%E4%B8%8A%E6%B5%B7%E7%94%B5%E4%BF%A1_ip.txt', 8),
            ('xcpab/good', 'https://raw.githubusercontent.com/xcpab/iptvzu/main/ip/good_%E4%B8%8A%E6%B5%B7%E7%94%B5%E4%BF%A1_ip.txt', 8),
        ],
    },
    {
        'name': '江苏电信',
        'priority': 3,
        'use_local_bj_template': False,
        'template_urls': [
            'https://raw.githubusercontent.com/q1017673817/iptvz/main/txt/%E6%B1%9F%E8%8B%8F%E7%94%B5%E4%BF%A1.txt',
            'https://raw.githubusercontent.com/Wind5170/IPTV/main/output/limited/%E6%B1%9F%E8%8B%8F%E7%94%B5%E4%BF%A1.m3u',
            'https://raw.githubusercontent.com/xcpab/iptvzu/main/txt/%E6%B1%9F%E8%8B%8F%E7%94%B5%E4%BF%A1.txt',
        ],
        'node_urls': [
            ('Wind5170/precise', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/ip/%E6%B1%9F%E8%8B%8F%E7%94%B5%E4%BF%A1_ip_precise.txt', 8),
            ('xcpab/good', 'https://raw.githubusercontent.com/xcpab/iptvzu/main/ip/good_%E6%B1%9F%E8%8B%8F%E7%94%B5%E4%BF%A1_ip.txt', 8),
            ('q1017673817/ip', 'https://raw.githubusercontent.com/q1017673817/iptvz/main/ip/%E6%B1%9F%E8%8B%8F%E7%94%B5%E4%BF%A1_ip.txt', 8),
        ],
    },
    {
        'name': '浙江电信',
        'priority': 4,
        'use_local_bj_template': False,
        'template_urls': [
            'https://raw.githubusercontent.com/q1017673817/iptvz/main/txt/%E6%B5%99%E6%B1%9F%E7%94%B5%E4%BF%A1.txt',
            'https://raw.githubusercontent.com/Wind5170/IPTV/main/output/limited/%E6%B5%99%E6%B1%9F%E7%94%B5%E4%BF%A1.m3u',
            'https://raw.githubusercontent.com/xcpab/iptvzu/main/txt/%E6%B5%99%E6%B1%9F%E7%94%B5%E4%BF%A1.txt',
        ],
        'node_urls': [
            ('Wind5170/precise', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/ip/%E6%B5%99%E6%B1%9F%E7%94%B5%E4%BF%A1_ip_precise.txt', 8),
            ('xcpab/good', 'https://raw.githubusercontent.com/xcpab/iptvzu/main/ip/good_%E6%B5%99%E6%B1%9F%E7%94%B5%E4%BF%A1_ip.txt', 8),
            ('q1017673817/ip', 'https://raw.githubusercontent.com/q1017673817/iptvz/main/ip/%E6%B5%99%E6%B1%9F%E7%94%B5%E4%BF%A1_ip.txt', 8),
        ],
    },
    {
        'name': '广东电信',
        'priority': 5,
        'use_local_bj_template': False,
        'template_urls': [
            'https://raw.githubusercontent.com/Wind5170/IPTV/main/output/limited/%E5%B9%BF%E4%B8%9C%E7%94%B5%E4%BF%A1.m3u',
            'https://raw.githubusercontent.com/xcpab/iptvzu/main/txt/%E5%B9%BF%E4%B8%9C%E7%94%B5%E4%BF%A1.txt',
            'https://raw.githubusercontent.com/q1017673817/iptvz/main/txt/%E5%B9%BF%E4%B8%9C%E7%94%B5%E4%BF%A1.txt',
        ],
        'node_urls': [
            ('Wind5170/precise', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/ip/%E5%B9%BF%E4%B8%9C%E7%94%B5%E4%BF%A1_ip_precise.txt', 8),
            ('q1017673817/ip', 'https://raw.githubusercontent.com/q1017673817/iptvz/main/ip/%E5%B9%BF%E4%B8%9C%E7%94%B5%E4%BF%A1_ip.txt', 8),
            ('xcpab/good', 'https://raw.githubusercontent.com/xcpab/iptvzu/main/ip/good_%E5%B9%BF%E4%B8%9C%E7%94%B5%E4%BF%A1_ip.txt', 8),
        ],
    },
    {
        'name': '四川电信',
        'priority': 6,
        'use_local_bj_template': False,
        'template_urls': [
            'https://raw.githubusercontent.com/Wind5170/IPTV/main/output/limited/%E5%9B%9B%E5%B7%9D%E7%94%B5%E4%BF%A1.m3u',
            'https://raw.githubusercontent.com/xcpab/iptvzu/main/txt/%E5%9B%9B%E5%B7%9D%E7%94%B5%E4%BF%A1.txt',
            'https://raw.githubusercontent.com/q1017673817/iptvz/main/txt/%E5%9B%9B%E5%B7%9D%E7%94%B5%E4%BF%A1.txt',
        ],
        'node_urls': [
            ('Wind5170/precise', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/ip/%E5%9B%9B%E5%B7%9D%E7%94%B5%E4%BF%A1_ip_precise.txt', 8),
            ('q1017673817/ip', 'https://raw.githubusercontent.com/q1017673817/iptvz/main/ip/%E5%9B%9B%E5%B7%9D%E7%94%B5%E4%BF%A1_ip.txt', 8),
            ('xcpab/good', 'https://raw.githubusercontent.com/xcpab/iptvzu/main/ip/good_%E5%9B%9B%E5%B7%9D%E7%94%B5%E4%BF%A1_ip.txt', 8),
        ],
    },
    {
        'name': '北京联通',
        'priority': 7,
        'use_local_bj_template': False,
        'template_urls': [
            'https://raw.githubusercontent.com/Wind5170/IPTV/main/output/limited/%E5%8C%97%E4%BA%AC%E8%81%94%E9%80%9A.m3u',
            'https://raw.githubusercontent.com/q1017673817/iptvz/main/txt/%E5%8C%97%E4%BA%AC%E8%81%94%E9%80%9A.txt',
            'https://raw.githubusercontent.com/xcpab/iptvzu/main/txt/%E5%8C%97%E4%BA%AC%E8%81%94%E9%80%9A.txt',
        ],
        'node_urls': [
            ('Wind5170/precise', 'https://raw.githubusercontent.com/Wind5170/IPTV/main/ip/%E5%8C%97%E4%BA%AC%E8%81%94%E9%80%9A_ip_precise.txt', 8),
            ('q1017673817/ip', 'https://raw.githubusercontent.com/q1017673817/iptvz/main/ip/%E5%8C%97%E4%BA%AC%E8%81%94%E9%80%9A_ip.txt', 8),
            ('xcpab/good', 'https://raw.githubusercontent.com/xcpab/iptvzu/main/ip/good_%E5%8C%97%E4%BA%AC%E8%81%94%E9%80%9A_ip.txt', 8),
        ],
    },
]


def fetch_text(url, timeout=10):
    opener = make_opener(use_proxy=False)
    req = urllib.request.Request(url, headers={'User-Agent': 'curl/8.0'})
    with opener.open(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'replace')


def is_public_host(host_port):
    if ':' not in host_port:
        return False
    host, port_s = host_port.rsplit(':', 1)
    host = host.strip().lower()
    if not port_s.isdigit() or not (1 <= int(port_s) <= 65535):
        return False
    if not host or '.' not in host or host in ('localhost', 'ipipip'):
        return False
    if host.startswith(('10.', '127.', '192.168.', '225.', '239.', '233.', '238.', '224.', '0.', '169.254.')):
        return False
    if re.match(r'^172\.(1[6-9]|2\d|3[01])\.', host):
        return False
    if re.match(r'^[\d.]+$', host):
        parts = host.split('.')
        if len(parts) != 4 or any(not p.isdigit() or int(p) > 255 for p in parts):
            return False
    return True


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
            url = url.strip().split('$', 1)[0].strip()
            if url.startswith(('http://', 'https://')):
                items.append((name.strip(), url))
    return items


# ---------------- 频道归一化与映射 ----------------

def clean_raw_name(name):
    s = name.strip()
    s = s.replace('⁺', '+').replace('＋', '+').replace('－', '-').replace('—', '-')
    s = re.sub(
        r'[\[\(（【][^\]\)）】]*(?:1080p|720p|576p|480p|50fps|50p|25p|hd|sd|高清|标清|超清|hdr|sdr|ac3|ipv4|ipv6|测试|备|线路\d*)[^\]\)）】]*[\]\)）】]',
        '',
        s,
        flags=re.I,
    )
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
            '华数爱上4k电影': '爱上4K',
        }

        self.cctv_num = {}
        for ch in self.rows_order:
            if ch['group'] == '央视':
                m = re.match(r'^CCTV(\d+)(?!\+)', ch['name'])
                if m and ch['name'] not in ('CCTV4欧洲', 'CCTV4美洲'):
                    self.cctv_num[int(m.group(1))] = ch['name']

        self.weishi = {ch['name']: ch['name'] for ch in self.rows_order if ch['group'] == '卫视'}

        self.aliases = {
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
            '睛彩竞技': '睛彩竞技(组播)',
            '睛彩篮球': '睛彩篮球(组播)',
            '睛彩青少': '睛彩青少(组播)',
            '睛彩广场舞': '睛彩广场舞(组播)',
            '北京iptv淘baby': '北京IPTV淘BABY',
            '北京淘baby': '北京IPTV淘BABY',
            '北京iptv淘剧场': '北京IPTV淘剧场',
            '北京淘剧场': '北京IPTV淘剧场',
            '北京iptv淘电影': '北京IPTV淘电影',
            '北京淘电影': '北京IPTV淘电影',
            '北京iptv淘娱乐': '北京IPTV淘娱乐',
            '北京淘娱乐': '北京IPTV淘娱乐',
            '北京iptv萌宠tv': '北京IPTV萌宠TV',
            '北京萌宠tv': '北京IPTV萌宠TV',
        }

    def match(self, raw_name):
        s = clean_raw_name(raw_name)
        sl = s.lower()
        if not sl:
            return None

        if 'kaku' in sl and 'brtv' in sl:
            return 'BRTV卡酷少儿'

        # 1. 4K 严格匹配
        if '4k' in sl:
            s_4k = re.sub(r'超高清|超清|高清|超|hdr|sdr|50p|25p|ac3|-', '', sl)
            for k, target in self.uhd_map.items():
                if s_4k == k:
                    return target
            if s_4k.startswith('cctv4k'):
                return 'CCTV4K超高清(50P)'
            if '北京卫视4k' in s_4k:
                return '北京卫视4K(50P/AC3)'
            if '爱上4k' in s_4k:
                return '爱上4K'
            if '北京iptv4k' in s_4k:
                return '北京IPTV4K超清'
            return None

        # 2. CCTV 严格匹配
        if 'cctv' in sl:
            if 'cctv5+' in sl or 'cctv-5+' in sl or 'cctv5plus' in sl:
                return 'CCTV5+体育赛事'
            if ('欧洲' in s or 'eu' in sl) and '4' in sl:
                return 'CCTV4欧洲'
            if ('美洲' in s or 'am' in sl) and '4' in sl:
                return 'CCTV4美洲'
            m = re.match(r'^cctv-?(\d{1,2})(?!\d|\+|k)', sl)
            if m:
                num = int(m.group(1))
                if num in self.cctv_num:
                    return self.cctv_num[num]
            return None

        # 3. 别名表
        s_trim = re.sub(r'(?:hd|sd|高清|标清|超清)$', '', sl)
        for cand in (sl, s_trim, re.sub(r'频道$', '', s_trim)):
            if cand in self.aliases:
                return self.aliases[cand]

        # 4. 省卫视
        s_no_pd = re.sub(r'频道$', '', s_trim)
        for ws in self.weishi:
            if s_trim == ws.lower() or s_no_pd == ws.lower():
                return ws

        return None


# ---------------- MPEG-TS PCR 精确码率 + ffprobe 硬件级校验 ----------------

def parse_ts_pcr_bitrate(data):
    """纯 Python 解析 MPEG-TS PCR 27MHz 时间戳，计算真实原盘码率（Mbps）。"""
    pcrs = {}
    n = len(data)
    i = 0
    # 对齐第一个 0x47 同步字节
    while i + 376 <= n and not (data[i] == 0x47 and data[i + 188] == 0x47):
        i += 1
    while i + 188 <= n:
        if data[i] != 0x47:
            i += 1
            continue
        pid = ((data[i + 1] & 0x1F) << 8) | data[i + 2]
        afc = (data[i + 3] >> 4) & 0x03
        if afc in (2, 3):
            afl = data[i + 4]
            if afl >= 7 and (data[i + 5] & 0x10):
                b0, b1, b2, b3, b4, b5 = data[i + 6:i + 12]
                base = (b0 << 25) | (b1 << 17) | (b2 << 9) | (b3 << 1) | (b4 >> 7)
                ext = ((b4 & 0x01) << 8) | b5
                sec = (base * 300 + ext) / 27000000.0
                pcrs.setdefault(pid, []).append((i, sec))
        i += 188
    best_br = 0.0
    for pts in pcrs.values():
        if len(pts) >= 2:
            dt = pts[-1][1] - pts[0][1]
            dbytes = pts[-1][0] - pts[0][0]
            if 0.04 < dt < 30.0 and dbytes > 0:
                best_br = max(best_br, dbytes * 8 / dt / 1e6)
    return best_br


def parse_fps(rate_str):
    if not rate_str or rate_str in ('0/0', 'N/A'):
        return 0.0
    try:
        if '/' in rate_str:
            a, b_val = rate_str.split('/', 1)
            bv = float(b_val)
            return float(a) / bv if bv > 0 else 0.0
        return float(rate_str)
    except ValueError:
        return 0.0


def ffprobe_bytes(data):
    """对已下载到内存的 TS 样本离线执行 ffprobe（零额外网络流量，约 30ms）。"""
    if not FFPROBE_BIN or len(data) < 65536:
        return {}
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix='.ts', delete=False) as tf:
            tf.write(data)
            tmp_path = tf.name
        r = subprocess.run(
            [
                FFPROBE_BIN,
                '-v', 'quiet',
                '-print_format', 'json',
                '-show_streams',
                '-show_format',
                '-analyzeduration', '2000000',
                '-probesize', str(len(data)),
                tmp_path,
            ],
            capture_output=True,
            text=True,
            timeout=4,
        )
        if r.returncode != 0 or not r.stdout.strip():
            return {}
        info = json.loads(r.stdout)
        out = {'width': 0, 'height': 0, 'fps': 0.0, 'vcodec': '', 'acodec': '', 'fmt_br_mbps': 0.0}
        fmt_br = info.get('format', {}).get('bit_rate')
        if fmt_br and str(fmt_br).isdigit():
            out['fmt_br_mbps'] = int(fmt_br) / 1e6
        for st in info.get('streams', []):
            ct = st.get('codec_type')
            if ct == 'video' and out['height'] == 0:
                out['width'] = int(st.get('width') or 0)
                out['height'] = int(st.get('height') or 0)
                fps = parse_fps(st.get('avg_frame_rate')) or parse_fps(st.get('r_frame_rate'))
                # 排除异常高值（部分 TS 报 90000）
                out['fps'] = fps if 10.0 <= fps <= 120.0 else 0.0
                out['vcodec'] = (st.get('codec_name') or '').lower()
            elif ct == 'audio' and not out['acodec']:
                out['acodec'] = (st.get('codec_name') or '').lower()
        return out
    except Exception:
        return {}
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def probe_ts_stream(url, sample_bytes=524288, timeout=3.0, max_read_sec=2.5, use_ffprobe=True):
    """拉取真实 MPEG-TS 样本，带无条件读取超时上限，返回完整质量与速度指标字典。"""
    opener = make_opener(use_proxy=True)
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={'User-Agent': UA})
        with opener.open(req, timeout=timeout) as r:
            ttfb_ms = int((time.time() - t0) * 1000)
            if r.status != 200:
                return {'ok': False, 'status': r.status, 'ttfb_ms': ttfb_ms, 'detail': f'http {r.status}'}
            t1 = time.time()
            chunks = []
            got = 0
            read_fn = getattr(r, 'read1', r.read)
            while got < sample_bytes:
                if time.time() - t1 > max_read_sec:
                    break
                buf = read_fn(min(16384, sample_bytes - got))
                if not buf:
                    break
                chunks.append(buf)
                got += len(buf)
            dt = max(time.time() - t1, 0.001)
            data = b''.join(chunks)

        if len(data) < 65536:
            return {'ok': False, 'status': 200, 'ttfb_ms': ttfb_ms, 'detail': f'short {len(data)}B'}

        # 确认合法 MPEG-TS 同步字节
        sync_ok = False
        idx = data.find(b'G', 0, 512)
        while idx != -1 and idx + 188 < len(data):
            if data[idx + 188:idx + 189] == b'G':
                sync_ok = True
                break
            idx = data.find(b'G', idx + 1, 512)
        if not sync_ok:
            return {'ok': False, 'status': 200, 'ttfb_ms': ttfb_ms, 'detail': 'not mpeg-ts'}

        speed_mbps = len(data) * 8 / 1e6 / dt
        pcr_br = parse_ts_pcr_bitrate(data)
        fp = ffprobe_bytes(data) if use_ffprobe else {}
        stream_br = pcr_br if pcr_br > 0.3 else fp.get('fmt_br_mbps', 0.0)
        ratio = (speed_mbps / stream_br) if stream_br > 0.3 else 1.0

        return {
            'ok': True,
            'status': 200,
            'ttfb_ms': ttfb_ms,
            'speed_mbps': speed_mbps,
            'stream_br': stream_br,
            'ratio': ratio,
            'bytes': len(data),
            'width': fp.get('width', 0),
            'height': fp.get('height', 0),
            'fps': fp.get('fps', 0.0),
            'vcodec': fp.get('vcodec', ''),
            'acodec': fp.get('acodec', ''),
            'detail': 'ok',
        }
    except urllib.error.HTTPError as he:
        return {'ok': False, 'status': he.code, 'ttfb_ms': int((time.time() - t0) * 1000), 'detail': f'http {he.code}'}
    except Exception as e:
        return {'ok': False, 'status': 0, 'ttfb_ms': int((time.time() - t0) * 1000), 'detail': str(e)[:40]}


def check_udpxy_status_page(host_port):
    try:
        opener = make_opener()
        req = urllib.request.Request(f'http://{host_port}/status', headers={'User-Agent': UA})
        with opener.open(req, timeout=3.0) as r:
            body = r.read(4096).decode('utf-8', 'ignore').lower()
            return r.status == 200 and ('udpxy' in body or 'multi stream daemon' in body)
    except Exception:
        return False


# ---------------- 区域模板与节点加载 ----------------

def extract_rtp_suffix(url):
    """提取 /rtp/x.x.x.x:port 或 /udp/x.x.x.x:port 中的 (mode, addr)。"""
    m = re.search(r'/(rtp|udp)/(\d{1,3}(?:\.\d{1,3}){3}:\d{2,5})', url)
    if not m:
        return None
    return m.group(1), m.group(2)


def is_sd_raw_name(raw_name):
    return bool(re.search(r'(?:标清|\bSD\b|576p|480p)', raw_name, flags=re.I))


def load_region_data(reg_cfg, bj_rows, matcher):
    """加载区域候选主机列表与频道->[(mode, multicast_addr)]模板映射。"""
    host_votes = Counter()
    ch_paths = defaultdict(list)  # canonical_ch -> list of (mode, addr)
    ch_is_sd = {}
    seen_ch_addr = defaultdict(set)
    cctv1_refs_hd = []
    cctv1_refs_sd = []
    seen_ref_addr = set()

    if reg_cfg['use_local_bj_template']:
        for ch in bj_rows:
            if ch['group'] == '轮播':
                continue
            ch_paths[ch['name']].append(('rtp', ch['main']))
            seen_ch_addr[ch['name']].add(ch['main'])
            if ch['name'] == 'CCTV1综合':
                for addr in (ch['main'], ch.get('alt')):
                    if addr and addr not in seen_ref_addr:
                        seen_ref_addr.add(addr)
                        cctv1_refs_hd.append(('rtp', addr))
            elif ch['name'] == 'BRTV北京卫视' and ch['main'] not in seen_ref_addr:
                seen_ref_addr.add(ch['main'])
                cctv1_refs_hd.append(('rtp', ch['main']))

    ch_group = {ch['name']: ch['group'] for ch in bj_rows}
    for turl in reg_cfg['template_urls']:
        try:
            text = fetch_text(turl, timeout=10)
            for raw_name, u in parse_playlist(text):
                hp = urllib.parse.urlsplit(u).netloc
                if is_public_host(hp):
                    host_votes[hp] += 1
                rtp = extract_rtp_suffix(u)
                if not rtp:
                    continue
                target = matcher.match(raw_name)
                if not target:
                    continue
                mode, addr = rtp
                sd_flag = is_sd_raw_name(raw_name)
                if target == 'CCTV1综合' and addr not in seen_ref_addr:
                    seen_ref_addr.add(addr)
                    if sd_flag:
                        cctv1_refs_sd.append((mode, addr))
                    else:
                        cctv1_refs_hd.append((mode, addr))
                max_p = 2 if ch_group.get(target) == '4K' else 1
                if addr not in seen_ch_addr[target]:
                    if len(ch_paths[target]) < max_p:
                        if sd_flag and ch_paths[target]:
                            continue
                        seen_ch_addr[target].add(addr)
                        ch_paths[target].append((mode, addr))
                        ch_is_sd[target] = sd_flag
                    elif max_p == 1 and ch_is_sd.get(target) and not sd_flag:
                        # 用非标清路径替换先读到的标清路径
                        seen_ch_addr[target].add(addr)
                        ch_paths[target][0] = (mode, addr)
                        ch_is_sd[target] = False
        except Exception as e:
            print(f'[{reg_cfg["name"]}] 模板拉取失败 {turl.split("/")[-1]}: {e}', flush=True)

    for _, nurl, limit in reg_cfg['node_urls']:
        try:
            text = fetch_text(nurl, timeout=12)
            found = re.findall(r'(?:https?://)?([0-9a-zA-Z.-]+:\d{2,5})', text)
            added = 0
            seen = set()
            for hp in found:
                if hp in seen or not is_public_host(hp):
                    continue
                seen.add(hp)
                host_votes[hp] += 2
                added += 1
                if added >= limit:
                    break
        except Exception:
            pass

    # 选择基准测试频道（优先收集最多 4 条 CCTV1综合 路径以防首条误踩标清，其次 BRTV北京卫视）
    ref_paths = (cctv1_refs_hd + cctv1_refs_sd)[:4]
    if not ref_paths:
        ref_paths = ch_paths.get('CCTV1综合') or ch_paths.get('BRTV北京卫视') or next(iter(ch_paths.values()), [])
        ref_paths = ref_paths[:4]
    return {
        'cfg': reg_cfg,
        'candidates': [hp for hp, _ in host_votes.most_common(12)],
        'host_votes': host_votes,
        'ch_paths': ch_paths,
        'ref_paths': ref_paths,
    }


def screen_region_hosts(reg_data, min_ratio=0.70, max_hosts=2):
    """阶段一：对该区域的候选 udpxy 节点做 1MB 真实 TS 码率/延迟/ffprobe 筛选。"""
    name = reg_data['cfg']['name']
    ref_paths = reg_data['ref_paths']
    if not ref_paths or not reg_data['candidates']:
        return [], [], []

    live_nodes = []
    tier2_nodes = []
    rejected_nodes = []

    def test_one(hp):
        best_res = None
        best_mode = ref_paths[0][0]
        got_503 = False
        zero_fail_count = 0
        last_err = '拉流失败'
        for mode, addr in ref_paths:
            path_zero_fail = False
            # 先按模板 mode，若 400/404 再试另一 mode
            for m_try in (mode, 'udp' if mode == 'rtp' else 'rtp'):
                url = f'http://{hp}/{m_try}/{addr}'
                res = probe_ts_stream(url, sample_bytes=1048576, timeout=3.0, max_read_sec=2.8, use_ffprobe=True)
                if res['ok']:
                    # 多个参考路径时，优先真 1080p 高清，其次按原盘码率择优
                    if best_res is None or (res['height'] >= 1000, res['stream_br']) > (best_res['height'] >= 1000, best_res['stream_br']):
                        best_res = res
                        best_mode = m_try
                    break
                last_err = res.get('detail') or last_err
                if res['status'] == 503:
                    got_503 = True
                    break
                if res['status'] in (400, 404):
                    continue
                if res['status'] == 0:
                    path_zero_fail = True
                break
            if best_res and best_res['stream_br'] >= 6.0 and (best_res['height'] == 0 or best_res['height'] >= 1000):
                break
            if got_503 and not best_res:
                break
            if path_zero_fail and not best_res:
                zero_fail_count += 1
                if zero_fail_count >= 2:
                    break
        if best_res:
            return hp, 'live', best_mode, best_res
        if got_503:
            return hp, 'busy_503', ref_paths[0][0], {'detail': 'HTTP 503 Client limit'}
        # 严禁 /status-only 假在线进入 live 或 tier2；仅对北京电信超时节点检测 /status 用于排错标注
        fake_online = False
        reason = last_err
        if name == '北京电信' and any(k in last_err.lower() for k in ('timed out', 'timeout', 'short')):
            if check_udpxy_status_page(hp):
                fake_online = True
                reason = '假在线（/status 200 但拉流无视频，已拦截）'
        return hp, 'dead', None, {'detail': reason, 'fake_online': fake_online}

    with ThreadPoolExecutor(max_workers=6) as pool:
        for hp, kind, mode, res in pool.map(test_one, reg_data['candidates']):
            if kind == 'live':
                br = res['stream_br']
                ratio = res['ratio']
                ttfb = res['ttfb_ms']
                h = res['height']
                # 硬画质门槛：拒绝低码残血（<4.5M）、非高清（ffprobe<1000p）、慢延迟（>2500ms）、卡顿（ratio<min_ratio）
                reasons = []
                if ttfb > 2500:
                    reasons.append(f'ttfb={ttfb}ms > 2500ms')
                if not (br >= 4.5 or (br == 0 and h >= 1000)):
                    reasons.append(f'br={br:.1f}M < 4.5M')
                if h > 0 and h < 1000:
                    reasons.append(f'h={h}p < 1000p')
                if ratio < min_ratio:
                    reasons.append(f'ratio={ratio:.2f} < {min_ratio:.2f}')
                passed = len(reasons) == 0
                tag = 'PASS' if passed else 'DROP'
                res_str = f'{res["width"]}x{h} {res["fps"]:.0f}p {res["vcodec"]}' if h else 'no-ffprobe'
                print(
                    f'[{name}] {tag} {hp:26} | ttfb={ttfb:4}ms | spd={res["speed_mbps"]:5.1f}M | '
                    f'br={br:4.1f}M | ratio={ratio:.2f} | {res_str}',
                    flush=True,
                )
                if passed:
                    live_nodes.append({
                        'region': name,
                        'priority': reg_data['cfg']['priority'],
                        'host': hp,
                        'mode': mode,
                        'votes': reg_data['host_votes'][hp],
                        **res,
                    })
                else:
                    rejected_nodes.append({
                        'region': name,
                        'host': hp,
                        'kind': 'DROP',
                        'reason': '画质/速度未达标（' + ', '.join(reasons) + '）',
                    })
            elif kind == 'busy_503':
                tier2_nodes.append({
                    'region': name,
                    'priority': reg_data['cfg']['priority'],
                    'host': hp,
                    'mode': mode,
                    'votes': reg_data['host_votes'][hp],
                    'detail': res.get('detail', 'HTTP 503 Client limit'),
                })
                print(f'[{name}] TIER2 {hp:25} | {res.get("detail")}', flush=True)
            else:
                rkind = 'FAKE_ONLINE' if res.get('fake_online') else 'DEAD'
                rdetail = res.get('detail', '拉流失败')
                rejected_nodes.append({
                    'region': name,
                    'host': hp,
                    'kind': rkind,
                    'reason': rdetail,
                })
                if rkind == 'FAKE_ONLINE':
                    print(f'[{name}] BLOCK {hp:25} | {rdetail}', flush=True)

    # 按：码率档位（高码优先） -> 实时比达标 -> 低延迟排序
    live_nodes.sort(key=lambda n: (-round(n['stream_br'] / 1.5), -min(n['ratio'], 1.2), n['ttfb_ms']))
    tier2_nodes.sort(key=lambda n: -n['votes'])
    return live_nodes[:max_hosts], tier2_nodes, rejected_nodes


# ---------------- 阶段二：频道级码率/分辨率/速度严选 ----------------

def quality_sort_key(item):
    """单频道多线路排序键（越小越靠前）。"""
    h = item['height']
    fps = item['fps']
    br = item['stream_br']
    # 分辨率+帧率档位：4K 50P > 4K > 1080p 50P > 1080p > other
    if h >= 2000:
        tier = 4 if fps >= 45 else 3
    elif h >= 1000:
        tier = 2 if fps >= 45 else 1
    else:
        # 无 ffprobe 时用原盘码率近似区分 4K / 高码高清 / 普通高清
        if br >= 14.0:
            tier = 3
        elif br >= 6.5:
            tier = 2
        elif br >= 4.0:
            tier = 1
        else:
            tier = 0
    br_bucket = round(min(br, 45.0) / 2.0)
    return (-tier, -br_bucket, item['priority'], item['ttfb_ms'], -item['speed_mbps'])


def screen_channels(bj_rows, region_datasets, region_live_nodes, min_ratio=0.70, max_per_channel=3, quick=False):
    """阶段二：在各区域最优节点上按每主机 Semaphore(2) + 连续失败熔断并发实测频道真实码率与分辨率。"""
    quick_keep = {
        'CCTV1综合', 'CCTV2财经', 'CCTV3综艺', 'CCTV5体育', 'CCTV5+体育赛事', 'CCTV6电影', 'CCTV8电视剧', 'CCTV13新闻',
        'BRTV北京卫视', 'BRTV文艺', 'BRTV体育休闲', 'BRTV新闻',
        '湖南卫视', '浙江卫视', '江苏卫视', '东方卫视', '广东卫视', '深圳卫视', '山东卫视', '重温经典',
    }
    ch_meta = {ch['name']: ch for ch in bj_rows if ch['group'] != '轮播'}
    host_sems = {}
    host_lock = threading.Lock()
    host_fail_streak = Counter()
    host_tripped = set()
    jobs = []

    per_region_jobs = []
    for reg_data in region_datasets:
        rname = reg_data['cfg']['name']
        nodes = region_live_nodes.get(rname, [])
        if not nodes:
            continue
        primary = nodes[0]
        hp = primary['host']
        host_sems.setdefault(hp, threading.Semaphore(2))
        rjobs = []
        for ch_name, paths in reg_data['ch_paths'].items():
            if ch_name not in ch_meta:
                continue
            grp = ch_meta[ch_name]['group']
            if quick and grp != '4K' and ch_name not in quick_keep:
                continue
            for mode, addr in paths:
                rjobs.append((ch_name, grp, reg_data['cfg']['priority'], rname, primary, nodes[1:], mode, addr))
        if rjobs:
            per_region_jobs.append(rjobs)

    # 跨区域轮询交错排程（round-robin），确保所有活跃区域真正并行跑满每主机 2 并发，杜绝线程饥饿
    jobs = []
    max_len = max((len(rj) for rj in per_region_jobs), default=0)
    for idx in range(max_len):
        for rj in per_region_jobs:
            if idx < len(rj):
                jobs.append(rj[idx])

    print(f'\n[阶段二] 待实测运营商原盘频道流共 {len(jobs)} 条（跨 {len(per_region_jobs)} 区域交错并行，每主机限并发 2），开始质检...', flush=True)

    def run_job(job):
        ch_name, grp, prio, rname, primary, backups, mode, addr = job
        hp = primary['host']
        with host_lock:
            if hp in host_tripped:
                return None
        sem = host_sems[hp]
        sbytes = 1179648 if grp == '4K' else 524288
        max_sec = 3.2 if grp == '4K' else 2.2
        url = f'http://{hp}/{mode}/{addr}'
        with sem:
            with host_lock:
                if hp in host_tripped:
                    return None
            res = probe_ts_stream(url, sample_bytes=sbytes, timeout=3.0, max_read_sec=max_sec, use_ffprobe=True)
        with host_lock:
            if res['ok']:
                host_fail_streak[hp] = 0
            else:
                host_fail_streak[hp] += 1
                if host_fail_streak[hp] >= 8 and hp not in host_tripped:
                    host_tripped.add(hp)
                    print(f'[熔断] {rname} 节点 {hp} 连续失败 8 次（最后原因：{res.get("detail")}），跳过剩余探测', flush=True)
        if not res['ok']:
            return None
        return {
            'ch_name': ch_name,
            'group': grp,
            'priority': prio,
            'region': rname,
            'host': hp,
            'mode': mode,
            'addr': addr,
            'url': url,
            'backup_nodes': backups,
            **res,
        }

    raw_passed = defaultdict(list)
    with ThreadPoolExecutor(max_workers=16) as pool:
        for res in pool.map(run_job, jobs):
            if not res:
                continue
            grp = res['group']
            h = res['height']
            br = res['stream_br']
            # 1) 4K 频道严苛门槛：绝不允许 1080p/720p 假 4K 混入
            if grp == '4K':
                if FFPROBE_BIN:
                    if h > 0 and h < 2000:
                        continue
                    if h == 0 and br < 12.0:
                        continue
                else:
                    if br < 12.0:
                        continue
            # 2) 连接延迟与实时比门槛
            if res['ttfb_ms'] > 3000:
                continue
            if res['ratio'] < min_ratio * 0.85:
                continue
            raw_passed[res['ch_name']].append(res)

    # 筛选与排序：高清频道剔除低码标清，每台保留最多 max_per_channel 条不同主机线路
    selected = {}
    global_used_urls = set()
    for ch in bj_rows:
        if ch['group'] == '轮播':
            continue
        cands = raw_passed.get(ch['name'])
        if not cands:
            continue

        # 非 4K 频道：若存在真 1080p / 高码(>=4.5M) 线路，则剔除低码标清(<900p 或 <4.0M)
        if ch['group'] != '4K':
            has_hd = any((c['height'] >= 1000) or (c['height'] == 0 and c['stream_br'] >= 4.5) for c in cands)
            if has_hd:
                cands = [
                    c for c in cands
                    if (c['height'] >= 900 if c['height'] > 0 else c['stream_br'] >= 4.0)
                ]

        cands.sort(key=quality_sort_key)
        chosen = []
        used_hosts = set()
        # 先从不同区域的主节点各挑最优
        for c in cands:
            if c['url'] in global_used_urls or c['host'] in used_hosts:
                continue
            used_hosts.add(c['host'])
            global_used_urls.add(c['url'])
            chosen.append(c)
            if len(chosen) >= max_per_channel:
                break

        # 若线路不足 max_per_channel，用同区域已通过阶段一的 #2 王牌备份节点补充（不同主机）
        if len(chosen) < max_per_channel:
            for c in list(chosen):
                for bn in c['backup_nodes']:
                    if len(chosen) >= max_per_channel:
                        break
                    bhp = bn['host']
                    if bhp in used_hosts:
                        continue
                    burl = f'http://{bhp}/{c["mode"]}/{c["addr"]}'
                    if burl in global_used_urls:
                        continue
                    used_hosts.add(bhp)
                    global_used_urls.add(burl)
                    bc = dict(c)
                    bc['host'] = bhp
                    bc['url'] = burl
                    bc['ttfb_ms'] = bn['ttfb_ms']
                    bc['speed_mbps'] = bn['speed_mbps']
                    chosen.append(bc)

        if chosen:
            selected[ch['name']] = chosen

    return selected


# ---------------- 写出播放列表与状态报告 ----------------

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


def build_live_playlist(bj_rows, migu_rows, selected):
    passed_channels = len(selected)
    passed_routes = sum(len(v) for v in selected.values())
    out_m3u = os.path.join(HERE, 'live.m3u')
    if passed_channels < 20 and os.path.exists(out_m3u):
        print(f'[live] 警告：本轮通过频道数过少 ({passed_channels})，保留现有 live.m3u 不覆写！')
        return {'kept_old': True, 'passed_channels': passed_channels, 'passed_routes': passed_routes}

    uhd_4k = []
    regular = []
    group_ch_counts = Counter()
    group_route_counts = Counter()

    for ch in bj_rows:
        if ch['group'] == '轮播':
            continue
        routes = selected.get(ch['name'])
        if not routes:
            continue
        group_ch_counts[ch['group']] += 1
        group_route_counts[ch['group']] += len(routes)
        bucket = uhd_4k if ch['group'] == '4K' else regular
        for r in routes:
            bucket.append({
                'group': ch['group'],
                'name': ch['name'],
                'tvg': ch['tvg'],
                'logo': ch['logo'],
                'url': r['url'],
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
    write_playlist_pair('live', entries)
    return {
        'kept_old': False,
        'passed_channels': passed_channels,
        'passed_routes': passed_routes,
        'total_entries': len(entries),
        'group_ch_counts': dict(group_ch_counts),
        'group_route_counts': dict(group_route_counts),
    }


def build_bj_public_udpxy(bj_rows, migu_rows, bj_live, bj_tier2, max_udpxy=2):
    chosen = list(bj_live[:max_udpxy])
    if not chosen and bj_tier2:
        chosen = [bj_tier2[0]]
    out_m3u = os.path.join(HERE, 'udpxy-public.m3u')
    if not chosen:
        if os.path.exists(out_m3u):
            print('[udpxy-public] 本轮未检测到北京电信公网节点，保留现有 udpxy-public.m3u')
        return {'kept_old': os.path.exists(out_m3u), 'nodes': []}

    uhd_4k, regular, carousel = [], [], []
    for ch in bj_rows:
        bucket = uhd_4k if ch['group'] == '4K' else (carousel if ch['group'] == '轮播' else regular)
        for n in chosen:
            bucket.append({
                'group': ch['group'],
                'name': ch['name'],
                'tvg': ch['tvg'],
                'logo': ch['logo'],
                'url': f'http://{n["host"]}/{n["mode"]}/{ch["main"]}',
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
    return {'kept_old': False, 'nodes': chosen, 'total_entries': len(entries)}


def write_status_md(region_live_nodes, bj_tier2, selected, live_res, bj_pub_res, min_ratio, exit_isp, active_regions, region_rejected, region_cand_counts, region_tier2_counts):
    now_str = datetime.datetime.now(BJT).strftime('%Y-%m-%d %H:%M:%S CST (UTC+8)')
    fp_status = f'已启用 (`{os.path.basename(FFPROBE_BIN)}`)' if FFPROBE_BIN else '未安装（使用纯 Python MPEG-TS PCR 码率校验）'
    lines = [
        '# 每日原盘质检与自动更新报告（STATUS）',
        '',
        f'- **最近运行时间**：`{now_str}`',
        f'- **本次检测出口**：`{exit_isp}`',
        f'- **检测区域范围**：`{" / ".join(r["name"] for r in active_regions)}`',
        f'- **流媒体画质检测引擎**：{fp_status}',
        f'- **节点实时比门槛**：`>= {min_ratio:.2f}`（高码优先 + 低 TTFB 延迟排序）',
        '',
        '## 1. 主力严选列表（`live.m3u` / `live.txt`）',
        '',
    ]

    if live_res.get('kept_old'):
        lines.append(f'> 本轮通过频道过少（{live_res["passed_channels"]} 台），已保留上一次可用列表。')
    else:
        lines.append(
            f'- 100% 运营商原盘组播转单播实测通过：**{live_res["passed_channels"]} 个频道**（共 **{live_res["passed_routes"]} 条线路**）'
            f'+ **咪咕 45 台**，合计 **{live_res["total_entries"]} 条线路**。'
        )
        lines.append('')
        lines.append('| 分组 | 频道数 | 线路数 |')
        lines.append('|---|---:|---:|')
        for g in ('4K', '咪咕', '赛事', '央视', '北京', '卫视', '特色'):
            ch_c = live_res['group_ch_counts'].get(g, 0)
            rt_c = live_res['group_route_counts'].get(g, 0)
            if ch_c:
                lines.append(f'| {g} | {ch_c} | {rt_c} |')

    lines.extend([
        '',
        '## 2. 阶段一入选运营商王牌节点实测数据',
        '',
        '| 区域 | 节点前缀 | 首字节延迟 | 实测下载 | 原盘码率(PCR) | 实时比 | 基准流画质 |',
        '|---|---|---:|---:|---:|---:|---|',
    ])
    for reg in active_regions:
        rname = reg['name']
        for n in region_live_nodes.get(rname, []):
            q = f'{n["width"]}x{n["height"]} {n["fps"]:.0f}p {n["vcodec"]}/{n["acodec"]}' if n['height'] else 'MPEG-TS (PCR)'
            lines.append(
                f'| {rname} | `http://{n["host"]}/{n["mode"]}/` | {n["ttfb_ms"]} ms | '
                f'{n["speed_mbps"]:.1f} Mbps | {n["stream_br"]:.1f} Mbps | {n["ratio"]:.2f} | {q} |'
            )

    uhd_rows = [(name, routes[0]) for name, routes in selected.items() if routes[0]['group'] == '4K']
    if uhd_rows:
        lines.extend([
            '',
            '## 3. 4K 分组逐台实测质检（展示每台第 1 主线路）',
            '',
            '| 频道 | 来源区域 | 实测画质 | 原盘码率 | 首字节延迟 | 入选线路数 |',
            '|---|---|---|---:|---:|---:|',
        ])
        for name, r in uhd_rows:
            q = f'{r["width"]}x{r["height"]} {r["fps"]:.0f}p {r["vcodec"]}' if r['height'] else '4K TS'
            lines.append(
                f'| {name} | {r["region"]} | {q} | {r["stream_br"]:.1f} Mbps | '
                f'{r["ttfb_ms"]} ms | {len(selected[name])} |'
            )

    lines.extend([
        '',
        '## 4. 纯北京电信公网全量列表（`udpxy-public.m3u` / `udpxy-public.txt`）',
        '',
    ])
    if bj_pub_res.get('nodes'):
        n0 = bj_pub_res['nodes'][0]
        is_live = 'speed_mbps' in n0
        st = f'实时出流 {n0["speed_mbps"]:.1f} Mbps / {n0["ttfb_ms"]} ms' if is_live else f'Tier2 真实节点满载 ({n0.get("detail", "HTTP 503 Client limit")})'
        lines.append(f'- 使用节点：`http://{n0["host"]}/{n0["mode"]}/`（{st}），含全量 155 台北京电信 + 咪咕 45 台（合计 {bj_pub_res["total_entries"]} 条）。')
    else:
        lines.append('> 本轮未检测到北京电信公网节点，已保留上一次可用列表。')

    lines.extend([
        '',
        '## 5. 本轮自动拦截/未通过节点（实测排错记录）',
        '',
        '所有节点均经真实拉取 MPEG-TS 视频流核验，严禁仅 `/status` 200 的“假在线”节点混入任何列表。',
        '',
    ])

    bj_rej = region_rejected.get('北京电信', [])
    if bj_tier2 or bj_rej:
        lines.extend([
            '### 北京电信未入选节点明细',
            '',
            '| 节点 | 状态 | 实测原因 |',
            '|---|---|---|',
        ])
        for n in bj_tier2:
            lines.append(f'| `{n["host"]}` | TIER2 满载 | {n.get("detail", "HTTP 503 Client limit")}（仅作 `udpxy-public` 兜底，不入 `live`） |')
        for r in bj_rej:
            tag = '已拦截（假在线）' if r['kind'] == 'FAKE_ONLINE' else ('画质/速度淘汰' if r['kind'] == 'DROP' else '拉流失败')
            lines.append(f'| `{r["host"]}` | {tag} | {r["reason"]} |')
        lines.append('')

    drop_others = [
        r for reg in active_regions if reg['name'] != '北京电信'
        for r in region_rejected.get(reg['name'], [])
        if r['kind'] == 'DROP'
    ]
    if drop_others:
        lines.extend([
            '### 其余区域画质/速度淘汰节点（DROP）',
            '',
            '| 区域 | 节点 | 淘汰原因 |',
            '|---|---|---|',
        ])
        for r in drop_others:
            lines.append(f'| {r["region"]} | `{r["host"]}` | {r["reason"]} |')
        lines.append('')

    lines.extend([
        '### 各区域节点初筛汇总',
        '',
        '| 区域 | 候选总数 | 通过入选 | 503 满载 | 拦截/失效 |',
        '|---|---:|---:|---:|---:|',
    ])
    for reg in active_regions:
        rn = reg['name']
        total_c = region_cand_counts.get(rn, 0)
        pass_c = len(region_live_nodes.get(rn, []))
        t2_c = region_tier2_counts.get(rn, 0)
        rej_c = len(region_rejected.get(rn, []))
        lines.append(f'| {rn} | {total_c} | {pass_c} | {t2_c} | {rej_c} |')

    b.write_text('STATUS.md', lines)
    print('已更新 STATUS.md')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')

    ap = argparse.ArgumentParser(description='纯运营商原盘组播转单播每日码率/分辨率/测速严选')
    ap.add_argument('--max-per-channel', type=int, default=3, help='live.m3u 单频道最多保留几条原盘线路，默认 3')
    ap.add_argument('--max-hosts-per-region', type=int, default=2, help='每个区域最多保留几个王牌节点，默认 2')
    ap.add_argument('--min-ratio', type=float, default=0.70, help='最小实时比 (下载速度/原盘码率)，云端跨洋可传 0.30')
    ap.add_argument('--telecom-only', action='store_true', help='仅筛选纯电信同网节点（排除北京联通，避免电信跨联通限速）')
    ap.add_argument('--http-proxy', default=None, help='走指定 HTTP 代理拉流测速，如 http://127.0.0.1:7890')
    ap.add_argument('--quick', action='store_true', help='快速冒烟模式（仅测 4K + 常用央视/北京/卫视）')
    ap.add_argument('--sync-migu', action='store_true', help='同步 zhanlala/migu-iptv 最新咪咕频道表')
    args = ap.parse_args()

    global HTTP_PROXY_URL
    HTTP_PROXY_URL = args.http_proxy

    exit_isp = detect_exit_isp()
    print('本次检测出口：', exit_isp, flush=True)
    print('画质检测引擎：', f'ffprobe ({FFPROBE_BIN}) + MPEG-TS PCR' if FFPROBE_BIN else '纯 Python MPEG-TS PCR（未安装 ffprobe）', flush=True)

    if args.sync_migu:
        migu_path = os.path.join(HERE, 'migu_channels.txt')
        old_migu = open(migu_path, encoding='utf-8').read() if os.path.exists(migu_path) else ''
        b.sync_migu()
        new_migu = open(migu_path, encoding='utf-8').read()
        if new_migu != old_migu:
            bj_tmp = b.load_bj_channels()
            mg_tmp = b.load_migu_channels()
            b.build_variant('multicast', bj_tmp, mg_tmp, segment='main', proxy=None)
            b.build_variant('udpxy', bj_tmp, mg_tmp, segment='main', proxy=b.DEFAULT_UDPXY_PREFIX)
            b.build_variant('multicast-alt', bj_tmp, mg_tmp, segment='alt', proxy=None)

    bj_rows = b.load_bj_channels()
    migu_rows = b.load_migu_channels()
    matcher = ChannelMatcher(bj_rows)

    active_regions = [r for r in REGIONS if not (args.telecom_only and '联通' in r['name'])]
    print(f'\n[阶段一] 拉取 {len(active_regions)} 个运营商原盘区域模板与候选节点，开始测速与码率筛选...', flush=True)
    region_datasets = []
    region_live_nodes = {}
    region_rejected = {}
    region_cand_counts = {}
    region_tier2_counts = {}
    bj_tier2 = []

    for reg_cfg in active_regions:
        rd = load_region_data(reg_cfg, bj_rows, matcher)
        region_datasets.append(rd)
        region_cand_counts[reg_cfg['name']] = len(rd['candidates'])
        live_nodes, tier2, rejected = screen_region_hosts(rd, min_ratio=args.min_ratio, max_hosts=args.max_hosts_per_region)
        region_live_nodes[reg_cfg['name']] = live_nodes
        region_rejected[reg_cfg['name']] = rejected
        region_tier2_counts[reg_cfg['name']] = len(tier2)
        if reg_cfg['name'] == '北京电信':
            bj_tier2 = tier2

    selected = screen_channels(
        bj_rows,
        region_datasets,
        region_live_nodes,
        min_ratio=args.min_ratio,
        max_per_channel=args.max_per_channel,
        quick=args.quick,
    )

    live_res = build_live_playlist(bj_rows, migu_rows, selected)
    bj_pub_res = build_bj_public_udpxy(bj_rows, migu_rows, region_live_nodes.get('北京电信', []), bj_tier2)
    write_status_md(
        region_live_nodes, bj_tier2, selected, live_res, bj_pub_res,
        args.min_ratio, exit_isp, active_regions,
        region_rejected, region_cand_counts, region_tier2_counts,
    )


if __name__ == '__main__':
    main()
