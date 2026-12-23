# 北京电信本地实测与自托管 GitHub Actions Runner 指南

GitHub 云端节点位于海外（美国 Azure），无法代表**北京电信本地真实路由与晚高峰连通率**。本仓库提供两套零门槛方案，让你直接在北京电信网络里实测、筛选并自动推送到 `zhanlala/bj-telecom-iptv`：

---

## 方案 A：5 分钟北京电信本地一键实测（无需配置 Runner）

适合偶尔在北京电信家里用电脑、NAS、树莓派或安卓手机（Termux）跑一次真实测速并顺手推上仓库。

### 1. Windows 电脑（PowerShell）

```powershell
git clone https://github.com/zhanlala/bj-telecom-iptv.git
cd bj-telecom-iptv

# 1) 仅本地实测（含咪咕最快 CDN IP 测速 + 运营商原盘码率/延迟质检）
.\scripts\bj_local_test.ps1

# 2) 只留纯电信同网节点（排除北京联通，避免北京电信晚高峰跨网限速）
.\scripts\bj_local_test.ps1 -TelecomOnly

# 3) 20 秒快速冒烟测试（只测 4K 与高频央视/北京/卫视）
.\scripts\bj_local_test.ps1 -Quick

# 4) 测完自动推送到 GitHub（直接刷新国内直连 m3u 订阅）
.\scripts\bj_local_test.ps1 -TelecomOnly -Push
```

> 建议装一下 `ffmpeg`（如 `winget install Gyan.FFmpeg`），脚本会自动调用 `ffprobe` 输出精确分辨率、帧率与编码；不装也能正常工作（自动退回纯 Python MPEG-TS PCR 精确码率校验）。

### 2. Linux / macOS / NAS / 树莓派 / Android Termux

```bash
git clone https://github.com/zhanlala/bj-telecom-iptv.git
cd bj-telecom-iptv

# 本地全量实测
sh scripts/bj_local_test.sh

# 仅纯电信同网 + 测完自动推送到 GitHub
sh scripts/bj_local_test.sh --telecom-only --push
```

- **Android 手机/电视盒子（Termux）**：安装 Termux 后执行 `pkg install python git ffmpeg`，再运行上面命令即可在客厅直接用北京电信 Wi-Fi 实测！
- **有北京电信出口代理时远程实测**：
  ```bash
  python update_live.py --min-ratio 0.75 --telecom-only --http-proxy http://127.0.0.1:7890
  ```

---

## 方案 B：北京电信常开设备部署 Self-Hosted Runner（每天自动在北京电信本地跑！）

如果北京电信家里有常开小设备（飞牛 fnOS / 群晖 / 极空间 / 威联通 NAS / 树莓派 / 迷你主机 / 旧电脑），部署一个轻量 GitHub Actions Self-Hosted Runner 后，每天北京时间 **07:15** 和 **19:15** 就会自动在**北京电信真实网络**里测速、质检、提交并更新你的国内直连 m3u！

### 第一步：在北京电信常开设备启动 Runner（二选一）

#### 方式 1：Docker Compose（NAS / 软路由推荐）
1. 在 GitHub 右上角头像 → **Settings → Developer settings → Personal access tokens → Fine-grained tokens** 生成一个仅限 `zhanlala/bj-telecom-iptv` 仓库、权限为 `Administration: Read and write` 的令牌。
2. 将仓库里的 [`scripts/runner-docker-compose.yml`](scripts/runner-docker-compose.yml) 复制到 NAS 上，把 `YOUR_GITHUB_PAT_HERE` 换成上一步的令牌（**切勿把含令牌的文件提交到公开仓库**）。
3. 启动容器并在容器内确保装好 `ffmpeg`：
   ```bash
   docker compose -f runner-docker-compose.yml up -d
   docker exec -u root bj-telecom-iptv-runner bash -lc "command -v ffprobe || (apt-get update && apt-get install -y ffmpeg python3)"
   ```

#### 方式 2：Linux / 树莓派原生部署（systemd 开机自启）
1. 先装好依赖：`sudo apt-get update && sudo apt-get install -y python3 ffmpeg git curl`
2. 打开仓库页面 **Settings → Actions → Runners → New self-hosted runner**，选择对应架构（x64 或 ARM64），按页面给出的 4 行官方命令下载并 `./config.sh` 注册。
3. 安装为开机自启系统服务：
   ```bash
   sudo ./svc.sh install
   sudo ./svc.sh start
   ```

### 第二步：在 GitHub 一键无痛切换（不用改任何代码！）

打开仓库 `https://github.com/zhanlala/bj-telecom-iptv` → **Settings → Secrets and variables → Actions → Variables**，新增变量：

| 变量名 | 推荐值 | 作用 |
|---|---|---|
| `IPTV_RUNNER` | `self-hosted` | 把定时任务从美区云端切换到北京电信本地设备（且自动切为更严格的本地门槛 `--min-ratio 0.75`） |
| `IPTV_EXTRA_ARGS` | `--telecom-only`（可选） | 额外传给 `update_live.py` 的参数；填 `--telecom-only` 表示只保留纯电信同网节点 |

> **随时回切云端**：如果北京电信家里设备离线或暂时不想开，只要把 `IPTV_RUNNER` 变量删除（或改成 `ubuntu-latest`），定时任务就会立刻自动恢复在 GitHub 云端运行！

### 第三步：手动验证一次
进入仓库 **Actions → Update Live Operator Streams → Run workflow**，约 1 分钟后打开 [STATUS.md](STATUS.md)，看到顶部 **`本次检测出口：当前 IP：... 来自于：中国 北京 电信`** 即大功告成！
