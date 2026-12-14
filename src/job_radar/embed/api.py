"""Public surface of the embed module; other modules import only from here."""

from job_radar.embed.model_files import (
    MODEL_FILES,
    DownloadError,
    ModelFile,
    download_model,
    http_fetch,
)
from job_radar.embed.onnx import MODEL_NAME, ModelNotFound, OnnxEmbedder, load_embedder
from job_radar.embed.runner import Embedder, EmbedReport, run_embed
from job_radar.embed.text import CvError, content_hash, cv_text, posting_text

DIMENSIONS = 384

__all__ = [
    "DIMENSIONS",
    "MODEL_FILES",
    "MODEL_NAME",
    "CvError",
    "DownloadError",
    "EmbedReport",
    "Embedder",
    "ModelFile",
    "ModelNotFound",
    "OnnxEmbedder",
    "content_hash",
    "cv_text",
    "download_model",
    "http_fetch",
    "load_embedder",
    "posting_text",
    "run_embed",
]
