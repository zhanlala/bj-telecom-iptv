<#
.SYNOPSIS
    一键写入、更新或移除 Windows 本机 hosts 中的咪咕 CDN 映射。

.DESCRIPTION
    使用幂等标记块（# >>> migu-iptv >>> ... # <<< migu-iptv <<<）更新
    C:\Windows\System32\drivers\etc\hosts，不破坏原有 hosts 条目，并自动刷新 DNS 缓存。

.EXAMPLE
    .\scripts\set_windows_hosts.ps1 -Ip 39.135.122.182
    .\scripts\set_windows_hosts.ps1                     # 自动调用 ..\build.py --find-ip 测速选取最快 IP
    .\scripts\set_windows_hosts.ps1 -Ip 39.135.122.182 -DryRun
    .\scripts\set_windows_hosts.ps1 -Remove
#>
[CmdletBinding()]
param(
    [string]$Ip,
    [switch]$Remove,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$TargetHost = 'cache.ott.fifalive.itv.cmvideo.cn'
$HostsPath = Join-Path $env:SystemRoot 'System32\drivers\etc\hosts'
$StartMark = '# >>> migu-iptv >>>'
$EndMark = '# <<< migu-iptv <<<'

function Test-IsAdmin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Test-IPv4([string]$Value) {
    $parsed = $null
    if (-not [System.Net.IPAddress]::TryParse($Value, [ref]$parsed)) { return $false }
    return $parsed.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork
}

if (-not $Remove -and [string]::IsNullOrWhiteSpace($Ip)) {
    $buildPy = Join-Path (Split-Path $PSScriptRoot -Parent) 'build.py'
    if (Test-Path $buildPy) {
        Write-Host '未指定 -Ip，正在调用 build.py --find-ip 自动测速选取最快移动 CDN IP...'
        $out = python $buildPy --find-ip 2>&1 | Out-String
        Write-Host $out
        if ($out -match '(\d{1,3}(?:\.\d{1,3}){3})\s+cache\.ott\.fifalive\.itv\.cmvideo\.cn') {
            $Ip = $Matches[1]
            Write-Host "自动选取 IP：$Ip"
        }
    }
    if ([string]::IsNullOrWhiteSpace($Ip)) {
        throw '未能自动获取 CDN IP，请手动传入参数，例如：.\scripts\set_windows_hosts.ps1 -Ip 39.135.122.182'
    }
}

if (-not $Remove -and -not (Test-IPv4 $Ip)) {
    throw "无效的 IPv4 地址：$Ip"
}

if (-not $DryRun -and -not (Test-IsAdmin)) {
    throw '修改系统 hosts 需要管理员权限，请右键「以管理员身份运行 PowerShell」后再执行（或加 -DryRun 仅预览）。'
}

$raw = if (Test-Path $HostsPath) { Get-Content -Path $HostsPath -Raw -Encoding UTF8 } else { '' }
$pattern = '(?ms)\r?\n?' + [regex]::Escape($StartMark) + '.*?' + [regex]::Escape($EndMark) + '\r?\n?'
$cleaned = [regex]::Replace($raw, $pattern, '').TrimEnd("`r", "`n")

if ($Remove) {
    $newContent = $cleaned + "`r`n"
    if ($DryRun) {
        Write-Host '[DryRun] 将从 hosts 中移除 migu-iptv 规则块（不修改系统文件）。'
        exit 0
    }
    [System.IO.File]::WriteAllText($HostsPath, $newContent, (New-Object System.Text.UTF8Encoding($false)))
    ipconfig /flushdns | Out-Null
    Write-Host '已移除 hosts 中的 migu-iptv 规则块并刷新 DNS 缓存。'
    exit 0
}

$block = "$StartMark`r`n$Ip $TargetHost`r`n$EndMark`r`n"
$newContent = if ([string]::IsNullOrEmpty($cleaned)) { $block } else { $cleaned + "`r`n`r`n" + $block }

if ($DryRun) {
    Write-Host "[DryRun] 预览将写入 $HostsPath 的规则块："
    Write-Host $block
    exit 0
}

[System.IO.File]::WriteAllText($HostsPath, $newContent, (New-Object System.Text.UTF8Encoding($false)))
ipconfig /flushdns | Out-Null
Write-Host "已写入：$Ip $TargetHost"
Write-Host '已刷新 DNS 缓存。可运行 ping cache.ott.fifalive.itv.cmvideo.cn 确认解析 IP。'
