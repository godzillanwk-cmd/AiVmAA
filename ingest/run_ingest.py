#!/usr/bin/env python3
"""
Extended ingest script: fetch page-level images, run Tesseract OCR, chunk text, and upsert chunks into Qdrant.
"""

import os
import time
import json
import argparse
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from PIL import Image
import pytesseract
from sentence_transformers import SentenceTransformer
from qdrant_client import QdrantClient
from qdrant_client.http.models import PointStruct

# Config via env
DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
USER_AGENT = os.environ.get("USER_AGENT", "cultural-vault-bot/1.0")
QDRANT_URL = os.environ.get("QDRANT_URL", "http://qdrant:6333")
COLLECTION = os.environ.get("COLLECTION_NAME", "documents")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "all-mpnet-base-v2")

# Local paths
RAW_DIR = DATA_DIR / "raw" / "loc_chronicling"
PAGES_DIR = DATA_DIR / "raw_pages"
CHUNKS_DIR = DATA_DIR / "normalized_chunks"

# Ensure directories
RAW_DIR.mkdir(parents=True, exist_ok=True)
PAGES_DIR.mkdir(parents=True, exist_ok=True)
CHUNKS_DIR.mkdir(parents=True, exist_ok=True)

HEADERS = {"User-Agent": USER_AGENT}
BASE = "https://chroniclingamerica.loc.gov"
TITLES_URL = f"{BASE}/titles.json"

# Helpers: chunking text with overlap
def chunk_text(text, chunk_size=1200, overlap=200):
    if not text:
        return []
    chunks = []
    start = 0
    text_len = len(text)
    while start < text_len:
        end = start + chunk_size
        chunk = text[start:end]
        chunks.append(chunk.strip())
        start = end - overlap
        if start < 0:
            start = 0
    return chunks

def fetch_titles(query=None):
    if (RAW_DIR / "titles.json").exists():
        return json.loads((RAW_DIR / "titles.json").read_text(encoding="utf-8"))
    params = {}
    if query:
        params["terms"] = query
    r = requests.get(TITLES_URL, params=params, headers=HEADERS, timeout=30)
    r.raise_for_status()
    RAW_DIR.joinpath("titles.json").write_text(r.text, encoding="utf-8")
    return r.json()

def find_page_links_from_title(title_obj):
    candidate_links = set()
    url = title_obj.get("url")
    if not url:
        return list(candidate_links)
    if url.startswith("/"):
        url = urljoin(BASE, url)
    try:
        r = requests.get(url, headers=HEADERS, timeout=30)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "lxml")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if any(p in href for p in ["/pages/", "/issues", "/issue", "/page"]):
                full = urljoin(BASE, href)
                candidate_links.add(full)
            if re.search(r"\.(tif|tiff|jpe?g|png)$", href, flags=re.I):
                full = urljoin(BASE, href)
                candidate_links.add(full)
    except Exception as e:
        print("[ingest] warning: failed to fetch title page", url, e)
    return list(candidate_links)

def find_image_url_from_page(page_url):
    if re.search(r"\.(tif|tiff|jpe?g|png)$", page_url, flags=re.I):
        return page_url
    try:
        r = requests.get(page_url, headers=HEADERS, timeout=30)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "lxml")
        img = soup.find("img")
        if img and img.get("src"):
            return urljoin(page_url, img["src"])
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if re.search(r"\.(tif|tiff|jpe?g|png)$", href, flags=re.I):
                return urljoin(page_url, href)
    except Exception as e:
        print("[ingest] warning: failed to parse page", page_url, e)
    return None

def download_file(url, dest_path, max_retries=3):
    for attempt in range(1, max_retries + 1):
        try:
            r = requests.get(url, headers=HEADERS, stream=True, timeout=60)
            r.raise_for_status()
            with open(dest_path, "wb") as fh:
                for chunk in r.iter_content(chunk_size=8192):
                    fh.write(chunk)
            return True
        except Exception as e:
            print(f"[ingest] download attempt {attempt} failed for {url}: {e}")
            time.sleep(1 + attempt)
    return False

def ocr_image_to_text(image_path):
    try:
        img = Image.open(image_path)
        text_parts = []
        try:
            for i in range(getattr(img, "n_frames", 1)):
                img.seek(i)
                text = pytesseract.image_to_string(img, lang='eng')
                text_parts.append(text)
        except Exception:
            text_parts.append(pytesseract.image_to_string(img, lang='eng'))
        return "\n".join(text_parts)
    except Exception as e:
        print("[ingest] OCR failed for", image_path, e)
        return ""

def write_chunk_file(chunk_id, item_id, text, meta):
    out = CHUNKS_DIR / f"{chunk_id}.json"
    payload = {"chunk_id": chunk_id, "item_id": item_id, "text": text, "meta": meta}
    out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return out

def upsert_chunks_to_qdrant(chunks, qclient, model):
    points = []
    for c in chunks:
        emb = model.encode([c["text"]])[0].tolist()
        payload = {"item_id": c["item_id"], "meta": c["meta"], "text": c["text"][:2000]}
        p = PointStruct(id=c["chunk_id"], vector=emb, payload=payload)
        points.append(p)
        if len(points) >= 64:
            qclient.upsert(collection_name=COLLECTION, points=points)
            points = []
    if points:
        qclient.upsert(collection_name=COLLECTION, points=points)


def main():
    import argparse as _ap
    p = _ap.ArgumentParser()
    p.add_argument("--query", required=False, default=None)
    p.add_argument("--max-titles", type=int, default=10)
    p.add_argument("--max-pages-per-title", type=int, default=5)
    p.add_argument("--delay", type=float, default=1.0)
    args = p.parse_args()

    titles_json = fetch_titles(query=args.query)
    titles = titles_json.get("titles") or []
    if not titles:
        print("[ingest] no titles found")
        return

    print("[ingest] loading embedding model:", EMBED_MODEL)
    model = SentenceTransformer(EMBED_MODEL)
    qclient = QdrantClient(url=os.environ.get("QDRANT_URL", "http://localhost:6333"), prefer_grpc=False)
    try:
        qclient.get_collection(collection_name=COLLECTION)
    except Exception:
        dim = model.get_sentence_embedding_dimension()
        qclient.recreate_collection(collection_name=COLLECTION, vectors_config={"size": dim, "distance": "Cosine"})

    title_count = 0
    for t in titles:
        title_count += 1
        if title_count > args.max_titles:
            break
        item_id = t.get("lccn") or t.get("id") or f"title_{title_count}"
        page_links = find_page_links_from_title(t)
        if not page_links:
            time.sleep(args.delay)
            continue

        pages_processed = 0
        for page_link in page_links:
            if pages_processed >= args.max_pages_per_title:
                break
            img_url = find_image_url_from_page(page_link)
            if not img_url:
                continue
            parsed = urlparse(img_url)
            ext = Path(parsed.path).suffix or ".tif"
            safe_page_id = re.sub(r"[^0-9A-Za-z_-]", "_", page_link)[0:120]
            fname = PAGES_DIR / f"{item_id}__{safe_page_id}{ext}"
            fname.parent.mkdir(parents=True, exist_ok=True)
            if not fname.exists():
                ok = download_file(img_url, fname)
                if not ok:
                    continue

            text = ocr_image_to_text(fname)
            if not text.strip():
                pages_processed += 1
                time.sleep(args.delay)
                continue

            text_clean = re.sub(r'\s+', ' ', text).strip()
            chunks = chunk_text(text_clean, chunk_size=1200, overlap=200)
            chunk_objs = []
            for i, chunk in enumerate(chunks):
                chunk_id = f"{item_id}__{safe_page_id}__chunk{i}"
                meta = {"title": t.get("title"), "page_source": page_link, "image_url": img_url, "date_range": t.get("start_year")}
                write_chunk_file(chunk_id, item_id, chunk, meta)
                chunk_objs.append({"chunk_id": chunk_id, "item_id": item_id, "text": chunk, "meta": meta})
            try:
                upsert_chunks_to_qdrant(chunk_objs, qclient, model)
            except Exception as e:
                print("[ingest] Qdrant upsert failed:", e)

            pages_processed += 1
            time.sleep(args.delay)

if __name__ == "__main__":
    main()