#!/bin/bash
# florr 看门狗：autopilot / daemon 挂了就拉回，不靠 launchd。
#
# 为什么需要它：agent 环境连不上 launchd（launchctl bootstrap 一律 exit 5），
# 长驻只能靠"自己跑着的循环"。它覆盖的是**崩溃/被杀/卡死**这一类；
# 真正"重启机器后自动起"仍然要走 launchd（见 install-launchd.sh）。
#
# 🔴 2026-10-02：本文件从 ~/.workbuddy/skills/ego-game-daemon/scripts/ 迁到 dsh 通道。
#    原来那份有三个会静默踩坑的问题，这里全部改掉：
#      ① RUNS 写死 `$HOME/.ego-game/runs` —— 那个目录在迁移后是空的，看门狗只看它，
#         等于**全程看不见真正在跑的 ~/.dsh/florr-runs**，daemon 死了它永远不吭声；
#      ② LAUNCH 指向 skill 侧 florr-autopilot-launch.sh，一拉就把 WorkBuddy 那条链复活
#         （编译产物 vendor/、node 路径、runs 落点全都退回 .workbuddy）—— 正是要解掉的东西；
#      ③ 依赖同目录 killer.sh，而 dsh 通道从来没有过这个文件，清场那一步一直是空转。
#    现在统一走 locations.sh（daemon.sh 同一个解析口径）+ 直接拉 dsh 的 autopilot.sh。
#
# 🔴 判活口径（2026-10-03 第 3 次修订，这次是**加判据**不是换判据）：
#    v1「只看日志推进，别信 pid」—— 这条是 2026-09 的口径，2026-10-03 被现场推翻：
#      daemon 早就死了，它的 .log 却停在最后一帧、mtime 一直被刷新 ⇒ 看门狗一句"拉回"
#      都没打，挂机现场空着，而日志看着还在长。现在三条判据取并集（见主循环里的注释）：
#        ① 最新 .log 的 mtime 在 STALE 内     ② daemon-*.jsonl 事件流新鲜
#        ③ daemon.pid 里的 pid 还活着（铁证，加分用）
#    注意 pid 这一条**不能反着用**：沙箱里 pgrep / lsof 都抓不到 daemon 的载体进程，
#    pid 死了不代表 daemon 死了，只能是"活着"那一边的证据。
#
# 🔴 拉回之前先清场：spawn 出来的 daemon 是 <...>/ego-browser nodejs，
#    `pkill -f daemon\.mjs` 从来没匹配对过（代码在重定向输入里，不进 cmdline），
#    残留不清会和新 daemon 抢同一个浏览器页面（#28）。
#
# 🔴 别重复拉：日志已经在新推进 = 有人（自己/launchd）在管，直接睡。

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 跑目录与 node 的解析，跟 daemon.sh / autopilot.sh 走同一份定义。
if [ -f "$SELF_DIR/locations.sh" ]; then . "$SELF_DIR/locations.sh"; else
  resolve_runs() { echo "${EGO_RUNS_DIR:-${HOME}/.dsh/florr-runs}"; }
fi
RUNS="$(resolve_runs)"
mkdir -p "$RUNS" || exit 1
AUTOPILOT="$SELF_DIR/autopilot.sh"
STALE=300          # 日志超过这么多秒没新内容 = 认为挂了
LIMIT=43200        # 最多拉回这么多次（一个月量级），防止无限重启刷日志
# 🔴 2026-10-03 补：判活里 .jsonl 那条用的新鲜窗口，跟 autopilot.sh 的 LIVE_WINDOW 同一口径
#    （实测最大 decision 间隔 228.5s，取 240s；这里 STALE 是 300s，两条窗口谁宽都行，
#      jsonl 这条单独留一条更紧的线，免得只有 .log 在动时看门狗集体瞎眼）。
LIVE_WINDOW="${LIVE_WINDOW:-240}"
# 面板自愈的最小重试间隔（秒）。面板起不起得来看运气/端口占用，一分钟试一次就够，
# 免得每次 beat 都拉一个出来（面板拉起要几秒，且它死了没人看日志，刷起来很吵）。
PANEL_MIN_INTERVAL="${PANEL_MIN_INTERVAL:-600}"

if [ ! -f "$AUTOPILOT" ]; then
  echo "[watchdog] ✗ 找不到 dsh 通道的 autopilot.sh：$AUTOPILOT" >&2
  exit 2
fi

# ── dsh 插件遥测：把状态写回 ~/.dsh/dsh-florr-watchdog/ ─────────────────────
# 为什么补这一段（2026-10-07）：插件目录里那份 status.json 是**旧版看门狗**写的，
# 当前这份 dsh 通道的看门狗只往本路 watchdog.log 打日志、不再落 status.json ⇒
# 插件目录里的遥测一直是陈旧数据（lastCheckAt 停在 8 小时前），看插件状态会误判。
# 现在每轮巡检都写一次，字段与旧版口径一致，另加 lane / runs 便于双路区分。
STATUS_DIR="${HOME}/.dsh/dsh-florr-watchdog"
mkdir -p "$STATUS_DIR" 2>/dev/null
# 路名：florr-runs-rsi → rsi；florr-runs → base（两条路各写一份，互不覆盖）
LANE="$(basename "$RUNS")"
case "$LANE" in
  florr-runs-rsi) LANE="rsi" ;;
  florr-runs)     LANE="base" ;;
esac
CRED_SRC="env"
grep -q '^export LOCAL_API_KEY=' "$HOME/.zshrc" 2>/dev/null && CRED_SRC="zshrc(.zshrc)"
CHECKS=0
LAUNCHED_PID=0
LAST_LAUNCH_AT=""
_num() { local v; v="$(cat "$1" 2>/dev/null || echo "")"; case "$v" in ''|*[!0-9]*) echo 0 ;; *) echo "$v" ;; esac; }
write_status() {
  # $1=lastResult  $2=detail  $3=logAgeSec
  local ap dp pa pd body
  ap="$(_num "$RUNS/autopilot.pid")"; dp="$(_num "$RUNS/daemon.pid")"
  pa=0; pd=0
  [ "$ap" -gt 0 ] && kill -0 "$ap" 2>/dev/null && pa=1
  [ "$dp" -gt 0 ] && kill -0 "$dp" 2>/dev/null && pd=1
  body="$(printf '{"checks":%s,"lastCheckAt":"%s","lastResult":"%s","detail":"%s","logAgeSec":%s,"lane":"%s","runs":"%s","autopilotPid":%s,"daemonPid":%s,"launchedPid":%s,"script":"%s","credentialSource":"%s","lastLaunchAt":"%s","procs":{"autopilot":%s,"daemon":%s}}' \
    "$CHECKS" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$2" "$3" \
    "$LANE" "$RUNS" "$ap" "$dp" "${LAUNCHED_PID:-0}" "$AUTOPILOT" "$CRED_SRC" \
    "${LAST_LAUNCH_AT:-}" "$pa" "$pd")"
  # 每路一份权威文件 + 一份共用 status.json（供插件读取；只有一条路在跑时不会被覆盖）
  printf '%s\n' "$body" > "$STATUS_DIR/status-$LANE.json" 2>/dev/null
  printf '%s\n' "$body" > "$STATUS_DIR/status.json" 2>/dev/null
}

# 清场：杀掉上一轮**本路**的浏览器实例（daemon 的载体），别让它跟新 daemon 抢同一个页面。
# 🔴 2026-10-02 修了两次，两次都是同一类坑（pkill -f 是**子串**匹配，不是路径边界匹配）：
#    v1  `pkill -f 'ego-browser.*nodejs'` 无差别清 —— 起第二条挂机路（基线 / RSI 探索路
#        各一个浏览器）时，这一句会把对手路的浏览器一起杀掉。
#    v2  `pkill -f "$RUNS"` —— 以为是收窄了，**其实没有**。基线 RUNS=…/.dsh/florr-runs 是
#        对手路 …/.dsh/florr-runs-rsi 的**前缀**，`pkill -f` 只要子串命中就杀 ⇒ 基线的
#        清场照样把 RSI 路的 daemon 包装壳一起掐了（受控实验实测：两条 dummy 同时被命中）。
#        后果很阴：对手路的日志**还在长**（它自己的 daemon 被换了、日志是旧的还没翻页），
#        看门狗一翻脸就把它当"挂了"，于是每过 5 分钟两路轮流被对方的看门狗掐一次，
#        两边都显示"正在跑"，实际都在原地重启。
#    v3（现在）模式里补一个 `/` 边界：…/florr-runs/ 后面必须紧跟 daemon-<ts>.log.raw，
#        对手路是 …/florr-runs-**rsi**/… ，`florr-runs` 后面跟的是 `-` 不是 `/` ⇒ 不匹配。
#        同时这也顺手解决了 v2 的另一个雷：手调本脚本时命令行里几乎必然带着
#        `EGO_RUNS_DIR=…/florr-runs`，`pkill -f "$RUNS"` 会把**调用它的那个 shell 自己**
#        也匹配上（实测 stop-daemon.sh 被自己这一句打出 `RUNS: unbound variable` 当场中断）。
cleanup_stale() {
  [ -n "$RUNS" ] || return 0
  # 🔴 2026-10-03 修（这条一直是空转，是"多 daemon 抢同一个页面"反复复发的根因）：
  #   上面那句 `pkill -f "$RUNS/daemon-*.log.raw"` 从来没匹配到过 —— daemon 的代码
  #   写在重定向输入里、不进 cmdline（v1/v2/v3 三次改 pkill 模式都栽在同一件事上）。
  #   结果就是：日志一停看门狗就拉一个新 autopilot/daemon，而**旧的那个压根没退**，
  #   于是同一路里越堆越多（10-03 实测堆到 4 个 daemon 互掐：xp 不涨、等级读不出、
  #   探针永远跑在旧代码上 —— 换码重启十次都白重启，因为新 daemon 一进来就撞上老 daemon）。
  #
  #   真正管用的入口是**文件描述符**：daemon 虽然活在 ego-browser 的 nodejs 通道里、
  #   杀不掉它的 bash 包装壳，但它**打开的日志文件 fd 是看得见的**（`lsof -nP`）。
  #   这里按 fd 反查持有本路 daemon 日志的 pid 再 kill —— 那才是 daemon 的载体。
  #   🔴 顺带说清一个反直觉的点：**daemon 会按固定路径重建自己的日志**。
  #     `mv` 走旧日志没用（它下一次 append 就把同名文件重新建出来，看门狗看到"日志在长"
  #     以为一切正常），所以"归档旧日志"从来不是换码重启的一步，杀进程才是。
  for pat in "daemon-[0-9]*\.log\.raw" "daemon-[0-9]*\.log"; do
    holders="$(lsof -nP 2>/dev/null | grep -E "$RUNS/$pat" | awk '{print $2}' | sort -u | tr '\n' ' ')"
    [ -z "$holders" ] && continue
    echo "[watchdog] 按 fd 清掉本路 daemon 载体：${holders}"
    for h in $holders; do kill "$h" 2>/dev/null; done
    sleep 2
    holders="$(lsof -nP 2>/dev/null | grep -E "$RUNS/$pat" | awk '{print $2}' | sort -u | tr '\n' ' ')"
    for h in $holders; do kill -9 "$h" 2>/dev/null; done
    sleep 1
  done
  # 旧路子留着当兜底（能匹配上就说明 cmdline 里真有那个路径）
  pkill -f "$RUNS/daemon-[^/]*\.log\.raw" >/dev/null 2>&1
  sleep 2
}

# 🔴 单实例（2026-10-03 修）：上面那轮判活**只看 daemon 日志 mtime**，判一次"卡死"就
#    `bash autopilot.sh ... &` 再 spawn 一个 —— 旧的 autopilot **从来不主动退**，于是每
#    5 分钟堆一层。实测 10-03 堆到 **12 个 autopilot / 4 个 daemon**，全在同一个浏览器
#    空间里各自决策、各自点屏（RSI 路 xp 不涨、等级读不出，就是这个造成的）。
#    这里只清**本脚本自己派生出来的**子进程（pgrep -P 拿不到对手路的），
#    所以另一条挂机路的 autopilot 不会被误伤（v2 那次 pkill -f "$RUNS" 的教训）。
cleanup_autopilot() {
  local kids=""
  kids="$(pgrep -P $$ 2>/dev/null | tr '\n' ' ')"
  [ -z "$kids" ] && return 0
  echo "[watchdog] 清掉本路旧 autopilot/daemon：${kids}"
  for c in $kids; do kill "$c" 2>/dev/null; done
  sleep 3
  kids="$(pgrep -P $$ 2>/dev/null | tr '\n' ' ')"
  for c in $kids; do kill -9 "$c" 2>/dev/null; done
  sleep 1
}

# ── 面板自愈（2026-10-04 加）─────────────────────────────────────────────────
# 为什么加：面板是**只读旁路**，它挂了不影响挂机，所以从来没人盯着它。10-04 的现场就是
#   挂机活得好好的（daemon 日志每秒在长），面板悄没声地没了，还是人来说"面板挂了"才发现。
#   daemon 有看门狗、autopilot 有看门狗，面板这儿是**三不管地带**。
# 🔴 别用 `pgrep -f dashboard.py`：面板是 python 常驻，cmdline 里只有 dashboard.py，
#   沙箱里 pgrep 抓不到东西时返回空而不是非零，拿它当判据等于"永远认为活着"。
#   判据就用面板自己认的 /api/state（dashboard.sh 也是这么探活的），探不通才算挂。
# 🔴 频率限制是必须的：dashboard.sh 拉起来要几秒，若每次 beat 都试，最坏每分钟起一个。
ensure_panel() {
  # 这条路压根没在挂机就别瞎起面板（否则一条停掉的路也会一直冒面板出来）
  [ -n "$LOG" ] || return 0
  [ -n "${PANEL_PORT:-}" ] || PANEL_PORT=8787
  local url=""
  if [ -f "$RUNS/dashboard.json" ]; then
    url="$(sed -n 's/.*"url":[[:space:]]*"\([^"]*\)".*/\1/p' "$RUNS/dashboard.json" | head -1)"
  fi
  if [ -n "$url" ]; then
    if curl -s --noproxy '*' -m 2 -o /dev/null "$url"api/state 2>/dev/null; then return 0; fi
  fi
  if [ -n "$PANEL_LAST_TRY" ] && [ $(( NOW - PANEL_LAST_TRY )) -lt "$PANEL_MIN_INTERVAL" ]; then
    return 0
  fi
  PANEL_LAST_TRY="$NOW"
  echo "[watchdog] 面板不在（记为 ${url:-无}）→ 拉一个（端口 ${PANEL_PORT}）"
  EGO_RUNS_DIR="$RUNS" bash "$SELF_DIR/dashboard.sh" florr.io "$PANEL_PORT" \
    >> "$RUNS/watchdog.dashboard.log" 2>&1
}

echo "[watchdog] start  lane=$(resolve_lane 2>/dev/null || echo base)  runs=$RUNS  autopilot=$AUTOPILOT  stale=${STALE}s"

n=0
stop_beats=0
PANEL_LAST_TRY=0
while true; do
  CHECKS=$((CHECKS + 1))
  sleep 60
  # 🔴 心跳：以前这个循环**只在"拉回"时才打一行** —— 于是一条看门狗 14:46 启动后
  #   直接被进程组回收死了（一次都没拉回、一行都没再打），挂机现场就**整整没有人管**，
  #   而两路 daemon/logs 看上去一切正常（autopilot 还活着），根本没人发现。
  #   现在每轮打一行 beat，顺带报"最新日志多久前写过"：一眼能看出"看门狗活着"和
  #   "daemon 活着"这两件事各自成立 —— 前者靠 beat 的推进，后者靠 age。
  LOG="$(ls -t "$RUNS"/daemon-*.log 2>/dev/null | grep -v '\.old-' | head -1)"

  # ── 判活：三个判据取并集，任意一个说"活着"就放行 ────────────────────────────
  # 🔴 2026-10-03 改。旧口径只有一条：最新 daemon-*.log 的 mtime 超过 STALE 就算挂。
  #    这条口径已经信过两次邪，其中一次是今天 22:0x 的现场：daemon 其实早就死了，
  #    可它的 .log 停在最后一帧、mtime 一直被别的东西刷新 ⇒ 看门狗一周"拉回"都没打，
  #    挂机现场空着，日志看上去却一直在长（我人工重起才发现的）。
  #    于是补两条：
  #      ② daemon-*.jsonl 事件流 —— 那才是**连续落盘**的那份（.log 是 grep 出来的
  #         人类可读轨迹，落盘频率没那么匀），它新鲜 = 真的有人在决策。
  #      ③ <RUNS>/daemon.pid 记的 pid 还活着（kill -0）。
  #         🔴 这条只能当**铁证**（活着就加分），当不了主判据：本沙箱 pgrep 抓不到
  #         daemon 的载体（pgrep -f daemon.mjs 恒空，代码在重定向输入里不进 cmdline），
  #         lsof 也看不到它开的文件 fd（对 ego lite / Electron 的 fd 不透出）——
  #         实测全机 lsof 里就是没有那个写日志的进程，只有文件大小在涨。
  #         所以"pid 死了"不能反推 daemon 死了，但"pid 活着"能 sturdy 地加一票。
  NOW="$(date +%s)"
  ensure_panel
  lage=999999
  if [ -n "$LOG" ]; then
    M="$(stat -f %m "$LOG" 2>/dev/null || echo 0)"
    if [ -n "$M" ] && [ "$M" != "0" ]; then lage=$(( NOW - M )); fi
  fi
  jage=999999
  _jm="$(find "$RUNS" -name 'daemon-*.jsonl' -type f -print 2>/dev/null | while read -r _f; do stat -f %m "$_f"; done | sort -rn | head -1)"
  if [ -n "$_jm" ]; then jage=$(( NOW - _jm )); fi
  DAEMON_PID="$(cat "$RUNS/daemon.pid" 2>/dev/null || echo "")"
  pid_alive=0
  if [ -n "$DAEMON_PID" ]; then kill -0 "$DAEMON_PID" 2>/dev/null && pid_alive=1; fi

  live_how=""
  [ "$lage" -lt "$STALE" ] && live_how="log ${lage}s"
  if [ "$jage" -lt "$LIVE_WINDOW" ]; then
    if [ -z "$live_how" ]; then live_how="jsonl ${jage}s"; else live_how="$live_how, jsonl ${jage}s"; fi
  fi
  if [ "$pid_alive" -eq 1 ]; then
    if [ -z "$live_how" ]; then live_how="pid $DAEMON_PID 还活着"; else live_how="$live_how, pid $DAEMON_PID 还活着"; fi
  fi

  if [ -n "$live_how" ]; then
    # 🔴 2026-10-04：这里原本写的是「全角左括号紧跟着 $live_how」（判活=活（$live_how，任一…））。
    #    这个沙箱的 shell 会把那一种写法**当场吞字节**：实测 `echo "1（$A，任一）"` 输出
    #    `1（\ufffd\ufffd任一）` —— 变量和「，」连人带字节一起没了，日志里就是一串乱码
    #    （字节层面：ef bc 88 后面本该是 61 62 63 65… 的 "abc"，实际变成 bc 8c 然后跳到 e4…）。
    #    全角括号后面跟**字面量**没事（面板那行「面板不在（记为 …）」一直好着），
    #    只在「紧跟变量」时炸，所以这里改 ASCII 括号 + 空格分隔。不影响判活逻辑
    #    （[-n "$live_how"] 判的是变量本身，不是写出去的字节）。
    echo "[watchdog] beat $(date +%H:%M:%S) 判活=活 ($live_how) 任一判据新鲜就放行"
    write_status healthy "live ($live_how)" "$lage"
    continue
  fi
  # 🔴 2026-10-04：**STOP 在位就不拉** —— 别把自己转进"拉回→秒退→再拉回"的空转烧循环。
  #    现场（RSI 路）：autopilot.sh:293 一看到 `$RUNS/STOP` 就地 `exit 0`，而看门狗拉回前
  #    **根本不看 STOP** ⇒ 「拉回 → autopilot 秒退 → 下一拍再拉回……」。日志里一片"已拉回"，
  #    挂机现场却空着，拉回计数一路涨（实测 14:16~14:18 两拍就到了第 4 次），还把 LIMIT 白吃掉
  #    （LIMIT=43200 够，但真出事时这条噪声会把"真拉回"盖住）。
  #    STOP 的语义是"人要让这条路歇着" ⇒ 保持安静：不起、不计数、每拍打一行说明白。
  if [ -f "$RUNS/STOP" ]; then
    stop_beats=$(( stop_beats + 1 ))
    echo "[watchdog] beat $(date +%H:%M:%S) STOP 在位（第 ${stop_beats} 拍），不起 autopilot（恢复就删掉 ${RUNS}/STOP）"
    continue
  fi
  echo "[watchdog] $(date +%H:%M:%S) 三个判据都不新鲜（log=${LOG##*/} ${lage}s / jsonl ${jage}s / pid=$([ "$pid_alive" -eq 1 ] && echo 活 || echo 死)）→ 拉回"

  cleanup_autopilot
  cleanup_stale
  if [ "$n" -ge "$LIMIT" ]; then
    echo "[watchdog] 已拉回 ${n} 次，到上限，停手（人工看看）"; exit 1
  fi
  n=$(( n + 1 ))
  # 🔴 **不能写 `setsid`**：本沙箱里 `setsid` **根本不存在**（command -v 为空），
  #   写上去的后果特别阴 —— 看门狗照样每隔 60s 醒来、照样打印"已拉回 autopilot"，
  #   而**那一行从来没执行过**，挂机就一直空着。
  #   本脚本自己是常驻后台任务（父进程还在，子子进程跟着它活着），
  #   所以直接 `&` + `disown` 就够了：不需要再脱离进程组。
  # 🔴 这里的每一个开关都必须是 **autopilot.sh 认的**（它第 81 行起的 case 白名单）。
  #    曾经放过 `--level-ocr on --bag-inventory on` —— autopilot 两个都不认，落进
  #    `*) GAME="$1"` 当游戏名，末位 `on` 一路坐上 game 的位置带到 daemon.sh，
  #    报「未知游戏 "on"」秒退；而 daemon 死 ⇒ 可读轨迹 .log 永不生成 ⇒ 看门狗只看 .log
  #    的 mtime，判定"日志 300s 没动"又拉一次 ⇒ **每 5 分钟死一次的循环**。
  #    现在 autopilot 对未知开关直接 exit 2（会点名），这种参数会当场炸出来，不会静默。
  # 🔴 以前这里是 `>/dev/null 2>&1`：autopilot 把 daemon 的报错收进自己的 $OUT（见
  #    autopilot.sh:293），看门狗这一扔，daemon 起不来的**唯一原因就没人看得见**。
  #    2026-10-03 实测为此白烧十分钟（以为看门狗没拉起、以为 pgrep 骗人，其实是
  #    daemon.sh 生成的 cfg 里有反引号，.mjs 一 SyntaxError，daemon 根本没起来）。
  #    现在落成本路的 autopilot.log —— 要么学会看日志，要么就别把报错扔掉。
  AUTO_LOG="$RUNS/watchdog.autopilot.log"
  # 🔴🔴 2026-10-04 修：**续行中间不许插注释行**（上面那条 `--bag-inventory on` 就是这么
  #    挂的）。在 `xxx \` 和下一个参数之间插一行 `# 注释`，bash / 本沙箱的 shell shim 都会
  #    把**续行打断** ⇒ 那条 `--bag-inventory` 变成一条独立命令，报
  #    `florr-watchdog.sh: line 237: --bag-inventory: command not found`，而紧跟其后的
  #    `--reflect / --afk / --hud / --region-classify / --doctor / --ui-probe` **整段被吞** ——
  #    看门狗日志里那一瞬间什么异常都没有，daemon 却已经少跑了半套开关。
  #    现场症状：RSI 路拉回来的 daemon 没有 --region-classify / --ui-probe（那正是 RSI 的本体）。
  #    ⇒ 注释一律挪到 `bash ...` **之前**，别塞进续行里。
  bash "$AUTOPILOT" florr.io \
    --total 999999 --round 60 \
    --loadout off --talents on --petal-stats off \
    --bag-inventory on \
    --reflect on --afk on --hud on \
    --region-classify on --region-provider local-region \
    --doctor on \
    --ui-probe "${UI_PROBE:-on}" \
    --ui-probe-keys "${UI_PROBE_KEYS:-obs,stance,field}" \
    >> "$AUTO_LOG" 2>&1 &
  LAUNCHED_PID="$!"
  LAST_LAUNCH_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  sleep 1
  if ! kill -0 "$LAUNCHED_PID" 2>/dev/null; then
    LAUNCHED_PID=0
    write_status unhealthy "autopilot exited at startup (attempt ${n})" "$lage"
    echo "[watchdog] 第 ${n} 次拉回失败：autopilot 启动后立即退出，请查看 $AUTO_LOG" >&2
    continue
  fi
  disown 2>/dev/null || true
  write_status unhealthy "launched autopilot (attempt ${n})" "$lage"
  echo "[watchdog] 第 ${n} 次拉回：已起 autopilot（wait 90s 后看日志）"
  sleep 90
  LOG="$(ls -t "$RUNS"/daemon-*.log 2>/dev/null | grep -v '\.old-' | head -1)"
  if [ -n "$LOG" ]; then
    AGE=$(( $(date +%s) - $(stat -f %m "$LOG" 2>/dev/null || echo 0) ))
    if [ "$AGE" -lt "$STALE" ]; then
      echo "[watchdog] ✅ 拉回成功（${AGE}s 前有新内容）"
    else
      echo "[watchdog] ❌ 拉回后日志仍 ${AGE}s 没动静 —— 现场比预见复杂，交给人工"
    fi
  fi
done
