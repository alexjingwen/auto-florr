"""Private, offline review sheet. Keep generated output outside version control."""

from report47 import T, lines
import os, html
from pathlib import Path

os.umask(0o077)


def esc(x):
    return html.escape(str(x), quote=True)


def action(a):
    m = a["mouse"]
    keys = ["+".join(v) for v in a["keys_33ms"] if v]
    return " ".join(
        filter(
            None,
            [
                f"Δ({m['dx']}, {m['dy']})" if m["dx"] or m["dy"] else "",
                ("按住 " if len(keys) == 6 else "") + (keys[0] if keys else ""),
                "无按键或位移" if not keys and not any(m.values()) else "",
            ],
        )
    )


def render():
    train = lines("full_fit.jsonl")
    review = lines("review.jsonl")
    with (T / "viewer.html").open("w") as f:
        f.write("""<!DOCTYPE html><html lang="zh-CN"><meta charset="UTF-8"><title>联合训练复盘</title>
<style>body{background:#121c24;color:#edf5f2;font:15px system-ui;margin:2rem}input,select{margin:.5rem;padding:.6rem;font:inherit;background:#20323f;color:white;border:1px solid #547485}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:.75rem;border-bottom:1px solid #304554}th{position:sticky;top:0;background:#18384b}a,b{color:#74e0bd}small{display:block;color:#a6c1cb}img{width:164px;max-height:100px;object-fit:contain}</style>
<h1>Qwen 与 Lumine2 联合复盘</h1><p>275 条训练监督与 144 条待复核记录。单击画面查看原图。Δ 表示模型鼠标位移。无按键也可能是松开或等待。</p>
<select id="filter"><option value="">全部记录</option><option>训练</option><option>复核</option></select><input id="q" placeholder="查找游戏、指令或动作"><b id="count"></b>
<table><thead><tr><th>操作前画面</th><th>来源</th><th>Qwen 原话</th><th>实际或回放动作</th><th>训练目标</th><th>证据</th></tr></thead><tbody>""")
        for r in train + review:
            mode = "训练" if r["split"] == "fit" else "复核"
            uri = esc(Path(r["frame"]).as_uri())
            target = action(r["target"]) if r["target"] else "—"
            f.write(
                f"""<tr data-mode="{mode}"><td><a href="{uri}"><img loading="lazy" src="{uri}"></a></td><td>{mode} · {esc(r["game"])}<small>{esc(r["id"])} · {esc(r["source"])}</small></td><td>{esc(r["goal"])}</td><td>{esc(action(r["action"]))}</td><td>{esc(target)}<small>{esc(r["supervision"] or "")}</small></td><td>{esc(r["evidence"])}</td></tr>"""
            )
        f.write("""</tbody></table><script>
const field=document.querySelector('#q'),mode=document.querySelector('#filter')
function show(){let n=0;for(let r of document.querySelectorAll('tbody tr')){r.hidden=(mode.value&&r.dataset.mode!==mode.value)||!r.textContent.toLowerCase().includes(field.value.toLowerCase());if(!r.hidden)n++}document.querySelector('#count').textContent=n+' 条'}
field.oninput=mode.onchange=show;show()</script></html>""")


if __name__ == "__main__":
    render()
