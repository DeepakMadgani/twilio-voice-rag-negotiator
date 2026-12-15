import { useEffect, useState } from "react";
import { FileUp, Search } from "lucide-react";
import { api } from "../api";
import type { DisputeCase, PolicyClause } from "../types";

interface Props {
  cases: DisputeCase[];
  activeCaseId: string;
  onSelectCase: (id: string) => void;
}

export function PolicyVaultPage({ cases, activeCaseId, onSelectCase }: Props) {
  const [detail, setDetail] = useState<DisputeCase | null>(null);
  const [policyTitle, setPolicyTitle] = useState("");
  const [policyText, setPolicyText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [query, setQuery] = useState("broadband outage credit");
  const [matches, setMatches] = useState<PolicyClause[]>([]);

  useEffect(() => {
    if (!activeCaseId) return;
    api.getCase(activeCaseId).then((c) => {
      setDetail(c);
      setPolicyTitle(c.policy_title);
      setMatches([]);
    });
  }, [activeCaseId]);

  async function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!activeCaseId) return;
    setSaving(true);
    setStatusMsg("");
    try {
      const res = await api.uploadPolicy(activeCaseId, policyTitle || "Updated Policy", policyText, file);
      const updated = await api.getCase(activeCaseId);
      setDetail(updated);
      setStatusMsg(`Indexed ${res.clauses.length} clauses for ${activeCaseId}.`);
      setFile(null);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setSaving(false);
    }
  }

  async function runRagTest(e: React.FormEvent) {
    e.preventDefault();
    if (!activeCaseId || !query.trim()) return;
    const res = await api.queryVault(activeCaseId, query);
    setMatches(res.matches);
  }

  return (
    <div className="page-wrap">
      <div className="row-between">
        <div>
          <div className="page-kicker">GROUNDED RAG SOURCE</div>
          <h1 className="page-title">Policy vault.</h1>
          <p className="page-subtitle">
            Upload a contract PDF or paste agreement sections. AdvocateCall cites exact section IDs during live calls.
          </p>
        </div>
        <select
          className="select"
          style={{ width: 320 }}
          value={activeCaseId}
          onChange={(e) => onSelectCase(e.target.value)}
        >
          {cases.map((c) => (
            <option key={c.case_id} value={c.case_id}>
              {c.case_id} — {c.title}
            </option>
          ))}
        </select>
      </div>

      <div className="two-col" style={{ marginBottom: 18 }}>
        <form className="card stack-sm" onSubmit={handleUpload}>
          <div className="card-title">Index contract or billing terms</div>
          <p className="card-sub">Supports PDF upload or plain text with section markers (§2.1, §4.2).</p>
          <input
            className="input"
            placeholder="Document title"
            value={policyTitle}
            onChange={(e) => setPolicyTitle(e.target.value)}
          />
          <input
            type="file"
            accept=".pdf,.txt"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
          <textarea
            className="textarea"
            rows={5}
            placeholder="Or paste clauses here (one per line)..."
            value={policyText}
            onChange={(e) => setPolicyText(e.target.value)}
          />
          <div className="row-between">
            <button className="btn btn-primary" type="submit" disabled={saving}>
              <FileUp size={14} />
              {saving ? "Indexing..." : "Replace & index clauses"}
            </button>
            {statusMsg && <span className="pill green">{statusMsg}</span>}
          </div>
        </form>

        <div className="card stack-sm">
          <div className="card-title">Live BM25 RAG retrieval probe</div>
          <p className="card-sub">
            Simulate what a support rep says and inspect which policy clauses rank highest.
          </p>
          <form onSubmit={runRagTest} style={{ display: "flex", gap: 8 }}>
            <input
              className="input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="e.g. We cannot waive late fees or outage downtime"
            />
            <button className="btn btn-primary" type="submit">
              <Search size={14} /> Probe
            </button>
          </form>

          {matches.length === 0 ? (
            <div style={{ fontSize: 13, color: "var(--ink-muted)", paddingTop: 6 }}>
              Run a probe to verify exact section retrieval scores before starting the call.
            </div>
          ) : (
            matches.map((m) => (
              <div className="clause-item cited" key={m.clause_id}>
                <div className="row-between">
                  <span className="clause-sec">
                    {m.section} · {m.title}
                  </span>
                  <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                    score {m.score}
                  </span>
                </div>
                <div style={{ fontSize: 13, marginTop: 4 }}>{m.text}</div>
              </div>
            ))
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-title">
          Indexed clauses — {detail?.policy_title || "Loading..."}
        </div>
        <p className="card-sub">
          {detail?.clauses?.length ?? 0} structured clauses ready for real-time retrieval.
        </p>
        {(detail?.clauses || []).map((cl) => (
          <div className="clause-item" key={cl.clause_id}>
            <div className="row-between">
              <span className="clause-sec">
                {cl.section} — {cl.title}
              </span>
              <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                cited {cl.cited_count ?? 0}x
              </span>
            </div>
            <div style={{ fontSize: 13.5, marginTop: 5, color: "var(--ink-secondary)" }}>{cl.text}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
