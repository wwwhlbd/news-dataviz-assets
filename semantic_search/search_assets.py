"""Semantic retrieval over the read-only published asset catalog."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import NamedTemporaryFile
import unicodedata
from zipfile import BadZipFile

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

import uform_model as uform


TOOL_DIR = Path(__file__).resolve().parent
DB = TOOL_DIR.parent / "assets.sqlite3"
CACHE = TOOL_DIR / ".cache"
MODEL_DIR = CACHE / "uform3"
INDEX = CACHE / "index.npz"
ALIASES_PATH = TOOL_DIR / "semantic_aliases.json"
INDEX_VERSION = 1
SQL = """SELECT id, name, category, description, tags_json, usage, relative_path, sha256,
                source_url, source_collection, source_asset_key, source_version, license_spdx,
                license_evidence, icon_style, topic, prototype_id, svg_relative_path, svg_sha256
         FROM assets ORDER BY id"""
GENERIC_TAGS = {"外部通用图标", "tabler icons", "线框", "填充", "outline", "filled"}
KEYWORD_ALIASES = {
    "高铁": "列车", "火车": "列车", "铁路": "铁路", "列车": "列车",
    "麦子": "麦穗", "小麦": "麦穗", "麦穗": "麦穗", "粮食": "粮食",
    "购物车": "购物车", "网购": "购物", "羽毛球": "羽毛球", "茶叶": "茶",
    "茶芽": "茶芽", "书籍": "书本", "书本": "书本", "汽车": "汽车",
    "公路": "公路", "飞机": "飞机", "公共交通": "公共交通",
}
RELATED_ASSETS = {
    "集装箱货轮": {"ext-tabler-outline-ship"},
    "手机支付": {"ext-tabler-outline-device-mobile-dollar"},
    "手机扫码支付": {"ext-tabler-outline-device-mobile-dollar"},
}


def _keyword_terms(query):
    query = query.casefold()
    terms = []
    occupied = set()
    for alias in sorted(KEYWORD_ALIASES, key=lambda term: (-len(term), term)):
        for match in re.finditer(re.escape(alias), query):
            span = set(range(match.start(), match.end()))
            if not occupied & span:
                terms.append(KEYWORD_ALIASES[alias])
                occupied.update(span)
    return list(dict.fromkeys(terms or [query]))


def catalog_rows(db):
    uri = Path(db).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        rows = [dict(row) for row in connection.execute(SQL)]
    for row in rows:
        row["tags"] = json.loads(row["tags_json"] or "[]")
    return rows


def _encoder(model_dir, name):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(uform.check_model(model_dir, name)), sess_options=options,
                                providers=["CPUExecutionProvider"])


def _text_input(model_dir):
    tokenizer = Tokenizer.from_file(str(uform.check_model(model_dir, "tokenizer.json")))
    tokenizer.no_padding()
    tokenizer.enable_truncation(max_length=50)
    return tokenizer


def _normalize(batch):
    matrix = np.asarray(batch, dtype=np.float32)
    if matrix.ndim != 2:
        raise ValueError("模型输出的向量维度不正确")
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or (norms < 1e-12).any():
        raise ValueError("模型返回了空向量或无效向量")
    return matrix / norms


def _embed_text(session, tokenizer, texts):
    ids = np.full((len(texts), 50), 1, dtype=np.int32)
    mask = np.zeros_like(ids)
    for i, encoded in enumerate(tokenizer.encode_batch(texts)):
        ids[i, :len(encoded.ids)] = encoded.ids
        mask[i, :len(encoded.ids)] = 1
    return _normalize(session.run(["embeddings"], {"input_ids": ids, "attention_mask": mask})[0])


def _document(row):
    fields = [row["name"], (row["source_asset_key"] or "").replace("-", " ")]
    fields += [tag for tag in row["tags"] if tag.casefold() not in GENERIC_TAGS]
    fields += [row["description"], row["usage"]]
    return "，".join(dict.fromkeys(value for value in fields if value))


def _image_path(root, row):
    path = (root / row["relative_path"]).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"素材路径超出素材仓库：{row['id']}")
    return path


def _image_batch(session, root, rows, settings):
    inputs = []
    for row in rows:
        path = _image_path(root, row)
        if uform.sha(path) != row["sha256"]:
            raise ValueError(f"素材文件的 SHA-256 不一致：{row['id']}")
        inputs.append(uform.image_input(path, settings))
    return _normalize(session.run(["embeddings"], {"images": np.concatenate(inputs)})[0])


def _metadata(catalog_sha, visual):
    return {"schema": INDEX_VERSION, "catalog_sha256": catalog_sha,
            "text_model_sha256": uform.TEXT_SHA, "tokenizer_sha256": uform.TOKENIZER_SHA,
            "image_model_sha256": uform.IMAGE_SHA if visual else None,
            "visual": visual}


def build_index(db=DB, index=INDEX, *, model_dir=MODEL_DIR, visual=True, progress=None):
    """Index every DB row and replace the local sidecar only after a complete build."""
    db, index = Path(db).resolve(), Path(index).resolve()
    if index == db:
        raise ValueError("向量索引路径必须与素材数据库分开")
    before = uform.sha(db)
    rows = catalog_rows(db)
    if not rows:
        raise ValueError("素材数据库为空")
    text = _encoder(model_dir, "text_encoder.onnx")
    tokenizer = _text_input(model_dir)
    documents = [_document(row) for row in rows]
    matrix = np.concatenate([
        _embed_text(text, tokenizer, documents[i:i + 64]) for i in range(0, len(rows), 64)
    ])
    vectors = {"text": matrix}
    if visual:
        image = _encoder(model_dir, "image_encoder.onnx")
        settings = uform.image_settings(model_dir)
        parts = []
        for i in range(0, len(rows), 24):
            parts.append(_image_batch(image, db.parent, rows[i:i + 24], settings))
            if progress and (i % 480 == 0 or i + 24 >= len(rows)):
                progress(min(i + 24, len(rows)), len(rows))
        vectors["image"] = np.concatenate(parts)
    if uform.sha(db) != before:
        raise ValueError("建索引期间素材数据库发生变化，请重新运行")
    metadata = _metadata(before, visual)
    index.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile(dir=index.parent, suffix=".npz", delete=False) as f:
            tmp = Path(f.name)
            np.savez_compressed(f, ids=np.asarray([row["id"] for row in rows]),
                                metadata=np.asarray(json.dumps(metadata)), **vectors)
        os.replace(tmp, index)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return dict(metadata, indexed=len(rows), index=str(index))


def _fold(text):
    normalized = unicodedata.normalize("NFKC", text).strip()
    normalized = normalized.strip('“”‘’「」《》"\'!?.,;:…。')
    return re.sub(r"[\s_-]+", "", normalized.casefold())


def _lookup_keys(query):
    key = _fold(query)
    base = re.sub(r"(?:矢量图标|透明图标|图标|图案)$", "", key)
    return {key, base} - {""}


def _load_index(index, fingerprint, asset_ids):
    try:
        with Path(index).open("rb") as file:
            archive = np.load(file, allow_pickle=False)
            if not isinstance(archive, np.lib.npyio.NpzFile):
                raise ValueError("索引需要使用 NPZ 格式")
            with archive:
                metadata = json.loads(str(archive["metadata"]))
                ids = archive["ids"]
                text = archive["text"]
                image = archive["image"] if "image" in archive.files else None
    except (BadZipFile, EOFError, KeyError, ValueError) as error:
        raise ValueError(f"无法读取向量索引 {index}，请运行 build 重建。") from error
    if metadata != _metadata(fingerprint, image is not None):
        raise ValueError("索引与当前素材库或模型不一致，请重建索引")
    if ids.tolist() != asset_ids:
        raise ValueError("索引与正式库的素材 ID 不一致，请重建索引")
    for matrix in (text, image):
        if matrix is not None and (matrix.shape != (len(asset_ids), 256)
                                   or not np.issubdtype(matrix.dtype, np.floating)
                                   or not np.isfinite(matrix).all()):
            raise ValueError("索引的向量数据无效，请运行 build 重建。")
    return metadata, text, image


def _prototype(row):
    if row["source_asset_key"]:
        return row["source_collection"], row["source_asset_key"]
    return row["source_collection"], row["prototype_id"] or row["id"]


def _ranks(scores, keep):
    order = keep[np.argsort(-scores[keep], kind="stable")]
    ranks = np.zeros(scores.shape, dtype=float)
    ranks[order] = 30 / (30 + np.arange(len(order)))
    return ranks


class SearchIndex:
    """Load the catalog and encoder once when handling repeated local queries."""

    def __init__(self, db=DB, index=INDEX, *, model_dir=MODEL_DIR):
        self.db = Path(db).resolve()
        fingerprint = uform.sha(self.db)
        self.rows = catalog_rows(self.db)
        if uform.sha(self.db) != fingerprint:
            raise ValueError("读入期间素材数据库发生变化，请重新加载")
        self.metadata, self.text_vectors, self.image_vectors = _load_index(
            index, fingerprint, [row["id"] for row in self.rows])
        aliases = (json.loads(ALIASES_PATH.read_text(encoding="utf-8"))
                   if ALIASES_PATH.is_file() else {})
        ids = {row["id"]: _prototype(row) for row in self.rows}
        self.aliases = {_fold(query): {ids[asset] for asset in assets if asset in ids}
                        for query, assets in aliases.items()}
        self.encoder = _encoder(model_dir, "text_encoder.onnx")
        self.tokenizer = _text_input(model_dir)

    def search(self, query, limit=5, *, license_spdx=None, source_collection=None,
               icon_style=None, vector_only=False):
        query = query.strip()
        query_keys = _lookup_keys(query)
        if not query_keys or limit < 1:
            raise ValueError("请输入检索词，并设置大于零的返回数量")
        filters = {
            field: value for field, value in (
                ("license_spdx", license_spdx), ("source_collection", source_collection),
                ("icon_style", icon_style),
            ) if value is not None
        }
        candidates = np.array([i for i, row in enumerate(self.rows)
                               if all(row[field] == value for field, value in filters.items())],
                              dtype=int)
        embedding = _embed_text(self.encoder, self.tokenizer, [query])[0]
        text_scores = self.text_vectors @ embedding
        image_scores = self.image_vectors @ embedding if self.image_vectors is not None else None
        ranks = _ranks(text_scores, candidates)
        if image_scores is not None:
            ranks = .6 * ranks + .4 * _ranks(image_scores, candidates)
        terms = _keyword_terms(query)
        alias_prototypes = set().union(*(self.aliases.get(key, ()) for key in query_keys))
        related_ids = set().union(*(RELATED_ASSETS.get(key, ()) for key in query_keys))
        selected = []
        for i in candidates:
            row = self.rows[i]
            prototype = _prototype(row)
            names = {_fold(row["name"]), _fold(row["source_asset_key"] or "")}
            direct = not query_keys.isdisjoint(names)
            alias = prototype in alias_prototypes
            kind = "name" if direct else "alias" if alias else "vector_candidate"
            score = float(ranks[i])
            if not vector_only:
                if direct or alias:
                    score += 2
                elif row["id"] in related_ids:
                    kind = "related_candidate"
                    score += 1.5
                elif any(term in (row["name"] or "").casefold() for term in terms):
                    score += .18
                elif any(term in (row["description"] or "").casefold() or term in row["tags"]
                         for term in terms):
                    score += .07
            selected.append((score, i, prototype, kind))
        selected.sort(key=lambda item: (-item[0], self.rows[item[1]]["icon_style"] == "filled",
                                        self.rows[item[1]]["id"]))
        results, seen = [], set()
        for score, i, prototype, kind in selected:
            if prototype in seen:
                continue
            seen.add(prototype)
            row = self.rows[i]
            path = _image_path(self.db.parent, row)
            if uform.sha(path) != row["sha256"]:
                raise ValueError(f"检索结果的图片文件与正式库记录不一致：{row['id']}")
            result = {key: row[key] for key in (
                "id", "name", "category", "relative_path", "source_url", "source_collection",
                "source_asset_key", "source_version", "license_spdx", "license_evidence",
                "icon_style", "topic", "usage", "sha256", "svg_relative_path", "svg_sha256"
            )}
            results.append(dict(result, tags=row["tags"], match=kind, rank_score=round(score, 6),
                                metadata_similarity=round(float(text_scores[i]), 6),
                                image_similarity=(round(float(image_scores[i]), 6)
                                                  if image_scores is not None else None)))
            if len(results) >= limit:
                break
        confirmed = any(hit["match"] in {"name", "alias"} for hit in results)
        return {"query": query, "indexed": len(self.rows), "candidate_assets": len(candidates),
                "used_image_vectors": image_scores is not None, "vector_only": vector_only,
                "status": ("name_or_reviewed_alias" if confirmed else
                           "review_candidates" if results else "no_candidates"),
                "results": results}


def progress(done, total):
    print(f"图像向量 {done}/{total}", file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB, help="素材 SQLite 数据库")
    parser.add_argument("--index", type=Path, default=INDEX, help="本地向量索引路径")
    parser.add_argument("--model-dir", type=Path, default=MODEL_DIR, help="本地 UForm3 模型目录")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare-model", help="下载并核对固定版本模型")
    prepare.add_argument("--text-only", action="store_true")
    build = commands.add_parser("build", help="为当前素材库生成索引")
    build.add_argument("--text-only", action="store_true")
    search = commands.add_parser("search", help="通过文字查询素材并返回 JSON")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=5)
    search.add_argument("--license", dest="license_spdx", help="按许可筛选，例如 MIT")
    search.add_argument("--source", dest="source_collection",
                        help="按来源库筛选，例如 economic-daily 或 tabler-icons")
    search.add_argument("--icon-style", choices=("outline", "filled"), help="按图标样式筛选")
    search.add_argument("--vector-only", action="store_true", help="按纯向量排序，用于对照")
    args = parser.parse_args()
    try:
        if args.command == "prepare-model":
            result = uform.prepare_model(args.model_dir, visual=not args.text_only)
        elif args.command == "build":
            result = build_index(args.db, args.index, model_dir=args.model_dir,
                                 visual=not args.text_only, progress=progress)
        else:
            if not args.index.is_file():
                raise FileNotFoundError(f"缺少索引 {args.index}。请先运行 build。")
            result = SearchIndex(args.db, args.index, model_dir=args.model_dir).search(
                args.query, args.limit, license_spdx=args.license_spdx,
                source_collection=args.source_collection, icon_style=args.icon_style,
                vector_only=args.vector_only)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
