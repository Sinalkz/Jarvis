// AudioWorkletProcessor capturing 16 kHz mono Int16 PCM chunks and RMS energy.
class PCMProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._targetRate = 16000;
    this._buffer = [];
    this._chunkSamples = 1600; // 100ms at 16 kHz
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0) return true;
    const channel = input[0];
    if (!channel || channel.length === 0) return true;

    const ratio = sampleRate / this._targetRate;
    let sumSq = 0;
    for (let i = 0; i < channel.length; i++) {
      sumSq += channel[i] * channel[i];
    }
    const rms = Math.sqrt(sumSq / channel.length);

    let offset = 0;
    while (offset < channel.length) {
      const idx = Math.floor(offset);
      const sample = Math.max(-1, Math.min(1, channel[idx]));
      const int16 = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
      this._buffer.push(int16);
      offset += ratio;
    }

    while (this._buffer.length >= this._chunkSamples) {
      const slice = this._buffer.splice(0, this._chunkSamples);
      const pcm = new Int16Array(slice);
      this.port.postMessage({ pcm: pcm.buffer, rms }, [pcm.buffer]);
    }
    return true;
  }
}

registerProcessor("pcm-processor", PCMProcessor);
