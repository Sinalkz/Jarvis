import { useEffect, useRef } from "react";
import type { PersonaMode, VoiceState } from "../types/jarvis";

interface VoiceOrbProps {
  state: VoiceState;
  mode: PersonaMode;
  energy: number;
  onStopSpeaking: () => void;
}

export function VoiceOrb({ state, mode, energy, onStopSpeaking }: VoiceOrbProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const stateRef = useRef(state);
  const modeRef = useRef(mode);
  const energyRef = useRef(energy);

  stateRef.current = state;
  modeRef.current = mode;
  energyRef.current = energy;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let rafId = 0;
    let phase = 0;

    const render = () => {
      const w = canvas.width;
      const h = canvas.height;
      const cx = w / 2;
      const cy = h / 2;
      ctx.clearRect(0, 0, w, h);

      const curState = stateRef.current;
      const isDebate = modeRef.current === "debate";
      const baseRgb = isDebate ? "245, 158, 11" : "34, 211, 238";
      const speed = curState === "thinking" ? 0.08 : curState === "speaking" ? 0.06 : 0.025;
      phase += speed;

      const boost = Math.min(1, energyRef.current * 8);
      const pulse =
        curState === "speaking"
          ? 12 + Math.sin(phase * 2.5) * 8
          : curState === "listening"
            ? 6 + boost * 18
            : curState === "thinking"
              ? 8 + Math.sin(phase * 3) * 4
              : Math.sin(phase) * 3;

      // Outer ambient glow
      const grad = ctx.createRadialGradient(cx, cy, 18, cx, cy, 92 + pulse);
      grad.addColorStop(0, `rgba(${baseRgb}, 0.45)`);
      grad.addColorStop(0.5, `rgba(${baseRgb}, 0.14)`);
      grad.addColorStop(1, `rgba(${baseRgb}, 0)`);
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(cx, cy, 92 + pulse, 0, Math.PI * 2);
      ctx.fill();

      // Rotating segmented outer HUD rings
      for (let rIdx = 0; rIdx < 3; rIdx++) {
        const radius = 44 + rIdx * 14 + pulse * (0.25 + rIdx * 0.15);
        const dir = rIdx % 2 === 0 ? 1 : -1;
        const start = phase * dir * (0.7 + rIdx * 0.35);
        ctx.strokeStyle = `rgba(${baseRgb}, ${0.75 - rIdx * 0.2})`;
        ctx.lineWidth = rIdx === 0 ? 2.4 : 1.5;
        for (let seg = 0; seg < 4; seg++) {
          const segStart = start + (seg * Math.PI) / 2;
          ctx.beginPath();
          ctx.arc(cx, cy, radius, segStart, segStart + Math.PI / 3.2);
          ctx.stroke();
        }
      }

      // Inner core
      ctx.fillStyle = `rgba(${baseRgb}, ${curState === "idle" ? 0.55 : 0.9})`;
      ctx.beginPath();
      ctx.arc(cx, cy, 22 + pulse * 0.25, 0, Math.PI * 2);
      ctx.fill();

      rafId = requestAnimationFrame(render);
    };

    rafId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(rafId);
  }, []);

  const stateLabel =
    state === "speaking"
      ? "SPEAKING — Speak or click to interrupt"
      : state === "listening"
        ? "LISTENING"
        : state === "thinking"
          ? "PROCESSING"
          : "STANDBY";

  return (
    <div className="orb-panel">
      <button
        type="button"
        className="orb-button"
        onClick={state === "speaking" ? onStopSpeaking : undefined}
        title={state === "speaking" ? "Click to interrupt Jarvis" : "Jarvis Telemetry Core"}
      >
        <canvas ref={canvasRef} width={220} height={220} className="orb-canvas" />
      </button>
      <div className={`orb-status orb-status--${state}`}>{stateLabel}</div>
    </div>
  );
}
