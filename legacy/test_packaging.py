"""CPU-only path/import/argument checks; never starts a viewer or CUDA job."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


class PackagingTests(unittest.TestCase):
    def test_original_entries_are_single_source_aliases(self):
        for name in ("browser_core.py", "serve_hsctile_pack_browser.py", "serve_native_sam_browser.py"):
            self.assertEqual((ROOT / "eval/hsctiles" / name).resolve(), HERE / "hsctiles" / name)
        self.assertTrue((HERE / "hsctiles/pages/native_sam.html").is_file())
        self.assertTrue((HERE / "label/static/index.html").is_file())

    def test_help_is_available_without_opening_datasets(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
        for tool in ("label", "cellect", "native", "portal"):
            with self.subTest(tool=tool):
                proc = subprocess.run([sys.executable, "-B", str(HERE / "launch.py"), tool, "--", "--help"],
                                      env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=40)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("usage:", proc.stdout)

    def test_imported_core_root_and_pages_are_correct(self):
        spec = importlib.util.spec_from_file_location("legacy_launcher", HERE / "launch.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        root, env, argv = module.command("native", ["--port", "9999"])
        self.assertEqual(root, ROOT)
        self.assertIn(str(ROOT), env["PYTHONPATH"].split(os.pathsep))
        self.assertEqual(argv[-2:], ["--port", "9999"])


if __name__ == "__main__":
    unittest.main()
