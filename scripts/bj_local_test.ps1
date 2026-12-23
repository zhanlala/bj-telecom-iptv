<#
.SYNOPSIS
    北京电信本地 Windows 一键实测与可选推送脚本。

.DESCRIPTION
    1. 检查 Python / ffprobe 与当前公网出口；
    2. 测出当前北京电信网络最快的咪咕移动 CDN IP（供写入 hosts / 路由器 dnsmasq）；
    3. 运行 update_live.py 按本地真实连接延迟、下载吞吐与原盘码率生成 live.m3u / udpxy-public.m3u / STATUS.md；
    4. 加 -Push 时自动 git commit & push 更新仓库与国内直连 m3u。

.EXAMPLE
    .\scripts\bj_local_test.ps1
    .\scripts\bj_local_test.ps1 -TelecomOnly
    .\scripts\bj_local_test.ps1 -Quick
    .\scripts\bj_local_test.ps1 -TelecomOnly -Push
    .\scripts\bj_local_test.ps1 -DryRun -TelecomOnly
#>
[CmdletBinding()]
param(
    [switch]$TelecomOnly,
    [switch]$Quick,
    [switch]$Push,
    [switch]$DryRun,
    [string]$HttpProxy
)

$ErrorActionPreference = 'Stop'
$RepoDir = Split-Path $PSScriptRoot -Parent

$pyArgs = @('update_live.py', '--min-ratio', '0.75')
if ($TelecomOnly) { $pyArgs += '--telecom-only' }
if ($Quick) { $pyArgs += '--quick' }
if (-not [string]::IsNullOrWhiteSpace($HttpProxy)) { $pyArgs += @('--http-proxy', $HttpProxy) }

if ($DryRun) {
    Write-Host "[DryRun] 仓库目录：$RepoDir"
    Write-Host '[DryRun] 将依次执行：'
    Write-Host '  1) python build.py --find-ip'
    Write-Host "  2) python $($pyArgs -join ' ')"
    if ($Push) {
        Write-Host '  3) git add live.* udpxy-public.* STATUS.md && git commit && git push'
    }
    exit 0
}

Set-Location $RepoDir

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw '未找到 python，请先安装 Python 3。'
}

Write-Host '=== 1. 环境检查 ==='
python --version
if (Get-Command ffprobe -ErrorAction SilentlyContinue) {
    ffprobe -version | Select-Object -First 1
} else {
    Write-Host 'ffprobe: 未安装（将使用纯 Python MPEG-TS PCR 码率校验；安装 ffmpeg 可额外输出分辨率/帧率）'
}

Write-Host ''
Write-Host '=== 2. 测当前网络最快的咪咕移动 CDN IP ==='
try { python build.py --find-ip } catch { Write-Host "测速提示：$($_.Exception.Message)" }

Write-Host ''
Write-Host "=== 3. 运行运营商原盘实测质检（python $($pyArgs -join ' ')） ==="
& python @pyArgs
if ($LASTEXITCODE -ne 0) { throw "update_live.py 退出码：$LASTEXITCODE" }

Write-Host ''
Write-Host '=== 4. 实测摘要（STATUS.md） ==='
Get-Content -Path (Join-Path $RepoDir 'STATUS.md') -Encoding UTF8 | Select-Object -First 45

if ($Push) {
    Write-Host ''
    Write-Host '=== 5. 提交并推送到 GitHub ==='
    git add live.m3u live.txt udpxy-public.m3u udpxy-public.txt STATUS.md
    $staged = git diff --cached --name-only
    if (-not $staged) {
        Write-Host '无内容变化，跳过推送。'
    } else {
        $ts = Get-Date -Format 'yyyy-MM-dd HH:mm'
        git commit -m "chore: update playlists from local Beijing Telecom probe ($ts)"
        git push
        Write-Host '推送完成！刷新播放器订阅即可使用最新北京电信实测列表。'
    }
}
