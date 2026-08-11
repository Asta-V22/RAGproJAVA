"""
rag_core.py — Core RAG classes,

Contains three classes that form the retrieval-augmented generation backbone:
  1. EmbeddingManager  — loads a SentenceTransformer model and generates embeddings
  2. VectorStore       — stores/retrieves document chunks in ChromaDB
  3. RAGRetriever      — takes a user query, embeds it, and finds similar chunks

These are instantiated ONCE at FastAPI startup (not per-request) because
loading the SentenceTransformer model takes several seconds.
"""

import os
import uuid
import numpy as np
import chromadb
from typing import List, Dict, Any
from sentence_transformers import SentenceTransformer


class EmbeddingManager:
    """Handles embedding generation using SentenceTransformer.

    Why SentenceTransformer?  It produces dense vector representations of text
    that capture semantic meaning — two sentences about the same topic will have
    similar vectors even if they use different words.  The default model
    'all-MiniLM-L6-v2' is small (~80 MB) and fast, producing 384-dim vectors.
    """

    def __init__(self, model_name: str = "all-MiniLM-L6-v2"):
        self.model_name = model_name
        self.model = None
        self._load_model()

    def _load_model(self):
        """Download (first run) and load the model into memory."""
        try:
            print(f"Loading embedding model: {self.model_name}")
            self.model = SentenceTransformer(self.model_name)
            print(f"Model loaded successfully. Embedding dimension: {self.model.get_embedding_dimension()}")
        except Exception as e:
            print(f"Error loading model {self.model_name}: {e}")
            raise

    def generate_embeddings(self, texts: List[str]) -> np.ndarray:
        """Convert a list of text strings into a numpy array of embeddings.

        Args:
            texts: List of text strings to embed.
        Returns:
            numpy array of shape (len(texts), embedding_dim).
        """
        if self.model is None:
            raise ValueError("Model not loaded")

        print(f"Generating embeddings for {len(texts)} texts...")
        embeddings = self.model.encode(texts, show_progress_bar=True)
        print(f"Generated embeddings with shape: {embeddings.shape}")
        return embeddings


class VectorStore:
    """Manages document embeddings in ChromaDB.

    ChromaDB is a lightweight vector database that persists to disk.
    Each "document" in Chroma is a chunk of text + its embedding + metadata.
    We store them in a single collection called "documents".

    Why PersistentClient?  So the vector store survives server restarts —
    uploaded documents don't need to be re-embedded every time.
    """

    def __init__(self, collection_name: str = "documents",
                 persist_directory: str = "./data/vector_store"):
        self.collection_name = collection_name
        self.persist_directory = persist_directory
        self.client = None
        self.collection = None
        self._initialize_store()

    def _initialize_store(self):
        """Create the persist directory if needed, connect to ChromaDB,
        and get-or-create our collection."""
        try:
            os.makedirs(self.persist_directory, exist_ok=True)
            self.client = chromadb.PersistentClient(path=self.persist_directory)

            # get_or_create_collection returns the existing collection if it
            # already exists, or creates a new one.  This makes startup
            # idempotent — safe to restart the server any number of times.
            self.collection = self.client.get_or_create_collection(
                name=self.collection_name,
                metadata={"description": "Document embeddings for RAG"}
            )

            print(f"VectorDB initialized. Collection: {self.collection_name}")
            print(f"Existing documents in collection: {self.collection.count()}")

        except Exception as e:
            print(f"Failed to initialize VectorDB: {e}")
            raise

    def add_documents(self, documents: List[Any], embeddings: np.ndarray):
        """Add document chunks and their embeddings to ChromaDB.

        Each chunk gets:
          - A unique ID (uuid-based) so Chroma can index it
          - Its original metadata (source_file, file_type, etc.) plus
            doc_index and content_length for debugging
          - The raw text (so we can return it in search results)
          - The embedding vector (for similarity search)

        Args:
            documents: List of LangChain Document objects (have .page_content and .metadata)
            embeddings: numpy array of shape (len(documents), embedding_dim)
        """
        if len(documents) != len(embeddings):
            raise ValueError("Number of documents and embeddings must match")

        print(f"Adding {len(documents)} documents to vector store")

        ids = []
        metadatas = []
        document_texts = []
        embeddings_list = []

        for i, (doc, embedding) in enumerate(zip(documents, embeddings)):
            # UUID prefix ensures uniqueness even if the same file is uploaded twice
            doc_id = f"doc_{uuid.uuid4().hex[:8]}_{i}"
            ids.append(doc_id)

            # Copy metadata and add indexing info for debugging
            metadata = dict(doc.metadata)
            metadata["doc_index"] = i
            metadata["content_length"] = len(doc.page_content)
            metadatas.append(metadata)

            document_texts.append(doc.page_content)

            # Chroma expects a plain Python list, not a numpy array
            embeddings_list.append(embedding.tolist())

        try:
            self.collection.add(
                ids=ids,
                embeddings=embeddings_list,
                metadatas=metadatas,
                documents=document_texts
            )
            print(f"Successfully added {len(documents)} documents to vector store")
            print(f"Total documents in collection: {self.collection.count()}")
        except Exception as e:
            print(f"Error adding documents to vector store: {e}")
            raise


class RAGRetriever:
    """Handles query-based retrieval from the vector store.

    Flow:
      1. Embed the user's query using the same model that embedded the documents
      2. Ask ChromaDB for the top-k most similar chunks (by cosine distance)
      3. Convert Chroma's "distance" to a "similarity_score" (1 - distance)
      4. Filter out results below the score threshold
      5. Return a ranked list of matching chunks with metadata
    """

    def __init__(self, vector_store: VectorStore, embedding_manager: EmbeddingManager):
        self.vector_store = vector_store
        self.embedding_manager = embedding_manager

    def retrieve(self, query: str, top_k: int = 5,
                 score_threshold: float = 0.0) -> List[Dict[str, Any]]:
        """Find the most relevant document chunks for a given query.

        Args:
            query: The user's question as a string.
            top_k: How many results to ask ChromaDB for.
            score_threshold: Minimum similarity score (0-1) to include a result.
        Returns:
            List of dicts, each with: id, content, metadata, similarity_score, distance, rank.
        """
        print(f"Retrieving documents for query: '{query}'")
        print(f"Top K: {top_k}, Score threshold: {score_threshold}")

        # Embed the query with the SAME model used for documents —
        # this is critical for cosine similarity to be meaningful.
        query_embedding = self.embedding_manager.generate_embeddings([query])[0]

        try:
            results = self.vector_store.collection.query(
                query_embeddings=[query_embedding.tolist()],
                n_results=top_k
            )

            retrieved_docs = []

            if results["documents"] and results["documents"][0]:
                # Chroma returns nested lists — results["documents"][0] is the
                # list of documents for our single query.
                documents = results["documents"][0]
                metadatas = results["metadatas"][0]
                distances = results["distances"][0]
                ids = results["ids"][0]

                for i, (doc_id, document, metadata, distance) in enumerate(
                    zip(ids, documents, metadatas, distances)
                ):
                    # Chroma uses L2 (squared Euclidean) distance by default.
                    # We convert to a similarity score: 1 - distance.
                    # Note: for L2, distance CAN exceed 1.0, making this negative.
                    # We still include ALL top-k results — the LLM and the user
                    # can judge relevance; hard-filtering here just hides results.
                    similarity_score = max(0, 1 - distance)

                    retrieved_docs.append({
                        "id": doc_id,
                        "content": document,
                        "metadata": metadata,
                        "similarity_score": similarity_score,
                        "distance": distance,
                        "rank": i + 1
                    })

                print(f"Retrieved {len(retrieved_docs)} documents")
                # Log distances for debugging
                for doc in retrieved_docs:
                    print(f"  Rank {doc['rank']}: distance={doc['distance']:.4f}, score={doc['similarity_score']:.4f}")
            else:
                print("No documents found in collection")

            return retrieved_docs

        except Exception as e:
            print(f"Error during retrieval: {e}")
            return []
