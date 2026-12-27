#!/bin/bash
# start-watchdog.sh —— 把 florr 看门狗**按能活的方式**拉起来（幂等，可重复跑）。
#
# 🔴 为什么必须有这么一个脚本（2026-10-02 实测出的保活姿势，别再手工试错）：
#    这个沙箱里常驻进程极难保活，踩法是递进的：
#      v1  `nohup … &`                 —— 不脱离进程组，工具调用一结束就被回收，日志停在半行；
#      v2  `run_in_background` + `&`    —— 任务一旦 completed（5s 就结束），子任务随进程组一起走；
#      v3  `run_in_background` + `wait` —— 本沙箱的 shim 里 `wait` 没有真正驻留，同样被带走；
#      v4（现在）**python Popen(start_new_session=True)** 起在**新会话**里 —— 实测连续两拍
#         beat 间隔正好 60s（15:37:20 / 15:38:20），工具调用早已结束也不受影响。
#    顺带修了一个**静默故障**：看门狗以前只在"拉回"时才打一行日志，所以 2026-10-02 14:46
#    启动的那两条 14:46 之后就死了（一次没拉回、一行没再打），挂机现场整整没人管，
#    而两路 daemon 看上去一切正常。现在每轮打 beat 心跳，一眼能看出"看门狗活着"和
#    "daemon 活着"这两件事各自成立。
#
# 幂等：同一个 RUNS 里已经有活着的看门狗就直接退出（不重拉）。
#   两个看门狗盯同一路是最糟的：它们互相看对方的日志，判定"有人在管"就都不拉，
#   真挂了反倒没人拉。
# 🔴 判活用 `<RUNS>/watchdog.pid` 的 `kill -0`，**不用 pgrep**：本沙箱 pgrep 只看得到 pid、
#   且常年返回空（实测有 daemon 在写文件时 pgrep 仍为空），拿它判活必然误判。
#
# 用法：
#   bash start-watchdog.sh                    # 起本路（默认 ~/.dsh/florr-runs）
#   bash start-watchdog.sh <runs-dir>         # 起指定路（RSI 探索路：…/florr-runs-rsi）
#   bash start-watchdog.sh --all              # 两路都起
#   bash start-watchdog.sh --status           # 只看状态，不起
set -uo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WATCHDOG="$SELF_DIR/florr-watchdog.sh"
MODE="${1:---all}"

# 🔴 2026-10-03 修：用法里写着 `bash start-watchdog.sh <runs-dir>`，但原来 resolve() 只认
#    EGO_RUNS_DIR，位置参数被**静默吞掉** —— 传了 RSI 目录却跑去起默认那一路（或两路都起），
#    "我起了 RSI" 这句话当场变成假的。现在位置参数优先，只 `--all` / `--status` 例外。
RUNS_ARG=""
case "$MODE" in
  --all|--status|-*) RUNS_ARG="" ;;
  *)                 RUNS_ARG="$MODE" ;;
esac

resolve() {
  if [ -n "${RUNS_ARG:-}" ]; then echo "$RUNS_ARG"; return; fi
  if [ -n "${EGO_RUNS_DIR:-}" ]; then echo "$EGO_RUNS_DIR"; return; fi
  if [ -f "$SELF_DIR/locations.sh" ]; then . "$SELF_DIR/locations.sh"; resolve_runs; return; fi
  echo "${HOME}/.dsh/florr-runs"
}

alive() { [ -n "${1:-}" ] && kill -0 "$1" 2>/dev/null; }

# 🔴 2026-10-03 用户拍板：**不同时开两个 florr**（两条挂机路各自的浏览器会话/剖面会互相掐，
#    实测冲突，不是一个"最好有"的备选，是会掉的分）。RSI 探索路已停，目录里留一个
#    DISABLED 标记；本脚本**拒绝把它拉起来**——免得下次一句 `--all` 或一条目录参数
#    又把第二条 florr 开回来（这个坑真踩过：--all 会连带补起 florr-runs-rsi）。
#    恢复方式：删掉 `<runs>/DISABLED` 再跑本脚本。
lane_disabled() { [ -f "$1/DISABLED" ]; }

# 真正起的一条：新会话脱离 + 追加写本路 watchdog.log + 写 watchdog.pid
spawn() {
  local runs="$1"
  PYTHON=python3
  command -v python3 >/dev/null 2>&1 || PYTHON=/usr/bin/python3
  $PYTHON - "$runs" "$WATCHDOG" <<'PY'
import os, subprocess, sys
runs, script = sys.argv[1], sys.argv[2]
os.makedirs(runs, exist_ok=True)
log = open(os.path.join(runs, "watchdog.log"), "a")
env = dict(os.environ); env["EGO_RUNS_DIR"] = runs
with open(os.path.join(runs, "watchdog.pid"), "w") as f:
    p = subprocess.Popen(["bash", script], env=env, stdin=subprocess.DEVNULL,
                         stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    f.write(str(p.pid) + "\n")
    f.flush()
    try:
        rc = p.wait(timeout=0.25)
    except subprocess.TimeoutExpired:
        pass
    else:
        f.truncate(0)
        sys.exit(f"看门狗启动后立即退出（{rc}），请查看 {log.name}")
print(str(p.pid))
PY
}

status_one() {
  local runs="$1" pid
  if lane_disabled "$runs"; then
    echo "  已停用  runs=$runs  （命中 $runs/DISABLED，本路不许起）"
    return
  fi
  pid="$(cat "$runs/watchdog.pid" 2>/dev/null || echo "")"
  if alive "$pid"; then echo "  运行中  runs=$runs  watchdog.pid=$pid";
  else echo "  未运行  runs=$runs  (watchdog.pid=${pid:-无})"; fi
}

if [ "$MODE" = "--status" ]; then
  resolve | while read -r r; do status_one "$r"; done
  # RSI 路：没显式指定目录、也没设 EGO_RUNS_DIR 时，按同族后缀补一路
  if [ -z "${RUNS_ARG:-}" ] && [ -z "${EGO_RUNS_DIR:-}" ] && [ -d "${HOME}/.dsh/florr-runs-rsi" ]; then
    status_one "${HOME}/.dsh/florr-runs-rsi"
  fi
  exit 0
fi

while IFS= read -r runs; do
  pid="$(cat "$runs/watchdog.pid" 2>/dev/null || echo "")"
  if alive "$pid"; then
    echo "已运行中（跳过重拉，否则两个看门狗盯同一路会互相判定'有人在管'）：$runs pid=$pid"
    continue
  fi
  if lane_disabled "$runs"; then
    echo "跳过（本路已停用：$runs/DISABLED；要恢复就先删这个标记，再跑本脚本）"
    continue
  fi
  [ -f "$WATCHDOG" ] || { echo "✗ 找不到 $WATCHDOG" >&2; exit 2; }
  pid="$(spawn "$runs")" || exit 1
  echo "已起看门狗  runs=$runs  pid=$pid  （约 60s 后看 $runs/watchdog.log 里有没有 beat 心跳）"
done < <(resolve)

if [ -z "${RUNS_ARG:-}" ] && [ -z "${EGO_RUNS_DIR:-}" ] && [ -d "${HOME}/.dsh/florr-runs-rsi" ]; then
  runs="${HOME}/.dsh/florr-runs-rsi"
  if lane_disabled "$runs"; then
    echo "跳过 RSI 探索路（已停用：$runs/DISABLED，不同时开两个 florr）"
  else
    pid="$(cat "$runs/watchdog.pid" 2>/dev/null || echo "")"
    if alive "$pid"; then
      echo "已运行中（跳过重拉）：$runs pid=$pid"
    else
      pid="$(spawn "$runs")" || exit 1
      echo "已起看门狗  runs=$runs  pid=$pid"
    fi
  fi
fi
