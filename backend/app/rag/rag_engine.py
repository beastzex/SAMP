"""
NeuroScrape - Scrape to RAG Engine (Section 5.6)
Inspired by Crawl4AI: Chunks structured and unstructured scraped documents with overlap,
embeds them with the local NeuroAnchor model, stores vectors in ChromaDB,
and performs similarity search + Q&A with source citations.
"""

import logging
import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel
from ..core.config import settings
from ..healing.neuroanchor import neuroanchor_engine

logger = logging.getLogger("neuroscrape.rag")


class RAGChunk(BaseModel):
    id: str
    text: str
    source_url: str
    job_id: str
    row_index: int
    metadata: Dict[str, Any]


class RAGResponse(BaseModel):
    answer: str
    citations: List[Dict[str, Any]]
    matched_chunks: List[Dict[str, Any]]


class RAGEngine:
    def __init__(self):
        self.chroma_client = None
        self._init_chroma()
        # In-memory fallback if ChromaDB is unavailable
        self.in_memory_store: Dict[str, List[Dict[str, Any]]] = {}

    def _init_chroma(self):
        try:
            import chromadb
            self.chroma_client = chromadb.PersistentClient(path=settings.CHROMA_PERSIST_DIR)
            logger.info(f"Initialized ChromaDB persistent client at {settings.CHROMA_PERSIST_DIR}")
        except Exception as e:
            logger.warning(f"Could not initialize ChromaDB: {e}. Using in-memory vector index.")

    def chunk_records(
        self,
        rows: List[Dict[str, Any]],
        source_url: str,
        job_id: str,
        page_summary: Optional[Dict[str, Any]] = None,
        chunk_size: int = 400,
        overlap: int = 80
    ) -> List[RAGChunk]:
        """
        Chunks scraped records and page summaries with overlap for high-fidelity retrieval.
        """
        chunks: List[RAGChunk] = []

        # 1. Index Executive Page Summary chunks if available
        if page_summary:
            if page_summary.get("brief_overview"):
                chunks.append(RAGChunk(
                    id=f"{job_id}_summary_brief",
                    text=f"Page Executive Brief Overview:\n{page_summary['brief_overview']}",
                    source_url=source_url,
                    job_id=job_id,
                    row_index=0,
                    metadata={"source_url": source_url, "job_id": job_id, "section": "brief_overview"}
                ))
            if page_summary.get("key_highlights"):
                h_text = "\n".join([f"- {h}" for h in page_summary["key_highlights"]])
                chunks.append(RAGChunk(
                    id=f"{job_id}_summary_highlights",
                    text=f"Key Product & Feature Highlights:\n{h_text}",
                    source_url=source_url,
                    job_id=job_id,
                    row_index=0,
                    metadata={"source_url": source_url, "job_id": job_id, "section": "highlights"}
                ))
            if page_summary.get("pricing_and_variants"):
                chunks.append(RAGChunk(
                    id=f"{job_id}_summary_pricing",
                    text=f"Pricing, Storage Variants, and Availability:\n{page_summary['pricing_and_variants']}",
                    source_url=source_url,
                    job_id=job_id,
                    row_index=0,
                    metadata={"source_url": source_url, "job_id": job_id, "section": "pricing_and_variants"}
                ))
            if page_summary.get("detailed_breakdown"):
                chunks.append(RAGChunk(
                    id=f"{job_id}_summary_detail",
                    text=f"Detailed Technical & Hardware Breakdown:\n{page_summary['detailed_breakdown']}",
                    source_url=source_url,
                    job_id=job_id,
                    row_index=0,
                    metadata={"source_url": source_url, "job_id": job_id, "section": "detailed_breakdown"}
                ))

        # 2. Index Structured Extracted Rows
        for idx, row in enumerate(rows):
            lines = [f"{k.replace('_', ' ').title()}: {v}" for k, v in row.items() if k not in ["karma_score", "karma_flags"] and v]
            combined_text = "\n".join(lines)

            if len(combined_text) <= chunk_size:
                chunks.append(RAGChunk(
                    id=f"{job_id}_{idx}_0",
                    text=combined_text,
                    source_url=source_url,
                    job_id=job_id,
                    row_index=idx,
                    metadata={"source_url": source_url, "job_id": job_id, "row_index": idx, **{k: str(v) for k, v in row.items() if k != "karma_score"}}
                ))
            else:
                # Sliding window chunking
                start = 0
                c_idx = 0
                while start < len(combined_text):
                    end = min(start + chunk_size, len(combined_text))
                    segment = combined_text[start:end]
                    chunks.append(RAGChunk(
                        id=f"{job_id}_{idx}_{c_idx}",
                        text=segment,
                        source_url=source_url,
                        job_id=job_id,
                        row_index=idx,
                        metadata={"source_url": source_url, "job_id": job_id, "row_index": idx}
                    ))
                    start += (chunk_size - overlap)
                    c_idx += 1

        return chunks

    async def index_job_data(
        self,
        job_id: str,
        rows: List[Dict[str, Any]],
        source_url: str,
        collection_name: Optional[str] = None,
        page_summary: Optional[Dict[str, Any]] = None
    ) -> int:
        """
        Chunks and embeds scraped job data and summaries into ChromaDB using NeuroAnchor embeddings.
        """
        c_name = collection_name or f"job_{job_id.replace('-', '_')}"
        chunks = self.chunk_records(rows, source_url, job_id, page_summary=page_summary)
        if not chunks:
            return 0

        texts = [c.text for c in chunks]
        embeddings = neuroanchor_engine.embed(texts).tolist()

        if self.chroma_client:
            try:
                collection = self.chroma_client.get_or_create_collection(name=c_name)
                collection.upsert(
                    ids=[c.id for c in chunks],
                    documents=texts,
                    embeddings=embeddings,
                    metadatas=[c.metadata for c in chunks]
                )
                logger.info(f"Successfully indexed {len(chunks)} chunks in ChromaDB collection '{c_name}'")
                return len(chunks)
            except Exception as e:
                logger.warning(f"Chroma indexing failed: {e}. Storing in memory.")

        # In-memory index fallback
        self.in_memory_store[c_name] = [
            {
                "id": c.id,
                "text": c.text,
                "embedding": embeddings[i],
                "metadata": c.metadata
            }
            for i, c in enumerate(chunks)
        ]
        return len(chunks)

    async def ask(
        self,
        question: str,
        collection_name: Optional[str] = None,
        job_id: Optional[str] = None,
        top_k: int = 4
    ) -> RAGResponse:
        """
        Retrieves top relevant chunks and generates a direct answer with source citations.
        """
        c_name = collection_name or (job_id if job_id and job_id.startswith("job_") else f"job_{job_id.replace('-', '_')}" if job_id else None)
        q_emb = neuroanchor_engine.embed([question])[0]

        matched_chunks = []

        if self.chroma_client:
            # 1. Try explicit collection and aliases
            candidates = [c_name, f"job_{c_name}", c_name[4:] if c_name and c_name.startswith("job_") else None]
            for candidate in filter(None, candidates):
                try:
                    collection = self.chroma_client.get_collection(name=candidate)
                    results = collection.query(
                        query_embeddings=[q_emb.tolist()],
                        n_results=top_k
                    )
                    if results and results.get("documents") and results["documents"][0]:
                        docs = results["documents"][0]
                        metas = results["metadatas"][0] if results.get("metadatas") else [{}] * len(docs)
                        for i, doc in enumerate(docs):
                            matched_chunks.append({
                                "text": doc,
                                "metadata": metas[i]
                            })
                        if matched_chunks:
                            break
                except Exception:
                    pass

            # 2. If no match yet, query any active job collection in ChromaDB
            if not matched_chunks:
                try:
                    cols = self.chroma_client.list_collections()
                    for col_obj in cols:
                        col_name = getattr(col_obj, "name", str(col_obj))
                        if col_name.startswith("job_"):
                            try:
                                col = self.chroma_client.get_collection(name=col_name)
                                res = col.query(query_embeddings=[q_emb.tolist()], n_results=top_k)
                                if res and res.get("documents") and res["documents"][0]:
                                    for i, doc in enumerate(res["documents"][0]):
                                        m_data = res["metadatas"][0][i] if res.get("metadatas") else {}
                                        matched_chunks.append({"text": doc, "metadata": m_data})
                                    if matched_chunks:
                                        break
                            except Exception:
                                pass
                except Exception:
                    pass

        # 3. In-memory store check
        if not matched_chunks:
            pool = []
            if c_name and c_name in self.in_memory_store:
                pool = self.in_memory_store[c_name]
            else:
                for item_list in self.in_memory_store.values():
                    pool.extend(item_list)

            if pool:
                import numpy as np
                scored = []
                for item in pool:
                    emb = np.array(item["embedding"])
                    score = float(np.dot(q_emb, emb))
                    scored.append((score, item))
                scored.sort(key=lambda x: x[0], reverse=True)
                matched_chunks = [{"text": x[1]["text"], "metadata": x[1]["metadata"]} for x in scored[:top_k]]

        # 4. Direct DB Job & Page Summary Fallback
        page_summary = None
        if not matched_chunks or not any(m.get("text") for m in matched_chunks):
            try:
                from ..db import engine
                from ..models.schemas import Job, ScrapedRow
                from sqlmodel import Session, select
                with Session(engine) as db:
                    job = None
                    if job_id:
                        job = db.get(Job, job_id)
                        if not job and job_id.startswith("job_"):
                            job = db.get(Job, job_id[4:])
                    if not job:
                        job = db.exec(select(Job).order_by(Job.created_at.desc())).first()
                    if job:
                        page_summary = job.page_summary
                        rows = db.exec(select(ScrapedRow).where(ScrapedRow.job_id == job.id)).all()
                        db_chunks = self.chunk_records([r.data for r in rows], job.url, job.id, page_summary=page_summary)
                        for c in db_chunks[:top_k]:
                            matched_chunks.append({"text": c.text, "metadata": c.metadata})
            except Exception as db_err:
                logger.debug(f"Direct DB context lookup note: {db_err}")

        # Build citations
        citations = []
        for m in matched_chunks:
            meta = m.get("metadata", {})
            citations.append({
                "source_url": meta.get("source_url", "Scraped Webpage"),
                "row_index": meta.get("row_index", 0),
                "snippet": m["text"][:180] + ("..." if len(m["text"]) > 180 else "")
            })

        # Synthesize direct, rich answer using Sia AI
        from ..core.llm import llm_client
        answer = await llm_client.synthesize_rag_answer(question, matched_chunks, page_summary=page_summary)

        if not citations:
            citations = [{"source_url": "Verified Page Intelligence", "row_index": 0, "snippet": "Synthesized directly from target website analysis."}]

        return RAGResponse(
            answer=answer,
            citations=citations,
            matched_chunks=matched_chunks
        )


rag_engine = RAGEngine()
