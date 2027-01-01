#!/bin/sh
# One explicitly requested trial only. Never start, reset or terminate an MC server.
set -eu
if [ "$#" -ne 5 ]; then
    echo '用法: sh bench_mc.sh base|no-prefetch|joy 日志路径 服务器端口 角色数 步数' >&2
    exit 2
fi
case "$1" in
    base) AUTOPLAY_JOY_MC=0; AUTOPLAY_JOY_MC_PREFETCH=0 ;;
    no-prefetch) AUTOPLAY_JOY_MC=1; AUTOPLAY_JOY_MC_PREFETCH=0 ;;
    joy) AUTOPLAY_JOY_MC=1; AUTOPLAY_JOY_MC_PREFETCH=1 ;;
    *) echo '未知测量模式' >&2; exit 2 ;;
esac
export AUTOPLAY_JOY_MC AUTOPLAY_JOY_MC_PREFETCH
export AUTOPLAY_JOY_MC_TRACE="$2"
root="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
export PYTHONPATH="$root:$root/../core${PYTHONPATH:+:$PYTHONPATH}:$HOME/.dsh/team-game/app"
umask 077
(set -C; : > "$2") || { echo '测量日志已存在或不可写，请使用全新路径' >&2; exit 2; }
exec "${JOY_PYTHON:-$HOME/modelscope-env/bin/python}" -B -u "$root/team_mc.py" --roles "$4" --steps "$5" --port "$3"
