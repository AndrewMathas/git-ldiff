"""Release checks catch changed projects and keep their work isolated."""

from contextlib import redirect_stdout
import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(os.environ.get("GIT_LDIFF_ROOT", Path(__file__).resolve().parents[1]))
loader = importlib.machinery.SourceFileLoader("_git_ldiff_release_tests", str(ROOT / "check_release"))
spec = importlib.util.spec_from_loader(loader.name, loader)
runner = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = runner
loader.exec_module(runner)


class ReleaseChecksTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="git-ldiff-release-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for name in ("git-ldiff", "git-ldiff.ini", "README.md", "check_release", "git-ldiff.tex"):
            shutil.copy2(ROOT / name, self.root / name)
        shutil.copytree(ROOT / "doc", self.root / "doc")
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        environment.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                           GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        environment_patch = patch.dict(os.environ, environment, clear=True)
        environment_patch.start()
        self.addCleanup(environment_patch.stop)

    def checks(self):
        return {result.name: result for result in runner.run_checks(self.root)}

    def git(self, *arguments):
        result = subprocess.run(["git", "-C", str(self.root), *arguments], capture_output=True,
                                text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_current_project_passes_and_checks_do_not_write_files(self):
        before = {path.relative_to(self.root): path.read_bytes()
                  for path in self.root.rglob("*") if path.is_file()}
        results = self.checks()
        for name in ("metadata", "manual", "syntax", "CLI", "README"):
            self.assertEqual(results[name].status, "success", results[name].detail)
        self.assertEqual(results["repository"].status, "skip")
        self.assertEqual({path.relative_to(self.root): path.read_bytes()
                          for path in self.root.rglob("*") if path.is_file()}, before)

    def test_manual_version_and_release_date_must_match_metadata(self):
        path = self.root / "git-ldiff.ini"
        original = path.read_text(encoding="utf-8")
        for key, value in (("version", "9.8.7"), ("release date", "1 January 2099 UTC")):
            with self.subTest(metadata=key):
                path.write_text(re.sub(r"^" + key + r"\s*=.*$", key + " = " + value,
                                       original, flags=re.MULTILINE), encoding="utf-8")
                result = self.checks()["manual"]
                self.assertEqual(result.status, "failure")
                self.assertIn("--manual", result.detail)

    def test_manual_check_detects_each_displayed_version(self):
        path = self.root / "git-ldiff.tex"
        original = path.read_text(encoding="utf-8")
        metadata = runner._metadata(self.root)
        version = metadata["version"]
        occurrences = (
            "pdftitle={git-ldiff and git-lpdf - " + version + "}",
            "{Version " + version + "};",
            "Version " + version + " --- " + metadata["release date"],
        )
        for occurrence in occurrences:
            with self.subTest(field=occurrence):
                self.assertIn(occurrence, original)
                path.write_text(original.replace(occurrence,
                                                  occurrence.replace(version, "0.0.0"), 1),
                                encoding="utf-8")
                result = self.checks()["manual"]
                self.assertEqual(result.status, "failure")
                self.assertIn("--manual", result.detail)

    def test_missing_or_incomplete_manual_source_fails(self):
        path = self.root / "git-ldiff.tex"
        original = path.read_text(encoding="utf-8")
        path.unlink()
        missing = self.checks()["manual"]
        self.assertEqual(missing.status, "failure")
        self.assertIn("--manual", missing.detail)
        path.write_text(original.split("% END GENERATED README BODY", 1)[0], encoding="utf-8")
        incomplete = self.checks()["manual"]
        self.assertEqual(incomplete.status, "failure")
        self.assertIn("--manual", incomplete.detail)

    def test_manual_metadata_validation_needs_no_pandoc_or_tex(self):
        metadata = runner._metadata(self.root)
        expected = (self.root / "git-ldiff.tex").read_text(encoding="utf-8")
        with patch.object(runner.subprocess, "run", side_effect=AssertionError("Unexpected external process")), \
                patch.object(runner.shutil, "which", side_effect=AssertionError("Unexpected tool lookup")):
            self.assertEqual(runner._checked_manual_source(self.root, metadata), expected)

    def test_stale_readme_fails_and_documentation_build_repairs_it(self):
        readme = self.root / "README.md"
        original = readme.read_text(encoding="utf-8").encode("utf-8")
        readme.chmod(0o640)
        original_mode = stat.S_IMODE(readme.stat().st_mode)
        readme.write_bytes(original + b"\nStale documentation\n")
        self.assertEqual(self.checks()["README"].status, "failure")
        self.assertEqual(runner.build_documentation(self.root), ["README.md"])
        self.assertEqual(readme.read_bytes(), original)
        self.assertEqual(stat.S_IMODE(readme.stat().st_mode), original_mode)
        self.assertEqual(self.checks()["README"].status, "success")

    def test_duplicate_metadata_is_a_failure(self):
        metadata = self.root / "git-ldiff.ini"
        metadata.write_text(metadata.read_text() + "\nversion = 99.0\n")
        result = self.checks()["metadata"]
        self.assertEqual(result.status, "failure")
        self.assertIn("duplicate", result.detail)
        self.assertEqual(self.checks()["manual"].status, "skip")

    def test_invalid_syntax_stops_cli_and_readme_execution(self):
        (self.root / "git-ldiff").write_text("def broken(\n")
        results = self.checks()
        self.assertEqual(results["syntax"].status, "failure")
        self.assertEqual(results["CLI"].status, "skip")
        self.assertEqual(results["README"].status, "skip")

    def test_missing_source_is_reported_without_traceback(self):
        (self.root / "git-ldiff").unlink()
        self.assertEqual(self.checks()["syntax"].status, "failure")

    def test_dirty_checkout_and_staged_or_unstaged_whitespace_fail(self):
        self.git("init", "-q")
        self.git("config", "user.name", "Test Author")
        self.git("config", "user.email", "author@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "core.hooksPath", str(self.root / "no-hooks"))
        (self.root / "sample.txt").write_text("Clean\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Initial fixture")
        self.assertEqual(self.checks()["repository"].status, "success")
        (self.root / "sample.txt").write_text("Clean\nTrailing spaces  \n")
        for staged in (False, True):
            if staged:
                self.git("add", "sample.txt")
            with self.subTest(staged=staged):
                results = self.checks()
                self.assertEqual(results["repository"].status, "failure")
                self.assertEqual(results["whitespace"].status, "failure")

    def test_missing_tests_fail_instead_of_reporting_success(self):
        output = io.StringIO()
        with redirect_stdout(output):
            status = runner.main(["--no-bootstrap", "--tests-only"], root=self.root)
        self.assertEqual(status, 1)
        self.assertIn("No tests were discovered", output.getvalue())

    def test_test_output_is_saved_in_full_log(self):
        suite = unittest.TestSuite([unittest.FunctionTestCase(lambda: print("sample child output"))])
        output = io.StringIO()
        with patch.object(runner, "test_groups", return_value=[("Sample tests", suite)]), redirect_stdout(output):
            status = runner.main(["--no-bootstrap", "--tests-only"], root=self.root)
        self.assertEqual(status, 0)
        log = (self.root / ".test-results/last-run.log").read_text()
        self.assertIn("sample child output", log)
        self.assertIn("Sample tests", log)
        self.assertNotIn("sample child output", output.getvalue())

    def test_offline_bootstrap_reuses_existing_environment(self):
        python = runner.bootstrap(self.root)
        configuration = self.root / ".venv/pyvenv.cfg"
        original = configuration.read_bytes()
        with patch.object(runner.venv, "EnvBuilder", side_effect=AssertionError("Unexpected environment recreation")):
            self.assertEqual(runner.bootstrap(self.root), python)
        self.assertTrue(python.is_file())
        self.assertEqual(configuration.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
