# -*- coding: utf-8 -*-
"""uRub — восстановление деталей нейросетью (Real-ESRGAN general, BSD-3-Clause).

Кадр уменьшается вдвое, сеть возвращает исходный размер: следы сжатия уходят, контуры и
фактура собираются заново. Считает на видеокарте (Windows — DirectML, Mac — CoreML),
если её нет — на процессоре (медленно)."""
import os
import sys
import threading

import cv2
import numpy as np

_net = None
_lock = threading.Lock()


def model_path():
    base = getattr(sys, "_MEIPASS", None)
    d = os.path.join(base, "jilo") if base else os.path.dirname(os.path.abspath(__file__))
    return os.path.join(d, "models", "restore.onnx")


def available():
    if not os.path.isfile(model_path()):
        return False
    try:
        import onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


class Net:
    TILE = 512
    PAD = 12

    def __init__(self):
        import onnxruntime as ort
        ort.set_default_logger_severity(3)
        have = ort.get_available_providers()
        self.sess, self.device = None, "процессор"
        fixed = [("h", self.TILE), ("w", self.TILE)]
        for prov, name in (("DmlExecutionProvider", "видеокарта"), ("CUDAExecutionProvider", "видеокарта"),
                           ("CoreMLExecutionProvider", "видеокарта"), ("CPUExecutionProvider", "процессор")):
            if prov not in have:
                continue
            try:
                so = ort.SessionOptions()
                if prov != "CPUExecutionProvider":      # постоянный размер плитки — быстрее на видеокарте
                    for d, v in fixed:
                        so.add_free_dimension_override_by_name(d, v)
                if prov == "DmlExecutionProvider":
                    so.enable_mem_pattern = False
                    so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
                p = [prov] if prov == "CPUExecutionProvider" else [prov, "CPUExecutionProvider"]
                s = ort.InferenceSession(model_path(), so, providers=p)
                if s.get_providers()[0] != prov:       # onnxruntime молча перешёл на процессор
                    continue
                s.run(None, {"input": np.zeros((1, 3, self.TILE, self.TILE), np.float32)})
                self.sess, self.device = s, name
                break
            except Exception as e:
                print("uRub: %s не запустился: %s" % (prov, e), file=sys.stderr)
        if self.sess is None:
            raise RuntimeError("Нейросеть не запустилась на этом компьютере")
        self.lock = threading.Lock()

    def run(self, img):
        """BGR uint8/uint16 -> BGR того же размера и типа float32-шкалы 0..255 (float32)."""
        H, W = img.shape[:2]
        k = 1 / 255.0 if img.dtype == np.uint8 else 1 / 65535.0
        hh, ww = (H + 1) // 2, (W + 1) // 2
        x = cv2.resize(img, (ww, hh), interpolation=cv2.INTER_AREA).astype(np.float32) * k
        x = cv2.cvtColor(x, cv2.COLOR_BGR2RGB)
        T, P = self.TILE, self.PAD
        S = T - 2 * P
        ny, nx = int(np.ceil(hh / S)), int(np.ceil(ww / S))
        xp = cv2.copyMakeBorder(x, P, ny * S - hh + P, P, nx * S - ww + P, cv2.BORDER_REFLECT_101
                                if min(hh, ww) > S else cv2.BORDER_REPLICATE)
        out = np.empty((ny * S * 2, nx * S * 2, 3), np.float32)
        with self.lock:
            for j in range(ny):
                for i in range(nx):
                    t = xp[j * S:j * S + T, i * S:i * S + T]
                    r = self.sess.run(None, {"input": np.ascontiguousarray(t.transpose(2, 0, 1)[None])})[0][0]
                    out[j * S * 2:(j + 1) * S * 2, i * S * 2:(i + 1) * S * 2] = \
                        r[:, 2 * P:2 * P + 2 * S, 2 * P:2 * P + 2 * S].transpose(1, 2, 0)
        out = np.clip(out[:hh * 2, :ww * 2], 0, 1)
        if out.shape[:2] != (H, W):
            out = np.ascontiguousarray(out[:H, :W])
        return cv2.cvtColor(out, cv2.COLOR_RGB2BGR) * 255.0


def get():
    global _net
    with _lock:
        if _net is None:
            _net = Net()
        return _net
