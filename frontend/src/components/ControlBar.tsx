import { Flame, Mic, MicOff, Radio, Send, Volume2, VolumeX } from "lucide-react";
import { useState, type FormEvent } from "react";
import type { PersonaMode, VoiceInputMode } from "../types/jarvis";

interface ControlBarProps {
  voiceMode: VoiceInputMode;
  personaMode: PersonaMode;
  ttsEnabled: boolean;
  isPttHolding: boolean;
  isBusy: boolean;
  onChangeVoiceMode: (mode: VoiceInputMode) => void;
  onTogglePersona: () => void;
  onToggleTts: () => void;
  onPttStart: () => void;
  onPttEnd: () => void;
  onSendText: (text: string) => void;
}

export function ControlBar({
  voiceMode,
  personaMode,
  ttsEnabled,
  isPttHolding,
  isBusy,
  onChangeVoiceMode,
  onTogglePersona,
  onToggleTts,
  onPttStart,
  onPttEnd,
  onSendText,
}: ControlBarProps) {
  const [draft, setDraft] = useState("");

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    const cleaned = draft.trim();
    if (!cleaned || isBusy) return;
    onSendText(cleaned);
    setDraft("");
  };

  return (
    <div className="control-bar">
      <div className="control-toggles">
        <div className="segmented">
          <button
            type="button"
            className={`seg-btn ${voiceMode === "hands_free" ? "is-active" : ""}`}
            onClick={() => onChangeVoiceMode("hands_free")}
            title="Hands-free continuous listening with VAD and barge-in"
          >
            <Radio size={14} />
            Hands-Free
          </button>
          <button
            type="button"
            className={`seg-btn ${voiceMode === "push_to_talk" ? "is-active" : ""}`}
            onClick={() => onChangeVoiceMode("push_to_talk")}
            title="Hold Spacebar or Mic button to speak"
          >
            <Mic size={14} />
            Push-to-Talk
          </button>
          <button
            type="button"
            className={`seg-btn ${voiceMode === "muted" ? "is-active" : ""}`}
            onClick={() => onChangeVoiceMode("muted")}
            title="Text only (microphone off)"
          >
            <MicOff size={14} />
            Muted
          </button>
        </div>

        <button
          type="button"
          className={`pill-btn ${personaMode === "debate" ? "is-debate" : ""}`}
          onClick={onTogglePersona}
          title="Toggle Devil's Advocate / Idea Sparring mode"
        >
          <Flame size={15} />
          {personaMode === "debate" ? "Debate Mode: ON" : "Standard Mode"}
        </button>

        <button
          type="button"
          className={`pill-btn ${ttsEnabled ? "is-active" : ""}`}
          onClick={onToggleTts}
          title="Toggle spoken voice responses"
        >
          {ttsEnabled ? <Volume2 size={15} /> : <VolumeX size={15} />}
          {ttsEnabled ? "Voice On" : "Silent"}
        </button>

        {voiceMode === "push_to_talk" && (
          <button
            type="button"
            className={`ptt-hold-btn ${isPttHolding ? "is-holding" : ""}`}
            onMouseDown={onPttStart}
            onMouseUp={onPttEnd}
            onMouseLeave={() => isPttHolding && onPttEnd()}
            onTouchStart={onPttStart}
            onTouchEnd={onPttEnd}
          >
            <Mic size={15} />
            {isPttHolding ? "Release to Send" : "Hold to Talk (Space)"}
          </button>
        )}
      </div>

      <form className="chat-form" onSubmit={handleSubmit}>
        <input
          type="text"
          className="chat-input"
          placeholder={
            personaMode === "debate"
              ? "Pitch an idea to stress-test with Jarvis..."
              : "Message Jarvis (or talk anytime)..."
          }
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <button type="submit" className="send-btn" disabled={!draft.trim() || isBusy}>
          <Send size={16} />
          Send
        </button>
      </form>
    </div>
  );
}
