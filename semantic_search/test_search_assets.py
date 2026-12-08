"""Regression tests for lookup normalization and invalid local indexes."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from search_assets import _load_index, _lookup_keys, _metadata


class TestIndexValidation(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.index = Path(directory.name) / "index.npz"
        self.fingerprint = "fixture-catalog"
        self.ids = ["fixture-asset"]
        self.text = np.ones((1, 256), dtype=np.float32)
        self.metadata = _metadata(self.fingerprint, visual=False)

    def write(self, **overrides):
        fields = {"metadata": np.asarray(json.dumps(self.metadata)),
                  "ids": self.ids, "text": self.text}
        fields.update(overrides)
        if fields["text"] is None:
            del fields["text"]
        np.savez(self.index, **fields)

    def test_loads_existing_text_only_index_format(self):
        self.write()
        metadata, text, image = _load_index(self.index, self.fingerprint, self.ids)
        self.assertEqual(metadata, self.metadata)
        np.testing.assert_array_equal(text, self.text)
        self.assertIsNone(image)

    def test_truncated_archive_gives_rebuild_message(self):
        self.write()
        self.index.write_bytes(self.index.read_bytes()[:100])
        with self.assertRaisesRegex(ValueError, "请运行 build 重建"):
            _load_index(self.index, self.fingerprint, self.ids)

    def test_missing_vector_gives_rebuild_message(self):
        self.write(text=None)
        with self.assertRaisesRegex(ValueError, "请运行 build 重建"):
            _load_index(self.index, self.fingerprint, self.ids)

    def test_wrong_file_format_gives_rebuild_message(self):
        with self.index.open("wb") as file:
            np.save(file, self.text)
        with self.assertRaisesRegex(ValueError, "请运行 build 重建"):
            _load_index(self.index, self.fingerprint, self.ids)

    def test_invalid_vector_dtype_gives_rebuild_message(self):
        self.write(text=self.text.astype(str))
        with self.assertRaisesRegex(ValueError, "向量数据无效"):
            _load_index(self.index, self.fingerprint, self.ids)

    def test_mismatched_catalog_is_rejected(self):
        self.write()
        with self.assertRaisesRegex(ValueError, "素材库或模型不一致"):
            _load_index(self.index, "other-catalog", self.ids)


class TestLookupKeys(unittest.TestCase):
    def test_asset_suffix_and_punctuation(self):
        self.assertEqual(_lookup_keys("「文具笔记本图标」"), {"文具笔记本图标", "文具笔记本"})
        self.assertEqual(_lookup_keys("Ｐｉｎｇ－Ｐｏｎｇ！"), {"pingpong"})

    def test_suffix_match_preserves_original_lookup(self):
        self.assertEqual(_lookup_keys("雷达图"), {"雷达图"})
        self.assertEqual(_lookup_keys("图标"), {"图标"})
        self.assertEqual(_lookup_keys("？！"), set())
