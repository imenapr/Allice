"""Simple GUI for Allice wake-word training.

Records positive (wake word) and negative samples, shows RMS live,
suggests negative sentences, and runs training + ONNX export.

Usage:
    python trainer/train_ui.py
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
import threading
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
SAMPLES_DIR = ROOT_DIR / "trainer" / "samples"
POS_DIR = SAMPLES_DIR / "positive"
NEG_DIR = SAMPLES_DIR / "negative"
MODEL_OUT = ROOT_DIR / "models" / "wakeword" / "alice.onnx"

SAMPLE_RATE = 16000
RECORD_SEC = 1.5
FRAME_SAMPLES = 1280

# Negative sentence suggestions grouped by length
NEGATIVE_SENTENCES = {
    "Short (1-2 words)": [
        "Hey", "Hello", "Stop", "Wait", "No", "Yes", "Sorry",
        "Hi", "Bye", "OK", "Please", "Thanks",
    ],
    "Medium (3-6 words)": [
        "Hey computer", "What time is it", "Play some music",
        "Turn on the lights", "What's the weather", "Set a timer",
        "Read my messages", "Open the browser", "Tell me a joke",
        "How are you", "Good morning", "Good night",
    ],
    "Longer (7+ words)": [
        "What's on my calendar today",
        "Remind me to call mom later",
        "Search for the nearest coffee shop",
        "Read the latest news headlines",
        "Send a text to Sarah",
        "What's the weather like tomorrow",
        "Play my favorite playlist",
        "Set an alarm for 7 AM",
        "Turn off the living room lights",
        "Read my unread emails",
    ],
    "Background noise": [
        "Just sit quietly (room tone / silence)",
        "Shuffle papers or type on the keyboard",
        "Cough or clear your throat",
        "Turn on a fan or air conditioner",
        "Play soft music in the background",
    ],
}


def count_samples() -> tuple[int, int]:
    pos = len(list(POS_DIR.glob("*.wav"))) if POS_DIR.exists() else 0
    neg = len(list(NEG_DIR.glob("*.wav"))) if NEG_DIR.exists() else 0
    return pos, neg


class TrainUI:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Allice Wake-Word Trainer")
        self.root.geometry("700x620")

        self.recording = False
        self.rms_var = tk.StringVar(value="RMS: --")
        self.status_var = tk.StringVar(value="Idle")
        self.pos_var = tk.StringVar(value="Positive: 0")
        self.neg_var = tk.StringVar(value="Negative: 0")
        self.log_var = tk.StringVar(value="")

        self._build_ui()
        self._refresh_counts()

    def _build_ui(self) -> None:
        pad = {"padx": 10, "pady": 6}

        # Header
        ttk.Label(
            self.root,
            text="Allice Wake-Word Training",
            font=("Segoe UI", 16, "bold"),
        ).pack(**pad)

        # Counts row
        count_frame = ttk.Frame(self.root)
        count_frame.pack(**pad)
        ttk.Label(count_frame, textvariable=self.pos_var, font=("Segoe UI", 11)).pack(side="left", padx=12)
        ttk.Label(count_frame, textvariable=self.neg_var, font=("Segoe UI", 11)).pack(side="left", padx=12)

        # RMS level
        ttk.Label(self.root, textvariable=self.rms_var, font=("Consolas", 12, "bold")).pack(**pad)

        # Status
        ttk.Label(self.root, textvariable=self.status_var, font=("Segoe UI", 10)).pack(**pad)

        # Record buttons
        btn_frame = ttk.Frame(self.root)
        btn_frame.pack(**pad)

        ttk.Button(
            btn_frame, text="Record Positive (wake word 'alice')",
            command=self._record_positive,
        ).pack(fill="x", pady=3)
        ttk.Button(
            btn_frame, text="Record Negative (other speech)",
            command=self._record_negative,
        ).pack(fill="x", pady=3)

        # Clear samples
        ttk.Button(
            self.root, text="Clear all recorded samples (start fresh)",
            command=self._clear_samples,
        ).pack(pady=3)

        # Number of samples
        num_frame = ttk.Frame(self.root)
        num_frame.pack(**pad)
        ttk.Label(num_frame, text="Samples per run:").pack(side="left")
        self.num_var = tk.StringVar(value="100")
        ttk.Entry(num_frame, textvariable=self.num_var, width=8).pack(side="left", padx=6)

        # Augmentation factor
        aug_frame = ttk.Frame(self.root)
        aug_frame.pack(**pad)
        ttk.Label(aug_frame, text="Augment each sample x (random variation):").pack(side="left")
        self.aug_var = tk.StringVar(value="100")
        ttk.Entry(aug_frame, textvariable=self.aug_var, width=8).pack(side="left", padx=6)
        ttk.Label(aug_frame, text="100 samples x100 = 10,000 per class", font=("Segoe UI", 9), foreground="#777").pack(side="left", padx=6)

        # Negative sentence suggestions
        ttk.Separator(self.root).pack(fill="x", **pad)
        ttk.Label(self.root, text="Negative sentences to say:", font=("Segoe UI", 11, "bold")).pack(**pad)

        self.sentence_text = tk.Text(self.root, height=12, wrap="word", font=("Segoe UI", 10))
        self.sentence_text.pack(fill="both", expand=True, padx=10, pady=4)
        self._fill_sentences()

        # Train button
        ttk.Button(
            self.root, text="Train + Export ONNX model",
            command=self._train,
        ).pack(pady=10)

        # Log
        ttk.Label(self.root, textvariable=self.log_var, font=("Segoe UI", 9), foreground="#555").pack(**pad)

    def _fill_sentences(self) -> None:
        lines: list[str] = []
        for group, items in NEGATIVE_SENTENCES.items():
            lines.append(f"--- {group} ---")
            for item in items:
                lines.append(f"• {item}")
            lines.append("")
        self.sentence_text.delete("1.0", "end")
        self.sentence_text.insert("1.0", "\n".join(lines))
        self.sentence_text.config(state="disabled")

    def _refresh_counts(self) -> None:
        pos, neg = count_samples()
        self.pos_var.set(f"Positive: {pos}")
        self.neg_var.set(f"Negative: {neg}")
        self.root.after(2000, self._refresh_counts)

    def _log(self, msg: str) -> None:
        self.log_var.set(msg)
        self.root.update_idletasks()

    def _count(self) -> int:
        try:
            return int(self.num_var.get())
        except ValueError:
            return 30

    def _record_positive(self) -> None:
        self._start_recording("positive", POS_DIR)

    def _record_negative(self) -> None:
        self._start_recording("negative", NEG_DIR)

    def _clear_samples(self) -> None:
        import shutil
        for d in (POS_DIR, NEG_DIR):
            if d.exists():
                shutil.rmtree(d)
            d.mkdir(parents=True, exist_ok=True)
        self._refresh_counts()
        self._log("Cleared all samples")

    def _start_recording(self, label: str, out_dir: Path) -> None:
        if self.recording:
            messagebox.showwarning("Busy", "Already recording. Wait for it to finish.")
            return
        count = self._count()
        self.recording = True
        thread = threading.Thread(target=self._record_loop, args=(label, count, out_dir), daemon=True)
        thread.start()

    def _record_loop(self, label: str, count: int, out_dir: Path) -> None:
        try:
            import sounddevice as sd
            import scipy.io.wavfile as wav
            import numpy as np

            out_dir.mkdir(parents=True, exist_ok=True)
            self.root.after(0, lambda: self.status_var.set(f"Recording {label} samples..."))
            self.root.after(0, lambda: self._log(f"Recording {count} {label} samples..."))

            with sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=FRAME_SAMPLES
            ) as stream:
                done = 0
                tries = 0
                max_tries = count * 3
                while done < count and tries < max_tries and self.recording:
                    tries += 1
                    self.root.after(0, lambda d=done: self.status_var.set(f"Sample {d + 1}/{count} — speak now!"))
                    self.root.after(0, lambda: self.rms_var.set("RMS: --"))

                    import time
                    time.sleep(0.5)
                    chunks: list = []
                    frames_needed = int(round(SAMPLE_RATE / FRAME_SAMPLES * RECORD_SEC))
                    for _ in range(frames_needed):
                        data, _ = stream.read(FRAME_SAMPLES)
                        chunks.append(data[:, 0].copy())
                        frame = data[:, 0].copy()
                        floats = frame.astype(np.float32) / 32768.0
                        rms = float(np.sqrt(np.mean(floats * floats)))
                        self.root.after(0, lambda r=rms: self.rms_var.set(f"RMS: {r:.4f}"))
                    audio = np.concatenate(chunks)
                    floats = audio.astype(np.float32) / 32768.0
                    rms = float(np.sqrt(np.mean(floats * floats)))

                    ok = rms >= 0.002
                    self.root.after(0, lambda r=rms, ok=ok: self._log(
                        f"Sample {done + 1}: RMS={r:.4f} {'ok' if ok else 'too quiet — retry'}"
                    ))
                    if not ok:
                        self.root.after(0, lambda d=done: self.status_var.set(f"Too quiet — re-recording sample {d + 1}"))
                        continue

                    out_path = out_dir / f"{label}_{done:03d}.wav"
                    wav.write(str(out_path), SAMPLE_RATE, audio)
                    self.root.after(0, lambda p=out_path: self._log(f"Saved {p.name}"))
                    done += 1

            self.root.after(0, lambda d=done: self.status_var.set(f"Done recording {label} samples ({d} saved)"))
            self.root.after(0, self._refresh_counts)
            self.root.after(0, lambda d=done: self._log(f"Finished {label}: {d} samples"))
        except Exception as exc:  # noqa: BLE001
            self.root.after(0, lambda: messagebox.showerror("Error", str(exc)))
            self.root.after(0, lambda: self.status_var.set("Error"))
        finally:
            self.recording = False

    def _train(self) -> None:
        if self.recording:
            messagebox.showwarning("Busy", "Still recording.")
            return
        pos, neg = count_samples()
        if pos == 0 or neg == 0:
            messagebox.showwarning("Need samples", "Record both positive and negative samples first.")
            return
        thread = threading.Thread(target=self._train_loop, daemon=True)
        thread.start()

    def _train_loop(self) -> None:
        try:
            self.root.after(0, lambda: self.status_var.set("Training..."))
            self.root.after(0, lambda: self._log("Training model..."))

            sys.path.insert(0, str(ROOT_DIR / "trainer"))
            from train_wakeword import train  # noqa: PLC0415

            try:
                augment = int(self.aug_var.get())
            except ValueError:
                augment = 5
            train(augment=augment)

            self.root.after(0, lambda: self.status_var.set("Training complete"))
            self.root.after(0, lambda: self._log("Model exported to models/wakeword/alice.onnx"))
            self.root.after(0, lambda: messagebox.showinfo("Done", "ONNX model exported."))
        except Exception as exc:  # noqa: BLE001
            self.root.after(0, lambda: messagebox.showerror("Training error", str(exc)))
            self.root.after(0, lambda: self.status_var.set("Training failed"))


def main() -> None:
    root = tk.Tk()
    TrainUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
