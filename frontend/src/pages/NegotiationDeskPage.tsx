import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Mic, MicOff, PhoneCall, PhoneOff, RefreshCw, Send, ShieldAlert, ShieldCheck, Volume2, VolumeX, Zap } from "lucide-react";
import { api, wsUrl } from "../api";
import type { DisputeCase, PresetScenario, TranscriptEvent } from "../types";
import { useTwilioVoice } from "../voice_sdk/useTwilioVoice";

interface Props {
  caseId: string;
  presets: PresetScenario[];
}

export function NegotiationDeskPage({ caseId, presets }: Props) {
  const [detail, setDetail] = useState<DisputeCase | null>(null);
  const [citedSections, setCitedSections] = useState<string[]>([]);
  const [repInput, setRepInput] = useState("");
  const [steerInput, setSteerInput] = useState("");
  const [pinInput, setPinInput] = useState("4829");
  const [smsPhone, setSmsPhone] = useState("");
  const [outboundPhone, setOutboundPhone] = useState("");
  const [guardMsg, setGuardMsg] = useState("");
  const [listeningMic, setListeningMic] = useState(false);
  const [uiWsLive, setUiWsLive] = useState(false);

  const voice = useTwilioVoice();
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const matchingPreset = useMemo(() => {
    if (!detail) return presets[0];
    return presets.find((p) => p.provider === detail.provider) ?? presets[0];
  }, [detail, presets]);

  const reloadCase = useCallback(async () => {
    if (!caseId) return;
    const latest = await api.getCase(caseId);
    setDetail(latest);
    const allCited = Array.from(
      new Set((latest.events || []).flatMap((ev) => ev.cited_sections || []))
    );
    if (allCited.length > 0) {
      setCitedSections(allCited.slice(-2));
    }
  }, [caseId]);

  useEffect(() => {
    reloadCase();
  }, [reloadCase]);

  useEffect(() => {
    if (!caseId) return;
    let closedByEffect = false;
    let sock: WebSocket | null = null;
    let reconnectTimer: number | undefined;
    let pingTimer: number | undefined;

    const connectUiWs = () => {
      if (closedByEffect) return;
      sock = new WebSocket(wsUrl(`/ws/ui/${caseId}`));
      sock.onopen = () => {
        setUiWsLive(true);
        reloadCase();
        pingTimer = window.setInterval(() => {
          if (sock && sock.readyState === WebSocket.OPEN) {
            sock.send("ping");
          }
        }, 20000);
      };
      sock.onmessage = (ev) => {
        const msg = JSON.parse(ev.data) as {
          type: string;
          event?: TranscriptEvent;
          sections?: string[];
          status?: string;
          settlement_status?: "none" | "pending" | "approved" | "rejected";
          proposed_amount?: number;
          proposed_summary?: string;
        };
        setDetail((prev) => {
          if (!prev) return prev;
          const existing = prev.events || [];
          const alreadyExists = msg.event && existing.some((e) => e.id === msg.event!.id);
          const nextEvents =
            msg.event && !alreadyExists ? [...existing, msg.event] : existing;
          return {
            ...prev,
            status: msg.status ?? prev.status,
            settlement_status: msg.settlement_status ?? prev.settlement_status,
            proposed_amount: msg.proposed_amount ?? prev.proposed_amount,
            proposed_summary: msg.proposed_summary ?? prev.proposed_summary,
            events: nextEvents,
          };
        });
        if (msg.type === "rag_citation" && msg.sections) {
          setCitedSections(msg.sections);
        }
      };
      sock.onclose = () => {
        setUiWsLive(false);
        if (pingTimer) window.clearInterval(pingTimer);
        if (!closedByEffect) {
          reconnectTimer = window.setTimeout(connectUiWs, 1500);
        }
      };
    };

    connectUiWs();

    const onFocusOrVisible = () => {
      if (document.visibilityState === "visible") {
        reloadCase();
      }
    };
    window.addEventListener("focus", onFocusOrVisible);
    document.addEventListener("visibilitychange", onFocusOrVisible);

    return () => {
      closedByEffect = true;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      if (pingTimer) window.clearInterval(pingTimer);
      window.removeEventListener("focus", onFocusOrVisible);
      document.removeEventListener("visibilitychange", onFocusOrVisible);
      sock?.close();
    };
  }, [caseId, reloadCase]);

  // Fallback polling while a live call is connected (keeps mobile browsers in sync)
  useEffect(() => {
    if (!voice.isConnected && detail?.status !== "in_call") return;
    const id = window.setInterval(() => {
      reloadCase();
    }, 2500);
    return () => window.clearInterval(id);
  }, [voice.isConnected, detail?.status, reloadCase]);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [detail?.events?.length]);

  async function handleDispatchOutbound() {
    const res = await api.dispatchCall(caseId, outboundPhone);
    setGuardMsg(`Dispatched ${res.call_sid} (${res.mode})`);
  }

  function handleSendRep(e: React.FormEvent) {
    e.preventDefault();
    if (!repInput.trim()) return;
    if (voice.agentSpeaking) {
      voice.sendInterrupt();
    }
    voice.sendRepPrompt(repInput);
    setRepInput("");
  }

  function handleSpeakMic() {
    type SpeechRecCtor = new () => {
      lang: string;
      interimResults: boolean;
      maxAlternatives: number;
      onresult: ((ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
      onerror: (() => void) | null;
      onend: (() => void) | null;
      start: () => void;
    };
    const w = window as unknown as {
      SpeechRecognition?: SpeechRecCtor;
      webkitSpeechRecognition?: SpeechRecCtor;
    };
    const Rec = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Rec) {
      setGuardMsg("Browser voice mic requires Chrome/Edge; type or click sample lines below.");
      return;
    }
    if (voice.agentSpeaking) {
      voice.sendInterrupt();
    }
    const rec = new Rec();
    rec.lang = "en-US";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    setListeningMic(true);
    rec.onresult = (ev) => {
      const spoken = ev.results[0]?.[0]?.transcript?.trim();
      if (spoken) {
        voice.sendRepPrompt(spoken);
      }
    };
    rec.onerror = () => setListeningMic(false);
    rec.onend = () => setListeningMic(false);
    rec.start();
  }

  async function handleSendSteer(e: React.FormEvent) {
    e.preventDefault();
    if (!steerInput.trim()) return;
    await api.sendSteer(caseId, steerInput);
    setSteerInput("");
  }

  async function handleApprove() {
    setGuardMsg("");
    try {
      const res = await api.approveSettlement(caseId, pinInput, smsPhone);
      setGuardMsg(`Approved & SMS ${res.receipt.status} (${res.receipt.sid})`);
    } catch (err) {
      setGuardMsg(err instanceof Error ? err.message : "PIN verification failed");
    }
  }

  async function handleReject() {
    await api.rejectSettlement(caseId);
    setGuardMsg("Offer rejected — agent instructed to continue.");
  }

  async function handleTakeover() {
    const res = await api.takeoverCall(caseId);
    setGuardMsg(`Call takeover: ${res.status}`);
  }

  if (!detail) {
    return (
      <div className="page-wrap">
        <p className="page-subtitle">Loading negotiation desk...</p>
      </div>
    );
  }

  return (
    <div className="page-wrap">
      <div className="row-between" style={{ marginBottom: 16 }}>
        <div>
          <div className="page-kicker">
            <span className="mono">{detail.case_id}</span> · {detail.provider}
          </div>
          <h1 className="page-title">Negotiation desk.</h1>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <span className={`pill ${voice.isConnected ? "green" : ""}`}>
            {voice.isConnected ? "Relay connected" : "Standby"}
          </span>
          <span
            className={`pill ${
              detail.settlement_status === "approved"
                ? "green"
                : detail.settlement_status === "pending"
                ? "amber"
                : ""
            }`}
          >
            Settlement: {detail.settlement_status}
          </span>
        </div>
      </div>

      <div className="desk-grid">
        {/* LEFT COLUMN: Goal & Live RAG Policy Clauses */}
        <div className="stack-sm">
          <div className="card">
            <div className="card-title">Dispute objective</div>
            <p style={{ fontSize: 13.5, color: "var(--ink-secondary)", margin: "6px 0 10px", lineHeight: 1.45 }}>
              {detail.goal}
            </p>
            <div className="row-between">
              <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>Target recovery</span>
              <span className="mono" style={{ fontWeight: 600 }}>${detail.target_amount.toFixed(2)}</span>
            </div>
          </div>

          <div className="card">
            <div className="card-title">Policy clauses (Live RAG)</div>
            <p className="card-sub">Clauses highlight automatically when cited on the call.</p>
            {(detail.clauses || []).map((cl) => {
              const isCited = citedSections.includes(cl.section);
              return (
                <div className={`clause-item ${isCited ? "cited" : ""}`} key={cl.clause_id}>
                  <div className="row-between">
                    <span className="clause-sec">{cl.section}</span>
                    {isCited && <span className="pill blue">CITED LIVE</span>}
                  </div>
                  <div style={{ fontWeight: 600, fontSize: 12.5, marginTop: 3 }}>{cl.title}</div>
                  <div style={{ fontSize: 12.5, color: "var(--ink-secondary)", marginTop: 3 }}>{cl.text}</div>
                </div>
              );
            })}
          </div>
        </div>

        {/* CENTER COLUMN: Live Transcript & Tool Events */}
        <div className="card">
          <div className="row-between" style={{ marginBottom: 12 }}>
            <div>
              <div className="card-title">Live call transcript & agent timeline</div>
              <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                Spoken-prefix barge-in truncation and PII masking active ·{" "}
                <span className="mono">{uiWsLive ? "UI sync live" : "reconnecting..."}</span>
              </div>
            </div>
            <div style={{ display: "flex", gap: 6 }}>
              <button className="btn btn-sm" onClick={reloadCase} title="Refresh transcript from server">
                <RefreshCw size={13} /> Refresh
              </button>
              <button
                className="btn btn-sm"
                onClick={() => voice.setSpeakOutLoud(!voice.speakOutLoud)}
                title="Toggle browser voice playback"
              >
                {voice.speakOutLoud ? <Volume2 size={14} /> : <VolumeX size={14} />}
                {voice.speakOutLoud ? "Audio on" : "Muted"}
              </button>
            </div>
          </div>

          <div className="transcript-box" ref={scrollRef}>
            {(detail.events || []).length === 0 && (
              <div className="msg-bubble sys">
                Click "Connect Judge Browser Call" on the right, then send or speak a support rep line to test live RAG + barge-in.
              </div>
            )}
            {(detail.events || []).map((ev) => {
              const cls =
                ev.speaker === "rep"
                  ? "rep"
                  : ev.speaker === "agent"
                  ? "agent"
                  : ev.speaker === "guard"
                  ? "guard"
                  : "sys";
              return (
                <div className={`msg-bubble ${cls}`} key={ev.id}>
                  <div className="row-between" style={{ marginBottom: 4 }}>
                    <span className="mono" style={{ fontSize: 11, fontWeight: 600, textTransform: "uppercase" }}>
                      {ev.speaker} · {ev.event_type}
                    </span>
                    <span className="mono" style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>
                      {ev.created_at.replace(" UTC", "")}
                    </span>
                  </div>
                  <div>{ev.content}</div>
                </div>
              );
            })}
          </div>
        </div>

        {/* RIGHT COLUMN: Browser Phone, Live Steer & Deterministic Guard */}
        <div className="stack-sm">
          <div className="card stack-sm">
            <div className="row-between">
              <div className="card-title" style={{ margin: 0 }}>Twilio voice control</div>
              <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                {voice.sdkConfigured ? "SDK LIVE" : "RELAY SIM"}
              </span>
            </div>

            {!voice.isConnected ? (
              <button className="btn btn-primary" onClick={() => voice.connectCall(caseId)}>
                <PhoneCall size={14} /> Connect judge browser call
              </button>
            ) : (
              <div style={{ display: "flex", gap: 8 }}>
                {voice.mode === "twilio-sdk" ? (
                  <button className="btn" style={{ flex: 1 }} onClick={voice.toggleMute}>
                    {voice.isMuted ? <MicOff size={14} /> : <Mic size={14} />}
                    {voice.isMuted ? "Unmute mic" : "Mute mic"}
                  </button>
                ) : (
                  <button
                    className="btn btn-danger"
                    style={{ flex: 1 }}
                    onClick={() => voice.sendInterrupt()}
                  >
                    <Zap size={14} /> Barge-in
                  </button>
                )}
                <button className="btn" onClick={voice.hangUp}>
                  <PhoneOff size={14} /> End
                </button>
              </div>
            )}

            {voice.mode === "twilio-sdk" ? (
              <div className="pill green" style={{ justifyContent: "center" }}>
                Live Twilio Mic Active — Speak & interrupt naturally
              </div>
            ) : (
              <form onSubmit={handleSendRep} className="stack-sm">
                <label style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-secondary)" }}>
                  Play as Support Rep (Judge Mode)
                </label>
                <div style={{ display: "flex", gap: 6 }}>
                  <input
                    className="input"
                    disabled={!voice.isConnected}
                    placeholder="Type or click Mic to speak..."
                    value={repInput}
                    onChange={(e) => setRepInput(e.target.value)}
                  />
                  <button
                    className={`btn btn-sm ${listeningMic ? "btn-danger" : ""}`}
                    type="button"
                    disabled={!voice.isConnected || listeningMic}
                    onClick={handleSpeakMic}
                    title="Speak as Support Rep via browser microphone"
                  >
                    <Mic size={13} />
                  </button>
                  <button className="btn btn-primary btn-sm" type="submit" disabled={!voice.isConnected}>
                    <Send size={13} />
                  </button>
                </div>
                {voice.agentSpeaking && (
                  <span className="pill amber" style={{ justifyContent: "center" }}>
                    Agent speaking — click Barge-in or Mic to interrupt
                  </span>
                )}
              </form>
            )}

            {matchingPreset && (
              <div className="stack-sm" style={{ gap: 5 }}>
                <span style={{ fontSize: 11, color: "var(--ink-muted)", textTransform: "uppercase" }}>
                  {voice.mode === "twilio-sdk" ? "Suggested lines to speak aloud" : "Sample rep pushback lines"}
                </span>
                {matchingPreset.rep_sample_lines.map((line, i) => (
                  <button
                    key={i}
                    type="button"
                    className="btn btn-sm"
                    style={{ justifyContent: "flex-start", textAlign: "left", fontWeight: 400 }}
                    disabled={!voice.isConnected || voice.mode === "twilio-sdk"}
                    onClick={() => voice.sendRepPrompt(line)}
                  >
                    “{line}”
                  </button>
                ))}
              </div>
            )}

            <div>
              <span style={{ fontSize: 11, color: "var(--ink-muted)", textTransform: "uppercase" }}>
                DTMF Keypad
              </span>
              <div className="keypad-grid">
                {["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"].map((d) => (
                  <button
                    key={d}
                    type="button"
                    className="keypad-btn"
                    disabled={!voice.isConnected}
                    onClick={() => voice.sendDtmf(d)}
                  >
                    {d}
                  </button>
                ))}
              </div>
            </div>

            <div style={{ borderTop: "1px solid var(--border-hairline)", paddingTop: 10 }} className="stack-sm">
              <input
                className="input mono"
                placeholder="PSTN phone (+1... / +91...)"
                value={outboundPhone}
                onChange={(e) => setOutboundPhone(e.target.value)}
              />
              <button className="btn btn-sm" type="button" onClick={handleDispatchOutbound}>
                Dispatch outbound PSTN call
              </button>
            </div>
          </div>

          {/* LIVE STEER */}
          <form className="card stack-sm" onSubmit={handleSendSteer}>
            <div className="card-title" style={{ margin: 0 }}>Live human steer</div>
            <p style={{ fontSize: 12, color: "var(--ink-muted)", margin: 0 }}>
              Inject strategy into the AI's next spoken turn without audio echo.
            </p>
            <div style={{ display: "flex", gap: 6 }}>
              <input
                className="input"
                placeholder="e.g. Counter at $45 or request retention"
                value={steerInput}
                onChange={(e) => setSteerInput(e.target.value)}
              />
              <button className="btn btn-sm btn-primary" type="submit">Steer</button>
            </div>
          </form>

          {/* DETERMINISTIC SETTLEMENT GUARD */}
          <div className="card stack-sm">
            <div className="row-between">
              <div className="card-title" style={{ margin: 0 }}>Settlement guard</div>
              {detail.settlement_status === "approved" ? (
                <ShieldCheck size={16} color="#047857" />
              ) : (
                <ShieldAlert size={16} color="#b45309" />
              )}
            </div>
            <div style={{ fontSize: 12.5, color: "var(--ink-secondary)" }}>
              {detail.proposed_amount
                ? `Detected offer: $${detail.proposed_amount.toFixed(2)}. AI cannot finalize without your PIN.`
                : "No settlement offer locked yet. Offer $25+ as the rep to trigger the lock."}
            </div>
            <div className="two-col">
              <input
                className="input mono"
                maxLength={6}
                placeholder="PIN (4829)"
                value={pinInput}
                onChange={(e) => setPinInput(e.target.value)}
              />
              <input
                className="input mono"
                placeholder="SMS phone (optional)"
                value={smsPhone}
                onChange={(e) => setSmsPhone(e.target.value)}
              />
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button className="btn btn-primary btn-sm" style={{ flex: 1 }} onClick={handleApprove}>
                Approve & send SMS
              </button>
              <button className="btn btn-sm" onClick={handleReject}>Reject</button>
            </div>
            <button className="btn btn-sm" onClick={handleTakeover}>
              Take over call in browser
            </button>
            {guardMsg && (
              <div className="mono" style={{ fontSize: 11.5, color: "var(--accent)" }}>
                {guardMsg}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
