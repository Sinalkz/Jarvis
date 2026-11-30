import { CloudSun, Newspaper, RefreshCw, Sparkles, Volume2 } from "lucide-react";
import type { DailyBriefing } from "../types/jarvis";

interface BriefingPanelProps {
  briefing: DailyBriefing | null;
  loading: boolean;
  onRefresh: () => void;
  onSpeakSummary: (summary: string) => void;
}

export function BriefingPanel({
  briefing,
  loading,
  onRefresh,
  onSpeakSummary,
}: BriefingPanelProps) {
  const weather = briefing?.payload.weather;
  const headlines = briefing?.payload.headlines ?? [];
  const conflicts = briefing?.payload.calendar.conflicts ?? [];

  return (
    <div className="hud-card">
      <div className="hud-card-header">
        <h2 className="hud-card-title">
          <Sparkles size={15} />
          Daily Briefing
        </h2>
        <div className="approval-actions">
          {briefing?.summary_text && (
            <button
              type="button"
              className="btn"
              onClick={() => onSpeakSummary(briefing.summary_text)}
              title="Read briefing aloud"
            >
              <Volume2 size={14} />
              Speak
            </button>
          )}
          <button
            type="button"
            className="btn"
            onClick={onRefresh}
            disabled={loading}
            title="Refresh live weather, calendar, and feeds"
          >
            <RefreshCw size={14} />
            {loading ? "Syncing..." : "Refresh"}
          </button>
        </div>
      </div>

      {!briefing ? (
        <p className="item-sub">Compiling today&apos;s briefing...</p>
      ) : (
        <div className="card-list">
          <div className="card-list-item">
            <div>{briefing.summary_text}</div>
            <div className="item-sub">Date: {briefing.briefing_date}</div>
          </div>

          {weather?.available && (
            <div className="card-list-item">
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <CloudSun size={15} color="#22d3ee" />
                <strong>{weather.location}</strong> — {weather.temperature_c}°C ({weather.condition})
              </div>
              <div className="item-sub">
                High {weather.high_c}°C / Low {weather.low_c}°C
                {weather.precip_chance !== undefined ? ` • Precip ${weather.precip_chance}%` : ""}
              </div>
            </div>
          )}

          {conflicts.length > 0 && (
            <div className="approval-card" style={{ marginTop: 0 }}>
              <div className="approval-header">Schedule Conflicts Detected</div>
              {conflicts.map((c, idx) => (
                <div key={idx} className="item-sub">
                  {c.first} overlaps with {c.second}
                </div>
              ))}
            </div>
          )}

          {headlines.length > 0 && (
            <div className="card-list-item">
              <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 4 }}>
                <Newspaper size={14} color="#22d3ee" />
                <strong>Topic Feeds</strong>
              </div>
              {headlines.slice(0, 4).map((item, idx) => (
                <div key={idx} className="item-sub" style={{ marginTop: 4 }}>
                  <a
                    href={item.link || "#"}
                    target="_blank"
                    rel="noreferrer"
                    style={{ color: "#e2e8f0", textDecoration: "none" }}
                  >
                    • {item.title}
                  </a>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
