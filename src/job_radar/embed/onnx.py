"""The multilingual-e5-small embedder on CPU (int8 ONNX); heavy imports happen on first use."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from job_radar.embed.model_files import MODEL_FILES

__all__ = ["MODEL_NAME", "OnnxEmbedder", "load_embedder"]

MODEL_NAME = "multilingual-e5-small"
DEFAULT_MODEL_DIR = Path("var/models")
_MAX_TOKENS = 512
_SUB_BATCH = 16
_PREFIX = {"query": "query: ", "passage": "passage: "}


class ModelNotFound(Exception):
    """The model files or the packages that run them are not there."""


class OnnxEmbedder:
    """Embeds text with attention-masked mean pooling and L2 normalisation."""

    name = MODEL_NAME

    def __init__(self, directory: Path) -> None:
        names = {file.name: directory / file.name for file in MODEL_FILES}
        if not all(path.is_file() for path in names.values()):
            raise ModelNotFound("model files are missing; run `job-radar embed --download`")
        try:
            import onnxruntime
            from tokenizers import Tokenizer
        except ImportError:
            raise ModelNotFound(
                "onnxruntime and tokenizers are not installed; run `uv sync --extra embed`"
            ) from None
        self._tokenizer: Any = Tokenizer.from_file(str(names["tokenizer.json"]))
        self._tokenizer.enable_truncation(max_length=_MAX_TOKENS)
        pad_id = self._tokenizer.token_to_id("<pad>")
        self._tokenizer.enable_padding(pad_id=1 if pad_id is None else pad_id, pad_token="<pad>")
        self._session: Any = onnxruntime.InferenceSession(
            str(names["model_int8.onnx"]), providers=["CPUExecutionProvider"]
        )
        self._inputs = frozenset(i.name for i in self._session.get_inputs())

    def embed(
        self, texts: Sequence[str], *, kind: Literal["query", "passage"]
    ) -> list[list[float]]:
        prefix = _PREFIX[kind]
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _SUB_BATCH):
            chunk = [prefix + t for t in texts[start : start + _SUB_BATCH]]
            vectors.extend(self._embed_chunk(chunk))
        return vectors

    def _embed_chunk(self, texts: list[str]) -> list[list[float]]:
        import numpy as np

        encodings = self._tokenizer.encode_batch(texts)
        ids = np.array([e.ids for e in encodings], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        hidden = self._session.run(None, feed)[0]
        weights = mask[:, :, None].astype(hidden.dtype)
        pooled = (hidden * weights).sum(axis=1) / np.maximum(weights.sum(axis=1), 1e-9)
        norms = np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
        result: list[list[float]] = (pooled / norms).astype(np.float64).tolist()
        return result


def load_embedder(directory: Path = DEFAULT_MODEL_DIR) -> OnnxEmbedder:
    """The embedder for the model files in ``directory``; raises ``ModelNotFound`` if absent."""
    return OnnxEmbedder(directory)
