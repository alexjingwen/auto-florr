#!/bin/bash
# ⚠️ 本文件是 **dsh 通道的手工副本**（overlay/scripts/），**不是**从 skills/ 生成的：
#    skills/ego-game-daemon/scripts/ 里加了参数/开关，这里必须同步 —— 否则 dsh 通道
#    （= 线上真正在跑的那份）上根本调不到它，而 WorkBuddy 通道一切正常，于是变成
#    "在 WorkBuddy 里验证通过、在线上关不掉"。publish-dsh.sh 会核对两边的开关并直接失败。
# autopilot.sh —— 无人值守循环挂机（把"人在旁边一轮轮重启"换掉）。**dsh 原生版**。
#
# 为什么需要它：daemon.sh 一次只跑**一轮**，到点就自己收尾。
# 这个脚本就是把那个"人"换掉：一轮正常结束 → 起下一轮；日志长时间无新内容（卡死）→ 杀掉重起；
# 进程崩了 → 下一轮照样起来。直到总时长用尽，或者出现了 STOP 标记。
#
# 用法：autopilot.sh florr.io --total 1440 --round 60 --talents on --afk on --hud on --loadout on
# 停止：stop-daemon.sh
#
# 与 WorkBuddy 侧的差别只有三处：RUNS 走 EGO_RUNS_DIR 规则、NODE 不写死、实现来自 vendor/。
set -uo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_ROOT="$(cd "$SELF_DIR/.." && pwd)"
SKILLS_ROOT="$SKILL_ROOT/vendor"

# 运行目录规则必须与 daemon.sh / dsh-florr-watchdog 完全一致（否则看门狗盯着空目录误判挂机已死）。
pick_runs() {
  if [ -n "${EGO_RUNS_DIR:-}" ]; then echo "$EGO_RUNS_DIR"; return; fi
  if [ -d "${HOME}/.workbuddy/ego-game-runs" ]; then echo "${HOME}/.workbuddy/ego-game-runs"; return; fi
  echo "${HOME}/.dsh/florr-runs"
}
RUNS="$(pick_runs)"

NODE="${NODE:-}"
if [ -z "$NODE" ] || [ ! -x "$NODE" ]; then
  for c in "$(command -v node || true)" /opt/homebrew/bin/node; do
    [ -n "$c" ] && [ -x "$c" ] && { NODE="$c"; break; }
  done
fi

GAME=""
TOTAL=1440
ROUND=60
LOADOUT="off"
TALENTS="on"
# ⚠️ 这一组才是**真正生效的默认值**：看门狗的 extraArgs 里没有 --petal-stats，
#    所以下面 `set --` 里那个 `${PETAL_STATS:-on}` 的 fallback **永远不会触发**（变量已非空）。
#    改默认值要改这里，改那里没用（2026-09-23 踩到）。
PETAL_STATS="on"
REFLECT="on"
AFK="on"
HUD="on"
# 等级数字用**专用识别器**读屏幕上的那个数字当真值（2026-09-26）：模型回报的 stats.level
# 有系统性误读（像素风的 8 被答成 3，实测占 43%），会被"只能 +1"的跳级护栏当成噪声杀掉。
# off = 退回旧行为（等级只信模型），仅用于对照与排障。
LEVEL_OCR="on"
# 区域分类（2026-09-26）：让模型先把画面切成几个大块（底部卡组栏、左上 HUD），
# 像素识别只在块内做。默认 on。采信顺序 = 模型稳票 → 注册表 fallback（= 原来那段写死的
# 常量）→ 旧默认，所以模型一次都没答对时行为与关闭这一层完全相同。
# 要临时关：这里改 off，或看门狗 extraArgs 里加 "--region-classify", "off"。
REGION_CLASSIFY="on"
# 🔴 2026-09-26（玩家定调「降低使用频率、提高模型大小」）：区域分类单独用强模型 + 低频。
# 默认值必须与 skills/ego-game-daemon/scripts/autopilot.sh 一致（publish-dsh.sh 会核对开关）。
REGION_PROVIDER="local-region"   # providers.json 条目名（= qwen3.5-122b）；传 none 走主 provider
REGION_RETRY=""                  # 空 = 用 daemon.mjs 默认 600000（10 分钟）
REGION_MAX=""                    # 空 = 用 daemon.mjs 默认 2
REGION_TIMEOUT=""
INTERVAL=""
MODEL=""
HANG=240           # 日志多久没新内容就判定卡死（秒）
GUIDES=""
DOCTOR="on"        # 每轮结束是否让医生自检自愈

usage() {
  cat <<'EOF'
用法: autopilot.sh <game> [--total 分钟] [--round 分钟] [--loadout on|off]
                          [--talents on|off] [--petal-stats on|off] [--bag-inventory on|off] [--interval 毫秒]
                          [--model 名] [--hang 秒] [--guides] [--doctor on|off]
  --total    总时长（分钟，默认 1440）。用完就收工。
  --round    单轮时长（分钟，默认 60）。
  --loadout  是否允许自动换装（默认 off；合成永远归玩家）
  --petal-stats  只读扫每朵花瓣的战斗数值落盘 petals.json，供配装按真实强度排序（默认 on）
  --afk      自动解除挂机检测（默认 on；关掉就会被踢下线）
  --hud      HUD 进度监控：经验条等级进度% + 卡组花瓣（默认 on）
  --hang     日志超过这么久没写入就判定卡死并重起（秒，默认 240）
  --doctor   每轮结束后自检自愈（默认 on）
  --runs DIR 本轮「家」目录（daemon 日志 / rl.json / stats.json / ui-cache / 认名投票表都放这儿）。
             给两路打法各指一个目录就能互不踩；不给则按 pick_runs 规则挑。
停止：stop-daemon.sh
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --total) TOTAL="$2"; shift 2 ;;
    --round) ROUND="$2"; shift 2 ;;
    --loadout) LOADOUT="$2"; shift 2 ;;
    --talents) TALENTS="$2"; shift 2 ;;
    --petal-stats) PETAL_STATS="$2"; shift 2 ;;
    --bag-inventory) BAG_INVENTORY="$2"; shift 2 ;;
    --region-classify) REGION_CLASSIFY="$2"; shift 2 ;;
    --region-provider) REGION_PROVIDER="$2"; shift 2 ;;
    --region-retry) REGION_RETRY="$2"; shift 2 ;;
    --region-max) REGION_MAX="$2"; shift 2 ;;
    --region-timeout) REGION_TIMEOUT="$2"; shift 2 ;;
    --reflect) REFLECT="$2"; shift 2 ;;
    --afk) AFK="$2"; shift 2 ;;
    --hud) HUD="$2"; shift 2 ;;
    --level-ocr) LEVEL_OCR="$2"; shift 2 ;;
    --interval) INTERVAL="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    --hang) HANG="$2"; shift 2 ;;
    --guides) GUIDES=on; shift ;;
    --doctor) DOCTOR="$2"; shift 2 ;;
    --runs) RUNS="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) GAME="$1"; shift ;;
  esac
done

[ -z "$GAME" ] && { usage >&2; exit 2; }
[ -z "${LOCAL_API_KEY:-}" ] && { echo "LOCAL_API_KEY 未设置" >&2; exit 2; }

# 🔴 把 RUNS 导出成 EGO_RUNS_DIR —— overlay 的 pick_runs 与 skills 版一样优先读它，
#    这样 daemon 的 rl.json / stats.json / ui-cache.json / petal-names.json 全跟着走。
#    （`--runs` 的过滤在下面调 daemon.sh 那一行做，必须从**重排后的 "$@"** 里滤，
#     不能在这儿照抄原始参数 —— 那边带的是 --total/--doctor 这类本层开关。）
export EGO_RUNS_DIR="$RUNS"
echo "[autopilot] 运行目录 = ${RUNS}"

# 写自己的 pid —— 看门狗靠它判活。
# ⚠️ 不写的话 autopilot.pid 会一直是旧值 → 看门狗读到"已死的 pid"→ 误判挂机死了 →
#    重复拉起一个，两个 autopilot 驱动同一个页面互相查封（真实踩过）。
mkdir -p "$RUNS" 2>/dev/null
echo $$ > "$RUNS/autopilot.pid" 2>/dev/null

# ⚠️ 用 `set --` + `"$@"` 而不是字符串拼接：受限 shim 的 shell 对未加引号的变量不做词分割，
#    拼成字符串会整个变成一个参数。
set -- --loadout "$LOADOUT" --talents "$TALENTS" \
       --petal-stats "${PETAL_STATS:-on}" --bag-inventory "${BAG_INVENTORY:-on}" --reflect "${REFLECT:-on}" \
       --region-classify "${REGION_CLASSIFY:-on}" --afk "$AFK" --hud "$HUD"
# 区域分类的模型与节流（2026-09-26）：默认强模型 + 低频。⚠️ 默认值在**本文件顶部**，不在这里。
set -- "$@" --region-provider "${REGION_PROVIDER:-local-region}"
[ -n "$REGION_RETRY" ] && set -- "$@" --region-retry "$REGION_RETRY"
[ -n "$REGION_MAX" ] && set -- "$@" --region-max "$REGION_MAX"
[ -n "$REGION_TIMEOUT" ] && set -- "$@" --region-timeout "$REGION_TIMEOUT"
# 等级读数（2026-09-26）：默认走识别器当真值；只有显式 --level-ocr off 才退回"只信模型"。
set -- "$@" --level-ocr "${LEVEL_OCR:-on}"
[ -n "$INTERVAL" ] && set -- "$@" --interval "$INTERVAL"
[ -n "$MODEL" ] && set -- "$@" --model "$MODEL"
# 上一轮刚写完日志，daemon.sh 的"防重复启动"会拦（它看日志 90 秒内有没有在写），
# 而我们就是要连着起下一轮 —— 所以必须 force。
set -- "$@" --force
[ -n "$GUIDES" ] && set -- "$@" --guides

DEADLINE=$(( $(date +%s) + TOTAL * 60 ))
round=0
echo "无人值守循环挂机（dsh 原生 / ego lite）"
echo "  game    = $GAME"
echo "  runs    = $RUNS"
echo "  cli     = ${EGO_BROWSER_CLI:-${HOME}/.local/bin/ego-browser}"
echo "  总时长  = ${TOTAL} 分钟（每轮 ${ROUND} 分钟）"
echo "  loadout = ${LOADOUT}   talents = ${TALENTS}   afk = ${AFK}   hud = ${HUD}"
echo "  卡死判定= 日志 ${HANG}s 无新内容"
echo "  停止    = $SELF_DIR/stop-daemon.sh"

# ── 单实例闸门 ────────────────────────────────────────────────────────────────
# daemon 是 setsid 脱离进程组起的，而收尾只 `kill $(cat daemon.pid)` 杀一个 pid ——
# 脱离会话的子进程照样活着。于是"上一轮还在跑"的同时下一轮又起来了，几十个 daemon 叠在一起：
# 每个都去调模型 → 模型被压到 50s+ → 每步都判超时 → vlm_fail_cap → 整轮 steps=0。
live_daemons() {
  local byps n=0 now m
  byps=$(pgrep -f "daemon\.mjs" 2>/dev/null | wc -l | tr -d ' ')
  now=$(date +%s)
  for f in "$RUNS"/daemon-*.log; do
    [ -f "$f" ] || continue
    m=$(stat -f %m "$f" 2>/dev/null || echo 0)
    [ "$((now - m))" -le 20 ] && n=$((n + 1))
  done
  [ "${byps:-0}" -gt "$n" ] 2>/dev/null && n=$byps
  echo "$n"
}

sleep_within_total() {
  local left=$((DEADLINE - $(date +%s)))
  [ "$left" -gt 0 ] || return 1
  [ "$left" -le "$1" ] || left=$1
  sleep "$left"
  [ "$(date +%s)" -lt "$DEADLINE" ]
}

wait_no_live_daemon() {
  local n waited=0
  while :; do
    n=$(live_daemons)
    [ "$n" = "0" ] && return 0
    [ "$waited" = "0" ] && echo "[autopilot] ⚠️ 还有 $n 个 daemon 在跑，先等它们结束（多实例叠加会把模型压垮）"
    if [ "$waited" -ge 60 ]; then
      PID=$(cat "$RUNS/daemon.pid" 2>/dev/null || echo "")
      if [ -z "$PID" ] || ! kill -0 "$PID" 2>/dev/null; then
        echo "[autopilot] daemon.pid 已失效但仍有 $n 个残留 daemon → 强制清理"
        pkill -f "daemon\.mjs" 2>/dev/null
        sleep_within_total 3 || return 1
      fi
    fi
    sleep_within_total 10 || return 1
    waited=$((waited + 10))
    if [ "$waited" -ge 300 ]; then
      echo "[autopilot] 等了 ${waited}s 仍有 $n 个残留 daemon → 强制清理后继续"
      pkill -f "daemon\.mjs" 2>/dev/null
      sleep_within_total 5 || return 1
      return 0
    fi
  done
}

while [ "$(date +%s)" -lt "$DEADLINE" ]; do
  if [ -f "$RUNS/STOP" ]; then echo "[autopilot] 检测到 STOP，收工"; exit 0; fi

  wait_no_live_daemon || break
  if [ -f "$RUNS/STOP" ]; then echo "[autopilot] 检测到 STOP，收工"; exit 0; fi

  ROUND_T0=$(date +%s)
  [ "$ROUND_T0" -lt "$DEADLINE" ] || break
  LEFT=$(( (DEADLINE - ROUND_T0 + 59) / 60 ))
  MINUTES=$ROUND
  if [ "${MINUTES%%.*}" -ge "$LEFT" ]; then MINUTES=$LEFT; fi
  round=$((round + 1))
  echo "[autopilot] ── 第 $round 轮开始（还剩约 ${LEFT} 分钟）"

  daemon_args=()
  for _a in "$@"; do
    case "$_a" in --runs) ;; *) daemon_args+=("$_a") ;; esac
  done
  OUT=$(EGO_AUTOPILOT_DEADLINE="$DEADLINE" bash "$SELF_DIR/daemon.sh" "$GAME" --minutes "$MINUTES" ${daemon_args[@]+"${daemon_args[@]}"} 2>&1)
  echo "$OUT" | tail -4
  LOG=$(printf '%s\n' "$OUT" | sed -n 's|^ *log *= *\(/[^ ]*\.log\).*|\1|p' | head -1)

  if [ -z "$LOG" ]; then
    echo "[autopilot] 没拿到日志路径（daemon 没起来？），30 秒后重试"
    sleep_within_total 30 || break
    continue
  fi

  while [ "$(date +%s)" -lt "$DEADLINE" ]; do
    if [ -f "$RUNS/STOP" ]; then echo "[autopilot] 检测到 STOP，收工"; exit 0; fi
    if grep -q '"event":"end"' "$LOG" 2>/dev/null; then
      # 日志里可能残留上一轮的 end（daemon.sh 因"防重复"拒绝启动时会回显旧日志路径），
      # 所以不能只看日志就认为本轮结束 —— 必须确认 daemon 真的不在了，
      # 否则会退化成"几秒一轮"的空转循环。
      if [ "$(live_daemons)" != "0" ]; then sleep_within_total 10 || break; continue; fi
      echo "[autopilot] 第 $round 轮正常结束"
      break
    fi
    MTIME=$(stat -f %m "$LOG" 2>/dev/null || echo 0)
    # ⚠️ 绝对不能用 0 冒充"读不到 mtime"：日志还没落盘时 stat 失败 → MTIME=0 →
    #    AGE = now-0 = 十七亿秒 → 每轮几秒内就被判"卡死"，叠出几十个孤儿 daemon。
    if [ "${MTIME:-0}" -eq 0 ] || [ "$MTIME" -lt "$ROUND_T0" ]; then
      MTIME=$ROUND_T0
    fi
    AGE=$(( $(date +%s) - MTIME ))
    if [ "$AGE" -gt "$HANG" ]; then
      echo "[autopilot] 日志已 ${AGE}s 没有新内容（> ${HANG}s），判定卡死 → 杀掉重起"
      PID=$(cat "$RUNS/daemon.pid" 2>/dev/null || echo "")
      [ -n "$PID" ] && kill "$PID" 2>/dev/null
      # kill 单个 pid 带不走 setsid 起的子进程，必须按名字把整族清干净。
      pkill -f "daemon\.mjs" 2>/dev/null
      sleep_within_total 3
      break
    fi
    sleep_within_total 15 || break
  done

  [ "$(date +%s)" -ge "$DEADLINE" ] && break

  # 一轮结束 → 让值班医生自检一轮（先给上一味药结账，再对当前日志诊断、必要时下新方）。
  # 一切改动落在覆盖层（overrides.json），源码 games.json 不动，且每种药都有回滚方案。
  if [ "$DOCTOR" = "on" ]; then
    DOCTOR_DIR="${HOME}/.dsh/skills/florr-doctor/scripts"
    if [ -f "$DOCTOR_DIR/doctor.mjs" ]; then
      echo "[autopilot] 值班医生自检中…"
      DOUT=$(bash -c "cd '$DOCTOR_DIR' && '$NODE' doctor.mjs once --no-images" 2>&1)
      echo "$DOUT" | grep -E '"phase"|"type"|"effect"|diagnosis' | head -8
    fi
  fi

  [ "$(date +%s)" -ge "$DEADLINE" ] && break
  echo "[autopilot] 5 秒后起下一轮"
  sleep_within_total 5 || break
done

echo "[autopilot] 总时长用尽（${TOTAL} 分钟），共跑 $round 轮"
