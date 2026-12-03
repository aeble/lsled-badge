"""CLI tests: import-figlet rejects font names that would leave the font directory."""
import sys

import pytest

from lsled.ui import cli


@pytest.mark.parametrize("name", ["../evil", "sub/dir", ".", ".."])
def test_import_rejects_path_names(tmp_path, monkeypatch, name):
    argv = ["lsled", "import-figlet", str(tmp_path / "x.flf"), "-n", name]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2