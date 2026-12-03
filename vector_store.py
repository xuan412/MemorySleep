"""长期记忆库。用 Chroma 存原文、摘要和摘要的向量。"""

import json
from functools import lru_cache
from uuid import uuid4

import chromadb
from filelock import FileLock

import config
import memory_systems
from embeddings import embed


@lru_cache(maxsize=8)
def _collection(db_dir):
    client = chromadb.PersistentClient(path=str(db_dir))
    return client.get_or_create_collection(
        name=config.VECTOR_COLLECTION,
        metadata={"hnsw:space": config.VECTOR_DISTANCE},
    )


def get_collection(system_id=None):
    return _collection(memory_systems.data_path(config.VECTOR_DB_DIR, system_id))


def write_lock():
    """同一时间只运行一次睡眠整理或清库。"""
    db_dir = memory_systems.data_path(config.VECTOR_DB_DIR)
    return FileLock(f"{db_dir}.lock")


def memory_count() -> int:
    return get_collection().count()


def search_similar(text: str, k: int) -> list:
    collection = get_collection()
    count = collection.count()
    if count == 0 or k <= 0:
        return []

    result = collection.query(query_embeddings=[embed(text)], n_results=min(k, count))
    hits = []
    for index, memory_id in enumerate(result["ids"][0]):
        hits.append({
            "id": memory_id,
            "summary": result["documents"][0][index],
            "metadata": result["metadatas"][0][index] or {},
            "similarity": 1 - result["distances"][0][index],
        })
    return hits


def all_memories(ids=None) -> list:
    if ids is not None and not ids:
        return []

    data = get_collection().get(ids=ids, include=["documents", "metadatas"])
    records = []
    for memory_id, summary, metadata in zip(data["ids"], data["documents"], data["metadatas"]):
        records.append({"id": memory_id, "summary": summary, "metadata": metadata or {}})
    return records


def find_repeat(summary: str):
    hits = search_similar(summary, k=1)
    if hits and hits[0]["similarity"] >= config.SIMILARITY_THRESHOLD:
        return hits[0]
    return None


def save_memory(summary: str, metadata: dict, memory_id=None) -> str:
    memory_id = memory_id or uuid4().hex
    embedding = embed(summary)
    get_collection().add(
        ids=[memory_id], embeddings=[embedding], documents=[summary], metadatas=[metadata],
    )
    return memory_id


def memory_occurrences(memory: dict) -> list:
    metadata = memory["metadata"]
    if metadata.get("occurrences"):
        return json.loads(metadata["occurrences"])
    return [{
        "id": memory["id"],
        "timestamp": metadata.get("timestamp", ""),
        "summary": memory["summary"],
        "raw_content": metadata.get("raw_content", ""),
    }]


def merge_memory(hit: dict, record: dict) -> None:
    """保留老编号，把两边的摘要、原文和时间一起保存。"""
    metadata = dict(hit["metadata"])
    occurrences = memory_occurrences(hit)
    occurrences.append({
        "id": record["id"],
        "timestamp": record.get("timestamp", ""),
        "summary": record["summary"],
        "raw_content": record.get("raw_content", ""),
    })

    summaries = []
    originals = []
    for item in occurrences:
        if item["summary"] not in summaries:
            summaries.append(item["summary"])
        if item["raw_content"] and item["raw_content"] not in originals:
            originals.append(item["raw_content"])

    summary = "\n".join(summaries)
    metadata["raw_content"] = "\n\n".join(originals)
    metadata["occurrences"] = json.dumps(occurrences, ensure_ascii=False)
    metadata["repeat_count"] = metadata.get("repeat_count", 1) + record.get("repeat_count", 1)
    metadata["timestamp"] = max(item["timestamp"] for item in occurrences)
    for field in config.SCORE_WEIGHTS:
        if field != "repeat":
            metadata[field] = max(metadata.get(field, 0), record.get(field, 0))

    embedding = embed(summary)
    get_collection().update(
        ids=[hit["id"]], embeddings=[embedding], documents=[summary], metadatas=[metadata],
    )


def clear_memories() -> int:
    """只删除当前长期记忆集合中的记录，保留集合配置。"""
    with write_lock():
        collection = get_collection()
        deleted = 0
        page_size = config.VECTOR_CLEAR_BATCH_SIZE
        while True:
            ids = collection.get(limit=page_size, include=[])["ids"]
            if not ids:
                return deleted
            collection.delete(ids=ids)
            deleted += len(ids)
