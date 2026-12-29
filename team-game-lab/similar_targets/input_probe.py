"""Exercise the actual Python-to-browser input stream on an isolated event page."""

from pathlib import Path
import sys, json, subprocess, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

base = Path(__file__).resolve().parent
app = base.parents[1] / "AutoPlay"
if not app.is_dir():
    app = base.parent
sys.path.insert(0, str(app))
from team_vision import packet
from lumine_protocol import parse_action, _NAMES


def record(keys, wheel=0, motion=0):
    raw = (
        "<|action_start|>"
        + ("<|action_sep|>".join([f"{motion} 0 {wheel}", *keys]))
        + "<|action_end|>"
    )
    return packet(parse_action(raw))


cases = {k: record([k]) for k in _NAMES}
cases = {k: v for k, v in cases.items() if v}
cases.update(
    chord=record(["shift W", "shift W D", "Shift D"]),
    double=record(["LMB", "", "LMB"]),
    scroll=record([""], 1),
    drag=record(["", "LB", "LB", "LB", "", ""], motion=31),
    combo=record(["a LMB", "a LMB", "a"]),
)


class Page(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path != "/test":
            return self.send_error(404)
        html = b"""<!doctype html><meta charset="utf-8"><title>Input audit</title><p>Local keyboard and mouse event audit</p><script>
        window.audit=[];
        for(const k of ['contextmenu','wheel','keydown','keyup','mousedown','mouseup','mousemove','auxclick']){
          addEventListener(k,e=>{
            e.preventDefault();
            if(e.isTrusted && (k!=='mousemove'||e.buttons)) audit.push([k,e.key??e.button,e.buttons,e.shiftKey,e.deltaY,e.code]);
          },{passive:false});
        }</script>"""
        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()
        self.wfile.write(html)


with ThreadingHTTPServer(("127.0.0.1", 0), Page) as srv:
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cfg = dict(
        url=f"http://127.0.0.1:{srv.server_port}/test",
        cases=cases,
        engine=(app / "ego/adaptive.mjs").as_uri(),
    )
    script = (
        "const cfg="
        + json.dumps(cfg)
        + ";\n"
        + """
const name='AutoPlay-MultiVision29';
const entry=(await listTaskSpaces()).find(s=>s.name===name);
if(entry && entry.ownership!=="agent")throw Error("Space no longer controlled");
const task=entry?await useTaskSpace(name):await createTaskSpace(name);
const p=task.page("p1");
await p.goto(cfg.url);
await p.snapshot();
if(await p.url()!==cfg.url)throw Error('wrong page');
const {gameInput}=await import(cfg.engine);
const [w,h]=await p.evaluate(()=>[innerWidth,innerHeight]);
let pos=[Math.round(w*(.3+Math.random()*.2)),Math.round(h*(.3+Math.random()*.2))];
await p.mouse.move(...pos,{label:'Initialize input test pointer'});
for(const [id,cmd] of Object.entries(cfg.cases)){
 const end=[pos[0]+cmd.dx,pos[1]+cmd.dy];
 await p.evaluate(()=>{window.audit.length=0});
 const applied=await gameInput(p,cmd,pos,end);
 if(cmd.wheel)await p.waitForFunction(()=>window.audit.some(x=>x[0]==='wheel'),undefined,{timeout:2000});
 pos=end;
 const events=await p.evaluate(()=>window.audit);
 console.log('EVENT '+JSON.stringify([id,applied,events]));
}
"""
    )
    try:
        proc = subprocess.run(
            [str(Path.home() / ".local/bin/ego-browser"), "nodejs"],
            input=script,
            text=True,
            capture_output=True,
        )
        Path("events.log").write_text(proc.stdout + "\n" + proc.stderr)
        print(proc.stdout.splitlines()[-1:] or proc.stderr[-250:])
        proc.check_returncode()
    finally:
        srv.shutdown()
    lines = [
        json.loads(line[6:])
        for line in Path("events.log").read_text().splitlines()
        if line.startswith("EVENT ")
    ]
    assert len(lines) == len(cases)
    failures = []
    for name, applied, events in lines:

        def count(k):
            return sum(e[0] == k for e in events)

        if name == "scroll":
            ok = any(e[0] == "wheel" and e[4] < 0 for e in events)
        elif name == "double":
            ok = count("mousedown") == count("mouseup") == 2
        elif name == "drag":
            ok = count("mousedown") == count("mouseup") == 1 and count("mousemove") >= 1
        elif name == "combo":
            ok = (
                count("keydown")
                == count("keyup")
                == count("mousedown")
                == count("mouseup")
                == 1
            )
        elif name == "chord":
            ok = (
                count("keydown") == count("keyup") == 3
                and sum(e[0] == "keydown" and bool(e[3]) for e in events) == 3
            )
        elif name in ["LB", "RB", "MB"]:
            ok = (
                count("mousedown") == count("mouseup") == 1
                and events[0][1] == {"LB": 0, "RB": 2, "MB": 1}[name]
            )
        else:
            key = cases[name]["keys"][0][0]
            key = " " if key == "Space" else key
            ok = (
                count("keydown") == count("keyup") == 1
                and events[0][1].lower() == key.lower()
            )
        if not ok:
            failures.append((name, events))
    print(len(lines), "cases", len(failures), "failed", failures[:6])
    if failures:
        sys.exit(1)
