import ast
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]


class IndependenceTests(unittest.TestCase):
    def test_no_runtime_dependency_or_benchmark_import(self):
        metadata = tomllib.loads((ROOT/"pyproject.toml").read_text())
        self.assertEqual(metadata["project"]["dependencies"], [])
        for file in (ROOT/"src/sarj_harness").glob("*.py"):
            self.assertFalse(file.is_symlink())
            for node in ast.walk(ast.parse(file.read_text())):
                if isinstance(node, ast.Import): names = [n.name.split(".")[0] for n in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0: names = [(node.module or "").split(".")[0]]
                else: continue
                self.assertTrue(set(names) <= sys.stdlib_module_names, (file, names))

    def test_installed_package_runs_from_unrelated_directory_without_project_path(self):
        with tempfile.TemporaryDirectory() as unrelated:
            result = subprocess.run([sys.executable, "-I", "-c", "import sys; import sarj_harness; from sarj_harness.agent import Agent; from sarj_harness.profiles import Profile; assert not {'runtime','integrations','evaluation','inspect_ai'} & sys.modules.keys(); print(Profile().metadata()['profile_id'])"],
                                    cwd=unrelated, capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "independent-generic-v2-draft")
