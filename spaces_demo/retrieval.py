"""Small, bounded BM25 index over plain text. No embeddings or disk database."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
import math
from pathlib import Path
import re

MAX_FILES = 3
MAX_FILE_BYTES = 256 * 1024
MAX_SESSION_CHARS = 100_000
MAX_CHUNKS = 240
CHUNK_CHARS = 700


def tokenize(text: str) -> list[str]:
    terms = re.findall(r"[a-z0-9_]+", text.lower())
    for part in re.findall(r"[\u4e00-\u9fff]+", text):
        terms.extend(part if len(part) == 1 else (part[i:i + 2] for i in range(len(part) - 1)))
    return terms


@dataclass(frozen=True)
class Chunk:
    id: str
    title: str
    content: str


def chunk_text(text: str, title: str, prefix: str) -> list[Chunk]:
    text = text.strip()
    return [Chunk(f"{prefix}-{i + 1}", title, text[start:start + CHUNK_CHARS])
            for i, start in enumerate(range(0, len(text), CHUNK_CHARS - 100))]


def builtin_chunks(directory: Path) -> tuple[Chunk, ...]:
    chunks = []
    for i, path in enumerate(sorted(directory.glob("*.md")), 1):
        content = path.read_text(encoding="utf-8")
        title = content.splitlines()[0].lstrip("# ").strip() or path.stem
        chunks.extend(chunk_text(content, title, f"demo{i}"))
    if not chunks:
        raise RuntimeError("缺少 demo_knowledge/*.md，请按部署说明上传完整文件。")
    return tuple(chunks)


def read_uploads(paths: list[str] | None) -> list[dict]:
    """Replace this session's documents; never write an uploaded file to the repo."""
    if len(paths or []) > MAX_FILES:
        raise ValueError(f"每次最多上传 {MAX_FILES} 个文件。")
    chunks, chars = [], 0
    for i, item in enumerate(paths or [], 1):
        path = Path(item)
        if path.suffix.lower() not in {".txt", ".md"}:
            raise ValueError("仅支持 UTF-8 编码的 .txt 和 .md 文件。")
        # Read at most limit + 1, even if a file changes after its size is checked.
        with path.open("rb") as stream:
            raw = stream.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError("单个文件不能超过 256 KiB。")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("文件不是 UTF-8 编码，请转换编码后上传。") from None
        if not text.strip() or "\x00" in text:
            raise ValueError("文件为空或不是纯文本。")
        chars += len(text)
        if chars > MAX_SESSION_CHARS:
            raise ValueError("本次上传总文字量不能超过 100,000 字符。")
        # Source labels are plain text and bounded; paths are never sent to the model.
        title = re.sub(r"[\r\n\x00-\x1f]", "", path.name)[:100]
        chunks.extend(chunk_text(text, title, f"upload{i}"))
        if len(chunks) > MAX_CHUNKS:
            raise ValueError("文档片段数量超限，请缩小文件。")
    return [asdict(chunk) for chunk in chunks]


class BM25Index:
    def __init__(self, chunks: list[Chunk] | tuple[Chunk, ...]):
        self.chunks = tuple(chunks)
        self.counts = tuple(Counter(tokenize(c.title + " " + c.content)) for c in chunks)
        self.lengths = tuple(sum(c.values()) for c in self.counts)
        self.avg_length = sum(self.lengths) / max(1, len(self.lengths)) or 1
        self.df = Counter(term for count in self.counts for term in count)

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        terms = set(tokenize(query[:2000]))
        scored = []
        for chunk, counts, length in zip(self.chunks, self.counts, self.lengths):
            score = 0.0
            for term in terms:
                frequency = counts[term]
                if frequency:
                    idf = math.log(1 + (len(self.chunks) - self.df[term] + .5) / (self.df[term] + .5))
                    score += idf * frequency * 2.5 / (frequency + 1.5 * (.25 + .75 * length / self.avg_length))
            if score > 0:
                scored.append({**asdict(chunk), "score": round(score, 4)})
        return sorted(scored, key=lambda item: (-item["score"], item["id"]))[:max(1, min(top_k, 5))]
