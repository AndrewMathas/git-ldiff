"""Source-based main discovery in repositories containing many documents."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(os.environ.get("GIT_LDIFF_ROOT", Path(__file__).resolve().parents[1]))
loader = importlib.machinery.SourceFileLoader("_git_ldiff_source_tests", str(ROOT / "git-ldiff"))
spec = importlib.util.spec_from_loader(loader.name, loader)
app = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = app
loader.exec_module(app)


def document(marker):
    return "\\documentclass{article}\n\\begin{document}\n" + marker + "\n\\end{document}\n"


@contextmanager
def working_directory(directory):
    previous = Path.cwd()
    os.chdir(directory)
    try:
        yield
    finally:
        os.chdir(previous)


class SourceSelectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="git-ldiff-source-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "repository with spaces"
        self.root.mkdir()
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        environment.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                           GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        environment_patch = patch.dict(os.environ, environment, clear=True)
        environment_patch.start()
        self.addCleanup(environment_patch.stop)
        self.git("init", "-q", "--template=")
        self.git("config", "user.name", "Test Author")
        self.git("config", "user.email", "author@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "core.hooksPath", str(self.base / "no-hooks"))
        self.compiled = []
        self.output = self.base / "output.pdf"

    def git(self, *arguments):
        result = subprocess.run(["git", "-C", str(self.root), *arguments],
                                text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        return result.stdout.strip()

    def write(self, relative, text, root=None):
        path = (self.root if root is None else root) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def fake_compile(self, repo, tex_file, *arguments, **keywords):
        self.compiled.append((tex_file, tex_file.read_text(encoding="utf-8"), arguments, keywords))
        result = tex_file.with_suffix(".pdf")
        result.write_bytes(b"%PDF-test\n")
        return result

    def invoke(self, arguments=(), cwd=None, mode="lpdf", compile_callback=None):
        output, errors = io.StringIO(), io.StringIO()
        argv = ["git-" + mode, "--open", "", "--output", str(self.output), *arguments]
        with working_directory(cwd or self.root), patch.object(sys, "argv", argv), \
                patch.object(app, "compile_tex", side_effect=compile_callback or self.fake_compile), \
                redirect_stdout(output), redirect_stderr(errors):
            status = app.main()
        return status, output.getvalue(), errors.getvalue()

    def test_single_deep_main_is_selected_among_tex_fragments(self):
        main = "papers/volume1/article/versions/final/main file.tex"
        self.write(main, document("THE DEEPLY NESTED DOCUMENT"))
        self.write("papers/volume1/article/versions/final/sections/deeper/intro.tex", "A fragment\n")
        self.write("misc/other.tex", "% \\documentclass{article}\nAnother fragment\n")
        self.write("context.bib", "\\documentclass{not-a-main}\n")
        self.commit("Nested project")
        status, _, errors = self.invoke()
        self.assertEqual(status, 0, errors)
        self.assertIn("THE DEEPLY NESTED DOCUMENT", self.compiled[0][1])
        self.assertEqual(self.compiled[0][0].name, "main file.tex")
        self.assertTrue(self.output.is_file())

    def test_two_nested_main_files_report_ambiguity_without_compiling(self):
        first = "papers/alpha/chapters/deep/main.tex"
        second = "papers/beta/versions/2026/main.tex"
        self.write(first, document("ALPHA"))
        self.write(second, document("BETA"))
        self.commit("Two independent papers")
        status, _, errors = self.invoke()
        self.assertEqual(status, 1)
        self.assertIn("--main", errors)
        listed = errors.replace("\\", "/")
        self.assertIn(first, listed)
        self.assertIn(second, listed)
        self.assertEqual(self.compiled, [])

    def test_leading_space_in_tracked_directory_is_preserved(self):
        self.write(" leading folder/papers/deep/main.tex", document("LEADING SPACE"))
        self.commit("A directory with a leading space")
        status, _, errors = self.invoke(cwd=self.root / " leading folder/papers/deep")
        self.assertEqual(status, 0, errors)
        self.assertIn("LEADING SPACE", self.compiled[0][1])

    def test_directory_source_ignores_current_and_preserved_build_children(self):
        self.write("live.tex", document("LIVE"))
        self.commit("A live document")
        snapshot = self.base / "directory source"
        self.write("paper/deep/main.tex", document("DIRECTORY"), root=snapshot)
        parent = snapshot / "builds"
        for _ in range(2):
            status, _, errors = self.invoke([str(snapshot), "--tmp", str(parent)])
            self.assertEqual(status, 0, errors)
        self.assertEqual(len(self.compiled), 2)
        self.assertEqual(len(list(parent.iterdir())), 2)
        self.assertTrue(all("DIRECTORY" in text for _, text, _, _ in self.compiled))

    def test_deep_invocation_uses_nearest_paper_scope(self):
        self.write("papers/alpha/main.tex", document("ALPHA"))
        fragment = self.write("papers/alpha/sections/part1/deep/fragment.tex", "A fragment\n")
        self.write("papers/beta/main.tex", document("BETA"))
        self.commit("Two papers with deep fragments")
        status, _, errors = self.invoke(cwd=fragment.parent)
        self.assertEqual(status, 0, errors)
        self.assertIn("ALPHA", self.compiled[0][1])
        self.assertNotIn("BETA", self.compiled[0][1])

    def test_scope_matching_respects_directory_boundaries(self):
        self.write("paper/main.tex", document("PAPER"))
        self.write("paper-extra/main.tex", document("OTHER PAPER"))
        fragment = self.write("paper/deep/sub/fragment.tex", "Fragment\n")
        self.commit("Adjacent directory names")
        status, _, errors = self.invoke(cwd=fragment.parent)
        self.assertEqual(status, 0, errors)
        self.assertIn("PAPER", self.compiled[0][1])
        self.assertNotIn("OTHER PAPER", self.compiled[0][1])

    def test_explicit_main_selects_cwd_relative_deep_path(self):
        self.write("papers/alpha/deep/main.tex", document("ALPHA"))
        self.write("papers/beta/more/deep/main.tex", document("BETA"))
        cwd = self.root / "papers/alpha"
        self.commit("Two explicit candidates")
        status, _, errors = self.invoke(["--main", "../beta/more/deep/main.tex"], cwd=cwd)
        self.assertEqual(status, 0, errors)
        self.assertIn("BETA", self.compiled[0][1])

    def test_historical_main_is_discovered_after_live_rename(self):
        historical = self.write("papers/deep/history/original.tex", document("HISTORICAL"))
        old = self.commit("Original main name")
        historical.rename(historical.with_name("current.tex"))
        historical.with_name("current.tex").write_text(document("CURRENT"))
        self.commit("Rename main file")
        status, _, errors = self.invoke([old])
        self.assertEqual(status, 0, errors)
        self.assertEqual(self.compiled[0][0].name, "original.tex")
        self.assertIn("HISTORICAL", self.compiled[0][1])
        self.assertNotIn("CURRENT", self.compiled[0][1])

    def test_historical_main_is_discovered_after_live_deletion(self):
        historical = self.write("papers/deep/history/deleted.tex", document("DELETED OLD MAIN"))
        old = self.commit("Historical main")
        historical.unlink()
        self.write("replacement/new-main.tex", document("NEW MAIN"))
        self.commit("Delete old main")
        status, _, errors = self.invoke([old])
        self.assertEqual(status, 0, errors)
        self.assertIn("DELETED OLD MAIN", self.compiled[0][1])

    def test_directory_source_uses_its_own_files_and_main(self):
        self.write("live-only.tex", document("LIVE TREE"))
        self.commit("Unrelated live manifest")
        snapshot = self.base / "external source"
        self.write("external/deep/unique/main.tex", document("DIRECTORY MAIN"), root=snapshot)
        self.write("external/deep/unique/sections/deeper/body.tex", "DIRECTORY FRAGMENT", root=snapshot)
        self.write("styles/directory-style.sty", "DIRECTORY STYLE", root=snapshot)
        status, _, errors = self.invoke([str(snapshot)])
        self.assertEqual(status, 0, errors)
        self.assertIn("DIRECTORY MAIN", self.compiled[0][1])
        build_main = self.compiled[0][0]
        # main() cleans successful temporary files; inspect inside the compile
        # callback rather than reading the removed build tree afterward.
        self.assertTrue(build_main.as_posix().endswith("external/deep/unique/main.tex"))

    def test_directory_manifest_includes_nested_support_files(self):
        self.write("live-only.tex", document("LIVE TREE"))
        self.commit("Unrelated live manifest")
        snapshot = self.base / "external source"
        self.write("external/deep/unique/main.tex", document("DIRECTORY MAIN"), root=snapshot)
        self.write("external/deep/unique/sections/deeper/body.tex", "DIRECTORY FRAGMENT", root=snapshot)
        self.write("styles/directory-style.sty", "DIRECTORY STYLE", root=snapshot)
        with working_directory(self.root):
            repo = app.Repository()
        extracted = self.base / "extracted directory"
        app.materialise(repo, str(snapshot), extracted)
        self.assertEqual((extracted / "external/deep/unique/sections/deeper/body.tex").read_text(), "DIRECTORY FRAGMENT")
        self.assertEqual((extracted / "styles/directory-style.sty").read_text(), "DIRECTORY STYLE")
        self.assertFalse((extracted / "live-only.tex").exists())

    def test_directory_repository_uses_its_own_index(self):
        self.write("live-only.tex", document("LIVE TREE"))
        self.commit("Live repository")
        snapshot = self.base / "other repository"
        snapshot.mkdir()
        for arguments in (("init", "-q", "--template="),):
            result = subprocess.run(["git", "-C", str(snapshot), *arguments], text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.write("other/deep/main.tex", document("OTHER INDEX"), root=snapshot)
        self.write("other/deep/sections/body.tex", "TRACKED IN OTHER REPO", root=snapshot)
        result = subprocess.run(["git", "-C", str(snapshot), "add", "."], text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.write("untracked.tex", document("UNTRACKED"), root=snapshot)
        status, _, errors = self.invoke([str(snapshot)])
        self.assertEqual(status, 0, errors)
        self.assertIn("OTHER INDEX", self.compiled[0][1])
        self.assertEqual(self.compiled[0][0].name, "main.tex")

    def test_historical_diff_discovers_main_in_requested_newer_source(self):
        main = self.write("papers/deep/original.tex", document("FIRST"))
        old = self.commit("First historical revision")
        main.write_text(document("SECOND"))
        new = self.commit("Second historical revision")
        main.rename(main.with_name("live-name.tex"))
        self.commit("Live filename changes")
        original_run = app.run
        diff_inputs = []

        def fake_run(command, **keywords):
            if command[0] != "latexdiff":
                return original_run(command, **keywords)
            old_tex, new_tex = Path(command[-2]), Path(command[-1])
            diff_inputs.append((old_tex.name, old_tex.read_text(), new_tex.name, new_tex.read_text()))
            return document("DIFF RESULT")

        with patch.object(app, "run", side_effect=fake_run):
            status, _, errors = self.invoke([old, new], mode="ldiff")
        self.assertEqual(status, 0, errors)
        self.assertEqual(diff_inputs[0][0], "original.tex")
        self.assertEqual(diff_inputs[0][2], "original.tex")
        self.assertIn("FIRST", diff_inputs[0][1])
        self.assertIn("SECOND", diff_inputs[0][3])
        self.assertIn("DIFF RESULT", self.compiled[0][1])

    def test_explicit_old_main_handles_renamed_document_in_diff(self):
        main = self.write("papers/deep/original.tex", document("FIRST"))
        old = self.commit("Original main")
        renamed = main.with_name("renamed.tex")
        main.rename(renamed)
        renamed.write_text(document("SECOND"))
        new = self.commit("Rename main")
        original_run = app.run
        diff_inputs = []

        def fake_run(command, **keywords):
            if command[0] != "latexdiff":
                return original_run(command, **keywords)
            old_tex, new_tex = Path(command[-2]), Path(command[-1])
            diff_inputs.append((old_tex.name, old_tex.read_text(), new_tex.name, new_tex.read_text()))
            return document("RENAMED DIFF")

        with patch.object(app, "run", side_effect=fake_run):
            status, _, errors = self.invoke([old, new, "--old-main", "papers/deep/original.tex"], mode="ldiff")
        self.assertEqual(status, 0, errors)
        self.assertEqual(diff_inputs[0][0], "original.tex")
        self.assertEqual(diff_inputs[0][2], "renamed.tex")
        self.assertIn("FIRST", diff_inputs[0][1])
        self.assertIn("SECOND", diff_inputs[0][3])


    def test_compiler_warning_preserves_default_build_directory_and_log(self):
        self.write("papers/deep/main.tex", document("WARNING BUILD"))
        self.commit("A document")
        original_mkdtemp = app.tempfile.mkdtemp

        def temporary_build(*arguments, **keywords):
            keywords["dir"] = self.base
            return original_mkdtemp(*arguments, **keywords)

        def compile_with_warning(repo, tex_file, *arguments, **keywords):
            result = self.fake_compile(repo, tex_file, *arguments, **keywords)
            tex_file.with_suffix(".log").write_text("Compiler exited with status 12\n")
            keywords["warnings"].append("latexmk exited with status 12")
            return result

        with patch.object(app.tempfile, "mkdtemp", side_effect=temporary_build):
            status, output, errors = self.invoke(compile_callback=compile_with_warning)
        self.assertEqual(status, 0, errors)
        compiled = self.compiled[0][0]
        self.assertTrue(compiled.is_file())
        self.assertTrue(compiled.with_suffix(".log").is_file())
        self.assertIn("build files left", output)


class BuildIsolationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="git-ldiff-isolation-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.live = self.base / "live repository"
        self.live.mkdir()
        self.snapshot = self.base / "extracted snapshot"
        self.snapshot.mkdir()
        self.document = self.snapshot / "papers/deep/main.tex"
        self.document.parent.mkdir(parents=True)
        self.document.write_text(document("SNAPSHOT"))
        self.repo = type("Repo", (), {"root": self.live})()

    def test_tex_and_bibliography_search_prefer_snapshot_and_exclude_live(self):
        inherited = {variable: "/custom/tex" for variable in ("TEXINPUTS", "BIBINPUTS", "BSTINPUTS")}
        with patch.dict(os.environ, inherited):
            environment = app.latex_environment(self.repo, self.snapshot, self.document.parent)
        for variable in inherited:
            with self.subTest(variable=variable):
                paths = environment[variable].split(os.pathsep)
                self.assertIn(str(self.document.parent), paths)
                self.assertIn(str(self.snapshot) + "//", paths)
                self.assertLess(paths.index(str(self.document.parent)), paths.index("/custom/tex"))
                self.assertLess(paths.index(str(self.snapshot) + "//"), paths.index("/custom/tex"))
                self.assertNotIn(str(self.live) + "//", paths)
                self.assertEqual(paths[-1], "")

    def test_live_inputs_are_an_explicit_fallback_after_snapshot(self):
        environment = app.latex_environment(self.repo, self.snapshot, self.document.parent, live_inputs=True)
        for variable in ("TEXINPUTS", "BIBINPUTS", "BSTINPUTS"):
            with self.subTest(variable=variable):
                paths = environment[variable].split(os.pathsep)
                self.assertIn(str(self.live) + "//", paths)
                self.assertLess(paths.index(str(self.snapshot) + "//"), paths.index(str(self.live) + "//"))

    def test_inherited_live_search_paths_are_remapped_into_snapshot(self):
        inherited = {variable: str(self.live / "styles") + "//" for variable in ("TEXINPUTS", "BIBINPUTS", "BSTINPUTS")}
        with patch.dict(os.environ, inherited):
            environment = app.latex_environment(self.repo, self.snapshot, self.document.parent)
        for variable, live_path in inherited.items():
            with self.subTest(variable=variable):
                paths = environment[variable].split(os.pathsep)
                self.assertIn(str(self.snapshot / "styles") + "//", paths)
                self.assertNotIn(live_path, paths)

    def run_bad_latexmk(self, command, **keywords):
        self.document.with_suffix(".pdf").write_bytes(b"%PDF-partial\n")
        self.document.with_suffix(".log").write_text("A real compiler failure was reported\n")
        return subprocess.CompletedProcess(command, 12, stdout=b"partial compilation", stderr=b"failure")

    def test_nonzero_compiler_status_warns_even_with_output_pdf(self):
        warnings = []
        errors = io.StringIO()
        with patch.object(app.shutil, "which", return_value="latexmk"), \
                patch.object(app, "run", side_effect=self.run_bad_latexmk), redirect_stderr(errors):
            output = app.compile_tex(self.repo, self.document, self.snapshot, "pdflatex", [], warnings=warnings)
        self.assertTrue(output.is_file())
        self.assertTrue(warnings)
        self.assertIn("latexmk", errors.getvalue())
        self.assertIn(str(self.document.with_suffix(".log")), errors.getvalue())

    def test_strict_mode_rejects_nonzero_status_even_with_output_pdf(self):
        with patch.object(app.shutil, "which", return_value="latexmk"), \
                patch.object(app, "run", side_effect=self.run_bad_latexmk), redirect_stderr(io.StringIO()):
            with self.assertRaises(app.GitLPDFError):
                app.compile_tex(self.repo, self.document, self.snapshot, "pdflatex", [], strict=True)
        self.assertTrue(self.document.with_suffix(".log").is_file())


    def test_fallback_reports_initial_latex_and_bibtex_failures(self):
        commands = []
        statuses = iter((1, 2, 0, 0))

        def fake_run(command, **keywords):
            commands.append(command)
            self.document.with_suffix(".pdf").write_bytes(b"%PDF-partial\n")
            self.document.with_suffix(".aux").write_text("\\bibdata{references}\n")
            self.document.with_suffix(".log").write_text("Fallback log\n")
            return subprocess.CompletedProcess(command, next(statuses), stdout=b"build output", stderr=b"")

        warnings = []
        errors = io.StringIO()
        with patch.object(app.shutil, "which", return_value=None), patch.object(app, "run", side_effect=fake_run), redirect_stderr(errors):
            result = app.compile_tex(self.repo, self.document, self.snapshot, "pdflatex", [], warnings=warnings)
        self.assertTrue(result.is_file())
        self.assertEqual([command[0] for command in commands], ["pdflatex", "bibtex", "pdflatex", "pdflatex"])
        self.assertIn("pdflatex", warnings[0])
        self.assertIn("status 1", warnings[0])
        self.assertIn("bibtex", warnings[0])
        self.assertIn("status 2", warnings[0])
        transcript = self.document.with_suffix(".build.log").read_text()
        self.assertIn("[exit status 1]", transcript)
        self.assertIn("[exit status 2]", transcript)
        self.assertEqual(transcript.count("[exit status 0]"), 2)

    def test_strict_fallback_rejects_bibtex_failure_even_when_latex_succeeds(self):
        def fake_run(command, **keywords):
            self.document.with_suffix(".pdf").write_bytes(b"%PDF-partial\n")
            self.document.with_suffix(".aux").write_text("\\bibdata{references}\n")
            return subprocess.CompletedProcess(command, 2 if command[0] == "bibtex" else 0, stdout=b"", stderr=b"")

        with patch.object(app.shutil, "which", return_value=None), patch.object(app, "run", side_effect=fake_run):
            with self.assertRaisesRegex(app.GitLPDFError, "bibtex"):
                app.compile_tex(self.repo, self.document, self.snapshot, "pdflatex", [], strict=True)
        self.assertTrue(self.document.with_suffix(".build.log").is_file())


if __name__ == "__main__":
    unittest.main()
