#!/usr/bin/env bash
# florr-autoplay 预装配技能的一键安装
#   把本目录（SKILL.md / references / scripts / vendor）装进 ~/.dsh/skills/florr-autoplay/
set -euo pipefail
SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="${EGO_DSH_SKILL_DIR:-${HOME}/.dsh/skills/florr-autoplay}"
command -v rsync >/dev/null 2>&1 || { echo "❌ 需要 rsync" >&2; exit 1; }
mkdir -p "$DEST"
cp -p "$SELF/SKILL.md" "$DEST/"
echo "   ✓ SKILL.md"
for e in references scripts vendor; do
  rsync -a --delete --exclude='.DS_Store' --exclude='__pycache__/' --exclude='*.pyc' \
    --exclude='*.log' --exclude='runs/' --exclude='*.bak*' --exclude='fixtures/' \
    "$SELF/$e/" "$DEST/$e/"
  echo "   ✓ $e"
done
echo ""
echo "完成。起一轮："
echo "  bash $DEST/scripts/autopilot.sh florr.io --total 999999 --round 60 --talents on --afk on --hud on --loadout on"
echo "停止："
echo "  bash $DEST/scripts/stop-daemon.sh"
