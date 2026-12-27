#!/bin/bash
# ⚠️ 本文件是 **dsh 通道的手工副本**（overlay/scripts/），**不是**从 skills/ 生成的：
#    skills/ego-game-daemon/scripts/ 里加了参数/开关，这里必须同步 —— 否则 dsh 通道
#    （= 线上真正在跑的那份）上根本调不到它，而 WorkBuddy 通道一切正常，于是变成
#    "在 WorkBuddy 里验证通过、在线上关不掉"。publish-dsh.sh 会核对两边的开关并直接失败。
# daemon.sh —— 启动常驻后台自动游玩（detached）。**dsh 原生版**。
#
#   daemon.sh florr.io --minutes 60
#   daemon.sh florr.io --minutes 30 --model qwen2.5vl:3b
# 停止：stop-daemon.sh
#
# ────────────────────────────────────────────────────────────────────────────
# 与 WorkBuddy 侧 `skills/ego-game-daemon/scripts/daemon.sh` 的**全部差别**（其余逐行相同）：
#
#   ① 仍然通过 `ego-browser nodejs` 起进程 —— **这一点不能改**。
#      `core.mjs` 依赖 ego lite 的运行时全局（`taskSpace` / `task` / Page API），
#      用裸 node 跑会在第一行就炸（2026-09-26 修掉：这里曾经改成 `"$NODE" "$TMP"`）。
#   ② 不再依赖 WorkBuddy 托管的 node（原来写死 ~/.workbuddy/binaries/node/...）。
#   ③ 运行目录走 EGO_RUNS_DIR，缺省落在 dsh 自留地 ~/.dsh/florr-runs（与看门狗同一套规则）。
#   ④ 智能模块从 `vendor/` 取（发布产物），不是从 ~/.workbuddy/skills 取。
#   ⑤ KEY 缺失时先看 ~/.dsh/florr-autoplay.env，方便无人值守自举。
# ────────────────────────────────────────────────────────────────────────────
set -uo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_ROOT="$(cd "$SELF_DIR/.." && pwd)"
SKILLS_ROOT="$SKILL_ROOT/vendor"          # ①④ 发布出来的能力层（源码唯一在仓库 skills/）
CLI="${EGO_BROWSER_CLI:-${HOME}/.local/bin/ego-browser}"   # ego lite 的 CLI（nodejs 通道的入口）

# ③ 运行目录：显式 EGO_RUNS_DIR → dsh 自留地。与 dsh-florr-watchdog 的 resolveRunsDir 规则
#    **必须一致**，否则看门狗会盯着一个没有人写的目录，每 10 分钟误判"挂机死了"再拉起一个。
#    🔴 2026-10-02：路径解析统一收敛到 locations.sh。原先这个 pick_runs 里还有一条
#       `if [ -d ~/.workbuddy/ego-game-runs ]` 的回退分支 —— 只要那个目录碰巧存在，
#       整条挂机链路（daemon / 面板 / 看门狗）就会跟着跑到 WorkBuddy 的地盘上；WorkBuddy
#       一搬走，它就静默退化成"面板开着但永远是空的"。删掉，只留 locations.sh 一份。
if [ -f "$SELF_DIR/locations.sh" ]; then . "$SELF_DIR/locations.sh"; else
  resolve_runs() { echo "${EGO_RUNS_DIR:-${HOME}/.dsh/florr-runs}"; }
fi
RUNS="$(resolve_runs)"
# 🔴 2026-10-02：**必须把这个目录 export 出去**。子 daemon 是 `ego-browser nodejs` 起的 node 进程，
#    它不读本文件的 RUNS 变量；以前 core.mjs 侧回落到 ~/.workbuddy/ego-game-runs，于是
#    **日志在 dsh 的地盘、Q 表和截图在 WorkBuddy 的地盘**（两边各写一半，面板和看门狗只能看到
#    日志那一半）。export 之后 shell 与 node 两侧落到同一个目录，「四路隔离」才真的隔离。
export EGO_RUNS_DIR="$RUNS"

# 🔴 2026-10-03：**隔离三件套的缺省值原来两路同源**（EGO_STATE_PATH 缺省 ~/.dsh/florr-state.json、
#    EGO_SPACE_SUFFIX 缺省空、EGO_CHROME_PROFILE 缺省 ~/.dsh/florr-chrome-profile）。这三个变量
#    在 daemon.sh 里一律是「可选覆盖」，漏给一个开关就两路共用同一份 —— 状态互相覆写、
#    浏览器空间撞成同一张页面、Chrome profile 抢同一把锁。
#    现在缺省一律**从本路 RUNS 派生**：忘给开关也只会错到**自己这一路**，不会串到隔壁。
#    想故意共用（比如两路共用一份 Chrome 剖面）就显式导出 EGO_CHROME_PROFILE 覆盖掉。
export EGO_STATE_PATH="${EGO_STATE_PATH:-$(lane_state_path)}"
export EGO_SPACE_SUFFIX="${EGO_SPACE_SUFFIX:-$(lane_space_suffix)}"
export EGO_CHROME_PROFILE="${EGO_CHROME_PROFILE:-$(lane_chrome_profile)}"
# 🔴 EGO_SPACE_ALLOW：会话卫生的「活路白名单」—— 基线 / RSI 两条**正在并存**的挂机路
#    互相不关。不设的话后起的那一路会把先起的那一路的空间整体 finish() 掉（实测它一启动
#    就 hygieneClosed=["game: florr.io"]，对手路当场 page label not found: p1）。
export EGO_SPACE_ALLOW="${EGO_SPACE_ALLOW:-$(lane_space_allow)}"

# ② 先 PATH，再 dsh profile 里的那份 node。**不再回退到 WorkBuddy 托管的 node**。
NODE="${NODE:-}"
if [ -z "$NODE" ] || [ ! -x "$NODE" ]; then
  NODE="$(resolve_node)"
fi

# ⑤ 无人值守自举：key 不在环境里就看一眼 env 文件（看门狗注入的是同名的 LOCAL_API_KEY）
#
# 只认 `KEY=VALUE`，逐行白名单校验变量名后 export；**不 source**（不执行文件里的任何东西）。
# ⚠️ 不用 `${!var}` 间接展开 —— 这个仓库的 shell 是受限 shim，间接展开会 `Bad substitution`；
#    改成 `printenv` 探一次"是否已存在"。
load_env_file() {
  local f="$1" line k v
  [ -f "$f" ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in ''|\#*) continue ;; esac
    case "$line" in *=*) ;; *) continue ;; esac
    k="${line%%=*}"; v="${line#*=}"
    case "$k" in [A-Za-z_]*) ;; *) continue ;; esac
    case "$k" in *[!A-Za-z0-9_]*) continue ;; esac
    v="${v%\"}"; v="${v#\"}"; v="${v%\'}"; v="${v#\'}"
    if [ -z "$(printenv "$k" 2>/dev/null || true)" ]; then
      export "$k=$v"
    fi
  done < "$f"
}
[ -z "${LOCAL_API_KEY:-}" ] && load_env_file "${HOME}/.dsh/florr-autoplay.env"

GAME=""
STEPS=100000
MINUTES=60
MODEL=""
PROVIDER=""
API="${LOCAL_API_BASE:-}"
KEY="${LOCAL_API_KEY:-}"
INTERVAL=1200
LOADING_WAIT=""
LOADING_RESTART_AFTER=""
LOADING_FIRST_RELOAD=""
RELOAD_BACKOFF=""
RELOAD_BACKOFF_MAX=""
RELOAD_WAIT_TICK=""
# 花瓣栏阈值：这个数**只能有一个主人：daemon.mjs**（历史上写在三处，改的时候必然只改一处）。
# 这里只留"继承"，不留数字 —— `:-` 后面留空 = 没设就走代码默认，设了就用你设的。
HUD_BAR_MIN="${HUD_BAR_MIN:-}"
LOADING_OVERRIDE_CAP=""
LOADING_POLL_MS=""
TALENTS="on"
TALENT_EVERY=""
LOADOUT="off"
LOADOUT_EVERY=""
PETAL_STATS="off"
# 🔴 背包统计（bag inventory）—— 只读扫背包里每一格的名字 / 数量 / 稀有度，落
#    <game>/bag-inventory.json，面板「背包卡牌统计」那块就吃 bag_inventory 事件。
#    ⚠️ 它是**评测 / 读数体系，不是挂机动作**，跟经验等级一样属于"一直在看"的那一类：
#       用户 2026-10-04 定调「独立于 rsi 的评测体系，跟经验等级一样」⇒ **默认常开**，
#       不跟 --ui-probe / planner 这些 RSI 探索开关一起被摘掉。
#    🔴 历史断链：daemon.mjs 判的是 `cfg.bagInventory === true`（严格等 true，undefined 也
#       等于关），而这条 cfg 曾经**根本不存在**（daemon.sh 里搜不到 --bag-inventory），
#       daemon.mjs 的扫描分支一次都没进过 —— 面板上的背包区块永远是空状态文案。
#       所以这里默认 on，且走「= off 才 false」的写法，保证没人传参时也是开着的。
BAG_INVENTORY="on"
# ⚠️ 变量名必须与 case 分支（--bag-every）+ cfg 里的 ${BAG_EVERY} **完全同名**。
#    2026-10-04 这里一度写成 BAG_EVERY_MS（多一个下划线）：有 600000 兜底没炸，
#    但"默认值只写一处"这条纪律当场就破了 —— 改默认值的人只会改看见的那个名字。
#    ⚠️ 而且**不能给 0 兜底**，见下面 cfg 里 bagInventoryEveryMs 的注释（?? 对 0 不回落）。
BAG_EVERY=""        # 不给 = cfg 走 600000（10 分钟一次）；给了就用你给的毫秒数
REFLECT="on"
AFK="on"
HUD="on"
HUD_MS=""
# 作战计划层（planner.mjs）：决策层每约 3 分钟问一次 122B 定「去哪 / 打谁 / 收什么」。
# 🔴 必须在这里兜底成空串：cfg 段用的是 $[ ... = off ] 这种**未加引号的**三元写法，
#    不传 --planner 时 $PLANNER 未定义，set -u 下整条 heredoc 直接失败 →
#    生成的临时脚本是坏的 → ego-browser nodejs 只吐一条 await SyntaxError → daemon 永远起不来
#    （看门狗看到没日志就一直「拉回—失败—再拉回」，现象极像"换码不生效"）。
#    PLAN_EVERY / PLAN_TIMEOUT_MS 用的是 ${X:-0}，自带兜底，不需要这一层。
PLANNER=""
# UI 随机探索探针（uiprobe.mjs）：每 20s 在局内随机按一个功能键 / 点一个图标，
# 用动作前后的截图差判定"这个输入到底有没有反馈"，顺带产出识别模型的配对训练样本。
# 关掉 = 完全不进那段代码（探针走旁路队列，坏了也不影响主循环）。
UI_PROBE=""
# 区域分类（模型先把 UI 分块，像素只在块内做细活）。⚠️ 这里是**单轮**默认；
# 无人值守挂机由 autopilot.sh 拼参数，那边顶部那组赋值才是真正生效的默认值。
REGION_CLASSIFY="on"
REGION_VOTES=""
REGION_RETRY=""
REGION_MAX=""
# 🔴 2026-09-26（玩家定调「降低使用频率、提高模型大小」）：这一层单独用强模型 + 低频。
#    默认值必须与 skills/ego-game-daemon/scripts/daemon.sh 一致（publish-dsh.sh 会核对开关）。
#    实测：3b 给 deck 的框 0/4 命中且方差极大；122B 4/4 覆盖真值、14~18s。
REGION_PROVIDER="local-region"
REGION_TIMEOUT=""
FORCE=false
GUIDES=""

while [ $# -gt 0 ]; do
  case "$1" in
    --force) FORCE=true; shift ;;
    --steps) STEPS="$2"; shift 2 ;;
    --minutes) MINUTES="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    --provider) PROVIDER="$2"; shift 2 ;;
    --api) API="$2"; shift 2 ;;
    --interval) INTERVAL="$2"; shift 2 ;;
    --loading-wait) LOADING_WAIT="$2"; shift 2 ;;
    --loading-restart-after) LOADING_RESTART_AFTER="$2"; shift 2 ;;
    --loading-first-reload) LOADING_FIRST_RELOAD="$2"; shift 2 ;;
    --reload-backoff) RELOAD_BACKOFF="$2"; shift 2 ;;
    --reload-backoff-max) RELOAD_BACKOFF_MAX="$2"; shift 2 ;;
    --reload-wait-tick) RELOAD_WAIT_TICK="$2"; shift 2 ;;
    --talents) TALENTS="$2"; shift 2 ;;
    --talent-every) TALENT_EVERY="$2"; shift 2 ;;
    --talent-idle) TALENT_IDLE="$2"; shift 2 ;;
    --talent-busy) TALENT_BUSY="$2"; shift 2 ;;
    --talent-busy-cap) TALENT_BUSY_CAP="$2"; shift 2 ;;
    --loadout) LOADOUT="$2"; shift 2 ;;
    --loadout-every) LOADOUT_EVERY="$2"; shift 2 ;;
    --petal-stats) PETAL_STATS="$2"; shift 2 ;;
    # 背包统计（评测 / 读数体系，默认 on，见顶部 BAG_INVENTORY 的注释）。
    # 🔴 这个开关**曾经根本不存在于本文件** —— daemon.mjs 认 cfg.bagInventory、面板也有
    #    「背包卡牌统计」区块，唯独这里漏了透传，整条链是断的。别再让它断第二次。
    --bag-inventory) BAG_INVENTORY="$2"; shift 2 ;;
    --bag-every) BAG_EVERY="$2"; shift 2 ;;
    --reflect) REFLECT="$2"; shift 2 ;;
    --afk) AFK="$2"; shift 2 ;;
    --hud) HUD="$2"; shift 2 ;;
    --hud-ms) HUD_MS="$2"; shift 2 ;;
    --ui-probe) UI_PROBE="$2"; shift 2 ;;
    # 放行哪些输入档（obs / stance / ui / move）。不给 = obs,stance,field（见 uiprobe.mjs）。
    --ui-probe-keys) UI_PROBE_KEYS="$2"; shift 2 ;;
    --region-classify) REGION_CLASSIFY="$2"; shift 2 ;;
    --region-votes) REGION_VOTES="$2"; shift 2 ;;
    --region-retry) REGION_RETRY="$2"; shift 2 ;;
    --region-max) REGION_MAX="$2"; shift 2 ;;
    --region-provider) REGION_PROVIDER="$2"; shift 2 ;;
    --region-timeout) REGION_TIMEOUT="$2"; shift 2 ;;
    # 作战计划层（决策层每约 3 分钟问一次 122B 定「去哪 / 打谁 / 收什么」，见 planner.mjs）。
    # 写在这里而不是只留环境变量：看门狗那层要能按路开关它（RSI 探索路想让模型多插手）。
    --planner) PLANNER="$2"; shift 2 ;;
    --plan-every) PLAN_EVERY="$2"; shift 2 ;;
    --guides) GUIDES=on; shift ;;
    -h|--help)
      echo "usage: daemon.sh <game> [--minutes M] [--steps N] [--model M] [--provider P] [--api URL]"
      echo "                  [--interval MS] [--loading-wait MS] [--loading-restart-after N]"
      echo "                  [--talents on|off] [--loadout on|off] [--petal-stats on|off]"
      echo "                  [--reflect on|off] [--afk on|off] [--hud on|off] [--guides] [--force]"
      echo "                  [--planner on|off] [--plan-every MS] [--plan-timeout MS]"
      echo "                  [--bag-inventory on|off] [--bag-every MS]（背包统计，默认 on）"
      echo ""
      echo "  环境变量：EGO_RUNS_DIR / EGO_CHROME_PROFILE / EGO_STATE_PATH（按路隔离用）"
      echo "                  RL_EPS（Bandit 探索率，0=默认 0.15）/ RL_MIN_N（默认 5）/ RL_LR（默认 0.2）"
      exit 0 ;;
    *) GAME="$1"; shift ;;
  esac
done

[ -z "$GAME" ] && { echo "usage: daemon.sh <game> [--minutes M] [--model M]" >&2; exit 2; }
[ -z "$KEY" ] && {
  echo "LOCAL_API_KEY 未设置 —— 后台决策需要本地 VLM 网关的 key" >&2
  echo "  临时：export LOCAL_API_KEY=...；无人值守：写进 ${HOME}/.dsh/florr-autoplay.env" >&2
  exit 2
}

# 防重复启动：同一时间只允许一个 daemon（两个会抢同一个浏览器页面/同一个 profile）。
if [ "$FORCE" != true ] && [ -f "$RUNS/daemon.log.path" ]; then
  PREV_LOG="$(cat "$RUNS/daemon.log.path" 2>/dev/null || echo "")"
  if [ -n "$PREV_LOG" ] && [ -f "$PREV_LOG" ]; then
    AGE=$(( $(date +%s) - $(stat -f %m "$PREV_LOG" 2>/dev/null || echo 0) ))
    if [ "$AGE" -lt 90 ]; then
      echo "⚠️  已有后台自动游玩在运行（${AGE}s 前还在写日志）：" >&2
      echo "     $PREV_LOG" >&2
      echo "    同时跑两个会互相抢页面。先停掉：$(dirname "$0")/stop-daemon.sh" >&2
      echo "    确认要并存（一般没必要）再加 --force。" >&2
      exit 2
    fi
  fi
fi

q() { printf '"%s"' "$(printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g')"; }

# 浏览器前置检查： ego lite 没起 / CLI 不在，都会在**几十秒后**才以"core 里 taskSpace
# 未定义"的形式炸出来，排障时完全看不出是环境没装。所以就在这一行先挡住（幂等，可重跑）。
"$SKILLS_ROOT/ego-browser-core/scripts/ego-up.sh" || exit 1

if [ "$GUIDES" = on ]; then
  echo "[daemon] 联网查攻略中…"
  "$NODE" "$SKILLS_ROOT/ego-game-daemon/scripts/guides.mjs" "$GAME" || echo "[daemon] 攻略刷新失败（不影响主循环）"
fi

# 前置检查和攻略刷新也占用总时长。自动续轮不能抹掉等待期间用户写入的 STOP。
if [ -n "${EGO_AUTOPILOT_DEADLINE:-}" ]; then
  if [ "$(date +%s)" -ge "$EGO_AUTOPILOT_DEADLINE" ] || [ -f "$RUNS/STOP" ]; then exit 0; fi
else
  rm -f "$RUNS/STOP"
fi

# 只预建**目录型**的那个：EGO_STATE_PATH 是文件，让 core.mjs 的 writeJson 自己 mkdir dirname
# （提前 mkdir -p 会造出一个名叫 ego-state.json 的目录，把文件再也写不进去）。
mkdir -p "$RUNS" "$EGO_CHROME_PROFILE"
TMP="$(mktemp "${TMPDIR:-/tmp}/ego-daemon.XXXXXX")"
chmod 600 "$TMP"   # 里面含 API key，仅本人可读

if [ -n "$API" ]; then
  PROVIDER_JSON="{ api: $(q "$API"), key: $(q "$KEY"), model: $(q "${MODEL:-qwen2.5vl:3b}") }"
else
  PROVIDER_JSON="await (await import(\"${SKILLS_ROOT}/ego-vlm-decide/scripts/decide.mjs\")).resolveProvider($(q "${PROVIDER:-}") || undefined)"
  [ -n "$MODEL" ] && PROVIDER_JSON="{ ...($PROVIDER_JSON), model: $(q "$MODEL") }"
fi

# 两份分开：$LOG 人类可读轨迹（daemon.mjs 自己 appendFile 逐行写 → 实时可 tail），
#           $RAW 原始 stdout/stderr，兜住运行时的报错。
LOG="$RUNS/daemon-$(date +%s).log"
RAW="$LOG.raw"

# ⚠️ 这个 heredoc 里**只能写 `//` 注释** —— 用 shell 的 `#` 不会被展开，会原样落进 .mjs，
#    而 JS 里 `#` 不是注释 → 线上直接 SyntaxError 起不来（2026-09-24 真实事故）。
cat > "$TMP" <<EOF
// 🔴 2026-10-02：必须在这里把 EGO_RUNS_DIR 补回来（本行上面那次 export 对 node 无效）。
//    ego-browser nodejs 起的进程会把环境清空：实测探针（/tmp/envprobe.mjs，走完全相同的
//    ego-browser nodejs 入口）打出来 EGO_RUNS_DIR=<UNSET>、EGO_STATE_PATH=<UNSET>、
//    RL_EPS=<UNSET> —— 上面 44 行那个 export EGO_RUNS_DIR=RUNS 在这个 child 里根本看不见。
//    🔴 本段在非 quoted heredoc（上面那句 cat > TMP <<EOF）里，所以 shell 会展开正文里的
//       美元符号和反引号：本注释一旦出现成对的反引号，就会在 .mjs 里配成 JS 模板字符串，
//       把后面几行代码整段吞进去 ⇒ 线上直接 SyntaxError 起不来。2026-10-02 就栽在这一行上
//       （原来写的是「core.mjs 第 29 行 process.env.EGO_RUNS_DIR || 反引号 + HOME + 反引号」，
//       展开后成对反引号把 if 那行和 runDaemon 那行全吞了，报 SyntaxError:
//       Unexpected identifier 'ACC_PRODUCT_CONFIG_PATH' —— 这个标识符其实来自 ego lite
//       自己注入的 preamble，从头到尾没人改过本文件）。
//       ⇒ 结论：这个 heredoc 里的注释不许出现反引号，也不许写"美元符号+花括号"这种写法：
//       本文件开了 set -u，注释里出现没定义的 XXX 会被 shell 当成未定义变量直接展开失败
//       （报错 XXX: unbound variable），把写 TMP 那一行打挂、TMP 落成一个空文件，
//       喂给 ego-browser 的就是空脚本 —— daemon 起不来、日志里只有一个 REPL 横幅。
//       写这类提醒一律用中文，别拿占位符去占位。
//    后果（没补这行时）：core.mjs 取不到环境变量只能走 default ⇒ node 侧产物（rl.json Q 表 /
//    stats.json / ui-cache.json / 截图）落到默认目录，而 shell 侧日志落在 RSI 目录：
//    一条挂机路被切成两半，两路互相覆写同一份 Q 表/截图（就是 #28 那类"两套读数交替污染"）。
//    在 import core 之前把变量写回 process.env 即可对齐。
//    ⚠️ 这一行必须写在 await import(...) **之前** —— core.RUNS_DIR 是模块加载时求值的常量。
// 🔴🔴 2026-10-03 修正（上一版这里用的是「值不存在时才赋值」的写法，
//    那版是**无效的**，它把隔离留了个后门）：探针实测（/tmp/envprobe2.mjs，走完全相同的
//    ego-browser nodejs 入口，外带 EGO_RUNS_DIR=…/florr-runs）打到脚本里的是
//      PROBE EGO_RUNS_DIR=…/florr-runs-rsi
//      PROBE EGO_STATE_PATH=…/florr-runs-rsi/ego-state.json
//      PROBE EGO_CHROME_PROFILE=…/florr-runs-rsi/chrome-profile
//    ⇒ **ego-browser nodejs 入口会把它自己记住的那一路的环境变量强写进来**，调用方传的
//      会被整个盖掉。于是那个「值不存在才赋值」的判空写法**永远不触发**（值"存在"，但
//      是**对手路**的值）⇒ node 侧产物（截图 / stats.json / rl.json / petal-names.json）
//      全落到对手路目录，而 shell 侧日志落在本路 —— 一条挂机路被切成两半。
//      现象：10-02 17:09 起基线路就变成"只有日志、没有任何产物"的空转半条路，
//      而两路 daemon 还在同一个浏览器空间里互相抢鼠标。
//    改法：**不要读环境变量，直接用 shell 字面量**（下面三行是 heredoc 里的字面量展开，
//    走的是 shell 的 RUNS 变量，不是 process.env），从根上绕开这一层强写。
//    之所以敢无条件赋值：这里的 RUNS 就是本文件第 39 行 resolve_runs() 解析出来的本路目录，
//    调用方想指定路也是走同一个变量，所以无条件赋值 == 「以调用方为准」，不会抢调用方的权。
//    ⚠️ 同样不许出现成对反引号（见上面那段），这里用 q() 生成 JS 字符串字面量。
process.env.EGO_RUNS_DIR = $(q "$RUNS");
process.env.EGO_STATE_PATH = $(q "$EGO_STATE_PATH");
process.env.EGO_CHROME_PROFILE = $(q "$EGO_CHROME_PROFILE");
const { runDaemon } = await import("${SKILLS_ROOT}/ego-game-daemon/scripts/daemon.mjs");
const provider = $PROVIDER_JSON;
provider.key = $(q "$KEY");   // key 只走内存，不落盘
console.log(JSON.stringify(await runDaemon({
  game: $(q "$GAME"),
  provider,
  steps: ${STEPS},
  maxMs: ${MINUTES} * 60 * 1000,
  deadlineMs: Number($(q "${EGO_AUTOPILOT_DEADLINE:-}")) * 1000 || undefined,
  intervalMs: ${INTERVAL},
  loadingWaitMs: ${LOADING_WAIT:-0},
  loadingRestartAfter: ${LOADING_RESTART_AFTER:-0},
  // 整页重载的限流闸门（见 daemon.mjs / reload-gate.mjs）。全部 0 = 用代码默认：
  // 首次耐心 12×45s≈9 分钟；之后 5→10→20→40→60 分钟退避封顶；被拦下时每 3 分钟回来看一眼。
  loadingFirstReloadMs: ${LOADING_FIRST_RELOAD:-0},
  reloadBackoffMs: ${RELOAD_BACKOFF:-0},
  reloadBackoffMaxMs: ${RELOAD_BACKOFF_MAX:-0},
  reloadWaitTickMs: ${RELOAD_WAIT_TICK:-0},
  // 主线程探活超时（ms）。0/缺省 = 用 daemon.mjs 的默认 3000。
  hungProbeMs: ${HUNG_PROBE_MS:-0},
  // 加载期"边等边看"。0/缺省 = 用 daemon.mjs 的默认。
  // ⚠️ 必须透传：shell 侧的 0 会把 daemon.mjs 的默认值整个盖掉。
  hudBarMin: ${HUD_BAR_MIN:-0},
  loadingOverrideCap: ${LOADING_OVERRIDE_CAP:-0},
  loadingPollMs: ${LOADING_POLL_MS:-0},
  talents: $([ "$TALENTS" = "off" ] && echo false || echo true),
  // ⚠️ 这三个默认值必须和 daemon.mjs 里的一致（60000 / 180000 / 30000），
  //    写死旧值会把代码里的新默认值整个盖掉。
  talentEveryMs: ${TALENT_EVERY:-60000},
  talentIdleMs: ${TALENT_IDLE:-180000},
  talentBusyMs: ${TALENT_BUSY:-30000},
  talentBusyCap: ${TALENT_BUSY_CAP:-3},
  // 🔴 2026-10-02：这两行的**方向曾经是反的**（写成了「= "on" 就 echo false」），与
  //    skills/ego-game-daemon/scripts/daemon.sh 相反 —— 于是 dsh 通道上「--loadout off」
  //    反而把 loadout **打开**（flags.loadout:true），「--petal-stats off」同理。
  //    实测日志 1790915298 跑出了 loadout:true / petalStats:true（历史每一轮的标准形状都是
  //    两者皆 false），publish-dsh.sh 只核对开关名、不校验方向，所以这个坑能一直活着。
  //    ⚠️ 下面这段注释所在位置在**未加引号的 heredoc** 里：正文里**不许出现反引号**
  //     （会被 shell 当命令替换执行，实测吐出三行 command not found），一律用「」代替。
  loadout: $([ "$LOADOUT" = "on" ] && echo true || echo false),
  loadoutEveryMs: ${LOADOUT_EVERY:-240000},
  petalStats: $([ "$PETAL_STATS" = "on" ] && echo true || echo false),
  petalStatsEveryMs: 600000,
  // 🔴 背包统计（bag inventory）：默认**常开**，属于评测 / 读数体系（跟经验等级一类），
  //    不挂在任何 RSI 探索开关上。daemon.mjs 判 cfg.bagInventory === true（严格），
  //    所以必须落到 true；这一行就是那条曾经整条缺失的链。
  bagInventory: $([ "$BAG_INVENTORY" = "off" ] && echo false || echo true),
  // 🔴 多久扫一次背包（ms）。**必须给 600000 兜底，不能给 0** —— 这里踩过一次（2026-10-04）：
  //    我一开始照抄旁边 regionRetryMs 的写法写成「美元 BAG_EVERY 冒号减 0」，结果 cfg.bagInventoryEveryMs
  //    = 0；而 daemon.mjs:611 判的是 cfg.bagInventoryEveryMs 双问号 600000，**双问号对 0 不回落**
  //    （只有 undefined/null 才回落），于是 0 把 10 分钟默认整个盖掉 ⇒ 每一次 cadence 判定都是
  //    「还没到重扫节奏（每 0 分钟一次）」⇒ 整轮只成功扫 1 次、数据停在起轮那一次（agoSec 上千秒）。
  //    对照 regionRetryMs 为什么敢写 0：daemon.mjs:1253 判的是「Number 括号 括号 大于 0 问号冒号 默认」，
  //    显式判了正数，0 才回落 —— 两种写法**不能互抄**，看 daemon.mjs 是用双问号还是 >0 很重要。
  //    🔴🔴 2026-10-04 二次踩坑（同一个 heredoc 里的老规矩又破了一次）：上面这几行的初版注释里
  //    写了**成对的反引号**（照抄 JS 代码时带过去了），而这个 heredoc 是未加引号的 —— 反引号被
  //    shell 当场当命令替换执行，吐出三行 command not found + 一条 command substitution syntax
  //    error，写 TMP 那一行直接被打挂 ⇒ 喂给 node 的是坏脚本。修法就是别写反引号，一律用「」。
  bagInventoryEveryMs: ${BAG_EVERY:-600000},
  reflect: $([ "$REFLECT" = "off" ] && echo false || echo true),
  afk: $([ "$AFK" = "off" ] && echo false || echo true),
  hud: $([ "$HUD" = "off" ] && echo false || echo true),
  hudEveryMs: ${HUD_MS:-4000},
  // 作战计划层开关（planner.mjs）：决策层每约 3 分钟问一次 122B，定「去哪 / 打谁 / 收什么」，
  // 然后每一步都把计划块注入操控提示词。默认 on —— 现状本来就是开的（没透传时 cfg.planner
  // 是 undefined，daemon.mjs 判的是「不等于 false」，等于常开）。补这一行不是为了改行为，
  // 是为了**能关**：RSI 那路想让 3B 少被计划框住，得能按路把它摘掉。
  // ⚠️ 写死 true 会永久盖掉这个开关，所以必须走「等号判断 + echo true/false」这一层写法。
  //    🔴 本 heredoc 未加引号：注释里**不许**出现成对的美元加括号，也不许写字面美元花括号
  //    （会被当场展开或命令替换，实测 daemon 起不来而看门狗把报错吞掉）。一律用「」+ 变量名。
  planner: $([ "$PLANNER" = "off" ] && echo false || echo true),
  // 多久重规划一次（ms）。0/没给 = planner.mjs 的 DEFAULT_PLAN_EVERY_MS（180000）。
  // ⚠️ 语义是「给了才用、否则回落默认值」，不是「取空值兜底」—— 这里的 0 意思是"别指定"，
  //    不是"每步都问一次"（那个坑在区域分类那边已经踩过一次）。
  planEveryMs: ${PLAN_EVERY:-0},
  // 问一次计划的最长等待（ms）。0/没给 = 退回地域分类的 timeout，再退回 90000。
  planTimeoutMs: ${PLAN_TIMEOUT_MS:-0},
  // 旁路任务队列（认名/区域命名与决策并行，见 sidetasks.mjs）。0/缺省 = 用 daemon.mjs 的默认。
  // ⚠️ sideLimit 不是"越大越好"：池里有视觉能力的目前只有 qwen2.5vl:3b（maxConcurrency=2）。
  sideLimit: ${SIDE_LIMIT:-0},
  sideBudgetMs: ${SIDE_BUDGET_MS:-0},
  sideTotalMs: ${SIDE_TOTAL_MS:-0},
  // ---- 区域分类（模型先把 UI 分块，像素只在块内做细活）----
  // ⚠️ 新增 cfg 项必须在这里透传，否则永远是 undefined。0 表示"用 daemon.mjs 的默认"
  //    （daemon.mjs 里那几处是「> 0 ? … : 默认」，别改成「??」，否则 0 会变成"每帧都问"）。
  //    🔴 本文件是**未加引号的 heredoc**：正文里的反引号会被 shell 当命令替换执行 → 注释
  //       被吃掉 + stderr 吐 "?: command not found"。这里的注释一律用「」不用反引号。
  regionClassify: $(q "${REGION_CLASSIFY:-on}"),
  regionVotes: ${REGION_VOTES:-0},
  regionRetryMs: ${REGION_RETRY:-0},
  regionMaxAttempts: ${REGION_MAX:-0},
  regionProvider: $(q "${REGION_PROVIDER:-local-region}"),
  regionTimeout: ${REGION_TIMEOUT:-0},
  // ---- 探索旋钮：Bandit 的 ε-greedy（RL 层在 farm↔explore 间择优）----
  // 0/没给 = 用 daemon.mjs 的默认（rlEps 0.15 / rlMinN 5 / rlLr 0.2）。
  // 想让某一路**更敢试**就把 RL_EPS 调大（0.5 上下 = 一半决策去试非最优打法），
  // 同时把 RL_MIN_N 压到 1，否则样本不够时 Bandit 根本不偏置（enough=false 直接沉默）。
  // ⚠️ 这两项就是"基线 vs RSI"两路有意拉开的那点差异 —— 对照才读得出信息量。
  rlEps: ${RL_EPS:-0},
  rlMinN: ${RL_MIN_N:-0},
  rlLr: ${RL_LR:-0},
  // 浏览器空间后缀：多挂机路（基线 / RSI 探索路）并存时各自一个空间 ——
  // taskSpace(名字) 按名字幂等，两条路都算出「task: florr.io」会抢同一张页面。不给 = 空。
  spaceSuffix: $(q "${EGO_SPACE_SUFFIX:-}"),
  spaceAllow: $(q "${EGO_SPACE_ALLOW:-}"),
  // UI 随机探索探针（随机按键 / 点图标看反馈）。0/空 = 关；给 1/on/true 才开。
  // 这里**不能**照抄探索旋钮那套「> 0 ? … : 默认」：探针默认就是关，
  // 而 shell 未给的项一律写成 0，uiProbeOn 收到 0 必须判为关（见 uiprobe.mjs 的注释）。
  uiProbe: $(q "${UI_PROBE:-off}"),
  // 放行哪些**输入档**（uiprobe.mjs 的 KEY_TABLE：obs / stance / ui / move，默认 obs,stance,field）。
  // 🔴 本 heredoc 是**非 quoted**（上面 cat > TMP <<EOF），正文里的成对反引号会被 shell 当
  //    命令替换执行、美元+花括号会被展开、井号注释原样落进 .mjs —— 所以这里只能用中文引号，
  //    一个反引号都不许出现、注释里不许写「美元+花括号」（2026-10-03 实测：
  //    注释里写了一对反引号 + 一处美元花括号，daemon.sh 当场报
  //    0: command not found / uiProbeOn("0") syntax error / XXX: unbound variable，
  //    daemon 一直起不来，而看门狗把报错吞了根本看不出来）。
  uiProbeKeys: $(q "${UI_PROBE_KEYS:-obs,stance,field}"),
  uiProbeEveryMs: ${UI_PROBE_EVERY_MS:-0},
  stopFile: $(q "$RUNS/STOP"),
  logFile: $(q "$LOG"),
}), null, 2));
EOF

# 脱离当前进程组起后台任务（nohup 挡不住"按进程组回收"，实测挂机只跑 49 秒就被外层清掉）。
spawn_detached() {
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$1" <<'PY'
import subprocess, sys
p = subprocess.Popen(["bash", "-c", sys.argv[1]], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
print(p.pid)
PY
  else
    nohup bash -c "$1" >/dev/null 2>&1 &
    echo $!
  fi
}

# ① 关键一行：把脚本**喂给 ego lite 的内嵌 node**（WorkBuddy 侧那句一模一样）。
#    浏览器不是"被我们拉起来的"，它就跑在 ego lite 进程里 —— 所以登录态、COOKIE、
#    localStorage（含界面语言 florrio_lang）全都是现成的，Cloudflare 也不会再拦一道。
PID="$(spawn_detached "'$CLI' nodejs < '$TMP' > '$RAW' 2>&1; rm -f '$TMP'")"
PID="$(printf '%s' "$PID" | tr -dc '0-9')"

echo "$PID" > "$RUNS/daemon.pid"
echo "$LOG" > "$RUNS/daemon.log.path"

echo "已启动后台自动游玩（dsh 原生 / ego lite）"
echo "  game    = $GAME"
echo "  cli     = ${CLI:-${HOME}/.local/bin/ego-browser}   上限 ${MINUTES} 分钟 / ${STEPS} 步"
echo "  lane    = $(resolve_lane)"
echo "  browser = ego lite（profile ${EGO_CHROME_PROFILE:-缺省}）"
echo "  model   = ${MODEL:-<providers.json 默认>}   上限 ${MINUTES} 分钟 / ${STEPS} 步"
echo "  talents = ${TALENTS}   loadout = ${LOADOUT}   petal-stats = ${PETAL_STATS}"
echo "  bag-inventory = ${BAG_INVENTORY}（每 ${BAG_EVERY:-600000}ms）"
echo "  afk     = ${AFK}   hud = ${HUD}（每 ${HUD_MS:-4000}ms）"
echo "  runs    = $RUNS"
echo "  state   = $EGO_STATE_PATH"
echo "  space   = task: ${GAME}${EGO_SPACE_SUFFIX}"
echo "  pid     = $PID"
echo "  log     = $LOG        (实时可 tail -f)"
echo "  raw     = $RAW"
echo "  优雅停止 = $(dirname "$0")/stop-daemon.sh"
