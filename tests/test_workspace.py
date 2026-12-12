import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from host.workspace import ensure_rclone


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.bin = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, PATH=str(self.bin)))

    def test_installs_only_once(self):
        brew = self.bin / "brew"
        brew.write_text("""#!/bin/sh
set -eu
test "$*" = "install rclone"
test ! -e "$PATH/rclone"
echo '#!/bin/sh' > "$PATH/rclone"
/bin/chmod +x "$PATH/rclone"
""")
        brew.chmod(0o700)
        self.assertEqual(ensure_rclone(), str(self.bin / "rclone"))
        self.assertEqual(ensure_rclone(), str(self.bin / "rclone"))

    def test_missing_homebrew(self):
        with self.assertRaisesRegex(ValueError, "Homebrew"):
            ensure_rclone()
