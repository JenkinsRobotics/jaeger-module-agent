from pathlib import Path
import shutil
import pytest
from . import support


@pytest.fixture(autouse=True)
def project(tmp_path):
    pytest.importorskip("jaeger_animation")
    root = tmp_path / "project"
    shutil.copytree(Path(__file__).with_name("fixtures"), root)
    (root / "dev/tools").mkdir(parents=True)
    support.ROOT = root
    support.texts.ROOT = None
    yield root
