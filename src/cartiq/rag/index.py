"""Local vector index (ChromaDB) over the metric definitions and the glossary.

Each metric and each glossary section is one short document. A question is turned
into a vector by the same embedding model, and the closest documents are returned.

The collection name contains a hash of the content, so editing a YAML file or the
glossary automatically builds a fresh index on the next start.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import chromadb
import numpy as np
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

from cartiq.config import CHROMA_DIR, EMBEDDINGS, GLOSSARY_PATH
from cartiq.semantic.model import SemanticModel


@dataclass(frozen=True)
class Document:
    id: str
    kind: str  # "metric" or "glossary"
    title: str
    text: str


class HashEmbedding(EmbeddingFunction[Documents]):
    """Offline word-hashing embedding for tests and CI. It matches words, not meaning."""

    SIZE = 512

    def __init__(self) -> None:
        pass

    @staticmethod
    def name() -> str:
        return "cartiq-hash"

    def get_config(self) -> dict:
        return {}

    @staticmethod
    def build_from_config(config: dict) -> HashEmbedding:
        return HashEmbedding()

    def __call__(self, input: Documents) -> Embeddings:  # noqa: A002 (Chroma's name)
        vectors = []
        for text in input:
            vector = np.zeros(self.SIZE, dtype=np.float32)
            for word in re.findall(r"\w+", text.lower()):
                digest = hashlib.md5(word.encode()).digest()
                vector[int.from_bytes(digest[:4], "big") % self.SIZE] += 1
            vectors.append(vector / (np.linalg.norm(vector) or 1))
        return vectors


def glossary_documents(path: Path = GLOSSARY_PATH) -> list[Document]:
    """One document per '## heading' section."""
    sections = path.read_text(encoding="utf-8").split("\n## ")[1:]
    documents = []
    for section in sections:
        title, _, body = section.partition("\n")
        slug = re.sub(r"\W+", "-", title.strip().lower())
        documents.append(Document(f"glossary:{slug}", "glossary", title.strip(), body.strip()))
    return documents


def metric_documents(model: SemanticModel) -> list[Document]:
    return [
        Document(
            f"metric:{m.id}",
            "metric",
            m.name,
            f"{m.name}. {m.description} Also called: {', '.join(m.synonyms)}.",
        )
        for m in model.metrics.values()
    ]


class SearchIndex:
    def __init__(
        self,
        documents: list[Document],
        embeddings: str = EMBEDDINGS,
        persist_dir: Path | None = CHROMA_DIR,
    ) -> None:
        self._documents = {d.id: d for d in documents}
        if embeddings == "hash":
            function = HashEmbedding()
        else:
            from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

            function = ONNXMiniLM_L6_V2()
        settings = chromadb.Settings(anonymized_telemetry=False)
        client = (
            chromadb.PersistentClient(str(persist_dir), settings=settings)
            if persist_dir
            else chromadb.EphemeralClient(settings=settings)
        )
        content = embeddings + "".join(f"{d.id}{d.title}{d.text}" for d in documents)
        name = "cartiq-" + hashlib.sha256(content.encode()).hexdigest()[:16]
        self._collection = client.get_or_create_collection(
            name, embedding_function=function, configuration={"hnsw": {"space": "cosine"}}
        )
        if self._collection.count() != len(documents):
            self._collection.upsert(
                ids=[d.id for d in documents],
                documents=[f"{d.title}\n{d.text}" for d in documents],
                metadatas=[{"kind": d.kind} for d in documents],
            )

    def search(self, query: str, kind: str, limit: int = 3) -> list[Document]:
        """The `limit` documents of one kind closest in meaning to the query."""
        found = self._collection.query(query_texts=[query], n_results=limit, where={"kind": kind})
        return [self._documents[i] for i in found["ids"][0]]


def build_index(
    model: SemanticModel, embeddings: str = EMBEDDINGS, persist_dir: Path | None = CHROMA_DIR
) -> SearchIndex:
    return SearchIndex(metric_documents(model) + glossary_documents(), embeddings, persist_dir)
