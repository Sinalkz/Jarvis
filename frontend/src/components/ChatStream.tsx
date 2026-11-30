import { CheckCircle2, ShieldAlert, Wrench, XCircle } from "lucide-react";
import { useEffect, useRef } from "react";
import type { ChatMessage } from "../types/jarvis";

interface ChatStreamProps {
  messages: ChatMessage[];
  partialTranscript: string;
  onResolveApproval: (approvalId: string, decision: "approve" | "reject") => void;
}

export function ChatStream({
  messages,
  partialTranscript,
  onResolveApproval,
}: ChatStreamProps) {
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, partialTranscript]);

  return (
    <div className="chat-stream">
      {messages.length === 0 && !partialTranscript && (
        <div className="chat-empty">
          <p className="chat-empty-title">J.A.R.V.I.S. Online</p>
          <p className="chat-empty-sub">
            Ask for your morning briefing, toggle Debate mode to stress-test an idea, or check and
            manage your Google Calendar by voice or text.
          </p>
        </div>
      )}

      {messages.map((msg) => (
        <div key={msg.id} className={`msg-row msg-row--${msg.role}`}>
          <div className={`msg-bubble msg-bubble--${msg.role}`}>
            <div className="msg-meta">
              <span>{msg.role === "user" ? "You" : "J.A.R.V.I.S."}</span>
              <span className="msg-channel">{msg.channel}</span>
            </div>

            {msg.tools && msg.tools.length > 0 && (
              <div className="tool-pills">
                {msg.tools.map((t, idx) => (
                  <span key={`${t.name}-${idx}`} className="tool-pill">
                    <Wrench size={12} />
                    {t.name}
                  </span>
                ))}
              </div>
            )}

            <div className="msg-content">{msg.content || "..."}</div>

            {msg.pendingApproval && (
              <div className="approval-card">
                <div className="approval-header">
                  <ShieldAlert size={16} />
                  <span>Confirmation Required ({msg.pendingApproval.risk_tier})</span>
                </div>
                <p className="approval-summary">{msg.pendingApproval.summary}</p>
                <div className="approval-actions">
                  <button
                    type="button"
                    className="btn btn-approve"
                    onClick={() => onResolveApproval(msg.pendingApproval!.id, "approve")}
                  >
                    <CheckCircle2 size={15} />
                    Approve
                  </button>
                  <button
                    type="button"
                    className="btn btn-reject"
                    onClick={() => onResolveApproval(msg.pendingApproval!.id, "reject")}
                  >
                    <XCircle size={15} />
                    Cancel
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      ))}

      {partialTranscript && (
        <div className="msg-row msg-row--user">
          <div className="msg-bubble msg-bubble--user msg-bubble--partial">
            <div className="msg-meta">
              <span>You</span>
              <span className="msg-channel">listening...</span>
            </div>
            <div className="msg-content">{partialTranscript}</div>
          </div>
        </div>
      )}

      <div ref={bottomRef} />
    </div>
  );
}
