from __future__ import annotations

import hashlib

import numpy as np


class FakeProvider:
    def embed(self, texts):
        rows = []
        for text in texts:
            digest = hashlib.sha256(text.encode("utf-8")).digest()
            vector = np.frombuffer(digest[:16], dtype=np.uint8).astype(np.float32)
            vector /= max(np.linalg.norm(vector), 1e-12)
            rows.append(vector)
        return np.stack(rows)

    def answer(self, *, question, context):
        return f"根据证据回答：{question} [S1]"

    def describe_image(self, data, media_type, source):
        return f"图片来源 {source}，识别到测试文字"

