#!/bin/sh
# 北京电信本地一键实测与可选推送脚本（适配 Linux / NAS / 树莓派 / macOS / Android Termux）
#
# 用法：
#   sh scripts/bj_local_test.sh                    # 本地全量实测（默认 min-ratio 0.75）
#   sh scripts/bj_local_test.sh --telecom-only     # 仅测纯电信同网节点（排除北京联通）
#   sh scripts/bj_local_test.sh --quick            # 约 20 秒快速冒烟测速
#   sh scripts/bj_local_test.sh --push             # 测完自动 commit & push 到 GitHub
#   sh scripts/bj_local_test.sh --telecom-only --push

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_DIR"

DO_PUSH=0
EXTRA_ARGS=""
for arg in "$@"; do
    if [ "$arg" = "--push" ]; then
        DO_PUSH=1
    else
        EXTRA_ARGS="$EXTRA_ARGS $arg"
    fi
done

PY_BIN=""
if command -v python3 >/dev/null 2>&1; then
    PY_BIN="python3"
elif command -v python >/dev/null 2>&1; then
    PY_BIN="python"
else
    echo "错误：未找到 python3，请先安装 Python 3。" >&2
    exit 1
fi

echo "=== 1. 环境与出口检查 ==="
echo "Python: $($PY_BIN --version 2>&1)"
if command -v ffprobe >/dev/null 2>&1; then
    echo "ffprobe: $(ffprobe -version 2>/dev/null | head -n 1)"
else
    echo "ffprobe: 未安装（将自动使用纯 Python MPEG-TS PCR 精确码率校验；安装 ffmpeg 可补充分辨率/帧率）"
fi

echo ""
echo "=== 2. 测当前网络最快的咪咕移动 CDN IP（hosts 用） ==="
$PY_BIN build.py --find-ip || true

echo ""
echo "=== 3. 运营商原盘实测质检（--min-ratio 0.75$EXTRA_ARGS） ==="
# shellcheck disable=SC2086
$PY_BIN update_live.py --min-ratio 0.75 $EXTRA_ARGS

echo ""
echo "=== 4. 实测摘要（STATUS.md） ==="
head -n 45 STATUS.md || true

if [ "$DO_PUSH" = "1" ]; then
    echo ""
    echo "=== 5. 提交并推送到 GitHub ==="
    git add live.m3u live.txt udpxy-public.m3u udpxy-public.txt STATUS.md
    if git diff --cached --quiet; then
        echo "无内容变化，跳过推送。"
    else
        git commit -m "chore: update playlists from local Beijing Telecom probe ($(date '+%Y-%m-%d %H:%M'))"
        git push
        echo "推送完成！稍后刷新播放器订阅即可生效。"
    fi
fi
