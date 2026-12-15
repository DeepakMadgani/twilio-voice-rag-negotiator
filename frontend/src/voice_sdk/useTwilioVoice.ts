import { useCallback, useEffect, useRef, useState } from "react";
import { Call, Device } from "@twilio/voice-sdk";
import { api, wsUrl } from "../api";

export type CallTransportMode = "idle" | "twilio-sdk" | "relay-sim";

interface UseTwilioVoiceReturn {
  mode: CallTransportMode;
  sdkConfigured: boolean;
  isConnected: boolean;
  isMuted: boolean;
  agentSpeaking: boolean;
  connectCall: (caseId: string) => Promise<void>;
  hangUp: () => void;
  toggleMute: () => void;
  sendRepPrompt: (text: string) => void;
  sendInterrupt: (utteranceUntilInterrupt?: string) => void;
  sendDtmf: (digit: string) => void;
  speakOutLoud: boolean;
  setSpeakOutLoud: (v: boolean) => void;
}

/**
 * Reusable Twilio Voice JS SDK + ConversationRelay WebSocket hook.
 * When Twilio credentials AND a public HTTPS/WSS tunnel are active, connects directly
 * via @twilio/voice-sdk (Twilio handles mic/speaker audio and opens /ws/relay/{caseId}).
 * Locally without a public tunnel, uses the identical ConversationRelay WebSocket protocol.
 */
export function useTwilioVoice(): UseTwilioVoiceReturn {
  const [mode, setMode] = useState<CallTransportMode>("idle");
  const [sdkConfigured, setSdkConfigured] = useState(false);
  const [isConnected, setIsConnected] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [agentSpeaking, setAgentSpeaking] = useState(false);
  const [speakOutLoud, setSpeakOutLoud] = useState(true);

  const deviceRef = useRef<Device | null>(null);
  const activeCallRef = useRef<Call | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const lastSpokenRef = useRef<string>("");

  useEffect(() => {
    Promise.all([api.twilioToken(), api.health()])
      .then(([tok, h]) => setSdkConfigured(Boolean(tok.configured && h.public_tunnel_ready)))
      .catch(() => setSdkConfigured(false));
  }, []);

  const speakText = useCallback(
    (text: string) => {
      if (!speakOutLoud || typeof window === "undefined" || !("speechSynthesis" in window)) {
        return;
      }
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(text);
      utter.rate = 1.04;
      utter.onstart = () => setAgentSpeaking(true);
      utter.onend = () => setAgentSpeaking(false);
      window.speechSynthesis.speak(utter);
    },
    [speakOutLoud]
  );

  const hangUp = useCallback(() => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "hangup" }));
      wsRef.current.close();
    }
    wsRef.current = null;

    if (activeCallRef.current) {
      activeCallRef.current.disconnect();
      activeCallRef.current = null;
    }
    if (deviceRef.current) {
      deviceRef.current.disconnectAll();
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setAgentSpeaking(false);
    setIsMuted(false);
    setIsConnected(false);
    setMode("idle");
  }, []);

  const connectRelaySimulator = useCallback(
    (caseId: string) => {
      const socket = new WebSocket(wsUrl(`/ws/relay/${caseId}`));
      wsRef.current = socket;

      socket.onopen = () => {
        socket.send(JSON.stringify({ type: "setup", callSid: `BROWSER-${Date.now()}` }));
        setIsConnected(true);
        setMode("relay-sim");
      };

      socket.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data) as { type: string; token?: string };
          if (msg.type === "text" && msg.token) {
            lastSpokenRef.current = msg.token;
            speakText(msg.token);
          }
        } catch {
          // ignore malformed frames
        }
      };

      socket.onclose = () => {
        setIsConnected(false);
        setMode("idle");
      };
    },
    [speakText]
  );

  const connectCall = useCallback(
    async (caseId: string) => {
      hangUp();

      if (sdkConfigured) {
        try {
          const tokenRes = await api.twilioToken();
          if (tokenRes.configured && tokenRes.token) {
            const dev = new Device(tokenRes.token, { logLevel: 1 });
            deviceRef.current = dev;
            const call = await dev.connect({ params: { caseId } });
            activeCallRef.current = call;
            call.on("accept", () => {
              setIsConnected(true);
              setMode("twilio-sdk");
            });
            call.on("disconnect", () => {
              activeCallRef.current = null;
              setIsConnected(false);
              setMode("idle");
            });
            call.on("error", () => {
              activeCallRef.current = null;
              connectRelaySimulator(caseId);
            });
            setIsConnected(true);
            setMode("twilio-sdk");
            return;
          }
        } catch {
          // Fall through cleanly to local simulator if browser blocks mic or SDK fails
        }
      }

      connectRelaySimulator(caseId);
    },
    [connectRelaySimulator, hangUp, sdkConfigured]
  );

  const toggleMute = useCallback(() => {
    setIsMuted((prev) => {
      const next = !prev;
      if (activeCallRef.current) {
        activeCallRef.current.mute(next);
      }
      return next;
    });
  }, []);

  const sendRepPrompt = useCallback((text: string) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN && text.trim()) {
      wsRef.current.send(JSON.stringify({ type: "prompt", voicePrompt: text.trim() }));
    }
  }, []);

  const sendInterrupt = useCallback((utteranceUntilInterrupt?: string) => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setAgentSpeaking(false);
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      const partial =
        utteranceUntilInterrupt ??
        lastSpokenRef.current.split(" ").slice(0, 7).join(" ");
      wsRef.current.send(
        JSON.stringify({ type: "interrupt", utteranceUntilInterrupt: partial })
      );
    }
  }, []);

  const sendDtmf = useCallback((digit: string) => {
    if (activeCallRef.current) {
      activeCallRef.current.sendDigits(digit);
      return;
    }
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "dtmf", digit }));
    }
  }, []);

  useEffect(() => () => hangUp(), [hangUp]);

  return {
    mode,
    sdkConfigured,
    isConnected,
    isMuted,
    agentSpeaking,
    connectCall,
    hangUp,
    toggleMute,
    sendRepPrompt,
    sendInterrupt,
    sendDtmf,
    speakOutLoud,
    setSpeakOutLoud,
  };
}
