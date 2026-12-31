"""Small local retrieval over the awareness notes in knowledge/. BM25 on stemmed Arabic words, no extra services."""

import math
import re
from collections import Counter
from functools import lru_cache

from . import config

FOLD = str.maketrans("أإآةى", "اااهي")


def _tokens(text: str) -> list[str]:
    words = re.findall(r"[\u0621-\u064Aa-z]+", text.lower().translate(FOLD))
    light = [re.sub(r"^(?:وال|بال|لل|ال|و|ب|ل)(?=.{3})", "", w) for w in words]
    return [re.sub(r"(?:تكم|تك|ته|تها|هم|ها|ين|ات|ك|ه|ي)$", "", w) if len(w) > 4 else w for w in light if len(w) > 1]


@lru_cache
def _index() -> tuple[list[dict], list[Counter], Counter, float]:
    notes, bags = [], []
    for path in sorted((config.ROOT / "knowledge").glob("*.md")):
        title, body = path.read_text(encoding="utf-8").split("\n", 1)
        notes.append({"id": path.stem, "title": title.lstrip("# "), "text": body.split("كلمات:")[0].strip()})
        bags.append(Counter(_tokens(title + " " + body)))
    frequency = Counter(term for bag in bags for term in bag)
    return notes, bags, frequency, sum(sum(b.values()) for b in bags) / max(1, len(bags))


def search(query: str, limit: int = 2) -> list[dict]:
    notes, bags, frequency, average = _index()
    terms, scored = set(_tokens(query)), []
    for note, bag in zip(notes, bags):
        size = sum(bag.values())
        score = sum(
            math.log(1 + (len(bags) - frequency[t] + 0.5) / (frequency[t] + 0.5))
            * bag[t] * 2.2 / (bag[t] + 1.2 * (0.25 + 0.75 * size / average))
            for t in terms if t in bag)
        if score:
            scored.append({**note, "score": round(score, 2)})
    return sorted(scored, key=lambda n: -n["score"])[:limit]
