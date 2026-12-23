import os
import unittest
from unittest.mock import patch

from app.shared import storage


class StorageTests(unittest.TestCase):
    def test_a_file_still_in_use_does_not_break_the_request(self):
        with patch.object(storage.time, "sleep"), patch.object(storage.shutil, "rmtree"):  # Nothing can be deleted yet.
            with storage.request_directory() as folder:
                (folder / "a.txt").write_text("a")
        self.assertTrue(folder.exists())
        os.utime(folder, (0, 0))
        with patch.object(storage.shutil, "rmtree", side_effect=PermissionError):
            storage.cleanup_stale_requests()
        storage.cleanup_stale_requests()
        self.assertFalse(folder.exists())
