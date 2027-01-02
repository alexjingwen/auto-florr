"""Local, append-only observation and decision records. No external transport."""

from contextlib import contextmanager
from contextvars import ContextVar
import uuid, re
import os, time, threading, json, hashlib, shutil, zlib, sys, traceback
from pathlib import Path


def fmt(d):
    return json.dumps(
        d, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Recorder:
    def __init__(self, base, tag, config):
        self.dir = Path(base) / tag
        self.dir.mkdir(parents=True, exist_ok=False)
        self.background = []
        self.store = (self.dir / "events.pack").open("xb")
        self.idx = (self.dir / "replay.jsonl").open("xb")
        self.images = 0
        self.n = 0
        self.step = 0
        self.prev = ""
        self.seen = set()
        self.lock = threading.RLock()
        self.t0 = time.monotonic_ns()
        self.sync = self.t0
        self.event("opening", config)

    def event(self, name, data=None, *, blob=None):
        t = time.monotonic_ns()
        with self.lock:
            self.n += 1
            if name == "image":
                self.images += 1
            record = dict(
                seq=self.n,
                step=self.step,
                ts=time.time(),
                ns=t - self.t0,
                event=name,
                prev=self.prev,
            )
            raw = fmt(data) if blob is None else blob
            content = sha(raw)
            wire = zlib.compress(raw, 1) if blob is None else raw
            record.update(
                sha=content,
                offset=self.store.tell(),
                size=len(wire),
                encoding="json.z" if blob is None else "bytes",
            )
            self.store.write(wire)
            self.store.flush()
            self.prev = sha(fmt(record))
            self.idx.write(fmt(dict(record, chain=self.prev)) + b"\n")
            self.idx.flush()
            if t - self.sync > 15e9 or name in ("state.commit", "terminal"):
                self.flush()
                self.sync = t
            return content

    def flush(self):
        for f in (self.store, self.idx):
            f.flush()
            os.fsync(f.fileno())

    def image(self, path):
        data = Path(path).read_bytes()
        h = sha(data)
        with self.lock:
            if h not in self.seen:
                self.event("image", blob=data)
                if len(self.seen) < 32768:
                    self.seen.add(h)
        return h

    def fail(self, where, e):
        self.event(
            "error",
            dict(
                where=where,
                error=type(e).__name__,
                detail=str(e)[:300],
                stack=traceback.format_tb(e.__traceback__)[-6:],
            ),
        )

    def close(self, reason):
        self.event("terminal", dict(reason=reason, images=self.images))
        self.store.close()
        self.idx.close()
        (self.dir / "sealed.json").write_bytes(
            fmt(dict(count=self.n, head=self.prev, images=self.images, reason=reason))
        )


def verify(root):
    root = Path(root)
    prev = ""
    n = images = 0
    offset = 0
    with (
        (root / "replay.jsonl").open("rb") as f,
        (root / "events.pack").open("rb") as pack,
    ):
        for line in f:
            r = json.loads(line)
            n += 1
            chain = r.pop("chain")
            assert (
                r["seq"] == n
                and r["prev"] == prev
                and sha(fmt(r)) == chain
                and r["offset"] == offset
            )
            wire = pack.read(r["size"])
            offset += len(wire)
            assert len(wire) == r["size"]
            data = zlib.decompress(wire) if r["encoding"] == "json.z" else wire
            assert sha(data) == r["sha"]
            if r["event"] == "image":
                images += 1
            prev = chain
        assert not pack.read(1)
    seal = json.loads((root / "sealed.json").read_bytes())
    assert (n, prev, images) == (seal["count"], seal["head"], seal["images"])
    return dict(
        events=n, unique=images, bytes=offset, chain=prev, reason=seal["reason"]
    )


if __name__ == "__main__":
    for a in sys.argv[1:]:
        print(a, verify(a))

_active = ContextVar("joytwin_log", default=None)


def current():
    return _active.get()


def event(key, **data):
    rec = current()
    if rec:
        return rec.event(key, data)


def frame(key, slot, path, **data):
    rec = current()
    if rec:
        ref = rec.image(path)
        rec.event(key, dict(slot=slot, image=ref, **data))
        return ref


def public(value):
    if isinstance(value, dict):
        return {
            str(k): public(v)
            for k, v in value.items()
            if str(k).lower()
            not in (
                "reasoning",
                "reasoning_content",
                "thinking",
                "analysis",
                "api_key",
                "authorization",
                "token",
            )
        }
    if isinstance(value, (tuple, list)):
        return [public(v) for v in value]
    if isinstance(value, str) and "<think>" in value:
        return re.sub(r"<think>.*?(?:</think>|$)", "", value, flags=re.S)
    return value


def vision(call, url, payload, timeout):
    rec = current()
    if rec is None:
        return call(url, payload, timeout=timeout)
    ref = rec.event(
        "vision.request",
        dict(payload, frames=[rec.image(p) for p in payload["frames"]]),
    )
    try:
        out = call(url, payload, timeout=timeout)
    except Exception as exc:
        event("vision.error", request=ref, error=type(exc).__name__)
        raise
    event("vision.response", request=ref, output=public(out))
    return out


def check():
    rec = current()
    if rec and rec.destination:
        dest, marker, minimum = rec.destination
        if (
            not dest.parent.is_mount()
            or dest.is_symlink()
            or (dest / ".autoplay-storage").read_text().strip() != marker
            or shutil.disk_usage(dest).free < minimum
        ):
            raise OSError("轨迹盘不可用或低于预留空间，暂停操作")


@contextmanager
def recording(game, slots, enabled=True, directory=None):
    if not enabled:
        yield None
        return
    import training_storage

    dest = training_storage.config() if directory is None else None
    if directory is None:
        if not dest:
            raise OSError("未配置本地轨迹盘")
        directory = training_storage.Dataset(
            dest, Path.home() / ".dsh/team-game/training-storage-status.json"
        ).target()
    folder = Path(directory) / "joytwin"
    if folder.is_symlink():
        raise OSError("invalid trace directory")
    tag = game + "-" + time.strftime("%H%M%S") + "-" + uuid.uuid4().hex[:12]
    code = {
        f.name: sha(f.read_bytes())
        for f in Path(__file__).parent.iterdir()
        if f.suffix in (".js", ".py") and f.is_file() and not f.is_symlink()
    }
    rec = Recorder(
        folder,
        tag,
        dict(game=game, slots=list(slots), code=code, policy="native", version=1),
    )
    rec.destination = dest
    token = _active.set(rec)
    reason = "complete"
    try:
        check()
        yield rec
    except BaseException as exc:
        reason = type(exc).__name__
        event("error", where="session", error=reason)
        raise
    finally:
        _active.reset(token)
        # The input owner is gone. Late replies can only append public results.
        for worker in rec.background:
            if worker.is_alive():
                worker.join()
        rec.close(reason)
