"""Create an isolated fact-vector cache for the F title ablation. No answer model."""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parent
ART = OUT.parent
ROOT = ART.parent
sys.path.insert(0, str(ROOT))
from project_demo.dataset import load_dataset
from project_demo.local_embedding import DIMENSIONS, LocalEmbedding, QUERY_INSTRUCTION
from project_demo.titled_facts import index_rows

RUNTIME = ROOT/'data/project_demo/v5-natural-runtime'
META = json.loads((ART/'eval-v5-bf-all20/manifest.json').read_text())
DS = load_dataset(next((ROOT.parent/'datasets').glob('*v5*')), 'app_focus')
INDEX = RUNTIME/'datasets'/DS.id/META['index']
CACHE = RUNTIME/'experiments'/'fact-title'/META['index']
QUESTIONS = [json.loads(s) for s in (DS.root/'evaluation/bf_all20/questions.jsonl').read_text().splitlines()]

def all_facts():
    with sqlite3.connect((INDEX/'knowledge.db').resolve().as_uri()+'?mode=ro', uri=True) as conn:
        facts = [dict(id=key, text=text, passage=passage)
                 for key, text, passage in index_rows(conn, DS.records)]
    assert DS.digest==META['digest']
    return facts

def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()

def encode(name, texts, model):
    key = digest(json.dumps(texts,ensure_ascii=False))
    directory = CACHE/name/key
    directory.mkdir(parents=True,exist_ok=True)
    chunks = []
    for i in range(0, len(texts), 24):
        path=directory/f'{i}.npy'
        if not path.exists():
            vectors=np.array(model._embed(texts[i:i+24]),dtype=np.float32)
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
                np.save(f, vectors)
            os.replace(f.name, path)
        chunks.append(np.load(path,allow_pickle=False))
        if i%120==0:print(name,i+len(chunks[-1]),'/',len(texts),flush=True)
    result=np.vstack(chunks)
    assert result.shape==(len(texts),DIMENSIONS) and np.isfinite(result).all()
    return result

def inputs():
    facts=all_facts()
    return facts,[f['passage'] for f in facts], [
        f"Instruct: {QUERY_INSTRUCTION}\nQuery:{q['question']}" for q in QUESTIONS]

if __name__=='__main__':
    facts,texts,queries=inputs()
    model=LocalEmbedding(RUNTIME/'models')
    encode('queries',queries,model)
    encode('title',texts,model)
