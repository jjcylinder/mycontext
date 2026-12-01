"""Opt-in representation for the F fact index. Provenance and evidence use original text."""

from pathlib import Path


def fact_embedding_text(source_title: str | None, fact_text: str) -> str:
    title = (source_title or '').strip()
    return f"{title}\n{fact_text}" if title else fact_text


def index_rows(connection, records):
    """Pair each indexed fact with its own source title when provenance is unambiguous."""
    from collections import defaultdict
    from kl_graph.query.fact_evidence import source_facts

    sources = defaultdict(set)
    for fact in source_facts(connection, records, candidates=records):
        sources[fact['id']].update(fact['evidence_ids'])
    for fact_id, text in connection.execute('SELECT id, text FROM facts ORDER BY rowid'):
        keys = sources[fact_id]
        title = records[next(iter(keys))].get('title') if len(keys) == 1 else None
        yield fact_id, text, fact_embedding_text(title, text)


def sidecar_path(native_index: Path) -> Path:
    return native_index.parent / 'fact-title-v1' / native_index.name


def rank_vector(directory: Path, vector: list[float], depth: int) -> list[str]:
    """Read a separately built cosine HNSW index; never mutate the native graph."""
    import zvec

    collection = zvec.open(str(directory / 'facts'), zvec.CollectionOption(read_only=True))
    hits = collection.query(zvec.Query('embedding', vector=vector), topk=depth)
    return [row.fields['fact_id'] for row in sorted(hits, key=lambda row: (row.score, row.fields['fact_id']))]


async def search_titled_facts(native_index: Path, dataset_digest: str, question: str, depth: int) -> list[str]:
    import json

    from kl_graph.config import cfg
    from kl_graph.ingest.embedder import Embedder
    from .context import ContextUnavailable

    directory = sidecar_path(native_index)
    manifest = directory / 'ready.json'
    if not manifest.is_file():
        raise ContextUnavailable('标题事实索引尚未构建')
    meta = json.loads(manifest.read_text())
    config = cfg.services.embedding
    if (meta['dataset_digest'], meta['native_index'], meta['model'], meta['dimensions'], meta['query_instruction']) != (
        dataset_digest, native_index.name, config.model, config.dim, config.query_instruction
    ):
        raise ContextUnavailable('标题事实索引与数据集或向量模型配置不一致')
    vector = await Embedder().aembed_one(question)
    return rank_vector(directory, vector, depth)
