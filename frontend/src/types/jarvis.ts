export type PersonaMode = "jarvis" | "debate";
export type VoiceState = "idle" | "listening" | "thinking" | "speaking";
export type VoiceInputMode = "hands_free" | "push_to_talk" | "muted";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  channel: "voice" | "text";
  tools?: Array<{ name: string; status: string }>;
  pendingApproval?: PendingApproval;
}

export interface PendingApproval {
  id: string;
  tool_call_id: string;
  tool_name: string;
  risk_tier: string;
  arguments: Record<string, unknown>;
  summary: string;
  created_at: string;
}

export interface CalendarEventItem {
  id: string;
  summary: string;
  start: string;
  end: string;
  location: string;
  description: string;
  html_link: string;
  all_day: boolean;
}

export interface IdeaItem {
  id: number;
  title: string;
  thesis: string;
  counterarguments: string[];
  status: "exploring" | "validated" | "parked";
  tags: string[];
  created_at: string;
  updated_at: string;
}

export interface DailyBriefing {
  briefing_date: string;
  summary_text: string;
  created_at: string;
  payload: {
    date: string;
    generated_at: string;
    user_name: string;
    calendar: {
      connected: boolean;
      today: CalendarEventItem[];
      tomorrow: CalendarEventItem[];
      conflicts: Array<{ first: string; second: string; overlap_start: string }>;
    };
    weather: {
      available: boolean;
      location?: string;
      temperature_c?: number;
      feels_like_c?: number;
      condition?: string;
      high_c?: number;
      low_c?: number;
      precip_chance?: number;
      reason?: string;
    };
    ideas: IdeaItem[];
    headlines: Array<{ title: string; link: string; source: string }>;
  };
}

export interface JarvisSettings {
  jarvis_llm_provider: "openrouter" | "grok" | "openai" | "gemini" | "groq" | "ollama";
  openrouter_api_key: string;
  has_openrouter_api_key: boolean;
  openrouter_model: string;
  openrouter_debate_model: string;
  openrouter_tts_model: string;
  openrouter_tts_voice: string;
  openrouter_stt_model: string;
  xai_api_key: string;
  has_xai_api_key: boolean;
  xai_model: string;
  xai_debate_model: string;
  openai_api_key: string;
  has_openai_api_key: boolean;
  openai_model: string;
  gemini_api_key: string;
  has_gemini_api_key: boolean;
  gemini_model: string;
  groq_api_key: string;
  has_groq_api_key: boolean;
  groq_model: string;
  ollama_base_url: string;
  ollama_model: string;
  elevenlabs_api_key: string;
  has_elevenlabs_api_key: boolean;
  elevenlabs_voice_id: string;
  elevenlabs_tts_model: string;
  elevenlabs_stt_model: string;
  jarvis_user_name: string;
  jarvis_location: string;
  jarvis_timezone: string;
  jarvis_rss_feeds: string;
  calendar: {
    connected: boolean;
    has_credentials_file: boolean;
    has_token_file: boolean;
  };
}

export interface VoiceOption {
  voice_id: string;
  name: string;
  category: string;
  preview_url: string;
}

export interface HealthStatus {
  status: string;
  llm_provider: string;
  llm_configured: boolean;
  elevenlabs_configured: boolean;
  openrouter_voice_configured?: boolean;
  voice_backend?: "elevenlabs" | "openrouter" | "browser_fallback";
  calendar: {
    connected: boolean;
    has_credentials_file: boolean;
    has_token_file: boolean;
  };
}
