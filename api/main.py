#!/usr/bin/env python3

import os
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from qdrant_client import QdrantClient
from sentence_transformers import SentenceTransformer
import requests
from typing import List, Optional

QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")
LLM_API_URL = os.getenv("LLM_API_URL", "http://localhost:8080")
COLLECTION = os.getenv("COLLECTION_NAME", "documents")
DEFAULT_TOP_K = int(os.getenv("DEFAULT_TOP_K", "5"))

app = FastAPI(title="Cultural Vault API")

embed_model = SentenceTransformer("all-MiniLM-L6-v2")
qclient = QdrantClient(url=QDRANT_URL, prefer_grpc=False)

class Query(BaseModel):
    query: str
    top_k: Optional[int] = DEFAULT_TOP_K

class Snippet(BaseModel):
    id: str
    score: float
    text: str
    meta: dict

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/semantic_search", response_model=List[Snippet])
def semantic_search(q: Query):
    if not q.query:
        raise HTTPException(status_code=400, detail="Query is required")
    qvec = embed_model.encode(q.query).tolist()
    try:
        hits = qclient.search(collection_name=COLLECTION, query_vector=qvec, limit=q.top_k, with_payload=True)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Qdrant search error: {e}")

    results = []
    for h in hits:
        payload = h.payload or {}
        meta = payload.get("meta") or {}
        text = payload.get("text") or ""
        results.append(Snippet(id=str(h.id), score=h.score or 0.0, text=text, meta=meta))
    return results

@app.post("/ask")
def ask(q: Query):
    snippets = semantic_search(q)
    if not snippets:
        return {"answer": "", "snippets": []}

    prompt = "You are an assistant trained on African American historical documents. Use only the source snippets below and cite them.\n\n"
    for i, s in enumerate(snippets, start=1):
        prompt += f"[{i}] {s.meta.get('title') or s.meta.get('item_id')}\n{s.text}\n\n"
    prompt += f"Question: {q.query}\n\nAnswer:"

    try:
        resp = requests.post(f"{LLM_API_URL}/generate", json={"prompt": prompt, "max_tokens": 400}, timeout=30)
        resp.raise_for_status()
        gen = resp.json()
        answer = gen.get("text") or gen.get("generated_text") or gen.get("output") or str(gen)
    except Exception as e:
        return {"error": f"LLM error: {e}", "snippets": [s.dict() for s in snippets]}

    return {"answer": answer, "snippets": [s.dict() for s in snippets]}
