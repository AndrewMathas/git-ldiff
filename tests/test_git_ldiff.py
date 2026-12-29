"""Offline regressions using temporary Git repositories and mocked TeX tools."""

from contextlib import contextmanager, redirect_stdout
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
loader = importlib.machinery.SourceFileLoader("_git_ldiff_tests", str(ROOT / "git-ldiff"))
spec = importlib.util.spec_from_loader(loader.name, loader)
app = importlib.util.module_from_spec(spec)
loader.exec_module(app)
DOCUMENT = "\\documentclass{article}\n\\begin{document}\nOriginal text\n\\end{document}\n"


@contextmanager
def working_directory(directory):
    previous = Path.cwd()
    os.chdir(directory)
    try:
        yield
    finally:
        os.chdir(previous)


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="git-ldiff-test-")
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
        self.git("init", "-q")
        self.git("config", "user.name", "Test Author")
        self.git("config", "user.email", "author@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "core.hooksPath", str(self.base / "no-hooks"))
        self.write("paper/main.tex", DOCUMENT)
        self.write("paper/chapters/one.tex", "A chapter\n")
        self.write("paper/images/a picture.txt", "image bytes\n")
        self.git("add", ".")
        self.git("commit", "-qm", "First & original_100%")
        with working_directory(self.root):
            self.repo = app.Repository()

    def git(self, *arguments):
        result = subprocess.run(["git", "-C", str(self.root), *arguments], capture_output=True,
                                text=True, timeout=30)
        if result.returncode:
            raise AssertionError(result.stderr or result.stdout)
        return result.stdout.strip()

    def write(self, relative, text):
        destination = self.root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
        return destination

    def test_commit_and_working_copy_preserve_nested_structure(self):
        self.write("paper/chapters/one.tex", "Changed chapter\n")
        self.write("paper/untracked.tex", "Untracked\n")
        old, new = self.base / "old", self.base / "new"
        app.materialise(self.repo, "HEAD", old)
        app.materialise(self.repo, app.WORKING_COPY, new)
        self.assertEqual((old / "paper/chapters/one.tex").read_text(), "A chapter\n")
        self.assertEqual((new / "paper/chapters/one.tex").read_text(), "Changed chapter\n")
        self.assertTrue((new / "paper/images/a picture.txt").is_file())
        self.assertFalse((new / "paper/untracked.tex").exists())

    def test_directory_materialisation_uses_repository_relative_paths(self):
        snapshot = self.base / "snapshot"
        (snapshot / "paper").mkdir(parents=True)
        (snapshot / "paper/main.tex").write_text("Snapshot\n")
        (snapshot / "extra.tex").write_text("Not tracked\n")
        target = self.base / "extracted"
        app.materialise(self.repo, str(snapshot), target)
        self.assertEqual((target / "paper/main.tex").read_text(), "Snapshot\n")
        self.assertTrue((target / "extra.tex").exists())

    def test_working_copy_skips_deleted_files(self):
        (self.root / "paper/chapters/one.tex").unlink()
        target = self.base / "working"
        app.materialise(self.repo, app.WORKING_COPY, target)
        self.assertTrue((target / "paper/main.tex").exists())
        self.assertFalse((target / "paper/chapters/one.tex").exists())

    def test_invalid_revision_is_a_controlled_error(self):
        with self.assertRaisesRegex(app.GitLPDFError, "neither a commit nor a directory"):
            app.materialise(self.repo, "missing-revision", self.base / "bad")

    def test_find_main_from_subdirectory_prefers_local_document(self):
        self.write("other/main.tex", DOCUMENT)
        self.write("context.bib", "\\documentclass{not-a-document}\n")
        self.git("add", ".")
        with working_directory(self.root / "paper"):
            self.assertEqual(app.find_main_tex(app.Repository()), Path("paper/main.tex"))
        with self.assertRaisesRegex(app.GitLPDFError, "several main LaTeX files"):
            app.find_main_tex(self.repo)

    def test_find_main_ignores_commented_documentclass(self):
        self.write("paper/chapters/comment.tex", "% \\documentclass{article}\n")
        self.git("add", ".")
        self.assertEqual(app.find_main_tex(self.repo), Path("paper/main.tex"))

    def test_relative_paths_and_outside_repository(self):
        with working_directory(self.root / "paper"):
            self.assertEqual(self.repo.relative("chapters/one.tex"), Path("paper/chapters/one.tex"))
            with self.assertRaisesRegex(app.GitLPDFError, "not inside the repository"):
                self.repo.relative(self.base / "outside.tex")

    def test_describe_commit_keeps_plain_text_for_later_escaping(self):
        self.assertIn("First & original_100%", self.repo.describe("HEAD"))

    def test_describe_directory_does_not_invoke_git_log(self):
        snapshot = self.base / "snapshot"
        snapshot.mkdir()
        with patch.object(app, "git", side_effect=AssertionError("Unexpected Git call")):
            self.assertIn(str(snapshot), self.repo.describe(str(snapshot)))

    def fake_compile(self, repo, tex_file, source_root, engine, engine_options, **kwargs):
        self.assertIn("\\backgroundsetup", tex_file.read_text())
        self.assertEqual(tex_file.parent.name, "paper")
        output = tex_file.with_suffix(".pdf")
        output.write_bytes(b"%PDF-test\n")
        return output

    def test_lpdf_delivers_commit_without_editing_source(self):
        options = app.parser("lpdf").parse_args(["HEAD", "--open", ""])
        before = (self.root / "paper/main.tex").read_bytes()
        with patch.object(app, "compile_tex", side_effect=self.fake_compile), redirect_stdout(io.StringIO()):
            result = app.lpdf(options, self.repo, Path("paper/main.tex"), self.base / "build")
        self.assertEqual(result, self.root / "paper/HEAD-main.pdf")
        self.assertEqual(result.read_bytes(), b"%PDF-test\n")
        self.assertEqual((self.root / "paper/main.tex").read_bytes(), before)

    def test_lpdf_can_build_directory_snapshot(self):
        snapshot = self.base / "snapshot"
        (snapshot / "paper").mkdir(parents=True)
        (snapshot / "paper/main.tex").write_text(DOCUMENT)
        destination = self.base / "result.pdf"
        options = app.parser("lpdf").parse_args([str(snapshot), "--output", str(destination), "--open", ""])
        with patch.object(app, "compile_tex", side_effect=self.fake_compile), redirect_stdout(io.StringIO()):
            result = app.lpdf(options, self.repo, Path("paper/main.tex"), self.base / "build")
        self.assertEqual(result, destination)
        self.assertEqual(result.read_bytes(), b"%PDF-test\n")

    def test_ldiff_builds_beside_new_document_and_keeps_diff(self):
        options = app.parser("ldiff").parse_args(["HEAD", "--keep", "--open", ""])
        options.ldiff_options = ["--flatten"]
        original_run = app.run
        calls = []

        def fake_run(command, **kwargs):
            if command[0] != "latexdiff":
                return original_run(command, **kwargs)
            calls.append((command, kwargs))
            self.assertEqual(Path(command[-2]).read_text(), DOCUMENT)
            self.assertTrue((Path(command[-1]).parent / "chapters/one.tex").is_file())
            return DOCUMENT.replace("Original text", "Changed text")

        with patch.object(app, "run", side_effect=fake_run), patch.object(app, "compile_tex", side_effect=self.fake_compile), redirect_stdout(io.StringIO()):
            result = app.ldiff(options, self.repo, Path("paper/main.tex"), self.base / "build")
        self.assertEqual(result, self.root / "paper/main-changes.pdf")
        kept = self.root / "paper/main-changes.tex"
        self.assertIn("Changed text", kept.read_text())
        self.assertIn("\\backgroundsetup", kept.read_text())
        self.assertEqual(len(calls), 1)
        self.assertIn("--flatten", calls[0][0])

    def test_ldiff_rejects_identical_versions_before_materialising(self):
        options = app.parser("ldiff").parse_args(["HEAD", "HEAD"])
        with patch.object(app, "materialise") as materialise:
            with self.assertRaisesRegex(app.GitLPDFError, "same, nothing to compare"):
                app.ldiff(options, self.repo, Path("paper/main.tex"), self.base / "build")
        materialise.assert_not_called()

    def test_reused_tmp_parent_preserves_prior_builds_and_unrelated_files(self):
        parent = self.base / "build parent"
        parent.mkdir()
        sentinel = parent / "unrelated.txt"
        sentinel.write_text("Keep this file\n")
        builds = []

        def build(options, repo, tex, tmp):
            builds.append(tmp)
            (tmp / "build-result.txt").write_text(f"Build {len(builds)}\n")

        arguments = ["git-lpdf", "--tmp", str(parent), "--open", ""]
        with working_directory(self.root), patch.object(sys, "argv", arguments), patch.object(app, "lpdf", side_effect=build), redirect_stdout(io.StringIO()):
            self.assertEqual(app.main(), 0)
            self.assertEqual(app.main(), 0)
        self.assertEqual(len(builds), 2)
        self.assertNotEqual(builds[0], builds[1])
        for index, directory in enumerate(builds, 1):
            self.assertEqual(directory.parent, parent)
            self.assertEqual((directory / "build-result.txt").read_text(), f"Build {index}\n")
        self.assertEqual(sentinel.read_text(), "Keep this file\n")


class FormattingAndCompilationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="git-ldiff-format-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def test_banner_escapes_commit_text_and_skips_commented_begin(self):
        tex = self.root / "main.tex"
        tex.write_text("% \\begin{document} is a comment\n" + DOCUMENT)
        app.add_banner(tex, r"Fix_1 & 100% {a} $b #c \ d")
        content = tex.read_text()
        self.assertTrue(content.startswith("% \\begin{document} is a comment\n"))
        self.assertIn(r"contents={Fix\_1 \& 100\% \{a\} \$b \#c \textbackslash{} d}", content)
        self.assertEqual(content.count(r"\backgroundsetup"), 1)
        self.assertLess(content.index(r"\backgroundsetup"), content.rindex(r"\begin{document}"))

    def test_banner_requires_document_environment(self):
        tex = self.root / "main.tex"
        tex.write_text("% \\begin{document}\nOnly a fragment\n")
        with self.assertRaisesRegex(app.GitLPDFError, "no .*begin"):
            app.add_banner(tex, "Banner")

    def test_recolour_changes_only_latexdiff_preamble(self):
        source = ("\\definecolor{BLUE}{rgb}{0,0,1} %DIF PREAMBLE\n"
                  "\\providecommand{\\DIFaddtex}[1]{{\\color{blue}#1}} %DIF PREAMBLE\n"
                  "\\color{blue}Ordinary blue text\n")
        result = app.recolour(source, "0.1,0.2,0.3")
        self.assertIn(r"\definecolor{DIFadd}{rgb}{0.1,0.2,0.3}", result)
        self.assertIn(r"{\color{DIFadd}#1}", result)
        self.assertIn(r"\color{blue}Ordinary blue text", result)
        self.assertEqual(app.recolour(source, ""), source)

    def test_texinputs_preserves_entries_without_trailing_separator(self):
        repo = type("Repo", (), {"root": self.root / "repository"})()
        source = self.root / "source"
        with patch.dict(os.environ, {"TEXINPUTS": "/custom/tex"}):
            environment = app.latex_environment(repo, source)
        entries = environment["TEXINPUTS"].split(os.pathsep)
        self.assertIn("/custom/tex", entries)
        self.assertLess(entries.index(str(source)), entries.index("/custom/tex"))
        self.assertTrue(environment["TEXINPUTS"].endswith(os.pathsep))

    def test_latexmk_uses_document_directory_and_engine_options(self):
        tex = self.root / "nested/main.tex"
        tex.parent.mkdir()
        tex.write_text(DOCUMENT)
        repo = type("Repo", (), {"root": self.root})()

        def fake_run(command, **kwargs):
            self.assertEqual(kwargs["cwd"], tex.parent)
            self.assertEqual(command[-1], "main.tex")
            self.assertIn("-pdfxe", command)
            self.assertIn("-shell-escape", command)
            tex.with_suffix(".pdf").write_bytes(b"%PDF-test")
            return subprocess.CompletedProcess(command, 0, b"", b"")

        with patch.object(app.shutil, "which", return_value="latexmk"), patch.object(app, "run", side_effect=fake_run):
            output = app.compile_tex(repo, tex, tex.parent, "xelatex", ["-shell-escape"])
        self.assertEqual(output, tex.with_suffix(".pdf"))

    def test_failed_compile_does_not_accept_stale_pdf(self):
        tex = self.root / "main.tex"
        tex.write_text(DOCUMENT)
        tex.with_suffix(".pdf").write_bytes(b"old PDF")
        repo = type("Repo", (), {"root": self.root})()
        failure = subprocess.CompletedProcess(["latexmk"], 1, b"", b"Build failed")
        with patch.object(app.shutil, "which", return_value="latexmk"), patch.object(app, "run", return_value=failure):
            with self.assertRaisesRegex(app.GitLPDFError, "unable to latex"):
                app.compile_tex(repo, tex, self.root, "pdflatex", [])
        self.assertFalse(tex.with_suffix(".pdf").exists())

    def test_fallback_compilation_accepts_dvi_engine(self):
        tex = self.root / "main.tex"
        tex.write_text(DOCUMENT)
        repo = type("Repo", (), {"root": self.root})()

        def fake_latex(tex_file, engine, options, environment):
            self.assertEqual(engine, "latex")
            tex_file.with_suffix(".dvi").write_bytes(b"DVI test")

        with patch.object(app.shutil, "which", return_value=None), patch.object(app, "run_latex_by_hand", side_effect=fake_latex):
            self.assertEqual(app.compile_tex(repo, tex, self.root, "latex", []), tex.with_suffix(".dvi"))


class InstallationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="git-ldiff-install-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source = self.root / "source/git-ldiff"
        self.source.parent.mkdir()
        self.source.write_bytes((ROOT / "git-ldiff").read_bytes())
        self.source.chmod(0o755)
        self.destination = self.root / "bin"
        self.destination.mkdir()
        source_patch = patch.object(app, "__file__", str(self.source))
        source_patch.start()
        self.addCleanup(source_patch.stop)

    @unittest.skipIf(os.name == "nt", "Unix symlink installation; native Windows launchers have separate tests")
    def test_relative_copy_install_creates_working_lpdf_link(self):
        with working_directory(self.root), redirect_stdout(io.StringIO()):
            app.install("bin", link=False)
        installed = self.destination / "git-ldiff"
        self.assertEqual(installed.read_bytes(), self.source.read_bytes())
        self.assertTrue(os.access(installed, os.X_OK))
        self.assertTrue((self.destination / "git-lpdf").is_file())
        self.assertEqual((self.destination / "git-lpdf").resolve(), installed)

    @unittest.skipIf(os.name == "nt", "Unix symlink installation; native Windows launchers have separate tests")
    def test_link_install_points_both_commands_at_checkout(self):
        with redirect_stdout(io.StringIO()):
            app.install(str(self.destination), link=True)
        for name in ("git-ldiff", "git-lpdf"):
            self.assertTrue((self.destination / name).is_symlink())
            self.assertEqual((self.destination / name).resolve(), self.source)

    @unittest.skipIf(os.name == "nt", "Unix symlink installation; native Windows launchers have separate tests")
    def test_installing_over_running_source_preserves_source(self):
        before = self.source.read_bytes()
        with redirect_stdout(io.StringIO()):
            app.install(str(self.source.parent), link=False)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertTrue(os.access(self.source, os.X_OK))
        self.assertEqual((self.source.parent / "git-lpdf").resolve(), self.source)

    @unittest.skipIf(os.name == "nt", "Unix symlink installation; native Windows launchers have separate tests")
    def test_link_installing_over_running_source_preserves_source(self):
        before = self.source.read_bytes()
        with redirect_stdout(io.StringIO()):
            app.install(str(self.source.parent), link=True)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertFalse(self.source.is_symlink())
        self.assertEqual((self.source.parent / "git-lpdf").resolve(), self.source)

    def test_missing_install_directory_is_a_controlled_error(self):
        with self.assertRaisesRegex(app.GitLPDFError, "not a directory"):
            app.install(str(self.root / "missing"), link=False)


if __name__ == "__main__":
    unittest.main()
