"""
app.py — FastAPI application that wraps the RAG pipeline as a web service.

This is the "brain" of the system. It exposes three endpoints:
  POST /rag/upload    — Upload files, chunk them, embed them, store in ChromaDB
  POST /rag/ask       — Ask a question, retrieve relevant chunks, generate an answer via Gemini
  GET  /rag/documents — List all uploaded files with their chunk counts

The heavy objects (embedding model, vector store, retriever, LLM) are created
ONCE at startup and reused across all requests — loading SentenceTransformer
takes ~5s, so we absolutely cannot do it per-request.

Data flow for a question:
  React → Spring Boot (:8080) → this service (:8000) → ChromaDB (local) + Gemini API
"""

import os
import tempfile
from typing import List

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from dotenv import load_dotenv

# LangChain document/text-splitting utilities
from langchain_core.documents import Document
from langchain_community.document_loaders import TextLoader, CSVLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter

# PDF conversion — turns PDF pages into markdown text
import pymupdf4llm

# PowerPoint text extraction
from pptx import Presentation

# Gemini LLM via LangChain
from langchain_google_genai import ChatGoogleGenerativeAI

# Our own RAG classes from the notebook
from rag_core import EmbeddingManager, VectorStore, RAGRetriever


# ---------------------------------------------------------------------------
# Load environment variables (.env must contain GEMINI_API_KEY)
# ---------------------------------------------------------------------------
load_dotenv()
gemini_api_key = os.getenv("GEMINI_API_KEY")

app = FastAPI(title="RAG Microservice", version="1.0.0")

# ---------------------------------------------------------------------------
# CORS — allow React dev server (:3000) and Spring Boot (:8080) to call us.
# During early development React talks directly to :8000; once Spring Boot is
# ready, React switches to :8080 which proxies here.
# ---------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173", "http://localhost:8080"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Global singletons — initialized once at startup, reused for every request.
# ---------------------------------------------------------------------------
embedding_manager = None
vector_store = None
rag_retriever = None
llm = None


@app.on_event("startup")
def startup():
    """Called once when the server starts.

    We create the heavy objects here so the first request doesn't pay the
    model-loading cost.  These are stored as module-level globals because
    FastAPI doesn't have a built-in "app state" pattern that's simpler
    than this.
    """
    global embedding_manager, vector_store, rag_retriever, llm

    print("=== Starting RAG Microservice ===")

    # 1. Load the embedding model (~80 MB download on first run)
    embedding_manager = EmbeddingManager()

    # 2. Connect to (or create) the ChromaDB vector store
    #    persist_directory is relative to where we run uvicorn from,
    #    which should be the python-service/ folder.
    vector_store = VectorStore(
        collection_name="documents",
        persist_directory="./data/vector_store"
    )

    # 3. Create the retriever (needs both the store and embedding model)
    rag_retriever = RAGRetriever(vector_store, embedding_manager)

    # 4. Create the Gemini LLM connection
    #    temperature=0.1 keeps answers focused and factual
    #    max_tokens=1024 prevents runaway responses
    if not gemini_api_key:
        print("WARNING: GEMINI_API_KEY not set — /rag/ask will fail")
    llm = ChatGoogleGenerativeAI(
        model="gemini-2.5-flash",
        google_api_key=gemini_api_key,
        temperature=0.1,
        max_tokens=1024
    )

    print("=== RAG Microservice ready ===")


# ---------------------------------------------------------------------------
# Text chunking — same settings as the original notebook
# ---------------------------------------------------------------------------
def chunk_documents(documents: List[Document]) -> List[Document]:
    """Split documents into smaller chunks for better retrieval.

    Why chunk?  Large documents dilute the embedding — a 10-page PDF about
    many topics will have a "blurry" embedding that doesn't match any
    specific question well.  Smaller chunks (~1000 chars) are more focused.

    chunk_overlap=200 means consecutive chunks share 200 characters,
    so we don't lose context at chunk boundaries.
    """
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=200,
        length_function=len,
        separators=["\n\n", "\n", " ", ""]  # try splitting at paragraph → line → word → char
    )
    chunks = splitter.split_documents(documents)
    print(f"Split {len(documents)} document(s) into {len(chunks)} chunks")
    return chunks


# ---------------------------------------------------------------------------
# File loaders — one function per file type.
# The .txt, .csv, .pdf loaders match the original notebook exactly.
# The .pptx loader is NEW (flagged below).
# ---------------------------------------------------------------------------

def load_txt(file_path: str, filename: str) -> List[Document]:
    """Load a .txt file using LangChain's TextLoader.
    Returns a list of Document objects (usually just one per file).
    """
    loader = TextLoader(file_path, encoding="utf-8")
    docs = loader.load()
    # Add source_file and file_type metadata to match PDF loader format
    for doc in docs:
        doc.metadata["source_file"] = filename
        doc.metadata["file_type"] = "txt"
    return docs


def load_csv(file_path: str, filename: str) -> List[Document]:
    """Load a .csv file using LangChain's CSVLoader.
    Each row becomes a separate Document with row metadata.
    """
    loader = CSVLoader(file_path)
    docs = loader.load()
    for doc in docs:
        doc.metadata["source_file"] = filename
        doc.metadata["file_type"] = "csv"
    return docs


def load_pdf(file_path: str, filename: str) -> List[Document]:
    """Load a .pdf file using pymupdf4llm — converts the entire PDF to
    markdown text and wraps it in a single Document.

    This is the exact approach from pdf_loader.ipynb: pymupdf4llm.to_markdown()
    produces clean markdown with headers, tables, etc. preserved.
    """
    markdown_text = pymupdf4llm.to_markdown(file_path)
    doc = Document(
        page_content=markdown_text,
        metadata={
            "source_file": filename,
            "file_type": "pdf"
        }
    )
    return [doc]


def load_pptx(file_path: str, filename: str) -> List[Document]:
    """Load a .pptx file using python-pptx.

    Iterates every slide, every shape, and pulls text from any shape
    that has a text_frame (text boxes, titles, content placeholders).
    All text is joined into one big string per file, then wrapped in a
    single Document — same pattern as the PDF loader above.

    Why one Document per file (not per slide)?  Keeps behavior consistent
    with the PDF loader and lets the chunker decide the optimal split points.
    """
    prs = Presentation(file_path)
    all_text = []

    for slide in prs.slides:
        for shape in slide.shapes:
            # Not all shapes have text — images, charts, etc. don't.
            # hasattr check avoids AttributeError on those shapes.
            if hasattr(shape, "text_frame"):
                text = shape.text_frame.text
                if text.strip():  # skip empty text frames
                    all_text.append(text)

    full_text = "\n".join(all_text)
    doc = Document(
        page_content=full_text,
        metadata={
            "source_file": filename,
            "file_type": "pptx"
        }
    )
    return [doc]


# Answer generation
def generate_answer(query: str, retrieved_docs: List[dict]) -> str:
    """Take the retrieved chunks, build a context block, and ask Gemini
    to answer the question using ONLY that context.

    Why "only from context"?  This is the core RAG idea — we ground the
    LLM's answer in our actual documents so it doesn't hallucinate.
    """
    # Join all retrieved chunk texts into one context string
    context = "\n\n".join([doc["content"] for doc in retrieved_docs])

    if not context:
        return "No relevant context found to answer the question."

    prompt = f"""Use the following context to answer the question concisely.
        Context:
        {context}

        Question: {query}

        Answer:
        """

    response = llm.invoke([prompt])
    return response.content


# Request/response models

class AskRequest(BaseModel):
    query: str
    top_k: int = 5


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.post("/rag/upload")
async def upload_files(files: List[UploadFile] = File(...)):
    """Accept one or more files, route each to the right loader by extension,
    chunk the text, generate embeddings, and store everything in ChromaDB.

    Why save to a temp file first?  LangChain's loaders expect a file path,
    not an in-memory buffer.  We write the uploaded bytes to a temp file,
    process it, then clean up.
    """
    results = []

    for file in files:
        filename = file.filename
        extension = os.path.splitext(filename)[1].lower()

        # Map file extension to the appropriate loader
        loader_map = {
            ".txt": load_txt,
            ".csv": load_csv,
            ".pdf": load_pdf,
            ".pptx": load_pptx,
        }

        if extension not in loader_map:
            results.append({
                "filename": filename,
                "error": f"Unsupported file type: {extension}"
            })
            continue

        # Save uploaded file to a temp location so loaders can read it by path
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=extension) as tmp:
                content = await file.read()
                tmp.write(content)
                tmp_path = tmp.name

            # 1. Load — produces LangChain Document objects
            documents = loader_map[extension](tmp_path, filename)

            # 2. Chunk — split into ~1000-char pieces
            chunks = chunk_documents(documents)

            if not chunks:
                results.append({
                    "filename": filename,
                    "file_type": extension.lstrip("."),
                    "chunks_added": 0
                })
                continue

            # 3. Embed — convert chunk text to vectors
            texts = [doc.page_content for doc in chunks]
            embeddings = embedding_manager.generate_embeddings(texts)

            # 4. Store — save chunks + embeddings in ChromaDB
            vector_store.add_documents(chunks, embeddings)

            results.append({
                "filename": filename,
                "file_type": extension.lstrip("."),
                "chunks_added": len(chunks)
            })

        except Exception as e:
            results.append({
                "filename": filename,
                "error": str(e)
            })

        finally:
            # Clean up the temp file
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)

    return results


@app.post("/rag/ask")
async def ask_question(request: AskRequest):
    """Take a user question, retrieve the most relevant chunks from ChromaDB,
    and generate an answer using Gemini.

    Returns the answer plus the source chunks (truncated to ~300 chars each
    so the UI isn't flooded with full document text).
    """
    if not request.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty")

    # Retrieve relevant chunks from the vector store
    retrieved = rag_retriever.retrieve(request.query, top_k=request.top_k)

    # Generate an answer grounded in the retrieved context
    answer = generate_answer(request.query, retrieved)

    # Build the sources list for the response — truncate content to ~300 chars
    # because the UI only shows a preview snippet, not the full chunk.
    sources = []
    for doc in retrieved:
        content = doc["content"]
        truncated = content[:300] + "..." if len(content) > 300 else content
        sources.append({
            "content": truncated,
            "source_file": doc["metadata"].get("source_file", "unknown"),
            "similarity_score": round(doc["similarity_score"], 4),
            "rank": doc["rank"]
        })

    return {
        "answer": answer,
        "sources": sources
    }


@app.get("/rag/documents")
async def list_documents():
    """Return a list of distinct source files in the collection, each with
    its chunk count.

    ChromaDB has no native "GROUP BY" or "DISTINCT" query, so we pull ALL
    metadata from the collection and aggregate in Python.  This is fine for
    hundreds/low thousands of chunks; for millions you'd want a different approach.
    """
    # Get all metadata from the collection (no embeddings or documents needed)
    all_data = vector_store.collection.get()

    # Count chunks per source_file
    file_counts = {}
    if all_data["metadatas"]:
        for metadata in all_data["metadatas"]:
            source = metadata.get("source_file", "unknown")
            file_counts[source] = file_counts.get(source, 0) + 1

    # Convert to a list of objects for the API response
    documents = [
        {"source_file": name, "chunk_count": count}
        for name, count in file_counts.items()
    ]

    return {"documents": documents}


# ---------------------------------------------------------------------------
# Entry point — run with: python app.py  (or: uvicorn app:app --reload)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
