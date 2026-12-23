# 北京电信 IPTV + 咪咕整合列表

中国电信北京 IPTV（精选去重 155 台，含 2026-12 新开 5 省卫视 4K）+ 中国移动咪咕直播（45 台），合计 **200 个频道**（不含轮播为 167 台），附 EPG 节目单与实测校验的高清台标。

## 频道概览

| 分组 | 数量 | 说明 |
|---|---:|---|
| 4K | 22 | CCTV4K（50P/普通）、北京卫视4K（50P/AC3 & SDR）、求索纪录4K（50P/AC3）、13 省卫视 4K（含 2026-12-18 新开天津/辽宁/重庆/江西/贵州卫视4K）、北京IPTV4K超清、爱上4K |
| 咪咕 | 7 | 至臻视界4K、咪视界4K、咪视界3D、睛彩竞技/篮球/青少/广场舞（移动直连 HLS） |
| 赛事 | 38 | 咪咕直播 01–38（有比赛时直播，平时轮播） |
| 央视 | 29 | CCTV1–17 高清、CCTV5+ 高清、CCTV4 欧/美、CGTN 6 台高清、CETV1 高清、CETV2/4 |
| 北京 | 17 | BRTV 9 台高清、BTV 国际高清、房山/朝阳/密云/门头沟/通州/平谷高清、延庆 |
| 卫视 | 35 | 24 个高清省卫视 + 11 个无 1080p 高清的省卫视/教育台（含四川卫视、云南/广西/陕西/山西/内蒙古/青海/海南/厦门/三沙/山东教育） |
| 特色 | 19 | 重温经典、金鹰纪实、四海钓鱼、中国天气、中国交通、证券服务、CHC动作电影、环球旅游、睛彩 4 台（组播高清版，免改 hosts）、北京IPTV 淘系列 5 台、金鹰卡通、嘉佳卡通 |
| 轮播 | 33 | 轮播-收视指南 至 轮播-星影（位于末尾分组，可用 `--no-carousel` 剔除） |

## 订阅地址（国内直连）

本仓库通过 **GitHub Actions 每天北京时间 07:15 / 19:15 自动聚合验活并更新**（最新一次检测覆盖情况见 [**STATUS.md**](STATUS.md)，也可在仓库 Actions 页面点击 `Run workflow` 随时手动刷新）。

### 推荐一：免组播、纯运营商原盘严选（每日 `ffprobe` 分辨率/码率/测速自动筛选）

已彻底移除画质参差不齐的杂牌公网单播，全部采用 **100% 运营商 IPTV 原盘组播转单播（北京电信优先 + 河北电信 / 北京联通 / 上海/广东/四川电信容错备份）+ 咪咕 45 台**，每日自动实测分辨率、帧率、原盘码率与连接延迟（明细见 [**STATUS.md**](STATUS.md)）：

| 列表 | 说明 | 国内直连（EdgeOne，推荐） | 国内直连（gh-proxy） |
|---|---|---|---|
| **`live.m3u`**（主推） | **100% 运营商原盘严选（每台最多 3 条高码高速线路）+ 咪咕 45 台**，杜绝 720p/假 4K 与低码压缩流 | `https://edgeone.gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/live.m3u` | `https://gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/live.m3u` |
| **`live.txt`** | 同上，适用于 DIYP / 影视仓 | `https://edgeone.gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/live.txt` | `https://gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/live.txt` |
| **`udpxy-public.m3u`** | **纯北京电信公网全量（全 155 台含 2026-12 新 5 省 4K + 17 个北京台）+ 咪咕 45 台**（注：公开北京电信节点晚高峰偶发 `503` 满载，日常优先用 `live.m3u`） | `https://edgeone.gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/udpxy-public.m3u` | `https://gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/udpxy-public.m3u` |
| **`udpxy-public.txt`** | 同上，适用于 DIYP / 影视仓 | `https://edgeone.gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/udpxy-public.txt` | `https://gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/udpxy-public.txt` |

> 备选线路：将前缀替换为 `https://cdn.jsdelivr.net/gh/zhanlala/bj-telecom-iptv@main/`（jsDelivr CDN，更新最多缓存 1 天）或 `https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/`（GitHub 源地址）。

### 推荐二：已开通北京电信 IPTV 组播专网（自家局域网用）

- **`multicast.m3u` / `.txt`**：纯组播 `rtp://225.1.8.x:port` + 咪咕 45 台（适合 `rtp2httpd` 规则替换或支持内置 udpxy 前缀的播放器）
- **`udpxy.m3u` / `.txt`**：`http://192.168.1.1:4022/rtp/225.1.8.x:port` + 咪咕 45 台（OpenWrt `udpxy`/`rtp2httpd` 常见默认地址）
- **`multicast-alt.m3u` / `.txt`**：备用网段 `rtp://225.1.0-1.x:port`（`重温经典` 回退至 `225.1.8.39:8002`）+ 咪咕 45 台

| 文件 | 国内直连（gh-proxy） | 国内直连（EdgeOne） |
|---|---|---|
| `multicast.m3u` | `https://gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/multicast.m3u` | `https://edgeone.gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/multicast.m3u` |
| `udpxy.m3u` | `https://gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/udpxy.m3u` | `https://edgeone.gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/udpxy.m3u` |
| `multicast-alt.m3u` | `https://gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/multicast-alt.m3u` | `https://edgeone.gh-proxy.org/https://raw.githubusercontent.com/zhanlala/bj-telecom-iptv/main/multicast-alt.m3u` |

M3U 头部已内置双 EPG：`https://epg.112114.xyz/pp.xml.gz` 和 `http://epg.51zmt.top:8000/e.xml.gz`。

## 北京电信组播使用指南

1. **组播转单播**：北京电信 `225.1.8.x` / `225.1.0-1.x` 组播源仅在北京电信本地宽带 IPTV 专网内可用。建议在 OpenWrt / 软路由部署 [rtp2httpd](https://github.com/stackia/rtp2httpd)（推荐，支持 FCC 快速换台与乱序重排）或 `udpxy`。
2. **自定义自家路由器 IP:端口**：如果路由器地址不是 `192.168.1.1:4022/rtp/`，可直接用 `build.py` 一键生成：

```bash
python build.py --proxy http://192.168.2.1:10000/udp/ -o my-iptv
python build.py --proxy http://192.168.1.1:4022/rtp/ --no-carousel -o my-live
python build.py --segment alt --proxy http://192.168.1.1:4022/rtp/ -o my-alt
```

3. **双网段说明**：北京电信同时存在 `225.1.8.x`（主用，社区兼容最广）和 `225.1.0-1.x`（备用）两套组播段，两套内容一致；如其中一套遇割接或异常可切换另一套测试。

## 北京电信播放咪咕频道必做设置

列表中的 45 个咪咕频道（`咪咕` 与 `赛事` 分组）直连中国移动服务器，不经过第三方中转。在**北京电信宽带**下，`cache.ott.fifalive.itv.cmvideo.cn` 默认会被解析为 `1.1.1.1` 导致无法播放，需在路由器（OpenWrt dnsmasq / AdGuard Home / OpenClash）或本机 hosts 中把该域名指向移动异网 CDN IP：

```bash
python build.py --find-ip          # 一键查出当前北京电信网络最快的移动 CDN IP
python build.py --check-migu       # 批量检查 45 个咪咕频道是否可播
```

- **普通家用路由器（小米 / TP-Link / 华为 / 华硕等）组播与 Hosts 详细步骤及脚本**，请直接阅读 [**ROUTER_GUIDE.md**](ROUTER_GUIDE.md)，配套脚本位于 `scripts/`：
  - [`scripts/migu_dns_proxy.py`](scripts/migu_dns_proxy.py)：零依赖纯 Python 局域网 DNS 转发器（适配 TP-Link / 未开 SSH 小米等不能改 hosts 的路由器）
  - [`scripts/xiaomi_migu_hosts.sh`](scripts/xiaomi_migu_hosts.sh)：小米/红米原厂固件解锁 SSH 后一键持久化 hosts（含可选 `rtp2httpd`/`udpxy` 自启）
  - [`scripts/set_windows_hosts.ps1`](scripts/set_windows_hosts.ps1)：Windows 一键写入 / 自动测速更新 / 清理咪咕 hosts
- 手机 / 电视 Clash 覆写图文步骤可参考 [zhanlala/migu-iptv](https://github.com/zhanlala/migu-iptv)。

> 提示：`特色` 分组中的 4 个 `睛彩*(组播)` 走北京电信本地组播，无需改 hosts；`咪咕` 分组中的同名频道走移动 HLS，两者互为备份。

## 自动更新与维护脚本

仅依赖 Python 3 标准库，无需 `pip install` 第三方包：

```bash
python update_live.py              # 运营商原盘两阶段质检（ffprobe 分辨率/PCR 码率/测速）并更新 live.* / udpxy-public.* / STATUS.md
python update_live.py --sync-migu  # 同时从 zhanlala/migu-iptv 同步最新咪咕频道表
python build.py                    # 重新生成本地组播 multicast / udpxy / multicast-alt（.m3u & .txt）
python build.py --no-carousel      # 剔除 33 个轮播台（输出 custom.m3u / custom.txt）
python build.py --no-migu          # 仅生成北京电信 155 台
```

- **GitHub Actions 自动更新**：[`.github/workflows/update-live.yml`](.github/workflows/update-live.yml) 每天北京时间 **07:15** 和 **19:15** 自动运行，调用 `ffprobe` + MPEG-TS PCR 精确测算每条流的分辨率、帧率、原盘码率与连接速度，剔除假 4K、低码标清和卡顿节点，并自动提交推送。也可在仓库 `Actions` 页面点击 `Run workflow` 随时手动刷新。
- **北京电信本地实测 / 自托管 Runner**：如果想直接在北京电信真实宽带环境测速筛选（支持纯电信同网 `--telecom-only`），请见 [**SELF_HOSTED_GUIDE.md**](SELF_HOSTED_GUIDE.md)，配套脚本：
  - [`scripts/bj_local_test.sh`](scripts/bj_local_test.sh)：Linux / NAS / 树莓派 / Termux 一键北京电信本地实测与推送
  - [`scripts/bj_local_test.ps1`](scripts/bj_local_test.ps1)：Windows PowerShell 一键实测与推送
  - [`scripts/runner-docker-compose.yml`](scripts/runner-docker-compose.yml)：NAS / 迷你主机一键部署自托管 GitHub Actions Runner
- **每日实测质检报表**：查看 [STATUS.md](STATUS.md)。

## 参考来源与 2026-12 更新说明

- 咪咕直播列表与检测逻辑：[zhanlala/migu-iptv](https://github.com/zhanlala/migu-iptv)（2026-12-01）
- 北京电信组播基准：[microjo/CT-BeijingIPTV-List](https://github.com/microjo/CT-BeijingIPTV-List)（2026-06-21）
- 运营商原盘组播转单播节点与模板来源：[Wind5170/IPTV](https://github.com/Wind5170/IPTV)、[q1017673817/iptvz](https://github.com/q1017673817/iptvz)、[xcpab/iptvzu](https://github.com/xcpab/iptvzu)、[adminouyang/231006](https://github.com/adminouyang/231006)
- 组播交叉核验：[xisohi/CHINA-IPTV](https://github.com/xisohi/CHINA-IPTV)、[zqs1qiwan/laobaitv](https://github.com/zqs1qiwan/laobaitv)

**相比 `microjo/CT-BeijingIPTV-List`（2026-06-21）的主要变动**：
- **新增 5 个 2026-12-18 开播省级卫视 4K**：贵州卫视4K（`225.1.8.107:3007`）、辽宁卫视4K（`225.1.8.113:3008`）、重庆卫视4K（`225.1.8.114:3009`）、江西卫视4K（`225.1.8.115:3010`）、天津卫视4K（`225.1.8.117:3011`），及对应 `225.1.1.105–109` 备用地址。
- **新增 `重温经典`**：`225.1.8.39:8002`（原始扫描与多仓库一致确认）。
- **剔除已下线频道**：移除已下线的 `财富天下`（`225.1.8.165:9136`）以及全部重复标清台（已有 1080p 高清的 CCTV/BRTV/CGTN/CETV1）和购物台；保留无 1080p 高清源的标清台（含 `四川卫视`）。
- **已知缺口**：`CCTV16 4K` 目前各公开仓库尚无确切的北京电信组播地址，待后续抓包确认后补充。

## 说明

本仓库仅整理公开的播放列表地址与构建脚本，不存储、不转发任何音视频流，仅供个人学习与局域网自用。
