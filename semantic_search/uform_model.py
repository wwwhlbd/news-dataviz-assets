"""Pinned UForm3 model files and image preprocessing shared by build and query."""

from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

import numpy as np
from PIL import Image


REVISION = "cd96b4d4b0d312d6133b93b9f714316c3cc62c58"
MODEL_URL = f"https://huggingface.co/unum-cloud/uform3-image-text-multilingual-base/resolve/{REVISION}"
TEXT_SHA = "e4dfc9d14b13c871a55386fdfc9d787446535dcb013c9ccf8c9db0323db3febf"
IMAGE_SHA = "b764843eeaa20a981f5f1baf19f4fedf33ee0385483fc0d30e15d5aa6ea4912e"
TOKENIZER_SHA = "bb801e1faa9cd81f2bcc3714d110354b04826fbc3ec552b1fa4f9794b68b8f84"
MODEL_FILES = {
    "text_encoder.onnx": TEXT_SHA,
    "tokenizer.json": TOKENIZER_SHA,
    "image_encoder.onnx": IMAGE_SHA,
    "config.json": "99cf37e9f96d98d2852c78f0f5aa35595c00d7aa61c748edfc27cbfc6f218cf8",
}


def sha(path):
    digest = sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_model(model_dir, name):
    path = Path(model_dir) / name
    if not path.is_file():
        raise FileNotFoundError(f"缺少模型文件 {path}。请先运行 prepare-model。")
    if sha(path) != MODEL_FILES[name]:
        raise ValueError(f"模型文件 SHA-256 不一致：{path}。请重新运行 prepare-model。")
    return path


def prepare_model(model_dir, *, visual=True):
    names = list(MODEL_FILES) if visual else ["text_encoder.onnx", "tokenizer.json"]
    folder = Path(model_dir).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        try:
            check_model(folder, name)
        except (FileNotFoundError, ValueError):
            temporary = None
            try:
                with NamedTemporaryFile(dir=folder, suffix=".download", delete=False) as target:
                    temporary = Path(target.name)
                    digest = sha256()
                    with urlopen(f"{MODEL_URL}/{name}?download=true", timeout=60) as source:
                        for chunk in iter(lambda: source.read(1024 * 1024), b""):
                            digest.update(chunk)
                            target.write(chunk)
                if digest.hexdigest() != MODEL_FILES[name]:
                    raise ValueError(f"下载的模型文件 SHA-256 不一致：{name}")
                os.replace(temporary, folder / name)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
    return {"model_dir": str(folder), "revision": REVISION, "files_verified": names}


def image_settings(model_dir):
    return json.loads(check_model(model_dir, "config.json").read_text(encoding="utf-8"))["image_encoder"]


def image_input(path, settings):
    with Image.open(path) as original:
        image = original.convert("RGBA")
    white = Image.new("RGBA", image.size, "white")
    white.alpha_composite(image)
    side = max(image.size)
    square = Image.new("RGB", (side, side), "white")
    square.paste(white.convert("RGB"), ((side - image.width) // 2, (side - image.height) // 2))
    square = square.resize((settings["image_size"], settings["image_size"]), Image.Resampling.BICUBIC)
    means = np.asarray(settings["normalization_means"], dtype=np.float32)
    deviations = np.asarray(settings["normalization_deviations"], dtype=np.float32)
    pixels = (np.asarray(square, dtype=np.float32) / 255 - means) / deviations
    return np.expand_dims(pixels.transpose(2, 0, 1), 0).astype(np.float32)
