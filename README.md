# RAG Pro — Full-Stack Retrieval-Augmented Generation

A 3-tier web app that lets you upload documents (PDF, TXT, CSV, PPTX), stores them as vector embeddings in ChromaDB, and answers questions about them using Google Gemini — grounded in your actual document content, not hallucinated.

**Architecture:**
```
React (:5173) → Spring Boot (:8080) → FastAPI (:8000) → ChromaDB + Gemini
```

**Request flow:** React sends user requests to Spring Boot, which proxies them to FastAPI. FastAPI does the real work — it chunks uploaded files, embeds them with SentenceTransformer, stores vectors in ChromaDB, and generates answers by retrieving relevant chunks and prompting Gemini with that context.

---

## Prerequisites

- **Python 3.11+** (for the FastAPI service)
- **Java 17+** (for Spring Boot — Java 23 works fine)
- **Node.js 18+** (for the React frontend)
- A **Google Gemini API key** (get one at https://aistudio.google.com/apikey)

---

## How to Run

You need **3 separate terminals**, one per service. Start them in this order.

---

### Terminal 1 — Python FastAPI Service (port 8000)

```powershell
cd python-service

# Create virtual environment (one-time)
python -m venv venv

# Activate it
venv\Scripts\activate

# Install dependencies (one-time, takes a few minutes)
pip install -r requirements.txt

# Set up your API key (one-time)
# Create a file called .env in python-service/ with:
#   GEMINI_API_KEY=your_actual_key_here

# Start the server
python app.py
```

**First run** downloads the SentenceTransformer model (~80 MB). After that, startup takes ~5 seconds.

You'll see:
```
=== Starting RAG Microservice ===
Loading embedding model: all-MiniLM-L6-v2
Model loaded successfully...
VectorDB initialized. Collection: documents
=== RAG Microservice ready ===
INFO:     Uvicorn running on http://0.0.0.0:8000
```

---

### Terminal 2 — Spring Boot Gateway (port 8080)

```powershell
cd spring-backend

# Start the server (downloads Maven + dependencies on first run)
.\mvnw.cmd spring-boot:run
```

You'll see:
```
Started RagApplication in X.XX seconds
```

---

### Terminal 3 — React Frontend (port 5173)

```powershell
cd react-frontend

# Install dependencies (one-time)
npm install

# Start the dev server
npm run dev
```

You'll see:
```
VITE vX.X.X  ready in XXX ms
➜  Local:   http://localhost:5173/
```

---

## Using the App

1. Open **http://localhost:5173** in your browser
2. **Upload** — Drag and drop files (.txt, .pdf, .csv, .pptx) onto the left panel
3. **Ask** — Type a question in the right panel and hit Enter/Send
4. The AI will find relevant passages from your uploaded documents and generate an answer

---

## Environment Variables

| Variable | File | Description |
|---|---|---|
| `GEMINI_API_KEY` | `python-service/.env` | Your Google Gemini API key |

> **Important:** Never commit `.env` to git. The `.env.example` file is a safe template to commit.

---

## Port Summary

| Service | Port | URL |
|---|---|---|
| FastAPI (Python) | 8000 | http://localhost:8000 |
| Spring Boot (Java) | 8080 | http://localhost:8080 |
| React (Vite) | 5173 | http://localhost:5173 |

---

## Project Structure

```
RagProJavaFSE/
├── python-service/              # Tier 1: FastAPI + RAG logic
│   ├── app.py                   # Endpoints: upload, ask, documents
│   ├── rag_core.py              # EmbeddingManager, VectorStore, RAGRetriever
│   ├── requirements.txt         # Python dependencies
│   ├── .env.example             # API key template
│   ├── .env                     # Your actual API key (git-ignored)
│   └── data/vector_store/       # ChromaDB persistent storage (auto-created)
│
├── spring-backend/              # Tier 2: Spring Boot proxy
│   ├── pom.xml                  # Maven config (spring-boot-starter-web only)
│   ├── mvnw.cmd                 # Maven wrapper (no Maven install needed)
│   └── src/main/java/com/ragpro/
│       ├── RagApplication.java  # Entry point
│       ├── AppConfig.java       # RestTemplate bean
│       └── RagController.java   # Proxy controller (upload/ask/documents)
│
├── react-frontend/              # Tier 3: React UI
│   └── src/
│       ├── App.jsx              # Two-panel layout + all logic
│       ├── App.css              # Component styles
│       ├── index.css            # Design tokens + global reset
│       └── main.jsx             # Vite entry point
│
├── reference/                   # Original notebook implementations (read-only)
└── README.md                    # This file
```

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `GEMINI_API_KEY not set` warning on FastAPI startup | Make sure `python-service/.env` exists and has your key |
| Spring Boot can't connect to FastAPI | Start FastAPI (Terminal 1) **before** Spring Boot |
| React shows network errors | Make sure both FastAPI and Spring Boot are running |
| Upload fails with large files | `application.properties` already sets 50MB limit |
| `mvnw.cmd` fails | Run directly: `java "-Dmaven.multiModuleProjectDirectory=." -cp ".mvn\wrapper\maven-wrapper.jar" org.apache.maven.wrapper.MavenWrapperMain spring-boot:run` |
