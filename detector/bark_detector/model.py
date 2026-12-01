import csv

import numpy as np
from ai_edge_litert.interpreter import Interpreter

SAMPLE_RATE = 16000
WINDOW = 15600  # 0.975 s, YAMNet's native input
HOP = 8000      # 0.5 s, so windows overlap by ~50%
WINDOW_S = WINDOW / SAMPLE_RATE


class Yamnet:
    def __init__(self, path: str, class_map: str, bark_classes: list[str], threads: int = 2):
        self.interpreter = Interpreter(model_path=path, num_threads=threads)
        self.interpreter.allocate_tensors()
        self.input = self.interpreter.get_input_details()[0]['index']
        self.output = self.interpreter.get_output_details()[0]['index']

        with open(class_map, newline='') as f:
            self.names = [row['display_name'] for row in csv.DictReader(f)]
        # by name, not index: hard-coded indices are how other projects got the wrong classes
        missing = [c for c in bark_classes if c not in self.names]
        if missing:
            raise ValueError(f'unknown YAMNet classes: {missing}')
        self.bark_idx = [self.names.index(c) for c in bark_classes]

    def scores(self, window: np.ndarray) -> np.ndarray:
        """521 class scores for one WINDOW of float32 samples in [-1, 1]."""
        self.interpreter.set_tensor(self.input, window.astype(np.float32, copy=False))
        self.interpreter.invoke()
        return self.interpreter.get_tensor(self.output)[0]

    def bark_score(self, scores: np.ndarray) -> float:
        return float(scores[self.bark_idx].max())


def load_model(cfg: dict) -> Yamnet:
    m = cfg['model']
    return Yamnet(m['path'], m['class_map'], m['bark_classes'], m['threads'])
