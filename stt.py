"""Local speech-to-text for Allice using faster-whisper."""

from __future__ import annotations

import numpy as np
from faster_whisper import WhisperModel

MODEL_FOR_LANG = {
    "en": "base.en",
    "ka": "small",
}


class LocalSTT:
    """Offline Whisper STT running on CPU with int8 quantization."""

    def __init__(
        self,
        model_size: str = "base.en",
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        self.device = device
        self.compute_type = compute_type
        self.lang = "en"
        self._models: dict[str, WhisperModel] = {
            model_size: WhisperModel(model_size, device=device, compute_type=compute_type)
        }
        self.model = self._models[model_size]

    def set_language(self, lang: str) -> None:
        """Switch STT model & language ('en' -> base.en, 'ka' -> small)."""
        target = lang if lang in MODEL_FOR_LANG else "en"
        if target == self.lang:
            return
        model_size = MODEL_FOR_LANG[target]
        if model_size not in self._models:
            print(f"[STT] Loading Whisper '{model_size}' model for '{target}'...")
            self._models[model_size] = WhisperModel(
                model_size, device=self.device, compute_type=self.compute_type
            )
        self.model = self._models[model_size]
        self.lang = target

    def transcribe(self, audio: np.ndarray, lang: str | None = None) -> str:
        """Transcribe 16kHz mono int16 or float32 PCM audio into text."""
        if audio.size == 0:
            return ""

        if lang is not None:
            self.set_language(lang)

        if audio.dtype != np.float32:
            samples = audio.astype(np.float32) / 32768.0
        else:
            samples = audio

        segments, _ = self.model.transcribe(
            samples,
            language=self.lang,
            beam_size=1,
            vad_filter=True,
        )
        text = " ".join(seg.text.strip() for seg in segments if seg.text.strip())
        return text.strip()
