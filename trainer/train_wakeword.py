import os
import sys
import glob
import wave
import argparse
import numpy as np
import scipy.signal
from sklearn.neural_network import MLPClassifier
import joblib

SAMPLE_RATE = 16000
DURATION = 1.5
SAMPLES_DIR = os.path.join(os.path.dirname(__file__), "samples")
POSITIVE_DIR = os.path.join(SAMPLES_DIR, "positive")
NEGATIVE_DIR = os.path.join(SAMPLES_DIR, "negative")
MODEL_DIR = os.path.join(os.path.dirname(__file__), "..", "models", "wakeword")
MODEL_PATH = os.path.join(MODEL_DIR, "alice.pkl")
ONNX_MODEL_PATH = os.path.join(MODEL_DIR, "alice.onnx")

os.makedirs(POSITIVE_DIR, exist_ok=True)
os.makedirs(NEGATIVE_DIR, exist_ok=True)
os.makedirs(MODEL_DIR, exist_ok=True)

try:
    import sounddevice as sd
except ImportError:
    sd = None


def extract_features(audio_data):
    """Extract 3 features matching main.py: energy, zero-crossing rate, spectral centroid."""
    if len(audio_data) == 0:
        return np.zeros(3, dtype=np.float32)

    # 1. RMS Energy
    energy = np.sqrt(np.mean(audio_data.astype(np.float32) ** 2))

    # 2. Zero Crossing Rate
    zcr = np.mean(
        np.abs(np.diff(np.signbit(audio_data).astype(int)))
    )

    # 3. Spectral Centroid via FFT
    try:
        f, Pxx = scipy.signal.welch(audio_data.astype(np.float32), fs=SAMPLE_RATE, nperseg=min(256, len(audio_data)))
        if np.sum(Pxx) > 0:
            centroid = np.sum(f * Pxx) / np.sum(Pxx)
        else:
            centroid = 0.0
    except Exception:
        centroid = 0.0

    return np.array([energy, zcr, centroid], dtype=np.float32)


def augment_audio(audio_data, factor=5):
    """Generate multiple augmented variations of a single audio sample."""
    augmented = [audio_data]
    for _ in range(factor - 1):
        # Random volume scaling (0.7 to 1.3)
        vol = np.random.uniform(0.7, 1.3)
        aug = audio_data.astype(np.float32) * vol

        # Random time shift (roll)
        shift = np.random.randint(-1000, 1000)
        aug = np.roll(aug, shift)

        # Add slight background noise
        noise = np.random.normal(0, 0.005, size=aug.shape)
        aug = aug + noise

        augmented.append(aug.astype(np.int16))
    return augmented


def load_dataset(augment_factor=1):
    X, y = [], []

    # Load positive
    pos_files = glob.glob(os.path.join(POSITIVE_DIR, "*.wav"))
    for file_path in pos_files:
        try:
            with wave.open(file_path, "rb") as wf:
                raw = wf.readframes(wf.getnframes())
                audio = np.frombuffer(raw, dtype=np.int16)
                variants = augment_audio(audio, factor=augment_factor)
                for var in variants:
                    feat = extract_features(var)
                    X.append(feat)
                    y.append(1)
        except Exception as e:
            print(f"Error reading {file_path}: {e}")

    # Load negative
    neg_files = glob.glob(os.path.join(NEGATIVE_DIR, "*.wav"))
    for file_path in neg_files:
        try:
            with wave.open(file_path, "rb") as wf:
                raw = wf.readframes(wf.getnframes())
                audio = np.frombuffer(raw, dtype=np.int16)
                variants = augment_audio(audio, factor=augment_factor)
                for var in variants:
                    feat = extract_features(var)
                    X.append(feat)
                    y.append(0)
        except Exception as e:
            print(f"Error reading {file_path}: {e}")

    return np.array(X), np.array(y)


def record_samples(label, count, threshold=0.002):
    if sd is None:
        print("Error: 'sounddevice' is not installed. Run 'pip install sounddevice'.")
        return

    target_dir = POSITIVE_DIR if label == "positive" else NEGATIVE_DIR
    existing = len(glob.glob(os.path.join(target_dir, "*.wav")))
    
    print(f"\n[Record] Recording {count} {label} samples (target threshold RMS >= {threshold})...")
    print("Speak clearly into your microphone when prompted.\n")

    recorded = 0
    i = 0
    while recorded < count:
        print(f"[{recorded+1}/{count}] Get ready...")
        sd.sleep(500)
        print(">>> SPEAK NOW <<<")

        frames = int(SAMPLE_RATE * DURATION)
        audio = sd.rec(frames, samplerate=SAMPLE_RATE, channels=1, dtype='int16')
        sd.wait()
        audio_flat = audio.flatten()

        # Check RMS energy
        rms = np.sqrt(np.mean(audio_flat.astype(np.float32) ** 2)) / 32768.0
        
        if rms < threshold:
            print(f"   (Too quiet: RMS {rms:.5f} < {threshold}. Retrying this sample...)")
            continue

        filename = os.path.join(target_dir, f"sample_{existing + recorded + 1:04d}.wav")
        with wave.open(filename, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(audio_flat.tobytes())

        print(f"   Saved {filename} (RMS: {rms:.5f})")
        recorded += 1


def train(augment=1):
    pos_count = len(glob.glob(os.path.join(POSITIVE_DIR, "*.wav")))
    neg_count = len(glob.glob(os.path.join(NEGATIVE_DIR, "*.wav")))

    if pos_count == 0 or neg_count == 0:
        print(f"Error: Need both positive and negative samples. Found positive: {pos_count}, negative: {neg_count}")
        return

    print(f"[Train] {pos_count} positive, {neg_count} negative samples (x{augment} with augmentation)")
    X, y = load_dataset(augment_factor=augment)
    print(f"[Train] Feature matrix: {X.shape}, labels: {np.sum(y == 1)} positive / {np.sum(y == 0)} negative")

    # Train MLP classifier
    clf = MLPClassifier(hidden_layer_sizes=(16, 8), max_iter=500, random_state=42)
    clf.fit(X, y)

    score = clf.score(X, y)
    print(f"[Train] Training accuracy: {score:.3f}")

    # Save model
    joblib.dump(clf, MODEL_PATH)
    print(f"[Train] Model saved to {MODEL_PATH}")

    # Export to ONNX for main.py compatibility
    try:
        from skl2onnx import convert_sklearn
        from skl2onnx.common.data_types import FloatTensorType
        initial_type = [("float_input", FloatTensorType([None, 3]))]
        onx = convert_sklearn(clf, initial_types=initial_type)
        with open(ONNX_MODEL_PATH, "wb") as f:
            f.write(onx.SerializeToString())
        print(f"[Train] ONNX model exported to {ONNX_MODEL_PATH}")
    except Exception as e:
        print(f"[Train] Warning: ONNX export skipped ({e})")


def main():
    parser = argparse.ArgumentParser(description="Wake Word Trainer")
    parser.add_argument("--record-positive", type=int, help="Record N positive samples")
    parser.add_argument("--record-negative", type=int, help="Record N negative samples")
    parser.add_argument("--threshold", type=float, default=0.002, help="RMS volume threshold")
    parser.add_argument("--train", action="store_true", help="Train model from samples")
    parser.add_argument("--augment", type=int, default=1, help="Data augmentation multiplier")
    args = parser.parse_args()

    if args.record_positive:
        record_samples("positive", args.record_positive, threshold=args.threshold)
    if args.record_negative:
        record_samples("negative", args.record_negative, threshold=args.threshold)
    if args.train:
        train(augment=args.augment)

    if not (args.record_positive or args.record_negative or args.train):
        parser.print_help()


if __name__ == "__main__":
    raise SystemExit(main())