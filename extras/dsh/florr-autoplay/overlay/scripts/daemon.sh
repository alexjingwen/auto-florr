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
#   ③ 运行目录走 EGO_RUNS_DIR，缺省仍沿用 ~/.workbuddy/ego-game-runs（与看门狗同一套规则）。
#   ④ 智能模块从 `vendor/` 取（发布产物），不是从 ~/.workbuddy/skills 取。
#   ⑤ KEY 缺失时先看 ~/.dsh/florr-autoplay.env，方便无人值守自举。
# ────────────────────────────────────────────────────────────────────────────
set -uo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_ROOT="$(cd "$SELF_DIR/.." && pwd)"
SKILLS_ROOT="$SKILL_ROOT/vendor"          # ①④ 发布出来的能力层（源码唯一在仓库 skills/）
CLI="${EGO_BROWSER_CLI:-${HOME}/.local/bin/ego-browser}"   # ego lite 的 CLI（nodejs 通道的入口）

# ③ 运行目录：显式 → WorkBuddy 侧已存在 → dsh 自留地。与 dsh-florr-watchdog 的
#    resolveRunsDir 规则**必须一致**，否则看门狗会盯着一个没有人写的目录，
#    每 10 分钟误判"挂机死了"再拉起一个。
pick_runs() {
  if [ -n "${EGO_RUNS_DIR:-}" ]; then echo "$EGO_RUNS_DIR"; return; fi
  if [ -d "${HOME}/.workbuddy/ego-game-runs" ]; then echo "${HOME}/.workbuddy/ego-game-runs"; return; fi
  echo "${HOME}/.dsh/florr-runs"
}
RUNS="$(pick_runs)"

# ② 先 PATH，再 dsh 自己的 node，最后才退回 WorkBuddy 托管的那份。
NODE="${NODE:-}"
if [ -z "$NODE" ] || [ ! -x "$NODE" ]; then
  for c in "$(command -v node || true)" /opt/homebrew/bin/node \
           "$(ls -d "${HOME}"/.dsh/profiles/*/node_modules/.bin/node 2>/dev/null | head -1)"; do
    [ -n "$c" ] && [ -x "$c" ] && { NODE="$c"; break; }
  done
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
BAG_INVENTORY="on"
REFLECT="on"
AFK="on"
HUD="on"
HUD_MS=""
# 等级数字用专用识别器读（屏幕上的那个数字 = 真值），模型读数降级成兜底。off = 退回旧行为。
LEVEL_OCR="on"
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
# 作战计划（决策层 122B 低频定"去哪/打谁/捡谁"，操控层每步注入）。off = 关掉整层（退回无计划）。
# 默认值必须与 skills/ego-game-daemon/scripts/daemon.sh 一致（publish-dsh.sh 会核对开关）。
PLANNER="on"
PLAN_EVERY=""
PLAN_TIMEOUT=""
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
    --bag-inventory) BAG_INVENTORY="$2"; shift 2 ;;
    --reflect) REFLECT="$2"; shift 2 ;;
    --afk) AFK="$2"; shift 2 ;;
    --hud) HUD="$2"; shift 2 ;;
    --hud-ms) HUD_MS="$2"; shift 2 ;;
    --level-ocr) LEVEL_OCR="$2"; shift 2 ;;
    --region-classify) REGION_CLASSIFY="$2"; shift 2 ;;
    --region-votes) REGION_VOTES="$2"; shift 2 ;;
    --region-retry) REGION_RETRY="$2"; shift 2 ;;
    --region-max) REGION_MAX="$2"; shift 2 ;;
    --region-provider) REGION_PROVIDER="$2"; shift 2 ;;
    --region-timeout) REGION_TIMEOUT="$2"; shift 2 ;;
    --planner) PLANNER="$2"; shift 2 ;;
    --plan-every) PLAN_EVERY="$2"; shift 2 ;;
    --plan-timeout) PLAN_TIMEOUT="$2"; shift 2 ;;
    --guides) GUIDES=on; shift ;;
    -h|--help)
      echo "usage: daemon.sh <game> [--minutes M] [--steps N] [--model M] [--provider P] [--api URL]"
      echo "                  [--interval MS] [--loading-wait MS] [--loading-restart-after N]"
      echo "                  [--talents on|off] [--loadout on|off] [--petal-stats on|off] [--bag-inventory on|off]"
      echo "                  [--reflect on|off] [--afk on|off] [--hud on|off] [--level-ocr on|off] [--guides] [--force]"
      echo ""
      echo "  环境变量：EGO_RUNS_DIR / EGO_CHROME_PROFILE（透传给 ego lite 的 profile）"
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

if [ -n "${EGO_AUTOPILOT_DEADLINE:-}" ]; then
  if [ "$(date +%s)" -ge "$EGO_AUTOPILOT_DEADLINE" ] || [ -f "$RUNS/STOP" ]; then exit 0; fi
else
  rm -f "$RUNS/STOP"
fi

mkdir -p "$RUNS"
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
  loadout: $([ "$LOADOUT" = "on" ] && echo false || echo true),
  loadoutEveryMs: ${LOADOUT_EVERY:-240000},
  petalStats: $([ "$PETAL_STATS" = "on" ] && echo false || echo true),
  petalStatsEveryMs: 600000,
  // ⚠️ 默认开：背包统计是**只读**操作（只开背包整屏读一遍清单，不点开详情、不拖拽），
  //    玩家 2026-09-29 明确要求"统计背包内所有卡牌的数量和稀有度"。显式 --bag-inventory off 才关。
  //    本文件是未加引号 heredoc，注释禁反引号。
  bagInventory: $([ "$BAG_INVENTORY" = "off" ] && echo false || echo true),
  bagInventoryEveryMs: 600000,
  // 清单可滚动，一屏只是切片 —— 默认回到顶后逐屏翻到底再报数（详见 petalstats.scanBagInventory）。
  // 翻屏用**滚轮**（不按键），最坏情况是"没反应"，不会误拖到花瓣而改坏卡组。
  // ⚠️ 取默认值必须用带冒号减号的写法（BAG_SCROLL 后跟 :-on），不能裸引用它：
  //    本脚本开头是 set -u，裸引用未定义变量会让**整条命令替换中止**、这一行只剩
  //    "bagScroll: ," —— 生成的 cfg 立刻成非法 JS，daemon 起不来（日志只有一行 SyntaxError）。
  //    同理：本文件是未加引号 heredoc，**注释里也不能出现任何裸变量引用**。
  bagScroll: $([ "${BAG_SCROLL:-on}" = "off" ] && echo false || echo true),
  // 最多读几屏：翻屏期间 bot 停着，不能无限翻。
  bagMaxViews: ${BAG_MAX_VIEWS:-3},
  reflect: $([ "$REFLECT" = "off" ] && echo false || echo true),
  afk: $([ "$AFK" = "off" ] && echo false || echo true),
  hud: $([ "$HUD" = "off" ] && echo false || echo true),
  hudEveryMs: ${HUD_MS:-4000},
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
  // ---- 作战计划（决策层 → 操控层，见 planner.mjs）----
  // planner: 决策层低频（默认 3 分钟一次，换命/换打法会提前）定「目标地点 / 优先攻击 /
  //    优先收集」，操控层**每步**都注入（3B 会把几步没再提的目标忘掉）。
  //    这是一次阻塞调用（122B 一次 15~20s），与区域分类同款代价；off = 整层关掉。
  // planEveryMs / planTimeoutMs: 0 = 用 daemon.mjs 的默认（180000 / 90000）。
  planner: $([ "$PLANNER" = "off" ] && echo false || echo true),
  planEveryMs: ${PLAN_EVERY:-0},
  planTimeoutMs: ${PLAN_TIMEOUT:-0},
  // ---- 等级读数：用**专用识别器读屏幕上的数字**当真值（判据见 monitor.readLevel）----
  // 为什么要有这个开关：模型回报的 stats.level 有一个**系统性误读** —— florr 的等级是像素风
  // 字体，那个 8 在 3B 眼里就是 3（真值 28 被稳定答成 23，实测占全部等级回报的 43%），
  // 而记账里那道「只能 +1」的跳级护栏于是拦下了**正确值**（实测 230 次误杀）。
  // 传 off 退回旧行为（等级只信模型 + 跳级护栏），保留它是为了对照与排障。
  levelOcr: $(q "${LEVEL_OCR:-on}"),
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
echo "  browser = ego lite（profile ${EGO_CHROME_PROFILE:-缺省}）"
echo "  model   = ${MODEL:-<providers.json 默认>}   上限 ${MINUTES} 分钟 / ${STEPS} 步"
echo "  talents = ${TALENTS}   loadout = ${LOADOUT}   petal-stats = ${PETAL_STATS}"
echo "  afk     = ${AFK}   hud = ${HUD}（每 ${HUD_MS:-4000}ms）"
echo "  runs    = $RUNS"
echo "  pid     = $PID"
echo "  log     = $LOG        (实时可 tail -f)"
echo "  raw     = $RAW"
echo "  优雅停止 = $(dirname "$0")/stop-daemon.sh"
