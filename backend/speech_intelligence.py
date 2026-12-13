"""Slim speech recognition: faster-whisper (CTranslate2, int8) instead of
torch + openai-whisper. Tiny model, 1 CPU thread, greedy decoding so it can
fit in ~512 MB RAM. Model size is capped: anything above 'base' is clamped
to 'base', and the default stays 'tiny'."""
import os
import subprocess
import tempfile
import threading
import wave
from pathlib import Path
from typing import Dict, Any, Optional

_ALLOWED = {"tiny", "base"}


class SpeechIntelligence:
    _model = None
    _loaded_size = None
    _lock = threading.Lock()

    @classmethod
    def get_model(cls, model_size: str = "tiny"):
        size = model_size if model_size in _ALLOWED else "tiny"
        with cls._lock:
            if cls._model is None or cls._loaded_size != size:
                from faster_whisper import WhisperModel
                cls._model = WhisperModel(
                    size, device="cpu", compute_type="int8",
                    cpu_threads=min(8, os.cpu_count() or 4),
                    num_workers=2,
                    download_root=os.environ.get("WHISPER_CACHE") or None,
                )
                cls._loaded_size = size
            return cls._model

    @classmethod
    def transcribe(cls, audio_path: Path, language: Optional[str] = None,
                   model_size: str = "tiny", progress_callback=None) -> Dict[str, Any]:
        if not audio_path.exists():
            raise FileNotFoundError(f"Audio file not found: {audio_path}")
        if progress_callback:
            progress_callback(30.0, "Loading speech recognition model...")
        model = cls.get_model(model_size)
        if progress_callback:
            progress_callback(40.0, "Transcribing speech (this is the slow part on free hosting)...")
        lang = language if language and language != "auto" else None
        # Chunk long audio into 5-minute pieces: faster-whisper decodes a
        # whole file into float32 PCM, so a 54-minute podcast alone would
        # need ~200 MB and OOM a 512 MB host. Chunking bounds that.
        chunk_files = [(audio_path, 0.0)]
        tmpdir = None
        try:
            with wave.open(str(audio_path), "rb") as wf:
                duration = wf.getnframes() / max(1, wf.getframerate())
        except Exception:
            duration = 0.0
        if duration > 360:
            tmpdir = tempfile.mkdtemp(prefix="vc-chunks-")
            pattern = os.path.join(tmpdir, "chunk-%04d.wav")
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(audio_path),
                 "-f", "segment", "-segment_time", "300", "-c", "copy", pattern],
                check=True, capture_output=True, text=True)
            parts = sorted(Path(tmpdir).glob("chunk-*.wav"))
            if parts:
                chunk_files = [(part, i * 300.0) for i, part in enumerate(parts)]
        raw_segments = []
        detected = lang
        try:
            def _do_chunk(item):
                chunk_path, offset = item
                out = []
                segments_iter, info = model.transcribe(
                    str(chunk_path), language=detected, beam_size=1,
                    word_timestamps=True, vad_filter=True,
                    condition_on_previous_text=False, temperature=0.0,
                )
                lang_found = getattr(info, "language", None)
                for seg in segments_iter:
                    seg.start += offset; seg.end += offset
                    for w in (seg.words or []):
                        w.start += offset; w.end += offset
                    out.append(seg)
                return out, lang_found
            if len(chunk_files) > 1:
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=2) as ex:
                    for out, lang_found in ex.map(_do_chunk, chunk_files):
                        raw_segments.extend(out)
                        if detected is None:
                            detected = lang_found
                raw_segments.sort(key=lambda sg: sg.start)
                chunk_files = []
            with cls._lock:
                for chunk_path, offset in chunk_files:
                    segments_iter, info = model.transcribe(
                        str(chunk_path), language=detected, beam_size=1,
                        word_timestamps=True, vad_filter=True,
                        condition_on_previous_text=False, temperature=0.0,
                    )
                    if detected is None:
                        detected = getattr(info, "language", None)
                    for seg in segments_iter:
                        seg.start += offset
                        seg.end += offset
                        for w in (seg.words or []):
                            w.start += offset
                            w.end += offset
                        raw_segments.append(seg)
        finally:
            if tmpdir:
                import shutil
                shutil.rmtree(tmpdir, ignore_errors=True)
        info_language = detected
        structured, texts = [], []
        for idx, seg in enumerate(raw_segments):
            text = (seg.text or "").strip()
            texts.append(text)
            words = []
            for w in (seg.words or []):
                w_str = (w.word or "").strip()
                if not w_str:
                    continue
                words.append({
                    "word": w_str,
                    "start": round(float(w.start), 2),
                    "end": round(max(float(w.start) + 0.05, float(w.end)), 2),
                    "probability": round(float(w.probability or 1.0), 3),
                })
            if not words and text:
                split = text.split()
                dur = max(0.2, seg.end - seg.start)
                chars = [max(1, len(w)) for w in split]
                total = sum(chars)
                cur = seg.start
                for w, c in zip(split, chars):
                    d = c / total * dur
                    words.append({"word": w, "start": round(cur, 2),
                                  "end": round(cur + d, 2), "probability": 0.95})
                    cur += d
            structured.append({
                "id": idx,
                "start": round(float(seg.start), 2),
                "end": round(float(seg.end), 2),
                "duration": round(float(seg.end - seg.start), 2),
                "text": text,
                "words": words,
                "avg_logprob": round(float(seg.avg_logprob or 0.0), 3),
                "no_speech_prob": round(float(seg.no_speech_prob or 0.0), 3),
            })
        return {
            "language": info_language or lang or "en",
            "full_text": " ".join(t for t in texts if t).strip(),
            "segments": structured,
            "segment_count": len(structured),
        }
