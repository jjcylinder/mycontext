"""Build an independent index and replay F with the original retrieval/packing code."""
import asyncio
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from project_demo.local_embedding import LocalEmbedding, MODEL_NAME, DIMENSIONS, QUERY_INSTRUCTION

# The standalone replay uses the frozen V5 embedding profile, including query formatting.
os.environ.update(KL_EMBED_MODEL=MODEL_NAME, KL_EMBEDDING_DIM=str(DIMENSIONS),
                  KL_EMBED_QUERY_INSTRUCTION=QUERY_INSTRUCTION, LITELLM_LOCAL_MODEL_COST_MAP='True')
from encode import ART, CACHE, DS, INDEX, META, OUT, QUESTIONS, ROOT, RUNTIME, digest, encode, inputs
from kl_graph.storage.vector_store import VectorPoint
from kl_graph.storage.zvec_vector_store import ZvecVectorStore
from kl_graph.ingest.embedder import Embedder
from project_demo import evidence_retrieval as retrieval
from project_demo.answer import AnswerModel
from project_demo.evidence_packing import pack
from project_demo.titled_facts import rank_vector, sidecar_path

os.environ['TIKTOKEN_CACHE_DIR'] = str(ROOT/'data/project_demo/tokenizers')

def read(path):
    return json.loads(path.read_text())

def save(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=1)+'\n')

def make_index(dest, facts, vectors, signature):
    meta=dict(dataset_digest=DS.digest,native_index=INDEX.name,model=MODEL_NAME,dimensions=DIMENSIONS,
              query_instruction=QUERY_INSTRUCTION,encoding_sha256=signature,fact_count=len(facts))
    if dest.exists():
        assert read(dest/'ready.json') == meta
        return
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work=Path(tmp)/'index'
        store=ZvecVectorStore(work,DIMENSIONS,collections=['facts'])
        try:
            points=[VectorPoint(f['id'],v.tolist(),{'fact_id':f['id']}) for f,v in zip(facts,vectors,strict=True)]
            store.upsert('facts',points)
            assert store.count('facts')==len(facts)
        finally:
            store.close()
        save(work/'ready.json',meta)
        try:
            work.rename(dest)
        except OSError:
            if not dest.exists() or read(dest/'ready.json')!=meta:
                raise

def original_vectors(facts):
    import numpy as np
    import zvec
    col=zvec.open(str(INDEX/'zvec_data/facts'),zvec.CollectionOption(read_only=True))
    keys=[ZvecVectorStore.stable_id_to_point_id(f['id']) for f in facts]
    docs=col.fetch(keys,output_fields=['fact_id'],include_vector=True)
    assert all(docs[k].fields['fact_id']==f['id'] for k,f in zip(keys,facts))
    return np.asarray([docs[k].vector('embedding') for k in keys],dtype=np.float32)

async def main(control):
    facts,texts,queries=inputs()
    embed=LocalEmbedding(RUNTIME/'models')
    query_vectors=encode('queries',queries,embed)
    if control:
        dest=CACHE/'control'
        vectors=original_vectors(facts)
    else:
        dest=sidecar_path(INDEX)
        vectors=encode('title',texts,embed)
    signature=digest(json.dumps([[f['id'],f['text'] if control else t] for f,t in zip(facts,texts)],ensure_ascii=False))
    make_index(dest,facts,vectors,signature)
    model=AnswerModel('',META['model'],'',32768,8192,1800,'','o200k_base')
    output=(CACHE/'control-inputs') if control else OUT
    output.mkdir(exist_ok=True)
    for row,vec in zip(QUESTIONS,query_vectors,strict=True):
        k=row['bf_id'];q=row['question'];vec=vec.tolist()
        if row['question_id']=='FG02':
            archive=read(ART/'eval-v5-fg-main10/FG02-retrieval.json')
            baseline=read(ART/'eval-v5-fg20-f-packing-offline/FG02.json')
        else:
            archive=read(ART/'eval-v5-bf20-f-hybrid'/f'{k}-retrieval.json')
            baseline=read(ART/'eval-v5-bf20-f-packing-offline'/f'{k}.json')
        with patch.object(retrieval,'query_original_vectors',AsyncMock(return_value=archive['vector'])):
            if control:
                ids=rank_vector(dest,vec,200)
                with patch.object(retrieval,'search',AsyncMock(return_value=ids)):
                    records,snap,audit=await retrieval.retrieve('http://unused',INDEX,DS,q,'项目A','F',DS.cutoff)
            else:
                with patch.object(Embedder,'aembed_one',AsyncMock(return_value=vec)) as query:
                    records,snap,audit=await retrieval.retrieve('http://unused',INDEX,DS,q,'项目A','F',DS.cutoff,fact_representation='title_text')
                    query.assert_awaited_once_with(q)
        assert audit['O']==archive['O'] and not snap.paths
        result=await pack(model,'F',q,'项目A',DS.cutoff,records,snap,shared_columns=True)
        assert result['input_tokens']<=8192
        archive_match=result['messages']==baseline['messages']
        last_attempt = {}
        for attempt in result['decisions']:
            last_attempt[attempt['source']] = attempt
        save(output/f'{k}.json',dict(case=k,fact_hits=audit['fact_hits'],O=audit['O'],T=audit['T'],intervals=result['intervals'],
             messages=result['messages'],input_tokens=result['input_tokens'],input_sha256=result['input_sha256'],
             last_attempt=last_attempt,matches_baseline=archive_match))
        print(k, 'matches archived baseline:',archive_match,flush=True)
    if not control:
        titles = [text.removesuffix(f['text']).removesuffix('\n')
                  for f, text in zip(facts, texts, strict=True)]
        save(OUT/'manifest.json',dict(**read(dest/'ready.json'),mode='F',corpus='V5 app_focus',query_set='BF01–BF20 revision 2',
             titled_facts=sum(bool(title) for title in titles),distinct_titles=len(set(titles)-{''}),
             backend='zvec HNSW cosine',depth=200,source_window=50,rrf_k=20,evidence_budget=8192,format='title + newline + original fact text'))
if __name__=='__main__':
    asyncio.run(main('--control' in sys.argv))
