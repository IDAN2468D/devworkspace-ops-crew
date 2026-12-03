import ast
import re
from dataclasses import dataclass

CHILD_MIN_TOKENS = 250
CHILD_MAX_TOKENS = 400
CHILD_OVERLAP_TOKENS = 40
PARENT_MAX_TOKENS = 1500

_MD_HEADER_RE = re.compile(r"^(#{1,3})\s+(.+)$")
_TOKEN_RE = re.compile(r"\S+")


@dataclass(frozen=True)
class ChildChunk:
    chunk_id: str
    parent_id: str
    chunk_index: int
    section_title: str
    text: str
    parent_text: str


def estimate_tokens(text: str) -> int:
    """Fast deterministic whitespace-token estimator."""
    return len(_TOKEN_RE.findall(text))


def _split_tokens(text: str, max_tokens: int, overlap_tokens: int = 0) -> list[str]:
    tokens = _TOKEN_RE.findall(text)
    if not tokens:
        return []
    if len(tokens) <= max_tokens:
        return [text.strip()]
    step = max(1, max_tokens - overlap_tokens)
    parts: list[str] = []
    for start in range(0, len(tokens), step):
        window = tokens[start : start + max_tokens]
        if window:
            parts.append(" ".join(window))
        if start + max_tokens >= len(tokens):
            break
    return parts


def _is_python_document(title: str, content: str) -> bool:
    if title.lower().endswith(".py"):
        return True
    stripped = content.lstrip()
    return stripped.startswith(("def ", "async def ", "class ", "import ", "from "))


def _is_markdown_document(title: str, content: str) -> bool:
    if title.lower().endswith(".md"):
        return True
    return any(_MD_HEADER_RE.match(line) for line in content.splitlines())


def _split_markdown_parents(content: str) -> list[tuple[str, str]]:
    """Split Markdown by H1/H2/H3 headers into (section_title, section_text) parent blocks."""
    sections: list[tuple[str, str]] = []
    current_title = "Document"
    buffer: list[str] = []

    for line in content.splitlines():
        match = _MD_HEADER_RE.match(line)
        if match:
            if buffer:
                body = "\n".join(buffer).strip()
                if body:
                    sections.append((current_title, body))
                buffer = []
            current_title = match.group(2).strip()
            buffer.append(line)
        else:
            buffer.append(line)

    if buffer:
        body = "\n".join(buffer).strip()
        if body:
            sections.append((current_title, body))

    bounded: list[tuple[str, str]] = []
    for sec_title, sec_text in sections:
        if estimate_tokens(sec_text) <= PARENT_MAX_TOKENS:
            bounded.append((sec_title, sec_text))
        else:
            for idx, part in enumerate(_split_tokens(sec_text, PARENT_MAX_TOKENS, overlap_tokens=50)):
                suffix = f" (part {idx + 1})" if idx > 0 else ""
                bounded.append((f"{sec_title}{suffix}", part))
    return bounded


def _split_python_parents(content: str) -> list[tuple[str, str]]:
    """Split Python source code by top-level AST definitions (classes & functions)."""
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return [("Module", part) for part in _split_tokens(content, PARENT_MAX_TOKENS, overlap_tokens=50)]

    lines = content.splitlines()
    parents: list[tuple[str, str]] = []
    covered_lines: set[int] = set()

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = max(1, node.lineno)
            end = getattr(node, "end_lineno", start) or start
            block = "\n".join(lines[start - 1 : end]).strip()
            if block:
                covered_lines.update(range(start, end + 1))
                kind = "class" if isinstance(node, ast.ClassDef) else "def"
                for idx, part in enumerate(_split_tokens(block, PARENT_MAX_TOKENS, overlap_tokens=50)):
                    suffix = f" (part {idx + 1})" if idx > 0 else ""
                    parents.append((f"{kind} {node.name}{suffix}", part))

    preamble_lines = [
        line for idx, line in enumerate(lines, start=1) if idx not in covered_lines and line.strip()
    ]
    if preamble_lines and not parents:
        for part in _split_tokens("\n".join(preamble_lines), PARENT_MAX_TOKENS, overlap_tokens=50):
            parents.append(("Module", part))
    elif preamble_lines:
        preamble = "\n".join(preamble_lines).strip()
        if estimate_tokens(preamble) >= 10:
            parents.insert(0, ("Module Preamble", preamble))

    return parents


def _split_parent_into_children(parent_text: str) -> list[str]:
    """Split a parent block into 250-400 token child chunks."""
    total_tokens = estimate_tokens(parent_text)
    if total_tokens <= CHILD_MAX_TOKENS:
        return [parent_text.strip()]

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", parent_text) if p.strip()]
    children: list[str] = []
    current_parts: list[str] = []
    current_tokens = 0

    for para in paragraphs:
        para_tokens = estimate_tokens(para)
        if para_tokens > CHILD_MAX_TOKENS:
            if current_parts:
                children.append("\n\n".join(current_parts))
                current_parts, current_tokens = [], 0
            children.extend(_split_tokens(para, CHILD_MAX_TOKENS, overlap_tokens=CHILD_OVERLAP_TOKENS))
            continue

        if current_tokens + para_tokens > CHILD_MAX_TOKENS and current_tokens >= CHILD_MIN_TOKENS:
            children.append("\n\n".join(current_parts))
            current_parts = [para]
            current_tokens = para_tokens
        elif current_tokens + para_tokens > CHILD_MAX_TOKENS:
            if current_parts:
                children.append("\n\n".join(current_parts))
            current_parts = [para]
            current_tokens = para_tokens
        else:
            current_parts.append(para)
            current_tokens += para_tokens

    if current_parts:
        children.append("\n\n".join(current_parts))
    return children


def build_parent_child_chunks(doc_id: str, title: str, content: str) -> list[ChildChunk]:
    """Build Parent-Child chunks using Markdown headers, Python AST, or token windows."""
    cleaned = content.strip()
    if not cleaned:
        return []

    if _is_python_document(title, cleaned):
        parents = _split_python_parents(cleaned)
    elif _is_markdown_document(title, cleaned):
        parents = _split_markdown_parents(cleaned)
    else:
        parents = [
            (title or "Document", part)
            for part in _split_tokens(cleaned, PARENT_MAX_TOKENS, overlap_tokens=50)
        ]

    result: list[ChildChunk] = []
    global_idx = 0
    for p_idx, (sec_title, parent_text) in enumerate(parents):
        parent_id = f"{doc_id}::parent_{p_idx}"
        child_texts = _split_parent_into_children(parent_text)
        for child_text in child_texts:
            result.append(
                ChildChunk(
                    chunk_id=f"{doc_id}::chunk_{global_idx}",
                    parent_id=parent_id,
                    chunk_index=global_idx,
                    section_title=sec_title,
                    text=child_text,
                    parent_text=parent_text,
                )
            )
            global_idx += 1
    return result
