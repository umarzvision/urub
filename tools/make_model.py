# -*- coding: utf-8 -*-
"""Собрать jilo/models/restore.onnx из весов Real-ESRGAN (realesr-general-x4v3, BSD-3-Clause).

    python tools/make_model.py realesr-general-x4v3.pth realesr-general-wdn-x4v3.pth 0.5

Веса: https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0
Третий параметр — доля «шумодавящей» версии (wdn). PyTorch не нужен. Результат ×4 сразу
уменьшается до ×2 внутри сети, веса хранятся в float16.
"""
import collections
import os
import pickle
import sys
import zipfile

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper


def load_pth(path):
    z = zipfile.ZipFile(path)
    root = z.namelist()[0].split("/")[0]
    DT = {"FloatStorage": np.float32, "HalfStorage": np.float16, "LongStorage": np.int64}

    def rebuild(storage, offset, size, stride, *a):
        n = int(np.prod(size)) if size else 1
        return storage[offset:offset + n].reshape(size)

    class U(pickle.Unpickler):
        def find_class(self, mod, name):
            if name in DT:
                return name
            if name in ("_rebuild_tensor_v2", "_rebuild_tensor"):
                return rebuild
            if name == "OrderedDict":
                return collections.OrderedDict
            raise pickle.UnpicklingError("неожиданный класс %s.%s" % (mod, name))

        def persistent_load(self, pid):
            return np.frombuffer(z.read("%s/data/%s" % (root, pid[2])), DT[pid[1]])
    d = U(z.open(root + "/data.pkl")).load()
    return d.get("params", d)


def main(a, b, k):
    A, B = load_pth(a), load_pth(b)
    w = {n: (A[n] * (1 - k) + B[n] * k).astype(np.float16) for n in A}
    idx = sorted({int(n.split(".")[1]) for n in w})
    nodes, init = [], []
    x = "input"
    for i in idx:
        t = w["body.%d.weight" % i]
        o = "x%d" % i
        names = ["w%d" % i]
        if t.ndim == 4:
            arrs = [t, w["body.%d.bias" % i]]
            names.append("b%d" % i)
        else:
            arrs = [t.reshape(-1, 1, 1)]
        cast = []
        for n, r in zip(names, arrs):
            init.append(numpy_helper.from_array(np.ascontiguousarray(r), n + "h"))
            nodes.append(helper.make_node("Cast", [n + "h"], [n], to=TensorProto.FLOAT))
            cast.append(n)
        if t.ndim == 4:
            nodes.append(helper.make_node("Conv", [x] + cast, [o], pads=[1, 1, 1, 1], kernel_shape=[3, 3]))
        else:
            nodes.append(helper.make_node("PRelu", [x] + cast, [o]))
        x = o
    nodes += [
        helper.make_node("DepthToSpace", [x], ["ps"], blocksize=4, mode="CRD"),
        helper.make_node("AveragePool", ["ps"], ["ps2"], kernel_shape=[2, 2], strides=[2, 2]),
        helper.make_node("Resize", ["input", "", "sc"], ["up"], mode="nearest",
                         coordinate_transformation_mode="asymmetric", nearest_mode="floor"),
        helper.make_node("Add", ["ps2", "up"], ["output"]),
    ]
    init.append(numpy_helper.from_array(np.array([1, 1, 2, 2], np.float32), "sc"))
    g = helper.make_graph(nodes, "restore",
                          [helper.make_tensor_value_info("input", TensorProto.FLOAT, [1, 3, "h", "w"])],
                          [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 3, "h2", "w2"])], init)
    m = helper.make_model(g, opset_imports=[helper.make_opsetid("", 14)], ir_version=8)
    onnx.checker.check_model(m)
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jilo", "models", "restore.onnx")
    onnx.save(m, out)
    print(out, os.path.getsize(out))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], float(sys.argv[3]))
