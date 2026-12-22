"""
  * reads every supported file in data/policy/  (.md .txt .pdf .csv .xlsx)
  * different chunking per file type:
        .md   -> split by headers first (sections), then RecursiveCharacterTextSplitter
        .txt  -> RecursiveCharacterTextSplitter directly
        .pdf  -> page by page, then splitter
        .csv/.xlsx -> row -> dict -> "key: value" string, then splitter
  * chunk_size=600, chunk_overlap=60
  * incremental pipeline: SHA-256 hash cache (data/cache/ingestion_hash_cache.json)
        unchanged file -> skipped, changed file -> old chunks deleted + re-added, removed file -> chunks deleted
  * explicit chunk IDs  "<file>::chunk-<n>"  and batches of 100

"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import src.sqlite_compat  # noqa: F401,E402  (must be first)

import hashlib  # noqa: E402
import json  # noqa: E402

import pandas as pd  # noqa: E402
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from src.config import POLICY_DIR  # noqa: E402
from src.sop_store import get_sop_collection  # noqa: E402

SUPPORTED_EXTENSIONS = {".md", ".txt", ".pdf", ".csv", ".xlsx"}
CACHE_PATH = PROJECT_ROOT / "data" / "cache" / "ingestion_hash_cache.json"
BATCH_SIZE = 100

text_splitter = RecursiveCharacterTextSplitter(chunk_size=600, chunk_overlap=60)
md_header_splitter = MarkdownHeaderTextSplitter(
    headers_to_split_on=[("#", "h1"), ("##", "h2"), ("###", "h3")],
    strip_headers=False,  # keep the heading text inside the chunk -> better retrieval + citations
)


def parse_and_chunk(path: Path):
    ext = path.suffix.lower()
    if ext == ".md":
        sections = md_header_splitter.split_text(path.read_text(encoding="utf-8"))
        return text_splitter.split_documents(sections)
    if ext == ".txt":
        return text_splitter.create_documents([path.read_text(encoding="utf-8", errors="ignore")])
    if ext == ".pdf":
        chunks = []
        for page_no, page in enumerate(PdfReader(str(path)).pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                chunks += text_splitter.create_documents([text], metadatas=[{"page": page_no}])
        return chunks
    if ext in (".csv", ".xlsx"):
        df = pd.read_csv(path) if ext == ".csv" else pd.read_excel(path)
        chunks = []
        for row_no, row in enumerate(df.fillna("").to_dict(orient="records"), start=1):
            text = "; ".join(f"{k}: {v}" for k, v in row.items())
            chunks += text_splitter.create_documents([text], metadatas=[{"row": row_no}])
        return chunks
    return []


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_ingestion() -> int:
    collection = get_sop_collection()
    cache = json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {}
    if collection.count() == 0 and cache:
        print("Vector store is empty but a cache exists (fresh clone / cloud restart) -> full rebuild.")
        cache = {}

    POLICY_DIR.mkdir(parents=True, exist_ok=True)
    current = {
        p.relative_to(POLICY_DIR).as_posix(): p
        for p in sorted(POLICY_DIR.rglob("*"))
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    }
    print(f"Found {len(current)} supported file(s) in {POLICY_DIR.name}/")

    cache_modified = False

    # 1) files deleted since the last run -> remove their chunks
    for name in sorted(set(cache) - set(current)):
        collection.delete(where={"source_file": name})
        cache.pop(name, None)
        cache_modified = True
        print(f"  - removed {name}")

    # 2) new or modified files -> (re)embed
    for name, path in current.items():
        digest = file_hash(path)
        if cache.get(name) == digest:
            print(f"  = unchanged {name}")
            continue
        try:
            collection.delete(where={"source_file": name})       # drop old version of this file
            chunks = parse_and_chunk(path)
            if not chunks:
                print(f"  ! no text extracted from {name}")
                continue
            ids, docs, metas = [], [], []
            for idx, chunk in enumerate(chunks):
                meta = {k: v for k, v in chunk.metadata.items() if isinstance(v, (str, int, float, bool))}
                meta.update({
                    "source_file": name,
                    "format": path.suffix.lower().lstrip("."),
                    "doc_type": "compliance_asset",
                    "chunk_index": idx,
                })
                ids.append(f"{name}::chunk-{idx}")
                docs.append(chunk.page_content)
                metas.append(meta)
            for start in range(0, len(ids), BATCH_SIZE):
                end = start + BATCH_SIZE
                collection.upsert(ids=ids[start:end], documents=docs[start:end], metadatas=metas[start:end])
            cache[name] = digest
            cache_modified = True
            print(f"  + indexed {name}: {len(ids)} chunks")
        except Exception as exc:
            print(f"  x failed {name}: {exc} (not cached, will retry next run)")

    if cache_modified:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(cache, indent=2))
    else:
        print("Index already up to date.")
    total = collection.count()
    print(f"Total chunks in Chroma collection: {total}")
    return total


if __name__ == "__main__":
    run_ingestion()
    # quick retrieval check
    res = get_sop_collection().query(query_texts=["What are the temperature rules for fresh perishables?"], n_results=2)
    for doc, meta in zip(res["documents"][0], res["metadatas"][0]):
        print("\n---", meta.get("source_file"), "|", meta.get("h2", ""), "\n", doc[:300])
