"""
Persistent ChromaDB collection for operational procedure documents.
* No account, no API key: data is saved in the folder data/chroma_db/
* Embeddings: Chroma's built-in free local model (all-MiniLM-L6-v2, ONNX, ~80 MB download on first use)
"""
import src.sqlite_compat  # noqa: F401  (must be first)

from src.config import CHROMA_DIR, SOP_COLLECTION

_collection = None  # cached per Python process (Streamlit reruns re-use it)


def get_sop_collection():
    global _collection
    if _collection is None:
        import chromadb
        from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

        CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(path=str(CHROMA_DIR))
        _collection = client.get_or_create_collection(
            name=SOP_COLLECTION,
            embedding_function=DefaultEmbeddingFunction(),
        )
    return _collection
