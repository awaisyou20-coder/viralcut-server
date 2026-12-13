"""Slim audio extraction/dynamics using ffmpeg + stdlib only (no numpy)."""
import math
import subprocess
import wave
from array import array
from pathlib import Path
from typing import Dict, Any
from backend.config import AUDIO_DIR, settings


class AudioExtractor:
    @staticmethod
    def extract_pcm_audio(video_path: Path, job_id: str) -> Path:
        output_wav = AUDIO_DIR / f"{job_id}_audio.wav"
        if output_wav.exists() and output_wav.stat().st_size > 44:
            return output_wav
        cmd = [settings.ffmpeg_binary, "-y", "-i", str(video_path), "-vn",
               "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", str(output_wav)]
        try:
            subprocess.run(cmd, capture_output=True, text=True, check=True)
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"FFmpeg audio extraction failed: {e.stderr[-500:]}")
        if not output_wav.exists() or output_wav.stat().st_size <= 44:
            raise RuntimeError("Extracted audio file is empty or missing audio track.")
        return output_wav

    @staticmethod
    def analyze_audio_dynamics(wav_path: Path, window_size_sec: float = 0.5) -> Dict[str, Any]:
        with wave.open(str(wav_path), "rb") as wf:
            sample_rate = wf.getframerate()
            num_frames = wf.getnframes()
            audio_bytes = wf.readframes(num_frames)
        samples = array("h")
        samples.frombytes(audio_bytes[: len(audio_bytes) // 2 * 2])
        if not samples:
            return {"envelope": [], "duration": 0.0, "mean_rms": 0.0, "peak_rms": 0.0}
        per_window = max(1, int(sample_rate * window_size_sec))
        envelope, silences = [], []
        for i in range(len(samples) // per_window):
            chunk = samples[i * per_window:(i + 1) * per_window]
            # step-sample every 4th sample: plenty for an energy envelope, 4x cheaper
            acc = 0.0
            n = 0
            for v in chunk[::4]:
                f = v / 32768.0
                acc += f * f
                n += 1
            rms = math.sqrt(acc / max(1, n))
            start = round(i * window_size_sec, 2)
            envelope.append({"time": start, "rms": round(rms, 4)})
            if rms < 0.015:
                silences.append((start, round(start + window_size_sec, 2)))
        vals = [e["rms"] for e in envelope] or [0.0]
        return {
            "duration": round(num_frames / sample_rate, 2) if sample_rate else 0.0,
            "envelope": envelope,
            "mean_rms": round(sum(vals) / len(vals), 4),
            "peak_rms": round(max(vals), 4),
            "silence_intervals": silences,
            "window_size": window_size_sec,
        }

    @staticmethod
    def get_energy_for_range(audio_dynamics: Dict[str, Any], start_time: float, end_time: float) -> float:
        envelope = audio_dynamics.get("envelope", [])
        vals = [e["rms"] for e in envelope if start_time <= e["time"] <= end_time]
        if not vals:
            return 0.5
        mean_rms = audio_dynamics.get("mean_rms", 0.05) or 0.05
        ratio = (sum(vals) / len(vals)) / mean_rms
        return round(min(1.0, max(0.1, ratio * 0.5)), 3)
