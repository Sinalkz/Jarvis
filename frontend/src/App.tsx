import { Settings2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api/client";
import { JarvisAudioEngine } from "./audio/audioEngine";
import { BriefingPanel } from "./components/BriefingPanel";
import { ChatStream } from "./components/ChatStream";
import { ControlBar } from "./components/ControlBar";
import { IdeasCalendarPanel } from "./components/IdeasCalendarPanel";
import { SetupWizardModal } from "./components/SetupWizardModal";
import { VoiceOrb } from "./components/VoiceOrb";
import type {
  CalendarEventItem,
  ChatMessage,
  DailyBriefing,
  HealthStatus,
  IdeaItem,
  PendingApproval,
  PersonaMode,
  VoiceInputMode,
  VoiceState,
} from "./types/jarvis";

function makeId(): string {
  return Math.random().toString(36).slice(2, 10);
}

export function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [partialTranscript, setPartialTranscript] = useState("");
  const [voiceState, setVoiceState] = useState<VoiceState>("idle");
  const [voiceMode, setVoiceMode] = useState<VoiceInputMode>("muted");
  const [personaMode, setPersonaMode] = useState<PersonaMode>("jarvis");
  const [ttsEnabled, setTtsEnabled] = useState(true);
  const [isPttHolding, setIsPttHolding] = useState(false);
  const [isBusy, setIsBusy] = useState(false);
  const [energy, setEnergy] = useState(0);
  const [statusBanner, setStatusBanner] = useState<string | null>(null);

  const [briefing, setBriefing] = useState<DailyBriefing | null>(null);
  const [briefingLoading, setBriefingLoading] = useState(false);
  const [calendarEvents, setCalendarEvents] = useState<CalendarEventItem[]>([]);
  const [ideas, setIdeas] = useState<IdeaItem[]>([]);
  const [setupOpen, setSetupOpen] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const audioRef = useRef<JarvisAudioEngine | null>(null);
  const activeAssistantIdRef = useRef<string | null>(null);
  const voiceModeRef = useRef(voiceMode);
  const isPttHoldingRef = useRef(isPttHolding);

  voiceModeRef.current = voiceMode;
  isPttHoldingRef.current = isPttHolding;

  const refreshSidebarData = useCallback(async () => {
    try {
      const [h, cal, ideaRes] = await Promise.all([
        api.health(),
        api.getCalendarEvents(3),
        api.listIdeas(),
      ]);
      setHealth(h);
      setCalendarEvents(cal.events);
      setIdeas(ideaRes.ideas);
    } catch {
      setStatusBanner("Backend unreachable. Ensure Jarvis server is running.");
    }
  }, []);

  const loadTodayBriefing = useCallback(async (force = false) => {
    setBriefingLoading(true);
    try {
      const res = force ? await api.refreshBriefing() : await api.getTodayBriefing();
      setBriefing(res.briefing);
    } catch {
      // Non-fatal if offline
    } finally {
      setBriefingLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshSidebarData();
    void loadTodayBriefing(false);
  }, [loadTodayBriefing, refreshSidebarData]);

  const sendWs = useCallback((payload: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
      return true;
    }
    return false;
  }, []);

  const handleInterrupt = useCallback(() => {
    audioRef.current?.stopPlayback();
    sendWs({ type: "interrupt" });
    setVoiceState("idle");
  }, [sendWs]);

  useEffect(() => {
    const engine = new JarvisAudioEngine({
      onChunk: (pcmBase64) => {
        if (voiceModeRef.current === "hands_free") {
          sendWs({ type: "audio_chunk", audio_base_64: pcmBase64 });
        } else if (voiceModeRef.current === "push_to_talk" && isPttHoldingRef.current) {
          sendWs({ type: "audio_chunk", audio_base_64: pcmBase64 });
        }
      },
      onBargeIn: () => {
        sendWs({ type: "interrupt" });
      },
      onEnergy: (rms) => setEnergy(rms),
    });
    audioRef.current = engine;

    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${window.location.host}/ws/voice`);
    wsRef.current = ws;

    ws.onmessage = (event: MessageEvent<string>) => {
      const msg = JSON.parse(event.data) as Record<string, unknown>;
      const type = String(msg.type || "");

      if (type === "session" && typeof msg.conversation_id === "string") {
        setConversationId(msg.conversation_id);
      } else if (type === "state" && typeof msg.state === "string") {
        setVoiceState(msg.state as VoiceState);
      } else if (type === "partial_transcript" && typeof msg.text === "string") {
        setPartialTranscript(msg.text);
      } else if (type === "committed_transcript" && typeof msg.text === "string") {
        setPartialTranscript("");
        setMessages((prev) => [
          ...prev,
          { id: makeId(), role: "user", content: msg.text as string, channel: "voice" },
        ]);
      } else if (type === "assistant_delta" && typeof msg.text === "string") {
        const delta = msg.text;
        setMessages((prev) => {
          const activeId = activeAssistantIdRef.current;
          if (!activeId) {
            const newId = makeId();
            activeAssistantIdRef.current = newId;
            return [
              ...prev,
              { id: newId, role: "assistant", content: delta, channel: "voice" },
            ];
          }
          return prev.map((m) =>
            m.id === activeId ? { ...m, content: m.content + delta } : m,
          );
        });
      } else if (type === "tool_start" && typeof msg.name === "string") {
        const toolName = msg.name;
        setMessages((prev) => {
          const activeId = activeAssistantIdRef.current ?? makeId();
          if (!activeAssistantIdRef.current) {
            activeAssistantIdRef.current = activeId;
            return [
              ...prev,
              {
                id: activeId,
                role: "assistant",
                content: "",
                channel: "voice",
                tools: [{ name: toolName, status: "running" }],
              },
            ];
          }
          return prev.map((m) =>
            m.id === activeId
              ? {
                  ...m,
                  tools: [...(m.tools ?? []), { name: toolName, status: "running" }],
                }
              : m,
          );
        });
      } else if (type === "approval_required" && msg.approval) {
        const approval = msg.approval as PendingApproval;
        setMessages((prev) => {
          const activeId = activeAssistantIdRef.current ?? makeId();
          if (!activeAssistantIdRef.current) {
            activeAssistantIdRef.current = activeId;
            return [
              ...prev,
              {
                id: activeId,
                role: "assistant",
                content: "",
                channel: "voice",
                pendingApproval: approval,
              },
            ];
          }
          return prev.map((m) =>
            m.id === activeId ? { ...m, pendingApproval: approval } : m,
          );
        });
      } else if (type === "audio_chunk" && typeof msg.audio_base_64 === "string") {
        void engine.enqueuePcm24k(msg.audio_base_64);
      } else if (type === "audio_mp3_chunk" && typeof msg.audio_base_64 === "string") {
        void engine.enqueueMp3Chunk(msg.audio_base_64);
      } else if (type === "browser_tts" && typeof msg.text === "string") {
        engine.speakBrowserFallback(msg.text);
      } else if (type === "turn_done" || type === "interrupted") {
        activeAssistantIdRef.current = null;
        setIsBusy(false);
        void refreshSidebarData();
      } else if ((type === "error" || type === "info") && typeof msg.message === "string") {
        setStatusBanner(msg.message);
      }
    };

    return () => {
      engine.stopMic();
      engine.stopPlayback();
      ws.close();
    };
  }, [refreshSidebarData, sendWs]);

  const handleVoiceModeChange = useCallback(
    async (nextMode: VoiceInputMode) => {
      setVoiceMode(nextMode);
      setStatusBanner(null);
      if (nextMode === "muted") {
        audioRef.current?.stopMic();
        setVoiceState("idle");
        return;
      }
      try {
        await audioRef.current?.ensurePlaybackContext();
        await audioRef.current?.startMic(() => voiceModeRef.current === "hands_free");
        sendWs({ type: "set_config", voice_mode: nextMode });
        setVoiceState(nextMode === "hands_free" ? "listening" : "idle");
      } catch (err) {
        setVoiceMode("muted");
        setStatusBanner(`Microphone access failed: ${String(err)}`);
      }
    },
    [sendWs],
  );

  const handlePttStart = useCallback(() => {
    if (voiceMode !== "push_to_talk") return;
    handleInterrupt();
    setIsPttHolding(true);
    setVoiceState("listening");
  }, [handleInterrupt, voiceMode]);

  const handlePttEnd = useCallback(() => {
    if (!isPttHoldingRef.current) return;
    setIsPttHolding(false);
    sendWs({ type: "commit_turn" });
  }, [sendWs]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.code !== "Space" || e.repeat) return;
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (voiceModeRef.current === "push_to_talk") {
        e.preventDefault();
        handlePttStart();
      }
    };
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.code !== "Space") return;
      if (voiceModeRef.current === "push_to_talk" && isPttHoldingRef.current) {
        e.preventDefault();
        handlePttEnd();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
    };
  }, [handlePttEnd, handlePttStart]);

  const handleSendText = useCallback(
    async (text: string, modeOverride?: PersonaMode) => {
      setStatusBanner(null);
      const effectiveMode = modeOverride ?? personaMode;
      setMessages((prev) => [
        ...prev,
        { id: makeId(), role: "user", content: text, channel: "text" },
      ]);

      if (ttsEnabled && wsRef.current?.readyState === WebSocket.OPEN) {
        await audioRef.current?.ensurePlaybackContext();
        activeAssistantIdRef.current = null;
        setIsBusy(true);
        if (modeOverride) {
          sendWs({ type: "set_config", mode: modeOverride });
        }
        sendWs({ type: "text_turn", text });
        return;
      }

      const assistantId = makeId();
      setIsBusy(true);
      setMessages((prev) => [
        ...prev,
        { id: assistantId, role: "assistant", content: "", channel: "text" },
      ]);
      try {
        for await (const ev of api.streamChat(text, conversationId, effectiveMode)) {
          if (ev.type === "session" && typeof ev.conversation_id === "string") {
            setConversationId(ev.conversation_id);
          } else if (ev.type === "text_delta" && typeof ev.text === "string") {
            const delta = ev.text;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, content: m.content + delta } : m,
              ),
            );
          } else if (ev.type === "tool_start" && typeof ev.name === "string") {
            const name = ev.name;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, tools: [...(m.tools ?? []), { name, status: "running" }] }
                  : m,
              ),
            );
          } else if (ev.type === "approval_required" && ev.approval) {
            const approval = ev.approval as PendingApproval;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, pendingApproval: approval } : m,
              ),
            );
          }
        }
        void refreshSidebarData();
      } catch (err) {
        setStatusBanner(String(err));
      } finally {
        setIsBusy(false);
      }
    },
    [conversationId, personaMode, refreshSidebarData, sendWs, ttsEnabled],
  );

  const handleResolveApproval = useCallback(
    async (approvalId: string, decision: "approve" | "reject") => {
      try {
        const res = await api.resolveApproval(approvalId, decision);
        setMessages((prev) =>
          prev
            .map((m) =>
              m.pendingApproval?.id === approvalId
                ? { ...m, pendingApproval: undefined }
                : m,
            )
            .concat({
              id: makeId(),
              role: "assistant",
              content: res.message,
              channel: "text",
            }),
        );
        void refreshSidebarData();
      } catch (err) {
        setStatusBanner(String(err));
      }
    },
    [refreshSidebarData],
  );

  const handleTogglePersona = useCallback(() => {
    const next: PersonaMode = personaMode === "jarvis" ? "debate" : "jarvis";
    setPersonaMode(next);
    sendWs({ type: "set_config", mode: next });
  }, [personaMode, sendWs]);

  const handleToggleTts = useCallback(() => {
    const next = !ttsEnabled;
    setTtsEnabled(next);
    if (!next) {
      audioRef.current?.stopPlayback();
    }
    sendWs({ type: "set_config", use_tts: next });
  }, [sendWs, ttsEnabled]);

  const handleSpeakSummary = useCallback(
    async (summary: string) => {
      await audioRef.current?.ensurePlaybackContext();
      if (!sendWs({ type: "speak_text", text: summary })) {
        audioRef.current?.speakBrowserFallback(summary);
      }
    },
    [sendWs],
  );

  const handleDebateIdea = useCallback(
    (idea: IdeaItem) => {
      setPersonaMode("debate");
      void handleSendText(
        `Let's spar on my idea "${idea.title}": ${idea.thesis}. Challenge it.`,
        "debate",
      );
    },
    [handleSendText],
  );

  return (
    <div className="hud-shell">
      <header className="hud-header">
        <div className="brand">
          <span className="brand-dot" />
          <h1 className="brand-title">J.A.R.V.I.S.</h1>
        </div>
        <div className="header-badges">
          <span className={`status-chip ${health?.llm_configured ? "is-ok" : "is-warn"}`}>
            Brain: {health ? `${health.llm_provider}${health.llm_configured ? "" : " (setup)"}` : "..."}
          </span>
          <span
            className={`status-chip ${
              health?.elevenlabs_configured || health?.openrouter_voice_configured
                ? "is-ok"
                : "is-warn"
            }`}
          >
            Voice:{" "}
            {health?.voice_backend === "elevenlabs"
              ? "ElevenLabs"
              : health?.voice_backend === "openrouter"
                ? "ElevenLabs (OpenRouter)"
                : "Browser fallback"}
          </span>
          <span className={`status-chip ${health?.calendar.connected ? "is-ok" : "is-warn"}`}>
            Calendar: {health?.calendar.connected ? "Connected" : "Not linked"}
          </span>
          <button type="button" className="btn" onClick={() => setSetupOpen(true)}>
            <Settings2 size={14} />
            Setup
          </button>
        </div>
      </header>

      {statusBanner && (
        <div className="hud-card" role="status">
          {statusBanner}
        </div>
      )}

      <main className="hud-main">
        <section className="hud-conversation-col">
          <VoiceOrb
            state={voiceState}
            mode={personaMode}
            energy={energy}
            onStopSpeaking={handleInterrupt}
          />
          <ChatStream
            messages={messages}
            partialTranscript={partialTranscript}
            onResolveApproval={handleResolveApproval}
          />
          <ControlBar
            voiceMode={voiceMode}
            personaMode={personaMode}
            ttsEnabled={ttsEnabled}
            isPttHolding={isPttHolding}
            isBusy={isBusy}
            onChangeVoiceMode={handleVoiceModeChange}
            onTogglePersona={handleTogglePersona}
            onToggleTts={handleToggleTts}
            onPttStart={handlePttStart}
            onPttEnd={handlePttEnd}
            onSendText={(t) => void handleSendText(t)}
          />
        </section>

        <aside className="hud-side-col">
          <BriefingPanel
            briefing={briefing}
            loading={briefingLoading}
            onRefresh={() => void loadTodayBriefing(true)}
            onSpeakSummary={(s) => void handleSpeakSummary(s)}
          />
          <IdeasCalendarPanel
            calendarConnected={Boolean(health?.calendar.connected)}
            events={calendarEvents}
            ideas={ideas}
            onOpenSetup={() => setSetupOpen(true)}
            onDebateIdea={handleDebateIdea}
          />
        </aside>
      </main>

      <SetupWizardModal
        open={setupOpen}
        onClose={() => setSetupOpen(false)}
        onSaved={() => {
          void refreshSidebarData();
          void loadTodayBriefing(true);
        }}
      />
    </div>
  );
}
