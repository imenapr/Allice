"""TTS adapter interface and Edge-TTS + pygame.mixer implementation for Allice."""

from __future__ import annotations

import asyncio
import math
import os
import re
import tempfile
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

import edge_tts
import pygame

VOICE_FOR_LANG = {
    "en": "en-US-JennyNeural",
    "ka": "ka-GE-EkaNeural",
}

POPULAR_VOICES = [
    {"id": "en-US-JennyNeural", "label": "Jenny (US English)"},
    {"id": "en-US-AriaNeural", "label": "Aria (US English)"},
    {"id": "en-US-GuyNeural", "label": "Guy (US English)"},
    {"id": "en-GB-SoniaNeural", "label": "Sonia (UK English)"},
    {"id": "ka-GE-EkaNeural", "label": "Eka (Georgian)"},
    {"id": "ka-GE-GiorgiNeural", "label": "Giorgi (Georgian)"},
]


def split_sentences(text: str) -> list[str]:
    """Split text into spoken sentences matching the HUD's Lyric splitter."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p.strip()]
    return parts if parts else ([text.strip()] if text.strip() else [])


class TTSAdapter(ABC):
    """Minimal adapter interface so additional TTS engines can be plugged in."""

    @abstractmethod
    def set_language(self, lang: str) -> None:
        """Select voice/settings for the active language code."""

    @abstractmethod
    def set_voice(self, voice: str) -> None:
        """Explicitly set the voice identifier."""

    @abstractmethod
    def speak(
        self,
        text: str,
        stop_event: threading.Event | None = None,
        on_level: Callable[[float], None] | None = None,
        on_sentence: Callable[[int, list[str]], None] | None = None,
        on_start: Callable[[], None] | None = None,
        lang: str | None = None,
    ) -> None:
        """Speak text aloud."""


class EdgeTTSAdapter(TTSAdapter):
    """Synthesizes speech with edge-tts (pipelined per sentence) and plays via pygame.mixer."""

    def __init__(self, voice: str = VOICE_FOR_LANG["en"]) -> None:
        self.default_voice = voice or VOICE_FOR_LANG["en"]
        self.voice = self.default_voice
        if not pygame.mixer.get_init():
            pygame.mixer.init(frequency=24000, buffer=512)

    def set_voice(self, voice: str) -> None:
        if voice and voice.strip():
            self.default_voice = voice.strip()
            self.voice = self.default_voice

    def set_language(self, lang: str) -> None:
        """Switch TTS voice ('ka' -> ka-GE-EkaNeural, 'en' -> configured default voice)."""
        if lang == "ka":
            self.voice = VOICE_FOR_LANG["ka"]
        else:
            self.voice = self.default_voice

    def _synth_sync(self, text: str, output_path: str, voice: str) -> str:
        async def _run() -> None:
            communicate = edge_tts.Communicate(text, voice)
            await communicate.save(output_path)

        asyncio.run(_run())
        return output_path

    def speak(
        self,
        text: str,
        stop_event: threading.Event | None = None,
        on_level: Callable[[float], None] | None = None,
        on_sentence: Callable[[int, list[str]], None] | None = None,
        on_start: Callable[[], None] | None = None,
        lang: str | None = None,
    ) -> None:
        """Stream-synthesize sentence 0 immediately while prefetching remaining sentences."""
        sentences = split_sentences(text)
        if not sentences:
            return

        if lang is not None:
            self.set_language(lang)
        active_voice = self.voice

        tmp_paths: list[str] = []
        for _ in sentences:
            fd, tmp_path = tempfile.mkstemp(prefix="allice_tts_", suffix=".mp3")
            os.close(fd)
            tmp_paths.append(tmp_path)

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures: list[Future[str]] = [
                    pool.submit(self._synth_sync, s, p, active_voice)
                    for s, p in zip(sentences, tmp_paths)
                ]

                started = False
                for idx, fut in enumerate(futures):
                    if stop_event is not None and stop_event.is_set():
                        break

                    tmp_path = fut.result()
                    if stop_event is not None and stop_event.is_set():
                        break

                    if not started:
                        started = True
                        if on_start is not None:
                            on_start()

                    if on_sentence is not None:
                        on_sentence(idx, sentences)

                    pygame.mixer.music.load(tmp_path)
                    pygame.mixer.music.play()

                    start = time.monotonic()
                    while pygame.mixer.music.get_busy():
                        if stop_event is not None and stop_event.is_set():
                            pygame.mixer.music.stop()
                            break
                        if on_level is not None:
                            elapsed = time.monotonic() - start
                            level = 0.4 + 0.4 * abs(math.sin(elapsed * 11.0))
                            on_level(level)
                        time.sleep(0.03)

                    try:
                        pygame.mixer.music.unload()
                    except Exception:
                        pass
        finally:
            if on_level is not None:
                on_level(0.0)
            try:
                pygame.mixer.music.unload()
            except Exception:
                pass
            for tmp_path in tmp_paths:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass


SpeechOutput = EdgeTTSAdapter
