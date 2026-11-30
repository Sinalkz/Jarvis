/**
 * Cross-platform Web Audio capture (16 kHz PCM AudioWorklet) and
 * gapless 24 kHz PCM playback with instant barge-in cancellation.
 */

export function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}

export function base64ToUint8Array(base64: string): Uint8Array {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

export function base64ToInt16(base64: string): Int16Array {
  return new Int16Array(base64ToUint8Array(base64).buffer);
}

export class JarvisAudioEngine {
  private captureCtx: AudioContext | null = null;
  private playbackCtx: AudioContext | null = null;
  private micStream: MediaStream | null = null;
  private workletNode: AudioWorkletNode | null = null;
  private activeSources: Set<AudioBufferSourceNode> = new Set();
  private nextStartTime = 0;
  private isCapturing = false;
  private isPlayingAudio = false;
  private speechStreakFrames = 0;
  private decodeChain: Promise<void> = Promise.resolve();
  private playbackGeneration = 0;

  private onChunk: (pcmBase64: string, rms: number) => void;
  private onBargeIn: () => void;
  private onEnergy: (rms: number) => void;

  constructor(opts: {
    onChunk: (pcmBase64: string, rms: number) => void;
    onBargeIn: () => void;
    onEnergy: (rms: number) => void;
  }) {
    this.onChunk = opts.onChunk;
    this.onBargeIn = opts.onBargeIn;
    this.onEnergy = opts.onEnergy;
  }

  async ensurePlaybackContext(): Promise<AudioContext> {
    if (!this.playbackCtx || this.playbackCtx.state === "closed") {
      this.playbackCtx = new AudioContext({ sampleRate: 24000 });
    }
    if (this.playbackCtx.state === "suspended") {
      await this.playbackCtx.resume();
    }
    return this.playbackCtx;
  }

  async startMic(bargeInEnabled: () => boolean): Promise<void> {
    if (this.isCapturing) return;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    const ctx = new AudioContext();
    await ctx.audioWorklet.addModule("/pcm-processor.js");

    const source = ctx.createMediaStreamSource(stream);
    const node = new AudioWorkletNode(ctx, "pcm-processor");
    node.port.onmessage = (event: MessageEvent<{ pcm: ArrayBuffer; rms: number }>) => {
      const { pcm, rms } = event.data;
      this.onEnergy(rms);

      // Client-side barge-in: require 2 consecutive voice frames (>0.045 RMS) while speaking.
      if (bargeInEnabled() && this.isPlayingAudio && rms > 0.045) {
        this.speechStreakFrames += 1;
        if (this.speechStreakFrames >= 2) {
          this.speechStreakFrames = 0;
          this.stopPlayback();
          this.onBargeIn();
        }
      } else {
        this.speechStreakFrames = 0;
      }

      this.onChunk(arrayBufferToBase64(pcm), rms);
    };

    source.connect(node);
    this.micStream = stream;
    this.captureCtx = ctx;
    this.workletNode = node;
    this.isCapturing = true;
  }

  stopMic(): void {
    this.isCapturing = false;
    this.speechStreakFrames = 0;
    this.workletNode?.disconnect();
    this.workletNode = null;
    this.micStream?.getTracks().forEach((t) => t.stop());
    this.micStream = null;
    if (this.captureCtx && this.captureCtx.state !== "closed") {
      void this.captureCtx.close();
    }
    this.captureCtx = null;
    this.onEnergy(0);
  }

  private scheduleAudioBuffer(ctx: AudioContext, buffer: AudioBuffer): void {
    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(ctx.destination);

    const now = ctx.currentTime;
    if (this.nextStartTime < now + 0.015) {
      this.nextStartTime = now + 0.025;
    }
    const startAt = this.nextStartTime;
    this.nextStartTime += buffer.duration;
    this.isPlayingAudio = true;

    this.activeSources.add(src);
    src.onended = () => {
      this.activeSources.delete(src);
      if (this.activeSources.size === 0) {
        this.isPlayingAudio = false;
      }
    };
    src.start(startAt);
  }

  async enqueuePcm24k(base64Chunk: string): Promise<void> {
    const ctx = await this.ensurePlaybackContext();
    const int16 = base64ToInt16(base64Chunk);
    if (int16.length === 0) return;

    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) {
      float32[i] = int16[i] / 32768;
    }

    const buffer = ctx.createBuffer(1, float32.length, 24000);
    buffer.getChannelData(0).set(float32);
    this.scheduleAudioBuffer(ctx, buffer);
  }

  enqueueMp3Chunk(base64Chunk: string): Promise<void> {
    const gen = this.playbackGeneration;
    this.decodeChain = this.decodeChain.then(async () => {
      if (gen !== this.playbackGeneration) return;
      const ctx = await this.ensurePlaybackContext();
      const raw = base64ToUint8Array(base64Chunk);
      const copy = new ArrayBuffer(raw.byteLength);
      new Uint8Array(copy).set(raw);
      const audioBuffer = await ctx.decodeAudioData(copy);
      if (gen !== this.playbackGeneration) return;
      this.scheduleAudioBuffer(ctx, audioBuffer);
    });
    return this.decodeChain;
  }

  speakBrowserFallback(text: string): void {
    if (!("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.rate = 1.05;
    utter.pitch = 0.95;
    this.isPlayingAudio = true;
    utter.onend = () => {
      this.isPlayingAudio = false;
    };
    utter.onerror = () => {
      this.isPlayingAudio = false;
    };
    window.speechSynthesis.speak(utter);
  }

  stopPlayback(): void {
    this.playbackGeneration += 1;
    for (const src of this.activeSources) {
      try {
        src.stop();
      } catch {
        // Ignore already-stopped nodes
      }
    }
    this.activeSources.clear();
    this.nextStartTime = 0;
    this.isPlayingAudio = false;
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  }
}
