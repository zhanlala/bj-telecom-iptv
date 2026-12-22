# 普通家用路由器（小米 / TP-Link 等）组播与 Hosts 配置指南

普通家用路由器原厂固件与 OpenWrt 软路由的差异非常大。动手之前先搞清两件事，可以少走很多弯路：

1. **原厂「IPTV」菜单 ≠ 组播转单播（udpxy）**：小米、TP-Link 等原厂固件自带的 IPTV 设置，本质上是把光猫的 IPTV VLAN **透传/桥接到路由器的某一个指定 LAN 口**（给运营商机顶盒用），原厂普遍**没有内置 `udpxy` / `rtp2httpd`**。此外，Wi-Fi 直接传 `rtp://` 组播极易触发组播风暴导致整个无线网变卡，全屋手机/电视无线观看必须先把组播转为 HTTP 单播。
2. **原厂 Web 后台普遍不能改 Hosts**：TP-Link 原厂固件和未解锁 SSH 的小米原厂固件，网页管理后台里**都没有自定义 Hosts / DNS 重写入口**。要在北京电信网络下播放咪咕 45 台（需将 `cache.ott.fifalive.itv.cmvideo.cn` 指向移动异网 CDN IP），必须借助 SSH 持久化、局域网轻量 DNS 转发或终端覆写。

---

## 一、北京电信光猫前置条件

要从北京电信网络里拿到 `225.1.8.x` / `225.1.0-1.x` 组播流，先确认家里光猫的接线方式：

| 常见拓扑 | 特点 | 组播接法 |
|---|---|---|
| **光猫路由模式**（光猫拨号，路由器当 AP/二级路由） | 最省心，无需改光猫 | 确认光猫后台开启 **IGMP Proxy / IGMP Snooping**；若路由器切为 **AP/桥接模式**，有线口设备可直接拿组播，或在任意接光猫的局域网设备跑 `rtp2httpd` 转单播 |
| **光猫桥接 + 路由器拨号**（有双线到路由器） | 推荐，稳定不互相干扰 | 网线 1 接光猫千兆上网口 → 路由器 WAN 口；网线 2 接光猫 **iTV 口** → 跑 `rtp2httpd` / `udpxy` 的局域网设备（或 OpenWrt 旁路由） |
| **光猫桥接 + 路由器拨号**（弱电箱到客厅只有一根线） | 需做单线复用 | 登录光猫超级后台（联系装维获取 `telecomadmin` 密码），记录 **INTERNET** 和 **OTHER/IPTV** 的 VLAN ID（北京电信不同区域/局点 VLAN ID 不尽相同，请以自家光猫后台为准），将两个 VLAN 绑定到光猫同一个 LAN 口送给路由器 |

---

## 二、小米 / 红米路由器（原厂固件，如 AX3000T / AX6000 / BE 系列）

### 2.1 原厂后台配置 IPTV（单线复用 / 专口给机顶盒或转码设备）

1. 浏览器打开 `192.168.31.1` 登录小米路由器后台。
2. 进入 **高级设置 → IPTV**，打开 **IPTV 功能**。
3. 连接类型选 **自定义**（或光猫已完成 VLAN 分流时选桥接），填入从北京电信光猫查到的 IPTV VLAN ID 与优先级（802.1p）。
4. 指定一个物理网口（例如 **LAN 4**）作为 **IPTV 专口**，保存。
5. 将这个 IPTV 专口接到：
   - 运营商机顶盒（传统看电视），**或**
   - 一台局域网常开设备（迷你主机 / NAS / 树莓派 / 旧电脑 / 软路由）的副网口（或 USB 网卡），在该设备上跑 [rtp2httpd](https://github.com/stackia/rtp2httpd) 或 `udpxy` 把组播转为 HTTP 单播，再运行：
     ```bash
     python build.py --proxy http://<该设备局域网IP>:4022/rtp/ -o my-iptv
     ```

### 2.2 改 Hosts（播放咪咕 45 台）

#### 情况 A：未解锁 SSH（不折腾路由器，全屋生效）
小米原厂 Web 后台无法填自定义 hosts，但可以在局域网任意一台常开电脑 / NAS / 树莓派上运行本仓库自带的零依赖脚本 **`scripts/migu_dns_proxy.py`**：

1. 先测出当前北京电信最快的移动异网 CDN IP：
   ```bash
   python build.py --find-ip
   ```
2. 在局域网常开设备上运行轻量 DNS 转发器（Windows 需管理员权限，Linux/macOS 加 `sudo`）：
   ```bash
   python scripts/migu_dns_proxy.py --ip 39.135.122.182
   ```
   > 若家里已有 NAS / Docker 跑了 **AdGuard Home**，直接在 AdGuard Home 的「过滤器 → DNS 重写」里添加 `cache.ott.fifalive.itv.cmvideo.cn` → `39.135.122.182` 即可，效果完全一致。
3. 打开小米路由器后台 → **常用设置 → 局域网设置 → DHCP 服务**：
   - **首选 DNS**：填运行 `migu_dns_proxy.py`（或 AdGuard Home）那台设备的局域网 IP（例如 `192.168.31.100`）。
   - **备用 DNS**：**留空或填同一个 IP**（切勿填 `114.114.114.114` / `223.5.5.5`，否则电视/手机会随机走备用 DNS 导致咪咕时好时坏）。
4. 电视/手机断开再重连一次 Wi-Fi 即可生效。

#### 情况 B：已解锁 SSH（保留原厂固件，路由器一机持久化，重启不丢）
小米/红米原厂固件底层就是 OpenWrt，`/data` 为可写持久分区。直接上传并运行本仓库自带脚本 **`scripts/xiaomi_migu_hosts.sh`**：

```bash
# 1. 在电脑上传脚本到小米路由器 /data 目录
scp scripts/xiaomi_migu_hosts.sh root@192.168.31.1:/data/

# 2. SSH 登录路由器执行（把 IP 换成 python build.py --find-ip 测出的最快 IP）
ssh root@192.168.31.1 "sh /data/xiaomi_migu_hosts.sh 39.135.122.182"

# 查看生效状态 / 卸载
ssh root@192.168.31.1 "sh /data/xiaomi_migu_hosts.sh status"
ssh root@192.168.31.1 "sh /data/xiaomi_migu_hosts.sh uninstall"
```

- 脚本通过 `dnsmasq` 的 `address=/cache.ott.fifalive.itv.cmvideo.cn/<IP>` 生效（同时自动屏蔽 AAAA 防止 IPv6 绕过），并写入小米最稳的 `uci firewall include` 开机自启，**路由器断电重启后依然有效**。
- **进阶（小米 SSH 直接跑组播转单播）**：如果你为路由器架构（aarch64/armv7）编译或下载了静态版 `rtp2httpd` 或 `udpxy` 并放到 `/data/bin/`，可执行：
  ```bash
  ssh root@192.168.31.1 "ENABLE_MULTICAST_PROXY=1 IPTV_IFACE=eth0.43 sh /data/xiaomi_migu_hosts.sh 39.135.122.182"
  ```
  （请将 `IPTV_IFACE` 替换为路由器上实际收到组播的接口名，如 `br-lan` / `eth0.43` / `wan`。）

---

## 三、TP-Link 路由器（易展 / XDR / BE 等国内原厂固件）

### 3.1 原厂后台配置 IPTV 与组播（IGMP）

1. 浏览器登录 `tplinkwifi.net` 或路由器管理 IP（如 `192.168.1.1` / `192.168.0.1`）。
2. 打开 **路由设置 → IPTV**（部分型号在 **高级设置 → 网络 → IPTV/VLAN** 或 **端口功能自定义**）：
   - 开启 **IPTV 功能**。
   - 按光猫模式选择 **桥接模式** 或 **自定义模式**（填上网与 IPTV 的 VLAN ID），并将某个 LAN 口（如 LAN 4）指定为 **IPTV 口**。
   - 若型号支持 **双 WAN 口**（部分新款 XDR / BE 系列），也可以将 WAN1 接宽带拨号、WAN2 接光猫 iTV 口。
3. 在 **高级设置 / 无线设置 / 局域网设置** 中确认开启：
   - **IGMP Snooping（组播侦听）**：**务必开启**，避免组播包广播到整个无线网造成 Wi-Fi 卡顿掉线。
   - **IGMP Proxy（组播代理）**：若菜单提供此开关，一并开启。
4. **易展（Mesh）组网排查提示**：部分易展子路由在后台自定义 IPTV 端口时可能出现物理网口序号与后台选项偏移一位的情况；若指定口不通，可换插相邻网口排查。

### 3.2 组播转单播（让全屋 Wi-Fi 手机、电视流畅看北京电信 4K）

TP-Link 原厂固件高度闭源，**无法安装 `udpxy` / `rtp2httpd`**。推荐两种最稳的接法：

- **方案 1（免换路由器，推荐）**：将 TP-Link 的 **IPTV 专口**（或光猫 iTV 口）接入局域网内一台常开设备（NAS / 迷你主机 / 树莓派 / N1 盒子 / 旧电脑），在该设备跑 [rtp2httpd](https://github.com/stackia/rtp2httpd) 或 Docker 版 `udpxy` 监听 `4022` 端口，再用：
  ```bash
  python build.py --proxy http://<该设备IP>:4022/rtp/ -o my-iptv
  ```
  生成单播列表导入全屋电视（TiviMate / APTV / Kodi / DIYP）。
- **方案 2（有线直放，仅适合电脑/有线电视）**：若光猫路由模式且 TP-Link 设为 AP 模式，网线直连电脑可用 PotPlayer / VLC 尝试直接打开 `multicast.m3u`（`rtp://225.1.8.x`）；**不建议用 Wi-Fi 直接播放 `rtp://`**。

### 3.3 改 Hosts（播放咪咕 45 台）

TP-Link 原厂固件**没有 Hosts 编辑界面也不开放 SSH**，请按你的使用场景三选一：

1. **全屋生效（最推荐）**：
   - 在局域网常开设备运行本仓库 **`scripts/migu_dns_proxy.py --ip <最快CDN_IP>`**（或 NAS 上的 AdGuard Home）。
   - 登录 TP-Link 后台 → **路由设置 → DHCP 服务器**：
     - **首选 DNS 服务器**：填该局域网设备的 IP（如 `192.168.1.100`）。
     - **备用 DNS 服务器**：**留空或填同一个 IP**（不要填 114/223/运营商 DNS）。
   - 保存后让电视、手机重连 Wi-Fi 即可，全屋免改单机设置。
2. **仅电视 / 手机看（家里无常开设备）**：
   - 在电视或手机上安装 Clash Meta for Android / FlClash，通过「覆写 → Hosts」写入 `cache.ott.fifalive.itv.cmvideo.cn: <IP>`，打开 `使用 Hosts`，并确保 `cmvideo.cn` 走直连（详细图文见 [zhanlala/migu-iptv](https://github.com/zhanlala/migu-iptv)）。
3. **仅 Windows 电脑看**：
   - 以管理员身份打开 PowerShell，运行本仓库自带的一键脚本：
     ```powershell
     .\scripts\set_windows_hosts.ps1 -Ip 39.135.122.182
     # 或自动测速写入：
     .\scripts\set_windows_hosts.ps1
     # 还原清理：
     .\scripts\set_windows_hosts.ps1 -Remove
     ```

---

## 四、其他常见家用路由器速查

| 品牌 / 固件 | 组播转单播（udpxy / rtp2httpd） | 改 Hosts（咪咕用） | 建议方案 |
|---|---|---|---|
| **OpenWrt / iStoreOS / ImmortalWrt** | 原生支持 `luci-app-udpxy` / `rtp2httpd` | 后台「网络 → DHCP/DNS → 主机名」直接填 | 一机完美搞定 |
| **华硕（官改 / 梅林固件）** | 后台「内部网络 → IPTV」自带 **udpxy 端口** 开关 | 开启 SSH/JFFS，写入 `/jffs/configs/dnsmasq.conf.add` | 一机完美搞定 |
| **小米 / 红米（原厂）** | 仅 IPTV VLAN 桥接；需解锁 SSH 放二进制或外接设备 | 未开 SSH 需用 DHCP 指向轻量 DNS；开 SSH 用 `scripts/xiaomi_migu_hosts.sh` | 开 SSH 或配局域网小设备 |
| **TP-Link（国内易展/XDR/BE）** | 仅 IPTV VLAN 桥接 + IGMP Snooping，无内置 udpxy | 原厂不支持，需用 DHCP 指向 `scripts/migu_dns_proxy.py` / AdGuard Home | 外接小设备或加 OpenWrt 旁路由 |
| **华为 / 中兴（原厂）** | 仅 IPTV VLAN 桥接，无内置 udpxy | 多数原厂不支持自定义 hosts（少数中兴型号有本地域名映射） | 同 TP-Link 方案 |

---

## 五、常见问题排查

1. **改完 DNS / hosts 后咪咕还是播不了？**
   - 检查是否填了「备用 DNS」为 `223.5.5.5` / `114.114.114.114`：客户端可能绕过了自定义 DNS。
   - 检查手机/电视是否开启了「私人 DNS（DoT/DoH）」：请关闭或设为自动。
   - 检查是否是 **IPv6 绕过**：本仓库的 `migu_dns_proxy.py` 和 `xiaomi_migu_hosts.sh`（dnsmasq `address=`）都会自动处理 `AAAA` 记录，确保不走错误的 IPv6 地址。
   - 在电脑运行 `ping cache.ott.fifalive.itv.cmvideo.cn`，看到的解析 IP 应为你填的移动 CDN IP（`39.135.x.x` 等，ping 不通没关系，只看解析出来的 IP）。
2. **一开电视，全屋 Wi-Fi 就卡顿或断流？**
   - 典型组播风暴症状：说明正在 Wi-Fi 上直放 `rtp://` 且路由器未正确隔离组播。请务必在路由器开启 **IGMP Snooping**，并改用 `rtp2httpd` / `udpxy` 转换为 HTTP 单播后播放。
3. **本仓库配套脚本一览**：
   - [`scripts/migu_dns_proxy.py`](scripts/migu_dns_proxy.py)：零依赖纯 Python 局域网 DNS 转发器（TP-Link / 未开 SSH 小米通用）
   - [`scripts/xiaomi_migu_hosts.sh`](scripts/xiaomi_migu_hosts.sh)：小米/红米原厂 SSH 一键持久化 hosts 与可选组播转发脚本
   - [`scripts/set_windows_hosts.ps1`](scripts/set_windows_hosts.ps1)：Windows 一键写入/测速更新/清理咪咕 hosts 脚本
