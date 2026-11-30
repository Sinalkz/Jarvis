import type {
  CalendarEventItem,
  DailyBriefing,
  HealthStatus,
  IdeaItem,
  JarvisSettings,
  PersonaMode,
  VoiceOption,
} from "../types/jarvis";

async function jsonRequest<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!resp.ok) {
    const detail = await resp.text();
    throw new Error(detail || `HTTP ${resp.status}`);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  health: () => jsonRequest<HealthStatus>("/api/health"),
  getSettings: () => jsonRequest<JarvisSettings>("/api/settings"),
  updateSettings: (updates: Partial<JarvisSettings>) =>
    jsonRequest<JarvisSettings>("/api/settings", {
      method: "PUT",
      body: JSON.stringify(updates),
    }),
  listVoices: () =>
    jsonRequest<{ configured: boolean; voices: VoiceOption[] }>("/api/voices"),
  listModels: () =>
    jsonRequest<{ provider: string; active_model: string; models: string[] }>("/api/models"),
  uploadCalendarCredentials: (credentialsJson: string) =>
    jsonRequest<{ saved: boolean; calendar: HealthStatus["calendar"] }>(
      "/api/calendar/credentials",
      {
        method: "POST",
        body: JSON.stringify({ credentials_json: credentialsJson }),
      },
    ),
  authCalendar: () =>
    jsonRequest<{ connected: boolean; auth_url?: string; calendar: HealthStatus["calendar"] }>(
      "/api/calendar/auth",
      { method: "POST" },
    ),
  getTodayBriefing: () =>
    jsonRequest<{ briefing: DailyBriefing }>("/api/briefings/today"),
  refreshBriefing: () =>
    jsonRequest<{ briefing: DailyBriefing }>("/api/briefings/refresh", {
      method: "POST",
    }),
  getCalendarEvents: (days = 3) =>
    jsonRequest<{
      connected: boolean;
      events: CalendarEventItem[];
      conflicts: Array<{ first: string; second: string; overlap_start: string }>;
    }>(`/api/calendar/events?days=${days}`),
  listIdeas: () => jsonRequest<{ ideas: IdeaItem[] }>("/api/ideas"),
  createIdea: (title: string, thesis: string) =>
    jsonRequest<{ idea: IdeaItem }>("/api/ideas", {
      method: "POST",
      body: JSON.stringify({ title, thesis }),
    }),
  resolveApproval: (approvalId: string, decision: "approve" | "reject") =>
    jsonRequest<{ decision: string; message: string; result?: string }>(
      `/api/approvals/${approvalId}`,
      {
        method: "POST",
        body: JSON.stringify({ decision }),
      },
    ),
  getConversationMessages: (conversationId: string) =>
    jsonRequest<{
      conversation_id: string;
      messages: Array<{
        id: number;
        role: "user" | "assistant";
        content: string;
        channel: "voice" | "text";
      }>;
    }>(`/api/conversations/${conversationId}/messages`),
  streamChat: async function* (
    message: string,
    conversationId: string | null,
    mode: PersonaMode,
  ): AsyncGenerator<Record<string, unknown>> {
    const resp = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message,
        conversation_id: conversationId,
        mode,
      }),
    });
    if (!resp.ok || !resp.body) {
      throw new Error(`Chat stream failed (${resp.status})`);
    }
    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const line = frame.trim();
        if (!line.startsWith("data:")) continue;
        const jsonStr = line.slice(5).trim();
        if (jsonStr) {
          yield JSON.parse(jsonStr) as Record<string, unknown>;
        }
      }
    }
  },
};
