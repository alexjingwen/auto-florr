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
# 🔴 2026-10-02：统一走 locations.sh，删掉写死在 WorkBuddy 目录上的回退分支（详见该文件头部注释）。
if [ -f "$SELF_DIR/locations.sh" ]; then . "$SELF_DIR/locations.sh"; else
  resolve_runs() { echo "${EGO_RUNS_DIR:-${HOME}/.dsh/florr-runs}"; }
fi
RUNS="$(resolve_runs)"

NODE="${NODE:-}"
if [ -z "$NODE" ] || [ ! -x "$NODE" ]; then
  NODE="$(resolve_node)"
fi

GAME=""
TOTAL=1440
ROUND=60
LOADOUT="off"
TALENTS="on"
# ⚠️ 这一组才是**真正生效的默认值**（看门狗拉起时显式传的那几个里没有 --petal-stats，
#    所以下面 `set --` 里那个 `${PETAL_STATS:-on}` 的 fallback 不会触发）。
#    改默认值要改这里，改那里没用（2026-09-23 踩到）。
# 🔴 反例就在旁边：--bag-inventory 的新手顺序是"autopilot 顶部给了默认 + 透传"，
#    少了这一层就变成 daemon 侧 cfg 永远 undefined、面板那块永远空白（2026-10-04）。
PETAL_STATS="on"
# 背包统计（bag inventory）：**评测 / 读数体系**，跟经验等级一类，2026-10-04 用户定调
#   「独立于 rsi 的评测体系，跟经验等级一样」⇒ 常开，不跟 --ui-probe / planner 一起被摘。
#   ⚠️ 这一层曾经完全缺失（本文件里搜不到 --bag-inventory），于是 daemon 的 cfg.bagInventory
#   永远是 undefined ⇒ daemon.mjs 的扫描分支一次都没进过 ⇒ 面板「背包卡牌统计」永远是空的。
#   默认值在这里（看门狗 extraArgs 给不给都不影响它生效）。
BAG_INVENTORY="on"
BAG_EVERY=""        # 空 = 用 daemon.mjs 默认 600000（10 分钟）；只在想加快节奏时给
REFLECT="on"
AFK="on"
HUD="on"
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
UI_PROBE=""        # --ui-probe on：局内随机按键 / 点图标，看有没有反馈（默认关）
# --ui-probe-keys 放行哪些输入档（uiprobe.mjs KEY_TABLE：obs / stance / ui / move）。
# 不给 = obs,stance,field（最保守：不碰面板、不碰移动）。要探贴边图标与 z/x/c/v 面板键，显式给 ui。
UI_PROBE_KEYS="obs,stance,field"
HANG=240           # 日志多久没新内容就判定卡死（秒）
GUIDES=""
DOCTOR="on"        # 每轮结束是否让医生自检自愈
RUNS_DIR=""        # --runs：本轮「家」目录（四路隔离用）；空 = 走 locations.sh 的规则

usage() {
  cat <<'EOF'
用法: autopilot.sh <game> [--total 分钟] [--round 分钟] [--loadout on|off]
                          [--talents on|off] [--petal-stats on|off] [--interval 毫秒]
                          [--model 名] [--hang 秒] [--guides] [--doctor on|off]
  --total    总时长（分钟，默认 1440）。用完就收工。
  --round    单轮时长（分钟，默认 60）。
  --loadout  是否允许自动换装（默认 off；合成永远归玩家）
  --petal-stats  只读扫每朵花瓣的战斗数值落盘 petals.json，供配装按真实强度排序（默认 on）
  --bag-inventory  只读扫背包每格的名字/数量/稀有度落盘 bag-inventory.json（默认 on，
                   属评测/读数体系，独立于 rsi 开关；关掉面板那块背包统计就没数）
  --afk      自动解除挂机检测（默认 on；关掉就会被踢下线）
  --hud      HUD 进度监控：经验条等级进度% + 卡组花瓣（默认 on）
  --ui-probe UI 随机探索探针：局内每 20s 随机按一个功能键 / 点一个图标，
             用前后截图差判定"这个输入有没有反馈"，样本同时供识别模型训练（默认 off）
  --ui-probe-keys 探针可放行的输入档，逗号分隔（obs / stance / ui / move），
             默认 obs,stance,field；含 ui 才会去点贴边的图标按钮（会开面板）
  --hang     日志超过这么久没写入就判定卡死并重起（秒，默认 240）
  --doctor   每轮结束后自检自愈（默认 on）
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
    # 🔴 背包统计的 flag 必须进这个白名单。2026-10-04 我加了「顶部默认值 + 透传」却
    #    漏了这一行，闸门当场抓住：default 分支把 --bag-inventory 当成**游戏名**，
    #    越界的 "on" 坐上 game 的位置 → 「未知游戏 on」秒退（watchdog 每 5 分钟死一轮）。
    #    这类漏加的代价是把开关接断，所以 test-flagalign 盯着"看门狗用的每个 flag autopilot 都认"。
    --bag-inventory) BAG_INVENTORY="$2"; shift 2 ;;
    --bag-every) BAG_EVERY="$2"; shift 2 ;;
    --region-classify) REGION_CLASSIFY="$2"; shift 2 ;;
    --region-provider) REGION_PROVIDER="$2"; shift 2 ;;
    --region-retry) REGION_RETRY="$2"; shift 2 ;;
    --region-max) REGION_MAX="$2"; shift 2 ;;
    --region-timeout) REGION_TIMEOUT="$2"; shift 2 ;;
    --reflect) REFLECT="$2"; shift 2 ;;
    --afk) AFK="$2"; shift 2 ;;
    --hud) HUD="$2"; shift 2 ;;
    # UI 随机探索探针（往下传给 daemon.sh）。on = 允许随机按键 / 点图标并观测反馈。
    # 🔴 这层必须接住并往下传：不接的话会掉进下面的未知开关分支，报「autopilot 不往下传」。
    --ui-probe) UI_PROBE="$2"; shift 2 ;;
    # 探针放行档位（往下传给 daemon.sh → cfg.uiProbeKeys）。接在 --ui-probe 后面，
    # 掉进未知分支会报「autopilot 不往下传」，这里必须显式认。
    --ui-probe-keys) UI_PROBE_KEYS="$2"; shift 2 ;;
    --interval) INTERVAL="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    --hang) HANG="$2"; shift 2 ;;
    --guides) GUIDES=on; shift ;;
    --doctor) DOCTOR="$2"; shift 2 ;;
    # 本轮「家」目录（四路隔离用）。与 skill 侧 of-record 的 autopilot.sh 同口径：
    # 传了就以它为准，**并且必须同时导出**，否则 shell 侧的日志/pid 和 node 侧的
    # jsonl/截图会落进两个目录（2026-10-03 事故：RSI 的 .log 跑到了基线目录）。
    # ⚠️ `--runs` 是**本层**参数，不能往下传给 daemon.sh（会被当成游戏名）。
    --runs) RUNS_DIR="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    # 🔴 未知开关**必须报错**，不能像以前那样 `*) GAME="$1"` 顺势吞掉。
    #    实测踩法：`--level-ocr on`（florr-watchdog 里写死过这一句）在这里没有 case，
    #    于是 `--level-ocr` 被当游戏名，shift 一轮后 `on` 又把 GAME 覆盖一遍 ——
    #    最后一个位置参数当上了 game，一路带到 daemon.sh，报「未知游戏 "on"」秒退。
    #    表现极其阴：daemon 起不来 ⇒ .log 永远不生成 ⇒ 看门狗只看 .log 的 mtime，
    #    判定"日志 300s 没动"⇒ 又拉一次 ⇒ 死循环，两边日志都显示"正在跑"。
    #    这里直接拒掉，错误一行看清是哪一个开关。
    #    ⚠️ 报错措辞要说准：被拒的开关**可能 daemon.sh 其实认**（例如 --hud-ms / --talent-every
    #       / --region-votes 那一批，daemon.sh 有 case，autopilot 这一层没接、也不会往下传）。
    #       所以不能说"这个开关不存在"，要说"autopilot 不往下传"，并指路：真要调就直调 daemon.sh。
    #       否则使用者会以为开关坏了、转头去改 daemon.sh，反而把事情搞乱（test-flagalign.mjs 守这条）。
    --*) echo "autopilot.sh：这一层没接开关 $1 —— 它不会被往下传给 daemon.sh" >&2
         echo "   （想用这个开关，请绕过 autopilot 直接调 daemon.sh；或先给 autopilot 加一行 case）" >&2
         exit 2 ;;
    *) GAME="$1"; shift ;;
  esac
done

[ -z "$GAME" ] && { usage >&2; exit 2; }
[ -z "${LOCAL_API_KEY:-}" ] && { echo "LOCAL_API_KEY 未设置" >&2; exit 2; }

# `--runs` 给了就以它为准，并**立刻导出**（理由见上面 --runs 那条注释）。
if [ -n "${RUNS_DIR:-}" ]; then
  RUNS="$RUNS_DIR"
  export EGO_RUNS_DIR="$RUNS"
  export FLORR_RUNS="$RUNS"
  echo "[autopilot] 运行目录 = ${RUNS}"
fi

# 写自己的 pid —— 看门狗靠它判活。
# ⚠️ 不写的话 autopilot.pid 会一直是旧值 → 看门狗读到"已死的 pid"→ 误判挂机死了 →
#    重复拉起一个，两个 autopilot 驱动同一个页面互相查封（真实踩过）。
mkdir -p "$RUNS" 2>/dev/null
echo $$ > "$RUNS/autopilot.pid" 2>/dev/null

# ⚠️ 用 `set --` + `"$@"` 而不是字符串拼接：受限 shim 的 shell 对未加引号的变量不做词分割，
#    拼成字符串会整个变成一个参数。
set -- --loadout "$LOADOUT" --talents "$TALENTS" \
       --petal-stats "${PETAL_STATS:-on}" --reflect "${REFLECT:-on}" \
       --bag-inventory "${BAG_INVENTORY:-on}" \
       --region-classify "${REGION_CLASSIFY:-on}" --afk "$AFK" --hud "$HUD"
# 区域分类的模型与节流（2026-09-26）：默认强模型 + 低频。⚠️ 默认值在**本文件顶部**，不在这里。
set -- "$@" --region-provider "${REGION_PROVIDER:-local-region}"
[ -n "$REGION_RETRY" ] && set -- "$@" --region-retry "$REGION_RETRY"
[ -n "$REGION_MAX" ] && set -- "$@" --region-max "$REGION_MAX"
[ -n "$REGION_TIMEOUT" ] && set -- "$@" --region-timeout "$REGION_TIMEOUT"
[ -n "$BAG_EVERY" ] && set -- "$@" --bag-every "$BAG_EVERY"
[ -n "$INTERVAL" ] && set -- "$@" --interval "$INTERVAL"
[ -n "$MODEL" ] && set -- "$@" --model "$MODEL"
[ -n "$UI_PROBE" ] && set -- "$@" --ui-probe "$UI_PROBE"
[ -n "$UI_PROBE_KEYS" ] && set -- "$@" --ui-probe-keys "$UI_PROBE_KEYS"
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
#
# 🔴 2026-10-03 第三次同类事故（RSI 路实测：**2 个 daemon 相隔 1 秒同时启动**、各自写
#    自己的 daemon-<epoch>.log，基线同一时刻只有 1 个）。根因是**本副本的判活窗口太短**：
#      `pgrep -f "daemon\.mjs"` 在本沙箱里**永远返回空**（实测：有 daemon 正在写文件时
#      `pgrep -f "daemon\.mjs"` 仍为空，而 `pgrep -l node` 能看到别的 node；`ps` 直接
#      `operation not permitted`）。于是判活完全依赖"日志最近 20 秒被写过"这一条，
#      而 daemon 的 decision 间隔是**重尾**的：n=38860，中位 10.1s、p90 19.7s、
#      p99 48.8s、max 228.5s —— **9.7% 的间隔 > 20s**（长模型调用 / vlm 超时 / 点掉加载页）。
#      旧 daemon 只要卡在一次长调用里，窗口就判它"死了" → 新一轮起来 → 两个并存。
#      RSI 比基线更容易踩到，因为 RL_EPS=0.55 更爱换区域 → loading 空窗更长。
#    修法三条（与 skill 侧 of-record 的 autopilot.sh 同一套口径，2026-10-01 已写好，
#    但 .sh 不走 sync-dsh-vendor.sh、publish-dsh.sh 又从未存在，所以一直没落到线上）：
#      ① 窗口 20s → 240s（> 实测最大间隔 228.5s），并**同时看 .jsonl 事件流**（比 .log 更真实）；
#      ② 排除**本轮自己**的产物（否则每轮结束后都要空等 4 分钟）；
#      ③ `daemon.pid` 还活着就是铁证（`kill -0` 对本进程的子进程一定有效，不受 pgrep 影响）。
LIVE_WINDOW=240              # 秒。依据：实测 decision 间隔 max=228.5s（见上）
AUTOPILOT_T0=$(date +%s)     # 本看守进程的启动时刻，见上面 ③
ROUND_STEM=""                # 当前/刚结束那一轮的产物前缀（daemon-<ms>），判活时排除
LIVE_LIST=""                 # 最近一次判活命中的文件，供日志取证

live_daemons() {
  local now n=0 m f base pid
  LIVE_LIST=""
  now=$(date +%s)
  # ① daemon.pid 还活着 = 铁证（收尾没杀干净 / 上一轮没退干净都在这里现形）
  pid=$(cat "$RUNS/daemon.pid" 2>/dev/null || echo "")
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    n=1; LIVE_LIST="pid:$pid"
  fi
  # ② 其它 daemon 的新鲜产物：.jsonl 事件流 + .log 都算，排除本轮自己
  # ③ 还必须**晚于本看守进程启动时刻** —— 否则"刚重启完的第一次循环"会把上一轮的
  #    残留产物当成本轮自己的（ROUND_STEM 此时还是空）而白等整整 300 秒。
  for f in "$RUNS"/florr.io/daemon-*.jsonl "$RUNS"/daemon-*.log "$RUNS"/daemon-*.log.raw; do
    [ -f "$f" ] || continue
    base=$(basename "$f")
    [ -n "$ROUND_STEM" ] && case "$base" in "$ROUND_STEM"*) continue ;; esac
    m=$(stat -f %m "$f" 2>/dev/null || echo 0)
    [ "$m" -lt "$((AUTOPILOT_T0 - 5))" ] && continue
    if [ "$((now - m))" -le "$LIVE_WINDOW" ]; then n=$((n + 1)); LIVE_LIST="$LIVE_LIST $base"; fi
  done
  # 🔴 证据必须**跟着返回值一起出**：`n=$(live_daemons)` 是命令替换 → 子 shell，
  #    函数里对 `LIVE_LIST` 的赋值**传不出来**（实测：明明抓到 2 个 daemon，证据栏却
  #    一片空白 —— 日志上完全看不出在等谁）。而 `set -u` 下直接读未初始化的变量会把
  #    **整个看门狗打退**。所以一次输出 "个数|证据"，调用方自己拆。
  echo "$n|$LIVE_LIST"
}

sleep_within_total() {
  local left=$((DEADLINE - $(date +%s)))
  [ "$left" -gt 0 ] || return 1
  [ "$left" -le "$1" ] || left=$1
  sleep "$left"
  [ "$(date +%s)" -lt "$DEADLINE" ]
}

wait_no_live_daemon() {
  local out n waited=0
  while :; do
    out=$(live_daemons)
    n=${out%%|*}
    LIVE_LIST=${out#*|}
    [ "$n" = "0" ] && return 0
    [ "$waited" = "0" ] && echo "[autopilot] ⚠️ 还有 $n 个 daemon 在跑，先等它们结束（多实例叠加会把模型压垮）｜证据：${LIVE_LIST:-（无）}"
    if [ "$waited" -ge 60 ]; then
      PID=$(cat "$RUNS/daemon.pid" 2>/dev/null || echo "")
      if [ -z "$PID" ] || ! kill -0 "$PID" 2>/dev/null; then
        echo "[autopilot] daemon.pid 已失效但仍有 $n 个残留 daemon（${LIVE_LIST:-（无）}）→ 强制清理"
        pkill -f "daemon\.mjs" 2>/dev/null
        # ⚠️ 原来这里写的是 `for f in ${LIVE_LIST:-}` 逐个补刀 —— **在本沙箱里跑不通**：
        #    本沙箱（含 bash）对**未加引号的变量不做词分割**，"pid:123 daemon-1.log"
        #    整个被当成**一个**参数，循环只跑一次、`kill` 拿到一整串 → 补刀静默失效。
        #    所以改成显式把行首那个 pid 摘出来（`%% *` 截到第一个空格）。
        #    另外注意：能走到这个分支说明 `daemon.pid` 已经失效，证据里通常只有文件名，
        #    此时确实**没有 pid 可杀** —— 那就只能指望 pkill，日志上把证据打清楚。
        _ev="${LIVE_LIST:-}"
        case "$_ev" in
          pid:*) _p="${_ev#pid:}"; _p="${_p%% *}"; [ -n "$_p" ] && kill "$_p" 2>/dev/null ;;
        esac
        sleep_within_total 3 || return 1
      fi
    fi
    sleep_within_total 10 || return 1
    waited=$((waited + 10))
    if [ "$waited" -ge 300 ]; then
      echo "[autopilot] 等了 ${waited}s 仍有 $n 个残留 daemon（${LIVE_LIST:-（无）}）→ 强制清理后继续"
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
  # 分钟向上取整，剩余不足一分钟的部分由后台按同一个绝对截止时间收尾。
  LEFT=$(( (DEADLINE - ROUND_T0 + 59) / 60 ))
  MINUTES=$ROUND
  if [ "${MINUTES%%.*}" -ge "$LEFT" ]; then MINUTES=$LEFT; fi
  round=$((round + 1))
  echo "[autopilot] ── 第 $round 轮开始（还剩约 ${LEFT} 分钟）"

  # 🔴 2026-10-03：**显式把运行目录 export 出去**，否则 shell 侧和 node 侧会分家。
  #    事故现场：RSI 路（EGO_RUNS_DIR=…/florr-runs-rsi）起的那条 daemon，
  #    它的 daemon-<epoch>.log 却落在**基线目录** ~/.dsh/florr-runs 下
  #    （日志里 39 处 florr-runs-rsi、`rl_q_sanitized.before` 正是 RSI 那份 Q 表），
  #    而 node 侧的 jsonl/截图仍然写在 RSI/florr.io —— 一条路被切成两半，
  #    基线的看门狗还把这条**别人的日志**当成本路的"还活着"证据。
  #    原因：本副本没有 `--runs` 这条参数，`FLORR_RUNS` 从来没被导出过，
  #    而 daemon.sh 只认环境变量。这里补上，两边就锁死同一个目录。
  export EGO_RUNS_DIR="$RUNS"
  export FLORR_RUNS="$RUNS"
  OUT=$(EGO_AUTOPILOT_DEADLINE="$DEADLINE" bash "$SELF_DIR/daemon.sh" "$GAME" --minutes "$MINUTES" "$@" 2>&1)
  echo "$OUT" | tail -4
  LOG=$(printf '%s\n' "$OUT" | sed -n 's|^ *log *= *\(/[^ ]*\.log\).*|\1|p' | head -1)

  if [ -z "$LOG" ]; then
    if [ -f "$RUNS/STOP" ] || [ "$(date +%s)" -ge "$DEADLINE" ]; then continue; fi
    echo "[autopilot] 没拿到日志路径（daemon 没起来？），30 秒后重试"
    sleep_within_total 30 || break
    continue
  fi
  # 记住本轮产物的前缀（如 daemon-1790780396），判活时排除它自己 ——
  # 否则每轮正常结束后，本轮刚写的 jsonl/log 在 240s 窗口里都是"新鲜"的，
  # 下一轮会在 wait_no_live_daemon 里白等 4~5 分钟（把每轮 60 分钟吃成 55 分钟）。
  ROUND_STEM=$(basename "$LOG" .log)

  while [ "$(date +%s)" -lt "$DEADLINE" ]; do
    if [ -f "$RUNS/STOP" ]; then echo "[autopilot] 检测到 STOP，收工"; exit 0; fi
    if grep -q '"event":"end"' "$LOG" 2>/dev/null; then
      # 日志里可能残留上一轮的 end（daemon.sh 因"防重复"拒绝启动时会回显旧日志路径），
      # 所以不能只看日志就认为本轮结束 —— 必须确认 daemon 真的不在了，
      # 否则会退化成"几秒一轮"的空转循环。
      # live_daemons 现在返回 "个数|证据"，这里只要个数（见上面那段注释）
      if [ "$(live_daemons|cut -d'|' -f1)" != "0" ]; then sleep_within_total 10 || break; continue; fi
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
