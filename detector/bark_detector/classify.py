"""Smoke test: per-window bark scores and top classes for a WAV file."""
import wave
from collections.abc import Iterator

import numpy as np

from .model import HOP, SAMPLE_RATE, WINDOW, Yamnet, load_model


def read_wav(path: str) -> np.ndarray:
    """16 kHz mono 16-bit WAV as float32 in [-1, 1], padded to at least one WINDOW."""
    with wave.open(path) as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (SAMPLE_RATE, 1, 2):
            raise SystemExit(f'need 16 kHz mono 16-bit WAV, convert with: ffmpeg -i {path} -ar 16000 -ac 1 out.wav')
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return np.pad(audio, (0, max(0, WINDOW - len(audio))))


def score_windows(model: Yamnet, audio: np.ndarray) -> Iterator[tuple[float, np.ndarray]]:
    """Yield (window start in seconds, class scores) for each overlapping window."""
    for start in range(0, len(audio) - WINDOW + 1, HOP):
        yield start / SAMPLE_RATE, model.scores(audio[start:start + WINDOW])


def print_window(model: Yamnet, start_s: float, scores: np.ndarray, threshold: float) -> None:
    top = int(scores.argmax())
    bark = model.bark_score(scores)
    hit = ' HIT' if bark >= threshold else '    '
    print(f'{start_s:6.1f}s  bark {bark:.2f}{hit}  top: {model.names[top]} {scores[top]:.2f}')


def print_top_classes(names: list[str], best: np.ndarray, n: int = 5) -> None:
    print(f'\ntop {n} classes (max over the file):')
    for i in best.argsort()[::-1][:n]:
        print(f'  {best[i]:.2f}  {names[i]}')


def classify(cfg: dict, path: str) -> None:
    audio = read_wav(path)
    model = load_model(cfg)
    threshold = cfg['model']['threshold']

    best = np.zeros(len(model.names))
    for start_s, scores in score_windows(model, audio):
        best = np.maximum(best, scores)
        print_window(model, start_s, scores, threshold)
    print_top_classes(model.names, best)
