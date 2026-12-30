"""Visible Florr states. Do not interact with active checks or ambiguous disconnects."""
import base64
from functools import lru_cache
import json
import os
from pathlib import Path
import time
import zlib

STATUS = Path.home()/'.dsh/team-game/app/.florr-duo-status.json'


@lru_cache
def labels():
    import numpy as np
    masks = {}
    for key,(w,h,data) in json.loads(Path(__file__).with_name('florr_labels.json').read_text()).items():
        bits = zlib.decompress(base64.b64decode(data))
        masks[key] = np.unpackbits(np.frombuffer(bits,dtype=np.uint8))[:w*h].reshape(h,w)
    return masks


def aligned(image):
    if image is not None and image.shape[:2]==(865,1396):
        return image[6:-6,6:-6]
    return image


def classify(path):
    import cv2
    import numpy as np
    source = cv2.imread(str(path))
    img = aligned(source)
    if img is None or img.shape[:2] != (853,1384):
        return 'unknown'
    white = cv2.inRange(img, (186,186,186), (255,255,255))
    def present(key, region):
        return cv2.minMaxLoc(cv2.matchTemplate(region, labels()[key],cv2.TM_CCORR_NORMED))[1] > .84
    if any(present(k,white[70:760,120:1264]) for k in ('afk','afk_alt')):
        return 'afk'
    if (present('offline',white[310:445,510:880]) or
            (source.shape[:2]==(865,1396) and present('offline_865',white[310:445,510:880]))):
        return 'lost' if present('lost',white[405:448,590:800]) else 'offline'
    # A transport retry can leave the entire old HUD visible behind it.
    if 'reconnecting' in labels() and present('reconnecting',white):
        return 'reconnecting'
    if present('guest',white):
        from florr_actor import named_control
        if named_control(source,'enter','lobby','开始'):
            return 'lobby'
    if np.count_nonzero(cv2.inRange(img[60:114,18:78],(0,180,190),(160,255,255)))>700:
        return 'playing'
    return 'unknown'


def publish(states, message):
    data = dict(states=states, message=message, updated=int(time.time()))
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATUS.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False))
    tmp.replace(STATUS)


def snapshot():
    try:
        data = json.loads(STATUS.read_text())
        if 0 <= time.time()-data['updated'] < 86400:
            return data
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def approve(frames, slots):
    """Only allow the guest lobby with one visible, named Start control."""
    import cv2
    from florr_actor import named_control
    return bool(slots) and all(classify(frames[k])=='lobby' and
        named_control(cv2.imread(str(frames[k])),'enter','lobby','开始') for k in slots)


def read_disconnect(path):
    """Recognize only the idle dialog locally. Other notices require no input."""
    import cv2
    from florr_actor import named_control
    source=cv2.imread(str(path))
    if classify(path)!='offline' or not named_control(source,'ack','offline','确定'):
        return None
    image=aligned(source)
    # Reject wider notices (another tab, an account prompt, or an unknown cause).
    red=cv2.inRange(image[400:416,525:860],(60,60,165),(115,120,225))
    width=int(((red>0).mean(axis=0)>.75).sum())
    if not 115<=width<=151:
        return None
    text=cv2.inRange(image[410:445,620:758],(186,)*3,(255,)*3)
    glyph=labels()['idle_reason_865' if source.shape[:2]==(865,1396) else 'idle_reason']
    score=cv2.minMaxLoc(cv2.matchTemplate(text,glyph,cv2.TM_CCORR_NORMED))[1]
    if score<.79:
        return None
    return dict(title='连接已断开',reason='你太久没有操作。',button='确定')


def panel_bytes(path):
    import cv2
    return aligned(cv2.imread(str(path)))[380:478,635:749].tobytes()


def idle_dialog(text):
    return (isinstance(text,dict) and text.get('title')=='连接已断开'
            and text.get('reason') in ('你太久没有操作。','你太久没有操作')
            and text.get('button')=='确定')


class Stopped(Exception):
    pass


class ReentryPending(Stopped):
    """Start was sent, but a loading screen still prevents confirmation."""


class Monitor:
    def __init__(self, capture, start=None):
        self.capture, self.start = capture, start
        self.attempted = set()
        self.recovered = set()
        self.playing_since = {}
        self.feedback = {}
        self.states = {}
        self.deadline = None
        self.generation = 0

    def read(self):
        frames = self.capture()
        self.states = {k:classify(p) for k,p in frames.items()}
        # A recovery attempt belongs to one outage, not the whole live session.
        # Only fresh gameplay observations can rearm it, never an elapsed timeout alone.
        if self.attempted or self.recovered:
            now = time.monotonic()
            for k in self.attempted | self.recovered:
                if self.states.get(k) != 'playing':
                    self.playing_since.pop(k, None)
                elif now - self.playing_since.setdefault(k, now) >= 60:
                    self.attempted.discard(k)
                    self.recovered.discard(k)
                    self.playing_since.pop(k)
        return frames

    def stop(self, reason):
        publish(self.states, reason)
        raise Stopped(reason)

    def check(self):
        frames = self.read()
        if 'afk' in self.states.values():
            self.generation += 1
            publish(self.states,'AFK Check · 双方暂停输入，等待页面变化')
            limit = min(time.monotonic()+120,self.deadline or float('inf'))
            while 'afk' in self.states.values() and time.monotonic()<limit:
                time.sleep(2)
                frames = self.read()
                if 'afk' in self.states.values():
                    publish(self.states,'AFK Check · 双方暂停输入，等待页面变化')
            if 'afk' in self.states.values():
                self.stop('AFK Check 仍在，已停止')
        offline = [k for k,v in self.states.items() if v=='offline']
        panels = {}
        if offline:
            repeated = self.recovered.intersection(offline)
            if repeated:
                self.stop(','.join(sorted(repeated))+' 重连后未稳定在线 60 秒又断线，暂停重试')
            if (not self.start or 'unknown' in self.states.values()
                    or (self.deadline and time.monotonic()>=self.deadline)):
                self.stop('连接已断开，请检查页面')
            for k in offline:
                self.feedback[k] = '正在本机核对断线提示'
                panels[k] = panel_bytes(frames[k])
                if not idle_dialog(read_disconnect(frames[k])):
                    self.feedback[k] = '未确认闲置断线，未点击'
                    self.stop(k+' 断线原因未确认，请检查页面')
                self.feedback[k] = '本机已识别「你太久没有操作」和「确定」'
        lost = [k for k,v in self.states.items() if v in ('lost','offline')]
        if lost:
            if not self.start or self.recovered.intersection(lost) or 'unknown' in self.states.values():
                self.stop('服务器连接丢失，已停止')
            before = self.states
            frames = self.read()
            if (before != self.states or any(panel_bytes(frames[k]) != panels[k] for k in panels)
                    or (self.deadline and time.monotonic()>=self.deadline)):
                self.stop('断线页面已变化')
            self.recovered.update(lost)
            self.generation += 1
            self.start(lost, reconnect=True)
            # A confirmed fresh outage owns a new lobby attempt, independently
            # of an earlier defeat. The repeat-disconnect guard remains armed.
            self.attempted.difference_update(lost)
            for k in offline:
                self.feedback[k] += ' · 已点击，等待确认'
            for _ in range(30):
                time.sleep(1)
                frames = self.read()
                if all(v in ('lobby','playing') for v in self.states.values()):
                    for k in offline:
                        self.feedback[k] = '已确认闲置断线 · 已点确定，弹窗已关闭'
                    break
                if 'afk' in self.states.values():
                    self.stop('重连中断，请检查页面')
            else:
                self.stop('重连未确认，请检查页面')
        slots = [k for k,v in self.states.items() if v=='lobby']
        if slots:
            if not self.start or self.attempted.intersection(slots) or 'unknown' in self.states.values():
                self.stop('已回到游客大厅，等待确认')
            publish(self.states,'游客大厅 · 正在核对开始按钮')
            if not approve(frames, slots):
                self.stop('未确认游客大厅，停止重进')
            before = self.states
            frames = self.read()
            if before!=self.states or (self.deadline and time.monotonic()>=self.deadline):
                self.stop('页面已变化或本轮超时，取消重进')
            self.generation += 1
            self.attempted.update(slots)
            publish(self.states,'正在重新进入训练场')
            self.start(slots)
            for _ in range(12):
                time.sleep(1)
                frames = self.read()
                if all(v=='playing' for v in self.states.values()):
                    publish(self.states,'已重进，等待重新会合')
                    return frames
                if any(v in ('afk','offline') for v in self.states.values()):
                    break
            if ('unknown' in self.states.values() and
                    set(self.states.values()) <= {'playing','unknown','lobby'}):
                reason='重进画面未确认，暂停输入等待识别'
                publish(self.states, reason)
                raise ReentryPending(reason)
            self.stop('未确认重进成功，已停止')
        if 'unknown' in self.states.values():
            self.stop('画面未确认，已暂停输入')
        publish(self.states,'双人画面监测中')
        return frames
