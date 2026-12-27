"""按 Minecraft 版本缓存官方资料。只返回参考文本，不写入攻略或执行策略。"""

import http.client
import json
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

from guide_lookup import strip_html

_ARTICLES = "https://www.minecraft.net/en-us/article/"
_FEED = "https://www.minecraft.net/en-us/feeds/community-content/rss"
_MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
# 每个主题保留一个固定官方页面。后两项分别用于筛选正文和排序。
_GUIDES = {
    "wood": ("how-craft", ("wood", "plank", "tree"), ("four", "wood block", "collect")),
    "tools": ("taking-inventory-pickaxe", ("pickaxe", "pick "), ("stick", "wood", "stone", "mine")),
    "survival": ("how-survive-your-first-night-minecraft", ("shelter", "night", "torch", "food"),
                 ("build", "safe", "monster", "light", "craft", "furnace", "hunger")),
    "nether": ("dragon-s-breath", ("nether", "blaze"), ("fortress", "powder", "defeat", "overworld")),
    "stronghold": ("stronghold", ("stronghold", "eyes of ender", "eye of ender"),
                   ("find", "portal", "activate", "throw", "direction", "ender")),
    "dragon": ("ender-dragon", ("crystal", "dragon", "tower"), ("destroy", "bow", "ranged", "heal")),
}
_TITLE = {
    "wood": r"wood|logs?|planks?|trees?",
    "tools": r"pickaxes?|tools?",
    "survival": r"first night|survival|survive",
    "nether": r"nether|blazes?",
    "stronghold": r"strongholds?|eyes? of ender",
    "dragon": r"ender dragon",
}
TOPICS = frozenset(_GUIDES) | {"updates"}
_VERSION = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3}){1,2}")
_MENTION = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){1,2}(?!\d|\.\d)")
TTL = 6 * 3600
MAX_BYTES = 1024 * 1024
MAX_EXCERPT = 240
TIMEOUT = 4
_FETCH_ERRORS = (OSError, http.client.HTTPException, ValueError, RecursionError)


def _guide_url(url, topic):
    if not isinstance(url, str) or not re.fullmatch(re.escape(_ARTICLES) + r"[a-z0-9-]{1,120}", url):
        return False
    slug = url[len(_ARTICLES):].replace("-", " ")
    return bool(re.search(r"\b(?:" + _TITLE[topic] + r")\b", slug))


def _get(url, *, discovered=None):
    """仅固定地址、已校验版本及同主题官网文章。无重定向、代理或鉴权头。"""
    if discovered is not None:
        if discovered not in _GUIDES or not _guide_url(url, discovered):
            raise ValueError("官网攻略地址和主题不符")
    elif (url not in (_MANIFEST, _FEED)
            and not any(url == _ARTICLES + slug for slug, _, _ in _GUIDES.values())
            and not re.fullmatch(re.escape(_ARTICLES) + r"minecraft-java-edition-[0-9]{1,3}(?:-[0-9]{1,3}){1,2}", url)):
        raise ValueError("不支持的官方资料地址")
    target = urlsplit(url)
    conn = http.client.HTTPSConnection(target.hostname, timeout=TIMEOUT)
    deadline = time.monotonic() + TIMEOUT
    try:
        conn.request("GET", target.path, headers={
            "User-Agent": "AutoPlay/1.0 MinecraftResearch", "Accept-Language": "en-US"})
        with conn.getresponse() as response:
            if response.status != 200:
                raise ValueError("官方资料未返回成功状态")
            raw = bytearray()
            while len(raw) <= MAX_BYTES:
                if time.monotonic() >= deadline:
                    raise TimeoutError("官方资料读取超时")
                chunk = response.read1(min(65536, MAX_BYTES + 1 - len(raw)))
                if not chunk:
                    if url == _FEED and raw.startswith((b"<\x00", b"\xff\xfe", b"\xfe\xff")):
                        return raw.decode("utf-16-le" if raw.startswith(b"<\x00") else "utf-16")
                    return raw.decode("utf-8-sig")
                raw.extend(chunk)
            raise ValueError("官方资料超出大小限制")
    finally:
        conn.close()


def _latest():
    manifest = json.loads(_get(_MANIFEST))
    latest = manifest.get("latest") if isinstance(manifest, dict) else None
    release = latest.get("release") if isinstance(latest, dict) else None
    if not isinstance(release, str) or not _VERSION.fullmatch(release):
        raise ValueError("正式版编号缺失")
    return release


def _release_url(version):
    if not _VERSION.fullmatch(version):
        raise ValueError("正式版编号无效")
    return _ARTICLES + "minecraft-java-edition-" + version.replace(".", "-")


def _publication(page):
    match = re.search(r'<meta\s+property="article:published_time"\s+content="([^"]{10,40})"', page)
    if not match:
        raise ValueError("无文章发布日期")
    date = datetime.fromisoformat(match[1].replace("Z", "+00:00"))
    if not date.tzinfo or date.timestamp() > time.time():
        raise ValueError("文章发布日期不可信")
    return date.astimezone(timezone.utc).date()


def _matches(topic, title):
    return (re.search(r"\b(?:" + _TITLE[topic] + r")\b", title, re.I)
            and re.search(r"\b(how to|guide|tips|tutorial|taking inventory|block of the week)\b", title, re.I)
            and not re.search(r"\b(bedrock|dungeons|legends|marketplace|realms|snapshot)\b", title, re.I))


def _recent(topic, after):
    feed = _get(_FEED)
    if re.search(r"<!DOCTYPE|<!ENTITY", feed, re.I):
        return None
    items = ElementTree.fromstring(feed).findall("./channel/item")
    candidates = []
    for item in items[:32]:
        link = item.find("{http://www.w3.org/2005/Atom}link")
        url = link.get("href") if link is not None else item.findtext("link")
        if not _guide_url(url, topic) or not _matches(topic, item.findtext("title", "")):
            continue
        try:
            date = parsedate_to_datetime(item.findtext("pubDate", "")[:80])
            if date.tzinfo and date.timestamp() <= time.time():
                day = date.astimezone(timezone.utc).date()
                if day > after:
                    candidates.append((day, url))
        except (ValueError, OverflowError, TypeError, OSError):
            continue
    return max(candidates, default=None)


def _guide(source, topic, version):
    # 固定页、官网近期 RSS、最多一篇候选。只在两处发布日期一致时替换固定页。
    page = _get(source)
    fallback = _excerpt(page, topic, version)
    published = None
    try:
        published = _publication(page)
        candidate = _recent(topic, published)
        if candidate:
            day, url = candidate
            new_page = _get(url, discovered=topic)
            if _publication(new_page) == day:
                return url, _excerpt(new_page, topic, version, check_title=True), day.isoformat()
    except _FETCH_ERRORS + (ElementTree.ParseError, OverflowError):
        pass
    return source, fallback, published.isoformat() if published else None


def _conflicts(text, version):
    # Publication date and cache freshness say nothing about game compatibility.
    return (any(v != version for v in _MENTION.findall(text))
            or bool(re.search(r"\b(?:bedrock|snapshot|pre-release|release candidate|rc\d+)\b", text, re.I)))


def _excerpt(page, topic, version, *, check_title=False):
    heading = re.search(r"<h1\b[^>]*>(.*?)</h1\s*>", page, re.I | re.S)
    if not heading:
        raise ValueError("官方文章标题缺失")
    title = " ".join(strip_html(heading.group(1)).split())
    if topic == "updates":
        # 不用正文中的旧版本引用判定归属，尤其避免 26.1 与 26.1.1 的前缀误匹配。
        if not re.fullmatch(r"Minecraft:? Java Edition " + re.escape(version), title, re.I):
            raise ValueError("版本不符")
        words = ("added", "fixed", "now ", "changed", "removed", "improved", "updated", "resolved")
        boosts = ("inventory", "crafting", "movement", "pickaxe", "mining", "spawn", "portal", "attack", "trade")
    else:
        if _conflicts(title, version) or (check_title and not _matches(topic, title)):
            raise ValueError("文章标题和攻略主题不符")
        _, words, boosts = _GUIDES[topic]
    body = strip_html(page[heading.end():])
    body = re.split(r"(?im)^\s*(?:Latest News|Get the Release|Newest News)\s*$", body, maxsplit=1)[0]
    candidates = []
    for line in re.split(r"\n|(?<=[.!?])\s+", body):
        sentence = " ".join(line.split())
        lower = sentence.lower()
        if not 16 <= len(sentence) <= 600 or not any(k in lower for k in words):
            continue
        if topic != "updates" and _conflicts(sentence, version):
            continue
        if re.search(r"https?://|[<>{}*]|cookie|subscribe|log in|download|ignore (all|previous)", lower):
            continue
        if topic == "updates" and re.search(r"_|minecraft:|syntax|data pack|resource pack|command", lower):
            continue  # 优先游戏机制，略去注册表标识符和开发者接口。
        score = sum(k in lower for k in words + boosts)
        candidates.append((score, sentence))
    if not candidates:
        raise ValueError("未找到与主题相关的正文")
    sentence = max(candidates, key=lambda pair: pair[0])[1]
    excerpt = " ".join(sentence.split()[:24])[:MAX_EXCERPT - 1]
    return excerpt + ("…" if len(excerpt) < len(sentence) else "")


def _cached(path, expected):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or set(data) != set(expected)
                or any(data[k] != expected[k] for k in ("topic", "version", "manifestSource"))
                or (data["source"] != expected["source"]
                    and (expected["topic"] == "updates" or not _guide_url(data["source"], expected["topic"])))
                or data["status"] != "fresh" or data["error"] or not data["excerpt"]):
            return None
        for key in ("excerpt", "latestExcerpt"):
            if not isinstance(data[key], str) or len(data[key]) > MAX_EXCERPT:
                return None
        if data["publishedAt"] is not None and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", data["publishedAt"]):
            return None
        if expected["topic"] == "updates":
            if data["verifiedFor"] != expected["version"] or data["appliesToGame"] is not True:
                return None
            latest = data["latestRelease"]
            if not isinstance(latest, str) or data["latestSource"] != _release_url(latest):
                return None
        elif (data["latestSource"] or data["latestRelease"] or data["latestExcerpt"]
              or data["verifiedFor"] is not None or data["appliesToGame"] is not None
              or _conflicts(data["excerpt"], expected["version"])):
            return None
        age = time.time() - datetime.fromisoformat(data["checkedAt"]).timestamp()
        if age < 0:
            return None
        return dict(data, status="cached" if age < TTL else "stale")
    except (ValueError, OSError, TypeError, RecursionError, OverflowError):
        return None


def _store(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    fp = tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    tmp = Path(fp.name)
    try:
        with fp:
            json.dump(result, fp, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def lookup(topic, game_version, directory):
    """返回当前版本资料。latestExcerpt 仅提示新版变化，不能作为当前版本规则。"""
    if not isinstance(topic, str) or topic not in TOPICS:
        raise ValueError("不支持的 Minecraft 资料主题")
    version = (game_version if isinstance(game_version, str) and _VERSION.fullmatch(game_version)
               else "unknown")
    updates = topic == "updates"
    if updates:
        source = _release_url(version) if version != "unknown" else _MANIFEST
    else:
        source = _ARTICLES + _GUIDES[topic][0]
    path = Path(directory) / f"{version}-{topic}.json"
    result = dict(topic=topic, version=version, source=source, status="fresh",
                  verifiedFor=None, appliesToGame=None,
                  checkedAt=datetime.fromtimestamp(time.time(), timezone.utc).isoformat(timespec="seconds"),
                  excerpt="", latestRelease=None, manifestSource=_MANIFEST if updates else None,
                  latestSource=None, latestExcerpt="", publishedAt=None, error=None)
    cached = _cached(path, result)
    if cached and cached["status"] == "cached":
        return cached

    if updates:
        try:
            release = _latest()
            result.update(latestRelease=release, latestSource=_release_url(release))
        except _FETCH_ERRORS:
            result["error"] = "最新正式版编号未获取"
    try:
        if source == _MANIFEST:
            raise ValueError("当前版本未知")
        if updates:
            result["excerpt"] = _excerpt(_get(source), topic, version)
            result.update(verifiedFor=version, appliesToGame=True)
        else:
            result["source"], result["excerpt"], result["publishedAt"] = _guide(source, topic, version)
    except _FETCH_ERRORS:
        if cached:
            return dict(cached, error="联网刷新失败，资料已过期")
        result.update(status="unavailable", error="当前版本更新说明未获取或版本不符" if updates
                      else "官方攻略正文未获取")
    if updates and result["latestRelease"] and result["latestRelease"] != version:
        try:
            result["latestExcerpt"] = _excerpt(_get(result["latestSource"]), topic, result["latestRelease"])
        except _FETCH_ERRORS:
            result["error"] = result["error"] or "新版说明正文未获取"
    if result["status"] == "fresh" and not result["error"]:
        try:
            _store(path, result)
        except OSError:
            result["error"] = result["error"] or "资料缓存未写入"
    return result
