# -*- coding: utf-8 -*-
"""
TTS Engine (VieNeu-TTS Voice Cloning + gTTS + Piper Offline + Edge-TTS)
=======================================================================
- Mặc định (`IOT_TTS_ENGINE=vieneu`): dùng VieNeu-TTS v3 Turbo (ONNX CPU, 0 MB VRAM)
  clone giọng Châu Tinh Trì (Vân Sơn lồng tiếng) từ `voices/van_son_chau_tinh_tri.wav`,
  tự động fallback sang gTTS / Piper offline nếu lỗi hoặc máy chưa cài `vieneu`.
- Hỗ trợ chuyển nhanh qua biến môi trường `IOT_TTS_ENGINE`:
    * `vieneu` -> Clone giọng mẫu WAV (mặc định: Vân Sơn lồng tiếng Châu Tinh Trì)
    * `gtts`   -> Giọng Google Dịch tiếng Việt (~450ms)
    * `piper`  -> Giọng VITS tiếng Việt chạy 100% offline trên PC
    * `edge`   -> Giọng Microsoft Azure Neural (`vi-VN-HoaiMyNeural`)
- Xuất đồng thời MP3 (trình duyệt) và PCM 16kHz 16-bit mono (loa I2S MAX98357A ESP32-S3).
"""

from __future__ import annotations

import asyncio
import io
import os
import pathlib
import sys
import threading

import av
import edge_tts
from gtts import gTTS
import numpy as np
import pygame
from scipy.signal import resample_poly

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

_ESPEAK_DIR = r"C:\Program Files\eSpeak NG"
if os.path.isdir(_ESPEAK_DIR) and _ESPEAK_DIR not in os.environ.get("PATH", ""):
    os.environ["PATH"] = _ESPEAK_DIR + os.pathsep + os.environ.get("PATH", "")

VOICE_FEMALE = "vi-VN-HoaiMyNeural"
VOICE_MALE = "vi-VN-NamMinhNeural"
DEFAULT_TTS_ENGINE = os.getenv("IOT_TTS_ENGINE", "gtts").strip().lower()
_DEFAULT_VOICES_DIR = pathlib.Path(__file__).resolve().parent / "voices"
DEFAULT_VIENEU_REF_AUDIO = os.getenv(
    "IOT_VIENEU_REF_AUDIO",
    str(_DEFAULT_VOICES_DIR / "van_son_chau_tinh_tri.wav"),
)
DEFAULT_VIENEU_REF_TEXT = os.getenv(
    "IOT_VIENEU_REF_TEXT",
    str(_DEFAULT_VOICES_DIR / "van_son_chau_tinh_tri.txt"),
)
DEFAULT_PIPER_MODEL = os.getenv(
    "IOT_PIPER_MODEL",
    r"E:\AI\Models\Piper\vi_VN-vais1000-medium.onnx",
)


def mp3_bytes_to_pcm16_16k(mp3_bytes: bytes) -> bytes:
    """Giải mã MP3 thành PCM 16-bit signed mono 16kHz cho loa I2S ESP32-S3."""
    if not mp3_bytes:
        return b""
    container = av.open(io.BytesIO(mp3_bytes), format="mp3")
    try:
        resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
        chunks = [
            rf.to_ndarray().tobytes()
            for frame in container.decode(audio=0)
            for rf in resampler.resample(frame)
        ]
        return b"".join(chunks)
    finally:
        container.close()


def pcm16_to_mp3_bytes(pcm16_bytes: bytes, sample_rate: int = 16000) -> bytes:
    """Nén buffer PCM 16-bit signed mono thành MP3 trong RAM bằng PyAV."""
    if not pcm16_bytes:
        return b""
    out_buf = io.BytesIO()
    container = av.open(out_buf, mode="w", format="mp3")
    try:
        stream = container.add_stream("libmp3lame", rate=sample_rate)
        stream.layout = "mono"
        pcm_arr = np.frombuffer(pcm16_bytes, dtype=np.int16).reshape(1, -1)
        frame = av.AudioFrame.from_ndarray(pcm_arr, format="s16", layout="mono")
        frame.sample_rate = sample_rate
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    finally:
        container.close()
    return out_buf.getvalue()


def resample_pcm16_mono(pcm_bytes: bytes, src_rate: int, dst_rate: int = 16000) -> bytes:
    if not pcm_bytes or src_rate == dst_rate:
        return pcm_bytes
    arr = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32)
    gcd = int(np.gcd(src_rate, dst_rate))
    up, down = dst_rate // gcd, src_rate // gcd
    res = resample_poly(arr, up, down)
    return np.clip(np.round(res), -32768, 32767).astype(np.int16).tobytes()


class TTSEngine:
    def __init__(
        self,
        voice: str = VOICE_FEMALE,
        engine: str = DEFAULT_TTS_ENGINE,
        piper_model_path: str = DEFAULT_PIPER_MODEL,
        vieneu_ref_audio: str = DEFAULT_VIENEU_REF_AUDIO,
    ):
        self.voice = voice
        self.engine = engine
        self.piper_model_path = piper_model_path
        self.vieneu_ref_audio = vieneu_ref_audio
        self._piper_voice = None
        self._piper_lock = threading.Lock()
        self._vieneu_tts = None
        self._vieneu_voice = None
        self._vieneu_init_error: str | None = None
        self._vieneu_lock = threading.Lock()
        self._mixer_ready = False

    def _ensure_piper(self):
        if self._piper_voice is not None:
            return self._piper_voice
        with self._piper_lock:
            if self._piper_voice is not None:
                return self._piper_voice
            if pathlib.Path(self.piper_model_path).is_file():
                from piper import PiperVoice
                self._piper_voice = PiperVoice.load(self.piper_model_path)
            return self._piper_voice

    def _ensure_vieneu(self):
        if self._vieneu_tts is not None and self._vieneu_voice is not None:
            return self._vieneu_tts, self._vieneu_voice
        with self._vieneu_lock:
            if self._vieneu_tts is not None and self._vieneu_voice is not None:
                return self._vieneu_tts, self._vieneu_voice
            if self._vieneu_init_error:
                raise RuntimeError(self._vieneu_init_error)
            ref_path = pathlib.Path(self.vieneu_ref_audio)
            if not ref_path.is_file():
                self._vieneu_init_error = f"Không tìm thấy audio mẫu: {ref_path}"
                raise FileNotFoundError(self._vieneu_init_error)
            try:
                from vieneu import Vieneu
                tts = Vieneu(mode="v3turbo")
                spk_emb, ref_codes = tts.encode_reference(str(ref_path), denoise=True)
                self._vieneu_tts = tts
                self._vieneu_voice = {"speaker_emb": spk_emb, "codes": ref_codes}
                return self._vieneu_tts, self._vieneu_voice
            except Exception as exc:
                self._vieneu_init_error = str(exc)
                raise

    def warmup(self) -> str:
        parts = []
        if self.engine == "vieneu" and pathlib.Path(self.vieneu_ref_audio).is_file():
            try:
                self._ensure_vieneu()
                parts.append(f"primary=vieneu ({pathlib.Path(self.vieneu_ref_audio).name})")
            except Exception as exc:
                print(f"⚠️ [TTS] VieNeu không khả dụng, fallback sang gtts/piper: {exc}")
                parts.append("primary=gtts (vieneu unavailable)")
        else:
            parts.append(f"primary={self.engine}")

        if pathlib.Path(self.piper_model_path).is_file():
            self._ensure_piper()
            parts.append(f"offline_fallback=piper ({pathlib.Path(self.piper_model_path).name})")
        return " | ".join(parts)

    def _synthesize_vieneu_sync(self, text: str) -> tuple[bytes, bytes]:
        tts, voice_dict = self._ensure_vieneu()
        with self._vieneu_lock:
            wav = tts.infer(text=text, voice=voice_dict)
        wav_arr = np.asarray(wav, dtype=np.float32)
        if wav_arr.size == 0:
            raise RuntimeError("VieNeu trả về audio rỗng")
        raw_pcm = np.clip(np.round(wav_arr * 32767.0), -32768, 32767).astype(np.int16).tobytes()
        src_rate = int(getattr(tts, "sample_rate", 48000))
        pcm_16k = resample_pcm16_mono(raw_pcm, src_rate, 16000)
        mp3_bytes = pcm16_to_mp3_bytes(pcm_16k, 16000)
        return mp3_bytes, pcm_16k

    def _synthesize_gtts_sync(self, text: str) -> tuple[bytes, bytes]:
        buf = io.BytesIO()
        gTTS(text=text, lang="vi", slow=False).write_to_fp(buf)
        mp3_bytes = buf.getvalue()
        if not mp3_bytes:
            raise RuntimeError("gTTS trả về audio rỗng")
        pcm_16k = mp3_bytes_to_pcm16_16k(mp3_bytes)
        return mp3_bytes, pcm_16k

    def _synthesize_piper_sync(self, text: str) -> tuple[bytes, bytes]:
        pv = self._ensure_piper()
        if pv is None:
            raise FileNotFoundError(f"Không tìm thấy model Piper tại {self.piper_model_path}")
        raw_pcm = b"".join(chunk.audio_int16_bytes for chunk in pv.synthesize(text))
        pcm_16k = resample_pcm16_mono(raw_pcm, pv.config.sample_rate, 16000)
        mp3_bytes = pcm16_to_mp3_bytes(pcm_16k, 16000)
        return mp3_bytes, pcm_16k

    async def _synthesize_edge_async(self, text: str) -> tuple[bytes, bytes]:
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                communicate = edge_tts.Communicate(text, self.voice)
                mp3_buf = bytearray()
                async for chunk in communicate.stream():
                    if chunk.get("type") == "audio":
                        mp3_buf.extend(chunk["data"])
                mp3_bytes = bytes(mp3_buf)
                if mp3_bytes:
                    pcm_bytes = await asyncio.to_thread(mp3_bytes_to_pcm16_16k, mp3_bytes)
                    return mp3_bytes, pcm_bytes
            except Exception as exc:
                last_err = exc
                await asyncio.sleep(0.2 * (attempt + 1))
        raise RuntimeError(f"Edge-TTS lỗi: {last_err}")

    async def synthesize_mp3_and_pcm16(self, text: str) -> tuple[bytes, bytes]:
        """Tổng hợp giọng nói tiếng Việt (VieNeu / gTTS / Piper / Edge) ra MP3 + PCM16 16kHz."""
        clean = (text or "").strip()
        if not clean:
            return b"", b""
        if clean[-1] not in ".!?…":
            clean += "."

        if (
            self.engine == "vieneu"
            and not self._vieneu_init_error
            and pathlib.Path(self.vieneu_ref_audio).is_file()
        ):
            try:
                return await asyncio.wait_for(
                    asyncio.to_thread(self._synthesize_vieneu_sync, clean),
                    timeout=25.0,
                )
            except Exception as exc:
                print(f"⚠️ [TTS VieNeu lỗi, fallback]: {exc}")

        if self.engine == "piper" and pathlib.Path(self.piper_model_path).is_file():
            return await asyncio.to_thread(self._synthesize_piper_sync, clean)

        if self.engine == "edge":
            try:
                return await asyncio.wait_for(self._synthesize_edge_async(clean), timeout=7.0)
            except Exception:
                pass

        # Fallback: Google Dịch tiếng Việt (gTTS) -> Piper offline -> Edge
        try:
            return await asyncio.wait_for(asyncio.to_thread(self._synthesize_gtts_sync, clean), timeout=6.0)
        except Exception:
            if pathlib.Path(self.piper_model_path).is_file():
                return await asyncio.to_thread(self._synthesize_piper_sync, clean)
            return await asyncio.wait_for(self._synthesize_edge_async(clean), timeout=7.0)

    def synthesize_pcm16(self, text: str) -> bytes:
        _, pcm_bytes = asyncio.run(self.synthesize_mp3_and_pcm16(text))
        return pcm_bytes

    def _ensure_mixer(self) -> None:
        if self._mixer_ready:
            return
        try:
            pygame.mixer.init()
            self._mixer_ready = True
        except Exception as exc:
            print(f"⚠️ [TTS] Không thể khởi tạo pygame audio: {exc}")

    def speak(self, text: str, play_sound: bool = True) -> str:
        """Chuyển văn bản thành giọng nói và phát ra loa máy tính."""
        if not text:
            return ""
        temp_dir = os.path.join(os.path.dirname(__file__), "temp_audio")
        os.makedirs(temp_dir, exist_ok=True)
        temp_audio = os.path.join(temp_dir, "tts_temp.mp3")
        try:
            mp3_bytes, _ = asyncio.run(self.synthesize_mp3_and_pcm16(text))
            with open(temp_audio, "wb") as f:
                f.write(mp3_bytes)
            if play_sound and os.path.exists(temp_audio):
                self._ensure_mixer()
                if self._mixer_ready:
                    pygame.mixer.music.load(temp_audio)
                    pygame.mixer.music.play()
                    while pygame.mixer.music.get_busy():
                        pygame.time.Clock().tick(10)
                    pygame.mixer.music.unload()
            return temp_audio
        except Exception as exc:
            print(f"❌ [TTS Lỗi]: {exc}")
            return ""


if __name__ == "__main__":
    import time
    tts = TTSEngine()
    print("Warmup:", tts.warmup())
    t0 = time.time()
    mp3, pcm = asyncio.run(tts.synthesize_mp3_and_pcm16("Hiện nhiệt độ phòng là 25,7 độ C."))
    print(f"✅ TTS OK in {(time.time()-t0)*1000:.0f}ms | MP3={len(mp3)}B | PCM16_16k={len(pcm)}B")
