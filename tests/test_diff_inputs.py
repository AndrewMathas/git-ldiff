"""Static diff inputs are resolved independently in each extracted source."""

import importlib.machinery
import importlib.util
from pathlib import Path
import os
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(os.environ.get("GIT_LDIFF_ROOT", Path(__file__).resolve().parents[1]))
loader = importlib.machinery.SourceFileLoader("_git_ldiff_input_tests", str(ROOT / "git-ldiff"))
spec = importlib.util.spec_from_loader(loader.name, loader)
app = importlib.util.module_from_spec(spec)
loader.exec_module(app)
DOCUMENT = "\\documentclass{article}\n\\begin{document}\n%s\n\\end{document}\n"


class DiffInputTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="git-ldiff-inputs-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.live = self.base / "live"
        self.live.mkdir()
        self.repo = SimpleNamespace(root=self.live, prefix="", tracked_files=lambda: app.directory_files(self.live))

    def write(self, root, name, text):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def snapshot(self, name="snapshot", body=r"\input{shared-body}"):
        root = self.base / name
        main = self.write(root, "docs/deep/paper/main.tex", DOCUMENT % body)
        return root, main

    def prepare(self, root, main, live_inputs=False):
        app.prepare_diff_inputs(self.repo, root, main, live_inputs=live_inputs)

    def test_each_snapshot_uses_its_own_shared_input(self):
        for version in ("old", "new"):
            root, main = self.snapshot(version)
            shared = self.write(root, "shared/shared-body.tex", version + " snapshot text\n")
            self.prepare(root, main)
            self.assertIn(r"\input{../../../shared/shared-body.tex}", main.read_text())
            self.assertEqual(shared.read_text(), version + " snapshot text\n")
        self.assertFalse((self.live / "shared").exists())

    def test_nested_inputs_keep_main_directory_resolution(self):
        root, main = self.snapshot()
        body = self.write(root, "shared/shared-body.tex", r"\input{tail}" + "\n")
        self.write(root, "resources/tail.tex", "Nested tail text\n")
        self.prepare(root, main)
        self.assertIn(r"\input{../../../resources/tail.tex}", body.read_text())

    def test_main_directory_takes_precedence_over_recursive_matches(self):
        root, main = self.snapshot()
        self.write(root, "docs/deep/paper/shared-body.tex", "Local text\n")
        self.write(root, "other/shared-body.tex", "Other text\n")
        self.prepare(root, main)
        self.assertIn(r"\input{shared-body.tex}", main.read_text())

    def test_root_file_takes_precedence_over_deeper_matches(self):
        root, main = self.snapshot()
        self.write(root, "shared-body.tex", "Root text\n")
        self.write(root, "other/shared-body.tex", "Other text\n")
        self.prepare(root, main)
        self.assertIn(r"\input{../../../shared-body.tex}", main.read_text())

    def test_duplicate_recursive_targets_fail_with_specific_paths(self):
        root, main = self.snapshot()
        self.write(root, "one/shared-body.tex", "First text\n")
        self.write(root, "two/shared-body.tex", "Second text\n")
        with self.assertRaisesRegex(app.GitLPDFError, "ambiguous input") as error:
            self.prepare(root, main)
        listed = str(error.exception).replace("\\", "/")
        self.assertIn("one/shared-body.tex", listed)
        self.assertIn("two/shared-body.tex", listed)

    def test_only_reachable_inputs_are_processed(self):
        root, main = self.snapshot()
        self.write(root, "shared/shared-body.tex", "Selected text\n")
        other = self.write(root, "another/main.tex", DOCUMENT % r"\input{ambiguous}")
        self.write(root, "one/ambiguous.tex", "First\n")
        self.write(root, "two/ambiguous.tex", "Second\n")
        before = other.read_bytes()
        self.prepare(root, main)
        self.assertEqual(other.read_bytes(), before)

    def test_comments_and_literal_input_examples_are_unchanged(self):
        literal = ("% \\input{ambiguous}\n"
                   "\\begin{verbatim}\n\\input{ambiguous}\n\\end{verbatim}\n"
                   "\\verb|\\input{ambiguous}|\n"
                   "\\lstinline{\\input{ambiguous}}\n")
        root, main = self.snapshot(body=literal + r"\% literal percent \input{shared-body}")
        self.write(root, "shared/shared-body.tex", "Actual text\n")
        self.write(root, "one/ambiguous.tex", "First\n")
        self.write(root, "two/ambiguous.tex", "Second\n")
        self.prepare(root, main)
        text = main.read_text()
        self.assertIn(literal, text)
        self.assertIn(r"\% literal percent \input{../../../shared/shared-body.tex}", text)

    def test_dynamic_filenames_are_preserved(self):
        root, main = self.snapshot(body=r"\input{\chosenfile}" + "\n" + r"\input{shared-body}")
        self.write(root, "shared/shared-body.tex", "Text\n")
        self.prepare(root, main)
        self.assertIn(r"\input{\chosenfile}", main.read_text())
        self.assertIn(r"\input{../../../shared/shared-body.tex}", main.read_text())

    def test_quoted_spaces_and_unbraced_input_are_supported(self):
        root, main = self.snapshot(body='\\input{"shared body"}\n\\input shared-tail\n')
        self.write(root, "shared/shared body.tex", "Body\n")
        self.write(root, "shared/shared-tail.tex", "Tail\n")
        self.prepare(root, main)
        self.assertIn(r"\input{../../../shared/shared body.tex}", main.read_text())
        self.assertIn(r"\input {../../../shared/shared-tail.tex}", main.read_text())

    def test_cyclic_inputs_fail_without_recursing_forever(self):
        root, main = self.snapshot()
        self.write(root, "shared/shared-body.tex", r"\input{main}" + "\n")
        with self.assertRaisesRegex(app.GitLPDFError, "cyclic static LaTeX inputs"):
            self.prepare(root, main)

    def test_absolute_live_repository_input_is_remapped_into_snapshot(self):
        live = self.write(self.live, "shared/body.tex", "Uncommitted live text\n")
        root, main = self.snapshot(body="\\input{" + live.as_posix() + "}")
        self.write(root, "shared/body.tex", "Historical text\n")
        self.prepare(root, main)
        self.assertIn(r"\input{../../../shared/body.tex}", main.read_text())
        self.assertEqual(live.read_text(), "Uncommitted live text\n")

    def test_live_input_opt_in_never_modifies_live_files(self):
        live = self.write(self.live, "shared-body.tex", r"\input{untouched}" + "\n")
        before = live.read_bytes()
        root, main = self.snapshot()
        self.prepare(root, main, live_inputs=True)
        self.assertEqual(live.read_bytes(), before)
        self.assertIn("live/shared-body.tex}", main.read_text())

    def test_includeonly_names_follow_rewritten_includes(self):
        root, main = self.snapshot(body=r"\includeonly{shared-body}" + "\n" + r"\include{shared-body}")
        self.write(root, "shared/shared-body.tex", "Included text\n")
        self.prepare(root, main)
        text = main.read_text()
        self.assertIn(r"\includeonly{../../../shared/shared-body}", text)
        self.assertIn(r"\include{../../../shared/shared-body.tex}", text)


if __name__ == "__main__":
    unittest.main()
