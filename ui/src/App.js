import React, { useState } from "react";
import axios from "axios";

const API_BASE = process.env.REACT_APP_API_URL || "http://localhost:8000";

export default function App() {
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(5);
  const [snippets, setSnippets] = useState([]);
  const [answer, setAnswer] = useState(""
  const [loading, setLoading] = useState(false);

  const doSearch = async () => {
    setLoading(true);
    setAnswer("");
    setSnippets([]);
    try {
      const resp = await axios.post(`${API_BASE}/semantic_search`, { query, top_k: topK });
      setSnippets(resp.data);
    } catch (e) {
      console.error(e);
      alert("Search failed: " + (e?.response?.data?.detail || e.message));
    } finally {
      setLoading(false);
    }
  };

  const doAsk = async () => {
    setLoading(true);
    setAnswer("");
    try {
      const resp = await axios.post(`${API_BASE}/ask`, { query, top_k: topK });
      if (resp.data.answer) {
        setAnswer(resp.data.answer);
      } else if (resp.data.error) {
        setAnswer("LLM error: " + resp.data.error);
        if (resp.data.snippets) setSnippets(resp.data.snippets);
      } else {
        setAnswer(JSON.stringify(resp.data));
      }
    } catch (e) {
      console.error(e);
      setAnswer("Request failed: " + (e?.message || ""));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ maxWidth: 900, margin: "40px auto", fontFamily: "Arial, sans-serif" }}>
      <h1>Cultural Vault — Explorer</h1>
      <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
        <input
          style={{ flex: 1, padding: 8 }}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search for people, places, topics (e.g., 'Black newspapers Chicago 1900')"
        />
        <input style={{ width: 60, padding: 8 }} value={topK} onChange={(e) => setTopK(Number(e.target.value))} />
        <button onClick={doSearch} disabled={loading}>Search</button>
        <button onClick={doAsk} disabled={loading}>Ask</button>
      </div>

      {loading && <div>Loading…</div>}

      {answer && (
        <div style={{ background: "#f8f8f8", padding: 12, borderRadius: 6, marginBottom: 12 }}>
          <h3>Answer</h3>
          <div style={{ whiteSpace: "pre-wrap" }}>{answer}</div>
        </div>
      )}

      <div>
        <h3>Snippets</h3>
        {snippets.length === 0 && <div>No snippets yet</div>}
        {snippets.map((s) => (
          <div key={s.id} style={{ border: "1px solid #eee", padding: 8, marginBottom: 8 }}>
            <div style={{ fontSize: 12, color: "#666" }}>
              {s.meta?.title || s.meta?.item_id} — score: {Math.round(s.score * 100) / 100}
            </div>
            <div style={{ marginTop: 6, whiteSpace: "pre-wrap" }}>{s.text}</div>
          </div>
        ))}
      </div>
    </div>
  );
}