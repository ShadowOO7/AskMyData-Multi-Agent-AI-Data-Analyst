"""
Business-term memory (ChromaDB), one collection per dataset.

The sales collection keeps the original name "business_terms" so an existing
chroma_data/ folder keeps working; other datasets use "business_terms_<name>".
ChromaDB is imported lazily: it is heavy, and the ablation can switch memory off.

Retrieval is filtered by distance (MAX_DISTANCE): an unrelated question gets no
context instead of the two least-bad matches. Set DEBUG_MEMORY=1 to print distances.
"""

import os
import re
from pathlib import Path

from app.datasets import get_dataset

_CHROMA_PATH = Path(os.environ.get("DATAPILOT_CHROMA_DIR") or Path(__file__).resolve().parent.parent / "chroma_data")
MAX_DISTANCE = 1.0


def _collection_name(dataset: str) -> str:
    return "business_terms" if dataset == "sales" else f"business_terms_{dataset}"


def _get_collection(dataset: str):
    import chromadb
    spec = get_dataset(dataset)
    client = chromadb.PersistentClient(path=str(_CHROMA_PATH))
    collection = client.get_or_create_collection(_collection_name(dataset))
    if collection.count() == 0:
        collection.add(ids=[t["id"] for t in spec.business_terms], documents=[t["text"] for t in spec.business_terms])
    return collection


_STOP = {"the", "and", "for", "are", "was", "our", "what", "which", "who", "how", "this", "that", "with", "from", "have", "has",
         "does", "your", "you", "per", "each", "all", "any", "can", "show", "give", "tell", "its", "not", "but", "than", "then",
         "there", "here", "when", "where", "these", "those", "they", "them", "their", "about", "also", "into", "only", "some",
         "such", "very", "will", "would", "could", "should", "been", "being", "were", "other", "more", "most", "many", "much",
         "every", "just", "get", "got", "many", "list", "number", "total", "average", "count", "table", "data"}


def _tokens(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z]+", text.lower()):
        if len(w) < 3 or w in _STOP:
            continue
        out.add(w[:-1] if len(w) > 4 and w.endswith("s") else w)
    return out


def _keyword_retrieve(question: str, notes, k: int) -> list[str]:
    """Dependency-free fallback used when ChromaDB is not installed (lean free hosting) or fails.
    Scores each note by shared content words; cruder than embeddings and can add a little noise."""
    q = _tokens(question)
    scored = []
    for i, t in enumerate(notes):
        score = len(q & _tokens(t["text"]))
        if score:
            scored.append((-score, i, t["text"]))
    return [text for _, _, text in sorted(scored)[:k]]


def retrieve_business_context(question: str, dataset: str = "sales", k: int = 2, max_distance: float = MAX_DISTANCE) -> list[str]:
    """Never raises: memory is an enhancement, so any failure degrades gracefully (ChromaDB, then keywords, then nothing)."""
    try:
        spec = get_dataset(dataset)
    except ValueError:
        return []
    if not spec.business_terms:                      # e.g. an uploaded file: no hand-written notes exist
        return []
    if os.getenv("DATAPILOT_MEMORY_BACKEND", "auto") != "keyword":
        try:
            collection = _get_collection(dataset)
            results = collection.query(query_texts=[question], n_results=k, include=["documents", "distances"])
            docs = results.get("documents", [[]])[0]
            distances = results.get("distances", [[]])[0]
            if os.getenv("DEBUG_MEMORY"):
                print(f"[memory:{dataset}] question={question!r} candidates={list(zip(docs, distances))}")
            return [doc for doc, dist in zip(docs, distances) if dist <= max_distance]
        except Exception:
            pass
    try:
        return _keyword_retrieve(question, spec.business_terms, k)
    except Exception:
        return []


def warm_up() -> None:
    """Download/cache the embedding model and seed every collection (used at Docker build time)."""
    from app.datasets import DATASETS
    for name in DATASETS:
        retrieve_business_context("warm up", dataset=name)
