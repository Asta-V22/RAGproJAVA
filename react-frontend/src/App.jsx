import { useState, useEffect, useRef } from 'react';
import './App.css';

/*
  App.jsx — Single-file React application for the RAG system.

  Two-panel layout:
    Left  → Document upload & list  (talks to GET/POST /api/documents, /api/upload)
    Right → Chat Q&A interface      (talks to POST /api/ask)

  All API calls go through the Spring Boot gateway on :8080.
  State management uses plain useState/useEffect — no Redux, no libraries.
*/

// Spring Boot gateway base URL — React (:3000) calls this, which proxies to FastAPI (:8000)
const API_BASE = 'http://localhost:8080/api';

function App() {
  // ---- Document panel state ----
  const [documents, setDocuments] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState(null); // {type: 'success'|'error', message: string}
  const [dragOver, setDragOver] = useState(false);

  // ---- Chat panel state ----
  const [messages, setMessages] = useState([]);         // [{role: 'user'|'assistant', content, sources?}]
  const [inputValue, setInputValue] = useState('');
  const [asking, setAsking] = useState(false);

  // Ref to auto-scroll chat to bottom
  const chatEndRef = useRef(null);
  const fileInputRef = useRef(null);

  // ---- Fetch document list on mount and after uploads ----
  useEffect(() => {
    fetchDocuments();
  }, []);

  // Auto-scroll chat when new messages arrive
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, asking]);

  // Clear upload status after 5 seconds
  useEffect(() => {
    if (uploadStatus) {
      const timer = setTimeout(() => setUploadStatus(null), 5000);
      return () => clearTimeout(timer);
    }
  }, [uploadStatus]);

  // ---- API calls ----

  async function fetchDocuments() {
    try {
      const res = await fetch(`${API_BASE}/documents`);
      const data = await res.json();
      setDocuments(data.documents || []);
    } catch (err) {
      console.error('Failed to fetch documents:', err);
    }
  }

  async function handleUpload(files) {
    if (!files || files.length === 0) return;

    setUploading(true);
    setUploadStatus(null);

    // Build a FormData with all selected files under the key "files"
    // which matches what Spring Boot's @RequestParam("files") expects
    const formData = new FormData();
    for (const file of files) {
      formData.append('files', file);
    }

    try {
      const res = await fetch(`${API_BASE}/upload`, {
        method: 'POST',
        body: formData,
        // Don't set Content-Type — browser sets it with the correct boundary
      });

      const data = await res.json();

      // Check if any file had an error
      const errors = data.filter(r => r.error);
      const successes = data.filter(r => !r.error);

      if (successes.length > 0) {
        const totalChunks = successes.reduce((sum, r) => sum + r.chunks_added, 0);
        setUploadStatus({
          type: 'success',
          message: `Uploaded ${successes.length} file(s) — ${totalChunks} chunks added`
        });
      }
      if (errors.length > 0) {
        setUploadStatus({
          type: 'error',
          message: `Failed: ${errors.map(e => e.filename).join(', ')}`
        });
      }

      // Refresh the document list to show new files
      fetchDocuments();
    } catch (err) {
      setUploadStatus({ type: 'error', message: `Upload failed: ${err.message}` });
    } finally {
      setUploading(false);
    }
  }

  async function handleAsk() {
    const query = inputValue.trim();
    if (!query || asking) return;

    // Add the user's message to the chat
    setMessages(prev => [...prev, { role: 'user', content: query }]);
    setInputValue('');
    setAsking(true);

    try {
      const res = await fetch(`${API_BASE}/ask`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query, top_k: 5 }),
      });

      const data = await res.json();

      // Add the assistant's response with sources
      setMessages(prev => [...prev, {
        role: 'assistant',
        content: data.answer || 'No answer received.',
        sources: data.sources || []
      }]);
    } catch (err) {
      setMessages(prev => [...prev, {
        role: 'assistant',
        content: `Error: ${err.message}`,
        sources: []
      }]);
    } finally {
      setAsking(false);
    }
  }

  // ---- Drag & drop handlers ----

  function handleDragOver(e) {
    e.preventDefault();
    setDragOver(true);
  }

  function handleDragLeave(e) {
    e.preventDefault();
    setDragOver(false);
  }

  function handleDrop(e) {
    e.preventDefault();
    setDragOver(false);
    const files = e.dataTransfer.files;
    handleUpload(files);
  }

  // ---- Helper: get file icon by extension ----
  function getFileIcon(filename) {
    const ext = filename.split('.').pop()?.toLowerCase();
    switch (ext) {
      case 'pdf':  return '📄';
      case 'txt':  return '📝';
      case 'csv':  return '📊';
      case 'pptx': return '📑';
      default:     return '📎';
    }
  }

  // ---- Helper: color-code similarity scores ----
  function getScoreClass(score) {
    if (score >= 0.5)  return 'high';
    if (score >= 0.25) return 'medium';
    return 'low';
  }

  // ---- Render ----
  return (
    <div className="app">
      {/* Header */}
      <header className="app-header">
        <span className="logo">RAG Pro</span>
        <span className="subtitle">Retrieval-Augmented Generation Pipeline</span>
      </header>

      <div className="app-body">
        {/* ============= LEFT PANEL: Documents ============= */}
        <div className="panel-left">
          <div className="panel-header">
            <h2>📁 Documents</h2>
          </div>

          {/* Upload zone — click or drag & drop */}
          <div
            className={`upload-zone ${dragOver ? 'drag-over' : ''}`}
            onClick={() => fileInputRef.current?.click()}
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
          >
            <div className="upload-icon">⬆️</div>
            <div className="upload-text">
              <strong>Click to upload</strong> or drag and drop
            </div>
            <div className="upload-formats">.txt, .pdf, .csv, .pptx</div>
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept=".txt,.pdf,.csv,.pptx"
              onChange={(e) => handleUpload(e.target.files)}
            />
          </div>

          {/* Upload progress spinner */}
          {uploading && (
            <div className="upload-spinner">
              <div className="spinner"></div>
              Uploading & embedding...
            </div>
          )}

          {/* Upload status toast */}
          {uploadStatus && (
            <div className={`upload-status ${uploadStatus.type}`}>
              {uploadStatus.message}
            </div>
          )}

          {/* Document list */}
          <div className="document-list">
            {documents.length === 0 ? (
              <div className="no-documents">
                No documents uploaded yet.<br />
                Upload files to get started.
              </div>
            ) : (
              documents.map((doc, i) => (
                <div key={i} className="document-item">
                  <span className="doc-icon">{getFileIcon(doc.source_file)}</span>
                  <span className="doc-name">{doc.source_file}</span>
                  <span className="chunk-badge">{doc.chunk_count} chunks</span>
                </div>
              ))
            )}
          </div>
        </div>

        {/* ============= RIGHT PANEL: Chat ============= */}
        <div className="panel-right">
          <div className="panel-header" style={{ background: 'var(--bg-secondary)', borderBottom: '1px solid var(--border)' }}>
            <h2>💬 Ask Questions</h2>
          </div>

          <div className="chat-messages">
            {messages.length === 0 && !asking && (
              <div className="chat-welcome">
                <div className="welcome-icon">🔍</div>
                <h3>Ask anything about your documents</h3>
                <p>Upload documents on the left, then ask questions here. The AI will find relevant passages and generate an answer.</p>
              </div>
            )}

            {messages.map((msg, i) => (
              <MessageBubble
                key={i}
                message={msg}
                getScoreClass={getScoreClass}
              />
            ))}

            {/* Typing indicator while waiting for answer */}
            {asking && (
              <div className="typing-indicator">
                <div className="typing-dots">
                  <span></span><span></span><span></span>
                </div>
                Thinking...
              </div>
            )}

            <div ref={chatEndRef} />
          </div>

          {/* Input area */}
          <div className="chat-input-area">
            <div className="chat-input-wrapper">
              <input
                type="text"
                placeholder="Ask a question about your documents..."
                value={inputValue}
                onChange={(e) => setInputValue(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleAsk()}
                disabled={asking}
              />
              <button
                className="send-button"
                onClick={handleAsk}
                disabled={asking || !inputValue.trim()}
              >
                Send
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

/*
  MessageBubble — Renders a single chat message (user or assistant).
  Assistant messages can have a collapsible "Sources" section.
*/
function MessageBubble({ message, getScoreClass }) {
  const [showSources, setShowSources] = useState(false);

  return (
    <div className={`message ${message.role}`}>
      <div className="message-bubble">
        {message.content}
      </div>

      {/* Sources toggle — only for assistant messages that have sources */}
      {message.role === 'assistant' && message.sources && message.sources.length > 0 && (
        <>
          <button
            className="sources-toggle"
            onClick={() => setShowSources(!showSources)}
          >
            {showSources ? '▼' : '▶'} {message.sources.length} source{message.sources.length !== 1 ? 's' : ''}
          </button>

          {showSources && (
            <div className="sources-list">
              {message.sources.map((src, i) => (
                <div key={i} className="source-card">
                  <div className="source-header">
                    <span className="source-file">{src.source_file}</span>
                    <span className={`source-score ${getScoreClass(src.similarity_score)}`}>
                      {(src.similarity_score * 100).toFixed(1)}%
                    </span>
                  </div>
                  <div className="source-content">{src.content}</div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default App;
