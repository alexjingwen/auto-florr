#!/bin/bash
# 构建 Team-Game-Lab.app —— 纯 .app bundle，零 py2app 依赖。
set -euo pipefail

APP="$HOME/.dsh/team-game/app/AutoPlay.app"
SRC="$(cd "$(dirname "$0")" && pwd)/console_app.py"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>AutoPlay</string>
  <key>CFBundleDisplayName</key><string>AutoPlay</string>
  <key>CFBundleIdentifier</key><string>local.dsh.team-game-lab</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>launcher</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>LSUIElement</key><false/>
  <key>NSAppTransportSecurity</key><dict>
    <key>NSAllowsLocalNetworking</key><true/>
  </dict>
</dict></plist>
PLIST

cp -R "$(dirname "$SRC")/ego" "$APP/Contents/Resources/"
resources=(
  game_context.py knowledge_prompts.py game_knowledge.py actor_priority.py team_mc.py
  compact_act_server.py action_memory.py button_actor.py team_live.py team_vision.py
  florr_actor.py florr_status.py florr_labels.json team_web.py team_runtime.py
  team_plan.py team_motion.py team_hunt.py team_ego.py background_games.py
  adaptive_loop.py web_agent.py ego_driver.py console_app.py autoplay.py
  static_server.py models.py localgames.py webgames.py qwen_planner.py
  desktop_play.py mc_controller.py mc_server.py mc_stats.py mc_guide.py
  mc_guide_refresh.py guide_lookup.py mc_bridge.js mc_interactions.js webui_server.py
  stage_store.py training_view.py mac_launcher.swift lumine_protocol.py link_reader.py
  glyph_actor.py word_actor.py
)
for f in "${resources[@]}"; do
  cp "$(dirname "$SRC")/$f" "$APP/Contents/Resources/$f"
done
mkdir -p "$APP/Contents/Resources/web" "$APP/Contents/Resources/guides" "$APP/Contents/Resources/guides/cache"
cp "$(dirname "$SRC")/web/"*.html "$(dirname "$SRC")/web/"*.css "$(dirname "$SRC")/web/"*.js "$APP/Contents/Resources/web/"
cp "$(dirname "$SRC")/guides/"*.json "$(dirname "$SRC")/guides/"*.md "$APP/Contents/Resources/guides/" 2>/dev/null || true
cp "$(dirname "$SRC")/guides/cache/"*.md "$APP/Contents/Resources/guides/cache/" 2>/dev/null || true

# 编译原生启动器：NSWindow + WKWebView，零 Chrome 依赖
SWIFT="/usr/bin/swiftc"
if [ -x "$SWIFT" ]; then
  "$SWIFT" "$APP/Contents/Resources/mac_launcher.swift" -o "$APP/Contents/MacOS/AutoPlayNative" \
    || { echo "ERROR: 原生启动器编译失败"; exit 1; }
else
  echo "ERROR: 找不到 swiftc，无法构建原生窗口"
  exit 1
fi

cat > "$APP/Contents/MacOS/launcher" <<'LAUNCH'
#!/bin/bash
# Finder 启动时 PATH 很干净，这里显式补全所有工具链路径。
export PATH="$HOME/.workbuddy/binaries/python/versions/3.13.12/bin:$HOME/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
PY="${AUTOPLAY_PYTHON:-$(command -v python3)}"
APPRES="$(cd "$(dirname "$0")/../Resources" && pwd)"
NATIVE="$(cd "$(dirname "$0")" && pwd)/AutoPlayNative"
PORT=8791
URL="http://127.0.0.1:$PORT/"

# 已有服务在跑：说明已有实例，直接拉起原生窗口（原生层会加载同一服务）。
if ! curl -fsS --noproxy '*' "$URL" >/dev/null 2>&1; then
  # 清掉沙箱注入，避免子进程读文件/HTTP 失败（沿用历史修复）。
  unset PYTHONPATH PYTHONSTARTUP
  # 后台启动本地服务，日志落盘便于排障。
  mkdir -p "$HOME/.dsh/team-game/app"
  "$PY" -S "$APPRES/webui_server.py" >"$HOME/.dsh/team-game/app/webui.log" 2>&1 &
  SRV=$!
  # 等服务就绪（最多 ~10s）。
  for i in $(seq 1 50); do
    if curl -fsS --noproxy '*' "$URL" >/dev/null 2>&1; then break; fi
    sleep 0.2
  done
fi

# 单实例守卫：清理旧 bundle 残留壳，避免 LaunchServices 把旧进程误判为已运行实例。
# 放在服务就绪之后：若当前实例仍在但服务曾掉线，上面已把它拉起，这里只避免重复开壳。
SELF_BUNDLE="$(cd "$APPRES/../.." && pwd)"
ALREADY=0
for pid in $(pgrep -f "AutoPlayNative" 2>/dev/null || true); do
  [ "$pid" = "$$" ] && continue
  BIN=$(lsof -p "$pid" 2>/dev/null | awk '$4=="txt" && /AutoPlayNative/ {print $NF; exit}')
  case "$BIN" in
    "$SELF_BUNDLE"/*) ALREADY=1 ;;
    *.Trash/*|*AutoPlay.app.old*)
      echo "[launcher] 终止旧版残留壳 pid=$pid ($BIN)" >&2
      kill -TERM "$pid" 2>/dev/null || true ;;
  esac
done
if [ "$ALREADY" = "1" ]; then
  exit 0
fi

# 原生窗口：NSWindow + WKWebView，零 Chrome 依赖。
# 窗口关闭时原生层 POST /api/shutdown，服务在 SHUTDOWN_DELAY 后自行退出。
exec "$NATIVE"
LAUNCH
chmod +x "$APP/Contents/MacOS/launcher"

# 生成图标：用 tkinter 无法画离屏图，改用一个最小 PNG 生成脚本 + sips 转 icns
python3 - "$APP/Contents/Resources/AppIcon.png" <<'PY'
import struct, zlib, sys
# 512x512 渐变方块 + 中心 "◎" 网格感图标（纯标准库写 PNG）
W = H = 512
rows = []
for y in range(H):
    row = bytearray()
    for x in range(W):
        # 背景：深蓝紫渐变
        t = y / H
        r = int(30 + 20 * t); g = int(30 + 20 * t); b = int(46 + 30 * t)
        cx, cy = x - W/2, y - H/2
        dist = (cx*cx + cy*cy) ** 0.5
        # 中心圆环
        if 120 < dist < 150:
            r, g, b = 137, 180, 250
        elif 60 < dist < 92:
            r, g, b = 148, 226, 213
        elif dist < 40:
            r, g, b = 166, 227, 161
        # 四角网格点
        for gx, gy in [(90,90),(90,422),(422,90),(422,422)]:
            if (x-gx)**2 + (y-gy)**2 < 12**2:
                r, g, b = 249, 226, 175
        row += bytes((r, g, b))
    rows.append(bytes(row))
raw = b''.join(b'\x00' + r for r in rows)
def chunk(t, d):
    return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
png = (b'\x89PNG\r\n\x1a\n'
       + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0))
       + chunk(b'IDAT', zlib.compress(raw, 9))
       + chunk(b'IEND', b''))
open(sys.argv[1], 'wb').write(png)
PY
sips -s format icns "$APP/Contents/Resources/AppIcon.png" --out "$APP/Contents/Resources/AppIcon.icns" >/dev/null 2>&1 \
  || { echo "WARN: icns 生成失败，使用 PNG 作为图标"; cp "$APP/Contents/Resources/AppIcon.png" "$APP/Contents/Resources/AppIcon.icns"; }
rm -f "$APP/Contents/Resources/AppIcon.png"

if [ "${AUTOPLAY_INSTALL:-1}" = 0 ] || [ "${1:-}" = "--build-only" ]; then
  echo "BUILT: $APP"
  exit 0
fi

# 注册 Launch Services（让 Finder 认识新 app）
LSREG=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
"$LSREG" -f "$APP" 2>/dev/null || true

# 安装到 /Applications：若已安装则先备份旧版再替换，避免用户双击到过期壳。
INSTALLED=/Applications/AutoPlay.app
if [ -d "$INSTALLED" ]; then
  rm -rf "${INSTALLED}.old" 2>/dev/null || true
  mv "$INSTALLED" "${INSTALLED}.old" 2>/dev/null || true
fi
cp -R "$APP" "$INSTALLED" 2>/dev/null && { echo "INSTALLED: $INSTALLED"; "$LSREG" -f "$INSTALLED" 2>/dev/null || true; } \
  || echo "WARN: 无法安装到 $INSTALLED（权限不足），可用 open \"$APP\" 启动构建版"

echo "BUILT: $APP"
echo "启动: open \"$INSTALLED\""
