import { CheckCircle2, KeyRound, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { JarvisSettings, VoiceOption } from "../types/jarvis";

interface SetupWizardModalProps {
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
}

export function SetupWizardModal({ open, onClose, onSaved }: SetupWizardModalProps) {
  const [settings, setSettings] = useState<JarvisSettings | null>(null);
  const [voices, setVoices] = useState<VoiceOption[]>([]);
  const [openrouterKeyInput, setOpenrouterKeyInput] = useState("");
  const [xaiKeyInput, setXaiKeyInput] = useState("");
  const [openaiKeyInput, setOpenaiKeyInput] = useState("");
  const [geminiKeyInput, setGeminiKeyInput] = useState("");
  const [groqKeyInput, setGroqKeyInput] = useState("");
  const [elevenKeyInput, setElevenKeyInput] = useState("");
  const [credsJson, setCredsJson] = useState("");
  const [authUrl, setAuthUrl] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) {
      setAuthUrl(null);
      return;
    }
    setStatusMsg(null);
    void (async () => {
      try {
        const [s, v] = await Promise.all([api.getSettings(), api.listVoices()]);
        setSettings(s);
        setVoices(v.voices);
        setOpenrouterKeyInput("");
        setXaiKeyInput("");
        setOpenaiKeyInput("");
        setGeminiKeyInput("");
        setGroqKeyInput("");
        setElevenKeyInput("");
      } catch (err) {
        setStatusMsg(String(err));
      }
    })();
  }, [open]);

  useEffect(() => {
    if (!open || !authUrl) return;
    const timer = window.setInterval(async () => {
      try {
        const h = await api.health();
        if (h.calendar.connected) {
          setAuthUrl(null);
          setSettings((prev) => (prev ? { ...prev, calendar: h.calendar } : prev));
          setStatusMsg("Google Calendar authorized!");
          onSaved();
        }
      } catch {
        // Ignore transient poll errors while user signs in
      }
    }, 1500);
    return () => window.clearInterval(timer);
  }, [open, authUrl, onSaved]);

  if (!open || !settings) return null;

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setStatusMsg(null);
    try {
      const updates: Partial<JarvisSettings> = {
        jarvis_llm_provider: settings.jarvis_llm_provider,
        openrouter_model: settings.openrouter_model,
        openrouter_debate_model: settings.openrouter_debate_model,
        openrouter_tts_model: settings.openrouter_tts_model,
        openrouter_tts_voice: settings.openrouter_tts_voice,
        openrouter_stt_model: settings.openrouter_stt_model,
        xai_model: settings.xai_model,
        xai_debate_model: settings.xai_debate_model,
        openai_model: settings.openai_model,
        gemini_model: settings.gemini_model,
        groq_model: settings.groq_model,
        ollama_base_url: settings.ollama_base_url,
        ollama_model: settings.ollama_model,
        elevenlabs_voice_id: settings.elevenlabs_voice_id,
        elevenlabs_tts_model: settings.elevenlabs_tts_model,
        elevenlabs_stt_model: settings.elevenlabs_stt_model,
        jarvis_user_name: settings.jarvis_user_name,
        jarvis_location: settings.jarvis_location,
        jarvis_timezone: settings.jarvis_timezone,
        jarvis_rss_feeds: settings.jarvis_rss_feeds,
      };
      if (openrouterKeyInput.trim()) updates.openrouter_api_key = openrouterKeyInput.trim();
      if (xaiKeyInput.trim()) updates.xai_api_key = xaiKeyInput.trim();
      if (openaiKeyInput.trim()) updates.openai_api_key = openaiKeyInput.trim();
      if (geminiKeyInput.trim()) updates.gemini_api_key = geminiKeyInput.trim();
      if (groqKeyInput.trim()) updates.groq_api_key = groqKeyInput.trim();
      if (elevenKeyInput.trim()) updates.elevenlabs_api_key = elevenKeyInput.trim();

      const updated = await api.updateSettings(updates);
      setSettings(updated);
      const voiceRes = await api.listVoices();
      setVoices(voiceRes.voices);
      setStatusMsg("Settings saved and reloaded live.");
      onSaved();
    } catch (err) {
      setStatusMsg(`Save failed: ${String(err)}`);
    } finally {
      setSaving(false);
    }
  };

  const handleUploadCreds = async () => {
    if (!credsJson.trim()) return;
    setStatusMsg(null);
    try {
      const res = await api.uploadCalendarCredentials(credsJson);
      setSettings((prev) => (prev ? { ...prev, calendar: res.calendar } : prev));
      setCredsJson("");
      setStatusMsg("credentials.json saved. Click Authorize Google Calendar to sign in.");
      onSaved();
    } catch (err) {
      setStatusMsg(`Credentials error: ${String(err)}`);
    }
  };

  const handleAuthCalendar = async () => {
    setStatusMsg("Preparing Google OAuth sign-in...");
    try {
      const res = await api.authCalendar();
      setSettings((prev) => (prev ? { ...prev, calendar: res.calendar } : prev));
      if (res.auth_url) {
        setAuthUrl(res.auth_url);
        window.open(res.auth_url, "_blank", "noopener,noreferrer");
        setStatusMsg(
          "Finish sign-in in the opened Google tab (or click the link below). Waiting for approval...",
        );
      } else if (res.connected) {
        setStatusMsg("Google Calendar authorized!");
        onSaved();
      }
    } catch (err) {
      setStatusMsg(`Google Calendar auth failed: ${String(err)}`);
    }
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true">
      <div className="modal-panel">
        <div className="hud-card-header">
          <h2 className="hud-card-title">
            <KeyRound size={16} />
            Jarvis Setup &amp; API Configuration
          </h2>
          <button type="button" className="btn" onClick={onClose}>
            <X size={15} />
            Close
          </button>
        </div>

        {statusMsg && (
          <div className="card-list-item" style={{ marginBottom: 10 }}>
            {statusMsg}
          </div>
        )}

        <form onSubmit={handleSave}>
          <div className="form-grid">
            <label className="field">
              Active LLM Provider
              <select
                value={settings.jarvis_llm_provider}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    jarvis_llm_provider: e.target.value as JarvisSettings["jarvis_llm_provider"],
                  })
                }
              >
                <option value="openrouter">OpenRouter (Default)</option>
                <option value="grok">xAI Grok</option>
                <option value="openai">OpenAI</option>
                <option value="gemini">Google Gemini</option>
                <option value="groq">Groq</option>
                <option value="ollama">Local Ollama</option>
              </select>
            </label>

            <label className="field">
              User Name
              <input
                value={settings.jarvis_user_name}
                onChange={(e) => setSettings({ ...settings, jarvis_user_name: e.target.value })}
              />
            </label>

            <label className="field">
              OpenRouter API Key{" "}
              {settings.has_openrouter_api_key ? `(${settings.openrouter_api_key})` : "(unset)"}
              <input
                type="password"
                placeholder="Paste OPENROUTER_API_KEY"
                value={openrouterKeyInput}
                onChange={(e) => setOpenrouterKeyInput(e.target.value)}
              />
            </label>

            <label className="field">
              OpenRouter Fast / Debate Model
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  value={settings.openrouter_model}
                  onChange={(e) => setSettings({ ...settings, openrouter_model: e.target.value })}
                  title="Fast model"
                />
                <input
                  value={settings.openrouter_debate_model}
                  onChange={(e) =>
                    setSettings({ ...settings, openrouter_debate_model: e.target.value })
                  }
                  title="Debate model"
                />
              </div>
            </label>

            <label className="field">
              OpenRouter Voice (ElevenLabs via OpenRouter)
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  value={settings.openrouter_tts_model}
                  onChange={(e) =>
                    setSettings({ ...settings, openrouter_tts_model: e.target.value })
                  }
                  title="OpenRouter TTS model"
                />
                <select
                  value={settings.openrouter_tts_voice}
                  onChange={(e) =>
                    setSettings({ ...settings, openrouter_tts_voice: e.target.value })
                  }
                  title="OpenRouter premade voice"
                >
                  <option value="george">george (British)</option>
                  <option value="daniel">daniel (British)</option>
                  <option value="brian">brian</option>
                  <option value="chris">chris</option>
                  <option value="rachel">rachel</option>
                </select>
              </div>
            </label>

            <label className="field">
              xAI Grok API Key {settings.has_xai_api_key ? `(${settings.xai_api_key})` : "(optional)"}
              <input
                type="password"
                placeholder="Optional XAI_API_KEY"
                value={xaiKeyInput}
                onChange={(e) => setXaiKeyInput(e.target.value)}
              />
            </label>

            <label className="field">
              Grok Fast / Debate Models
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  value={settings.xai_model}
                  onChange={(e) => setSettings({ ...settings, xai_model: e.target.value })}
                  title="Fast model"
                />
                <input
                  value={settings.xai_debate_model}
                  onChange={(e) => setSettings({ ...settings, xai_debate_model: e.target.value })}
                  title="Debate model"
                />
              </div>
            </label>

            <label className="field">
              ElevenLabs API Key{" "}
              {settings.has_elevenlabs_api_key ? `(${settings.elevenlabs_api_key})` : "(unset)"}
              <input
                type="password"
                placeholder="Paste ELEVENLABS_API_KEY"
                value={elevenKeyInput}
                onChange={(e) => setElevenKeyInput(e.target.value)}
              />
            </label>

            <label className="field">
              ElevenLabs Voice ID
              {voices.length > 1 ? (
                <select
                  value={settings.elevenlabs_voice_id}
                  onChange={(e) =>
                    setSettings({ ...settings, elevenlabs_voice_id: e.target.value })
                  }
                >
                  {voices.map((v) => (
                    <option key={v.voice_id} value={v.voice_id}>
                      {v.name} ({v.category})
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  value={settings.elevenlabs_voice_id}
                  onChange={(e) =>
                    setSettings({ ...settings, elevenlabs_voice_id: e.target.value })
                  }
                />
              )}
            </label>

            <label className="field">
              Location (Weather)
              <input
                value={settings.jarvis_location}
                onChange={(e) => setSettings({ ...settings, jarvis_location: e.target.value })}
              />
            </label>

            <label className="field">
              Timezone (IANA, e.g. Asia/Tehran or America/Los_Angeles)
              <input
                value={settings.jarvis_timezone}
                onChange={(e) => setSettings({ ...settings, jarvis_timezone: e.target.value })}
              />
            </label>

            <label className="field full">
              Briefing RSS/Atom Feeds (comma-separated)
              <input
                value={settings.jarvis_rss_feeds}
                onChange={(e) => setSettings({ ...settings, jarvis_rss_feeds: e.target.value })}
              />
            </label>

            <label className="field">
              OpenAI Key {settings.has_openai_api_key ? `(${settings.openai_api_key})` : ""}
              <input
                type="password"
                placeholder="Optional OPENAI_API_KEY"
                value={openaiKeyInput}
                onChange={(e) => setOpenaiKeyInput(e.target.value)}
              />
            </label>

            <label className="field">
              Gemini / Groq Keys (optional)
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  type="password"
                  placeholder="GEMINI_API_KEY"
                  value={geminiKeyInput}
                  onChange={(e) => setGeminiKeyInput(e.target.value)}
                />
                <input
                  type="password"
                  placeholder="GROQ_API_KEY"
                  value={groqKeyInput}
                  onChange={(e) => setGroqKeyInput(e.target.value)}
                />
              </div>
            </label>
          </div>

          <button type="submit" className="btn btn-approve" disabled={saving}>
            <CheckCircle2 size={15} />
            {saving ? "Saving..." : "Save & Reload Jarvis"}
          </button>
        </form>

        <hr style={{ borderColor: "var(--border)", margin: "16px 0" }} />

        <div className="field">
          <strong>
            Google Calendar OAuth2 —{" "}
            {settings.calendar.connected
              ? "Connected"
              : settings.calendar.has_credentials_file
                ? "Credentials saved (ready to authorize)"
                : "Needs credentials.json"}
          </strong>
          <textarea
            rows={3}
            placeholder="Paste Google Cloud Desktop OAuth credentials.json contents here..."
            value={credsJson}
            onChange={(e) => setCredsJson(e.target.value)}
          />
          <div className="approval-actions" style={{ marginTop: 8 }}>
            <button type="button" className="btn" onClick={handleUploadCreds}>
              Save credentials.json
            </button>
            <button type="button" className="btn btn-approve" onClick={handleAuthCalendar}>
              Authorize Google Calendar
            </button>
          </div>
          {authUrl && (
            <div style={{ marginTop: 8, fontSize: 13 }}>
              Popup blocked?{" "}
              <a
                href={authUrl}
                target="_blank"
                rel="noopener noreferrer"
                style={{ color: "var(--accent)", textDecoration: "underline" }}
              >
                Open Google Authorization Page
              </a>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
