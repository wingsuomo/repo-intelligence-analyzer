"""Generated from deepwiki-open f216676 (MIT). See THIRD_PARTY_NOTICES.md."""

from .chunks_base import TextSplitter

class LineTrackingTextSplitter(TextSplitter):
    """TextSplitter that annotates each chunk with its 1-based start/end line.

    adalflow's ``TextSplitter`` deep-copies the parent ``meta_data`` once and shares
    that single dict across every chunk of the same document, so we first give each
    chunk its own copy before writing per-chunk line numbers. Token chunks are exact
    substrings of the parent text, so each chunk is located with an order-preserving
    substring search to compute its line range.
    """

    def call(self, documents):
        parent_text = {doc.id: (doc.text or "") for doc in documents}
        split_docs = super().call(documents)

        chunks_by_parent = {}
        for chunk in split_docs:
            chunks_by_parent.setdefault(chunk.parent_doc_id, []).append(chunk)

        for parent_id, chunks in chunks_by_parent.items():
            text = parent_text.get(parent_id, "")
            cursor = 0
            for chunk in sorted(chunks, key=lambda c: c.order):
                # Each chunk needs its own meta_data copy (the parent shares one dict).
                chunk.meta_data = dict(chunk.meta_data or {})
                pos = text.find(chunk.text, cursor)
                if pos == -1:
                    pos = text.find(chunk.text)  # fall back to a global search
                if pos == -1:
                    continue  # leave line numbers unset if the chunk can't be located
                start_line = text.count("\n", 0, pos) + 1
                end_line = start_line + chunk.text.count("\n")
                chunk.meta_data["start_line"] = start_line
                chunk.meta_data["end_line"] = end_line
                cursor = pos + 1
        return split_docs

def _locate_snippet(text: str, snippet: str) -> tuple[int, int] | None:
    """Find the 1-based line range of ``snippet`` inside ``text``.

    LLM-provided line numbers are unreliable, but the snippet is copied verbatim,
    so the true location is recovered by searching the real file.
    """
    snippet = snippet.strip("\n")
    if not snippet:
        return None
    pos = text.find(snippet)
    if pos != -1:
        start = text.count("\n", 0, pos) + 1
        return start, start + snippet.count("\n")
    # Fallback: anchor on the first non-blank line of the snippet.
    first = next((ln.strip() for ln in snippet.splitlines() if ln.strip()), "")
    if first:
        idx = text.find(first)
        if idx != -1:
            start = text.count("\n", 0, idx) + 1
            return start, start + snippet.count("\n")
    return None
