"""One local, read-only research skill shared by game planners and guide readers."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re

FILE = Path(__file__).with_name("skills") / "game-research" / "SKILL.md"
OBSERVE = "现场研判"
SEARCH = "查询设计"
SOURCES = "证据核对"
VERIFY = "反馈复查"
SECTIONS = (OBSERVE, SEARCH, SOURCES, VERIFY)


@lru_cache(maxsize=1)
def load():
    """An incomplete skill must not replace the caller's own instructions."""
    try:
        raw = FILE.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return "", {}
    if len(raw) > 4096 or not raw.startswith("---\nname: game-research\n"):
        return "", {}
    chunks = re.split(r"^## (.+)$", raw, flags=re.MULTILINE)
    if tuple(chunks[1::2]) != SECTIONS or not chunks[0].rstrip().endswith("---"):
        return "", {}
    sections = dict(zip(SECTIONS, (x.strip() for x in chunks[2::2])))
    if not all(sections.values()):
        return "", {}
    return sha256(raw.encode()).hexdigest()[:12], sections


def augment(system, *sections):
    """Only alter the system prompt. The caller owns task, schema and tools."""
    _, parts = load()
    if not parts:
        return system
    return "\n".join([system, *(parts[key] for key in sections)])


def planning(system):
    return augment(system, OBSERVE, VERIFY)
