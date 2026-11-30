import { Calendar, Flame, Lightbulb } from "lucide-react";
import type { CalendarEventItem, IdeaItem } from "../types/jarvis";

interface IdeasCalendarPanelProps {
  calendarConnected: boolean;
  events: CalendarEventItem[];
  ideas: IdeaItem[];
  onOpenSetup: () => void;
  onDebateIdea: (idea: IdeaItem) => void;
}

function formatTime(iso: string, allDay: boolean): string {
  if (!iso) return "";
  if (allDay) return "All day";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function IdeasCalendarPanel({
  calendarConnected,
  events,
  ideas,
  onOpenSetup,
  onDebateIdea,
}: IdeasCalendarPanelProps) {
  return (
    <>
      <div className="hud-card">
        <div className="hud-card-header">
          <h2 className="hud-card-title">
            <Calendar size={15} />
            Google Calendar
          </h2>
          {!calendarConnected && (
            <button type="button" className="btn" onClick={onOpenSetup}>
              Connect
            </button>
          )}
        </div>
        {!calendarConnected ? (
          <p className="item-sub">
            Google Calendar is not linked yet. Add your OAuth desktop credentials in Setup to see
            live events and manage bookings.
          </p>
        ) : events.length === 0 ? (
          <p className="item-sub">No upcoming events in the next few days.</p>
        ) : (
          <ul className="card-list">
            {events.slice(0, 6).map((ev) => (
              <li key={ev.id} className="card-list-item">
                <strong>{ev.summary}</strong>
                <div className="item-sub">
                  {formatTime(ev.start, ev.all_day)}
                  {ev.location ? ` • ${ev.location}` : ""}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="hud-card">
        <div className="hud-card-header">
          <h2 className="hud-card-title">
            <Lightbulb size={15} />
            Idea Threads ({ideas.length})
          </h2>
        </div>
        {ideas.length === 0 ? (
          <p className="item-sub">
            No saved ideas yet. Switch to Debate Mode and pitch a concept to track theses and
            counterarguments here.
          </p>
        ) : (
          <ul className="card-list">
            {ideas.slice(0, 6).map((idea) => (
              <li key={idea.id} className="card-list-item">
                <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                  <strong>{idea.title}</strong>
                  <button
                    type="button"
                    className="btn"
                    style={{ padding: "2px 8px", fontSize: "0.74rem" }}
                    onClick={() => onDebateIdea(idea)}
                    title="Argue this idea in Debate Mode"
                  >
                    <Flame size={12} />
                    Spar
                  </button>
                </div>
                <div className="item-sub">{idea.thesis}</div>
                {idea.counterarguments.length > 0 && (
                  <div className="item-sub">
                    Counterpoints: {idea.counterarguments.length} • Status: {idea.status}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}
