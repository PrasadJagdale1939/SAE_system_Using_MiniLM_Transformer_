import unittest
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from unittest.mock import patch

from sae_demo.classroom import semantic


class ModelDownloadTests(unittest.TestCase):
    def test_model_asset_is_closed_before_atomic_rename(self):
        contents = b"test model contents"
        handles = {}
        replace = Path.replace

        def open_temporary(**kwargs):
            download = NamedTemporaryFile(**kwargs)
            handles[Path(download.name)] = download
            return download

        def replace_closed(source, target):
            self.assertTrue(handles[source].closed)
            return replace(source, target)

        with (
            TemporaryDirectory() as cache_dir,
            patch.dict(semantic.ASSETS, {"test.onnx": sha256(contents).hexdigest()}),
            patch.object(semantic, "NamedTemporaryFile", side_effect=open_temporary),
            patch.object(semantic, "urlopen", return_value=BytesIO(contents)),
            patch.object(Path, "replace", autospec=True, side_effect=replace_closed),
        ):
            cache = Path(cache_dir)
            asset = semantic._asset(cache, "test.onnx")
            self.assertEqual(asset.read_bytes(), contents)
            self.assertEqual(list(cache.iterdir()), [asset])
