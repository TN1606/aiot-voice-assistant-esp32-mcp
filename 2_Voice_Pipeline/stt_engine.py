# -*- coding: utf-8 -*-
"""
STT Engine Độc Lập (Local GPU RTX 5080 - Faster-Whisper + Silero VAD)
====================================================================
- Nhận diện giọng nói tiếng Việt 100% local, không phụ thuộc Google STT.
- Tự động nạp thư viện CUDA 12 có sẵn của Ollama (hoặc nvidia-cublas-cu12)
  để chạy trực tiếp trên GPU RTX 5080 (int8_float16), fallback CPU int8 nếu cần.
- Giải mã mọi định dạng âm thanh (WebM/Opus/MP3/WAV) bằng PyAV ngay trong RAM.
"""

from __future__ import annotations

import io
import os
import pathlib
import re
import sys
import tempfile
import threading
import time
import wave

import av
import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def _register_cuda_dlls() -> None:
    """Đăng ký đường dẫn DLL CUDA 12 cục bộ (từ Ollama hoặc nvidia packages) trên Windows."""
    if os.name != "nt":
        return
    candidates = [
        pathlib.Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "lib" / "ollama" / "cuda_v12",
        pathlib.Path(sys.prefix) / "Lib" / "site-packages" / "nvidia" / "cublas" / "bin",
        pathlib.Path(sys.prefix) / "Lib" / "site-packages" / "nvidia" / "cudnn" / "bin",
    ]
    for folder in candidates:
        if folder.is_dir():
            try:
                os.add_dll_directory(str(folder))
            except OSError:
                pass
            path_str = str(folder)
            if path_str not in os.environ.get("PATH", ""):
                os.environ["PATH"] = path_str + os.pathsep + os.environ.get("PATH", "")


_register_cuda_dlls()
from faster_whisper import WhisperModel  # noqa: E402


DEFAULT_WHISPER_MODEL = os.getenv("IOT_WHISPER_MODEL", "large-v3-turbo")
DEFAULT_WHISPER_DEVICE = os.getenv("IOT_WHISPER_DEVICE", "auto")  # auto | cuda | cpu

_HALLUCINATION_PATTERNS = (
    "subscribe cho kênh",
    "la la school",
    "ghiền mì gõ",
    "để không bỏ lỡ những vid",
    "hãy đăng ký kênh",
    "cảm ơn các bạn đã theo dõi",
    "cảm ơn các bạn đã xem video",
    "hẹn gặp lại các bạn trong những video",
    "chưa nghe rõ",
    "chưa nghe ngõ",
    "nói lại câu lệnh giúp",
)

_STT_VI_NORMALIZATIONS = (
    (re.compile(r"\bđọc sát\b|\bđọc sắp\b", re.IGNORECASE), "đọc sách"),
    (re.compile(r"\bđồ ẩm\b|\bđồ ấm\b|\bđộ ấm\b|\bdo âm\b", re.IGNORECASE), "độ ẩm"),
    (re.compile(r"\bnhư đồ\b|\bnhịt đồ\b|\bnhiệm đồ\b", re.IGNORECASE), "nhiệt độ"),
    (re.compile(r"\bnhiệt độ phong\b", re.IGNORECASE), "nhiệt độ phòng"),
    (re.compile(r"\bcần độ ánh sáng\b", re.IGNORECASE), "cường độ ánh sáng"),
    (re.compile(r"\banh sáng\b", re.IGNORECASE), "ánh sáng"),
)


def _normalize_vi_stt(text: str) -> str:
    norm = (text or "").strip()
    for pat, repl in _STT_VI_NORMALIZATIONS:
        norm = pat.sub(repl, norm)
    return norm


class STTEngine:
    def __init__(
        self,
        model_size: str = DEFAULT_WHISPER_MODEL,
        device: str = DEFAULT_WHISPER_DEVICE,
    ):
        self.model_size = model_size
        self.requested_device = device
        self.active_device = "cpu"
        self.compute_type = "int8"
        self._model: WhisperModel | None = None
        self._lock = threading.Lock()

    def _ensure_model(self) -> WhisperModel:
        if self._model is not None:
            return self._model

        with self._lock:
            if self._model is not None:
                return self._model

            t0 = time.time()
            try_cuda = self.requested_device in ("auto", "cuda")
            if try_cuda:
                try:
                    import ctranslate2

                    if ctranslate2.get_cuda_device_count() > 0:
                        self._model = WhisperModel(
                            self.model_size,
                            device="cuda",
                            compute_type="int8_float16",
                        )
                        self.active_device = "cuda"
                        self.compute_type = "int8_float16"
                        print(
                            f"✅ [STT] Faster-Whisper '{self.model_size}' sẵn sàng trên GPU CUDA ({time.time() - t0:.2f}s)"
                        )
                        return self._model
                except Exception as exc:
                    print(f"⚠️ [STT] Không khởi tạo được CUDA ({exc}), chuyển sang CPU int8.")

            self._model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type="int8",
                cpu_threads=max(4, min(8, os.cpu_count() or 4)),
            )
            self.active_device = "cpu"
            self.compute_type = "int8"
            print(
                f"✅ [STT] Faster-Whisper '{self.model_size}' sẵn sàng trên CPU int8 ({time.time() - t0:.2f}s)"
            )
            return self._model

    def warmup(self) -> str:
        """Nạp trước model Whisper vào VRAM để lệnh thoại đầu tiên không bị trễ."""
        model = self._ensure_model()
        silence = np.zeros(16000, dtype=np.float32)
        segs, _ = model.transcribe(silence, language="vi", beam_size=1)
        list(segs)
        return f"{self.model_size} ({self.active_device}/{self.compute_type})"

    @staticmethod
    def _decode_to_float32_16k(audio_bytes: bytes, fmt_hint: str | None = None) -> np.ndarray:
        """Giải mã WebM/Opus/MP3/OGG/WAV trong RAM về numpy float32 mono 16kHz."""
        if not audio_bytes:
            return np.zeros(0, dtype=np.float32)

        buf = io.BytesIO(audio_bytes)
        container = av.open(buf, format=fmt_hint) if fmt_hint else av.open(buf)
        try:
            resampler = av.audio.resampler.AudioResampler(
                format="s16",
                layout="mono",
                rate=16000,
            )
            pcm_chunks = []
            for frame in container.decode(audio=0):
                for rf in resampler.resample(frame):
                    pcm_chunks.append(rf.to_ndarray().tobytes())
        finally:
            container.close()

        pcm_bytes = b"".join(pcm_chunks)
        if not pcm_bytes:
            return np.zeros(0, dtype=np.float32)
        return np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0

    def _transcribe_float32(self, audio_f32: np.ndarray) -> str:
        if audio_f32.size < 1600:  # < 0.1s
            return ""

        # Khử DC offset để đo RMS chính xác và tránh méo tiếng nói nhỏ
        audio_f32 = audio_f32 - float(np.mean(audio_f32))

        # Kiểm tra nhanh năng lượng tránh hallucination khi hoàn toàn im lặng / nhiễu nền
        rms = float(np.sqrt(np.mean(np.square(audio_f32))))
        if rms < 0.004:
            return ""

        # Chuẩn hóa theo RMS (tránh bị 1 xung click peak làm nhỏ tiếng nói)
        if rms < 0.09:
            gain = min(10.0, 0.10 / rms)
            audio_f32 = np.clip(audio_f32 * gain, -0.98, 0.98)

        model = self._ensure_model()
        # Không truyền initial_prompt vì Whisper rất dễ bị lệch sang văn mẫu YouTube tiếng Việt
        segments, _ = model.transcribe(
            audio_f32,
            language="vi",
            beam_size=5,
            temperature=0.0,
            vad_filter=True,
            vad_parameters={
                "threshold": 0.55,
                "min_speech_duration_ms": 250,
                "min_silence_duration_ms": 350,
                "speech_pad_ms": 200,
            },
            condition_on_previous_text=False,
            no_speech_threshold=0.5,
            log_prob_threshold=-1.0,
            compression_ratio_threshold=2.2,
        )
        valid_parts = []
        for seg in segments:
            if getattr(seg, "no_speech_prob", 0.0) > 0.55:
                continue
            if getattr(seg, "avg_logprob", 0.0) < -1.0:
                continue
            part = seg.text.strip()
            if not part:
                continue
            lower_part = part.lower()
            if any(pat in lower_part for pat in _HALLUCINATION_PATTERNS):
                continue
            valid_parts.append(part)
        return _normalize_vi_stt(" ".join(valid_parts).strip())

    def transcribe_pcm16(self, pcm_bytes: bytes, sample_rate: int = 16000) -> str:
        """Nhận diện trực tiếp buffer PCM 16-bit signed mono (từ micro INMP441 ESP32-S3)."""
        if not pcm_bytes or len(pcm_bytes) < 3200:
            return ""
        # Nếu gửi kèm header WAV RIFF -> tách giải mã chuẩn
        if pcm_bytes[:4] == b"RIFF":
            return self.transcribe_audio_bytes(pcm_bytes, fmt_hint="wav")

        if sample_rate == 16000:
            usable = len(pcm_bytes) - (len(pcm_bytes) % 2)
            audio_f32 = np.frombuffer(pcm_bytes[:usable], dtype=np.int16).astype(np.float32) / 32768.0
            return self._transcribe_float32(audio_f32)

        # Resample nếu sample_rate khác 16kHz
        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        return self.transcribe_audio_bytes(wav_buf.getvalue(), fmt_hint="wav")

    def transcribe_audio_bytes(self, audio_bytes: bytes, fmt_hint: str | None = None) -> str:
        """Nhận diện trực tiếp bytes âm thanh từ trình duyệt (WebM/Ogg/WAV/MP3)."""
        try:
            audio_f32 = self._decode_to_float32_16k(audio_bytes, fmt_hint=fmt_hint)
            return self._transcribe_float32(audio_f32)
        except Exception as exc:
            print(f"❌ [STT Bytes Lỗi]: {exc}")
            return ""

    def transcribe_audio_file(self, audio_file_path: str) -> str:
        """Chuyển đổi file âm thanh trên đĩa thành văn bản tiếng Việt."""
        try:
            with open(audio_file_path, "rb") as f:
                data = f.read()
            ext = pathlib.Path(audio_file_path).suffix.lstrip(".").lower() or None
            return self.transcribe_audio_bytes(data, fmt_hint=ext)
        except Exception as exc:
            print(f"❌ [STT File Lỗi]: {exc}")
            return ""

    def listen_from_mic(self, max_duration_s: float = 6.0) -> str:
        """Thu âm qua microphone laptop (sounddevice) với tự động dừng khi im lặng."""
        try:
            import sounddevice as sd

            sample_rate = 16000
            chunk_samples = 1600  # 100ms
            max_chunks = int(max_duration_s * 10)
            silence_limit = 12    # 1.2s im lặng sau khi nói -> dừng
            speech_started = False
            silent_chunks = 0
            frames = []

            print("\n🎤 Đang lắng nghe giọng nói qua microphone (Faster-Whisper Local)...")
            with sd.InputStream(samplerate=sample_rate, channels=1, dtype="float32") as stream:
                for _ in range(max_chunks):
                    data, _ = stream.read(chunk_samples)
                    mono = data[:, 0].copy()
                    frames.append(mono)
                    rms = float(np.sqrt(np.mean(np.square(mono))))
                    if rms > 0.015:
                        speech_started = True
                        silent_chunks = 0
                    elif speech_started:
                        silent_chunks += 1
                        if silent_chunks >= silence_limit:
                            break

            if not frames or not speech_started:
                print("⚠️ Không phát hiện giọng nói.")
                return ""

            audio_f32 = np.concatenate(frames)
            print("⏳ Đang nhận diện tiếng Việt trên GPU...")
            return self._transcribe_float32(audio_f32)
        except Exception as exc:
            print(f"❌ [STT Mic Lỗi]: {exc}")
            return ""


if __name__ == "__main__":
    stt = STTEngine()
    info = stt.warmup()
    print(f"STT Engine sẵn sàng: {info}")
