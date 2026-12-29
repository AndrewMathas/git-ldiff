"""Opt-in real TeX builds: GIT_LDIFF_TEX_TESTS=1 python -m unittest discover -s tests."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(os.environ.get("GIT_LDIFF_ROOT", Path(__file__).resolve().parents[1]))
TOOLS = ("git", "latexmk", "latexdiff", "pdflatex", "bibtex")
MISSING_TOOLS = [tool for tool in TOOLS if shutil.which(tool) is None]
ENABLED = os.environ.get("GIT_LDIFF_TEX_TESTS") == "1"
DEEP = Path("projects/algebra/volume/chapter/paper")
MAIN = DEEP / "main.tex"
STYLE = Path("shared/styles/versionmarker.sty")
BIBLIOGRAPHY = Path("shared/bib/references.bib")
DOCUMENT = r"""\documentclass{article}
\usepackage{amsmath,hyperref}
\usepackage{versionmarker}
\begin{document}
\typeout{SELECTED-MAIN:DEEP}
\input{sections/intro}
A reference to~\cite{sample}. Inline mathematics $x^2+1$.
\bibliographystyle{plain}
\bibliography{references}
\end{document}
"""
SIBLING = r"""\documentclass{article}
\begin{document}
\typeout{SIBLING-DOCUMENT}
This independent document must not be selected.
\end{document}
"""


@unittest.skipUnless(ENABLED, "Set GIT_LDIFF_TEX_TESTS=1 to run real TeX integration builds")
class TeXIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if MISSING_TOOLS:
            raise RuntimeError("Missing requested TeX integration tools: " + ", ".join(MISSING_TOOLS))

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="git-ldiff-tex-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "repository with spaces"
        self.root.mkdir()
        self.home = self.base / "isolated-home"
        self.home.mkdir()
        self.environment = {
            key: value for key, value in os.environ.items()
            if not key.startswith("GIT_") and key not in (
                "PYTHONPATH", "PYTHONHOME", "TEXINPUTS", "BIBINPUTS", "BSTINPUTS",
                "TEXMFHOME", "TEXMFCONFIG", "TEXMFVAR")
        }
        self.environment.update(
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
            GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
            HOME=str(self.home), PYTHONDONTWRITEBYTECODE="1", NO_COLOR="1")
        self.git("init", "-q", "--template=")
        self.git("config", "user.name", "TeX Test Author")
        self.git("config", "user.email", "tex-tests@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", str(self.base / "no-hooks"))
        self.write(MAIN, DOCUMENT)
        self.write(DEEP / "sections/commented.tex", "% \\documentclass{article}\n")
        self.write(DEEP / "sections/deeper/fragment.tex", "A deeply nested fragment.\n")
        self.write("other/independent.tex", SIBLING)
        self.write(BIBLIOGRAPHY,
                   "@book{sample, author={Example Author}, title={Nested References}, year={2020}}\n")
        self.set_version("OLD")
        self.git("add", ".")
        self.git("commit", "-qm", "Original nested document")
        self.old = self.git("rev-parse", "HEAD").strip()
        self.set_version("NEW")
        self.git("commit", "-qam", "Updated nested inputs and shared style")
        self.new = self.git("rev-parse", "HEAD").strip()
        self.set_version("WORKTREE")
        self.bin = self.base / "bin"
        self.bin.mkdir()
        for mode in ("ldiff", "lpdf"):
            (self.bin / f"git-{mode}").symlink_to(ROOT / "git-ldiff")
        self.build_parent = self.base / "builds"
        self.output = self.base / "result.pdf"

    def write(self, relative, text):
        destination = self.root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
        return destination

    def set_version(self, version):
        self.write(STYLE, "\\ProvidesPackage{versionmarker}\n"
                   f"\\typeout{{SOURCESTYLE:{version}}}\n")
        self.write(DEEP / "sections/intro.tex",
                   f"\\typeout{{SOURCESECTION:{version}}}\n"
                   f"The {version.lower()} version of the nested introduction.\n")

    def git(self, *arguments):
        result = subprocess.run(["git", "-C", str(self.root), *arguments],
                                env=self.environment, capture_output=True,
                                text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        return result.stdout

    def snapshot(self, revision):
        destination = self.base / "external snapshot"
        destination.mkdir()
        names = self.git("ls-tree", "-r", "--name-only", revision).splitlines()
        for name in names:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            result = subprocess.run(["git", "-C", str(self.root), "show", f"{revision}:{name}"],
                                    env=self.environment, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
            target.write_bytes(result.stdout)
        return destination

    def build(self, mode, revisions, style, section=None, main=MAIN, extra=()):
        command = [sys.executable, str(self.bin / f"git-{mode}"), *revisions,
                   "--strict", "--open", "", "--tmp", str(self.build_parent),
                   "--output", str(self.output), *extra]
        result = subprocess.run(command, cwd=self.root / DEEP, env=self.environment,
                                capture_output=True, text=True, timeout=120)
        logs = list(self.build_parent.rglob("*.log")) if self.build_parent.exists() else []
        diagnostic = result.stdout + result.stderr
        for log in logs:
            diagnostic += f"\n--- {log.name} ---\n" + log.read_text(errors="replace")[-5000:]
        self.assertEqual(result.returncode, 0, diagnostic)
        self.assertTrue(self.output.read_bytes().startswith(b"%PDF-"), diagnostic)
        children = list(self.build_parent.iterdir())
        self.assertEqual(len(children), 1, diagnostic)
        stem = main.stem + ("-changes" if mode == "ldiff" else "")
        suffix = (main.parent / (stem + ".log")).as_posix()
        matches = [path for path in children[0].rglob(stem + ".log")
                   if path.as_posix().endswith("/" + suffix)]
        self.assertEqual(len(matches), 1, diagnostic)
        log_path = matches[0]
        log = log_path.read_text(errors="replace")
        self.assertIn("SELECTED-MAIN:DEEP", log, diagnostic)
        self.assertNotIn("SIBLING-DOCUMENT", log, diagnostic)
        self.assertIn("SOURCESTYLE:" + style, log, diagnostic)
        for other in {"OLD", "NEW", "WORKTREE"} - {style}:
            self.assertNotIn("SOURCESTYLE:" + other, log, diagnostic)
        if section is not None:
            self.assertIn("SOURCESECTION:" + section, log, diagnostic)
        bibliography = log_path.with_suffix(".bbl")
        self.assertTrue(bibliography.is_file(), diagnostic)
        self.assertIn(r"\bibitem{sample}", bibliography.read_text(), diagnostic)
        self.assertNotIn("There were undefined references", log, diagnostic)
        return log

    def test_historical_nested_document_uses_committed_inputs(self):
        self.build("lpdf", [self.old], "OLD", section="OLD")

    def test_working_nested_document_uses_working_inputs(self):
        self.build("lpdf", [], "WORKTREE", section="WORKTREE")

    def test_directory_snapshot_discovers_main_absent_from_current_index(self):
        snapshot = self.snapshot(self.old)
        directory_main = DEEP / "directory-only.tex"
        (snapshot / MAIN).rename(snapshot / directory_main)
        self.build("lpdf", [str(snapshot)], "OLD", section="OLD", main=directory_main)

    def test_commit_diff_uses_new_snapshot_inputs(self):
        self.build("ldiff", [self.old, self.new], "NEW", section="NEW")

    def test_working_diff_uses_working_snapshot_inputs(self):
        self.build("ldiff", ["HEAD"], "WORKTREE", section="WORKTREE")

    def test_historical_main_is_discovered_after_live_rename(self):
        self.git("mv", str(MAIN), str(DEEP / "renamed.tex"))
        self.git("commit", "-qm", "Rename the main file")
        self.build("lpdf", [self.old], "OLD", section="OLD")

    def test_diff_flattens_shared_root_input_from_each_snapshot(self):
        self.write(MAIN, DOCUMENT.replace(r"\input{sections/intro}", r"\input{shared-body}"))
        shared = Path("shared/shared-body.tex")
        self.set_version("OLD")
        self.write(shared, "OldSharedSnapshotText proves the first claim.\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Original document with a shared root input")
        old = self.git("rev-parse", "HEAD").strip()
        self.set_version("NEW")
        self.write(shared, "NewSharedSnapshotText proves the revised claim.\n")
        self.git("commit", "-qam", "Revise the shared root input")
        new = self.git("rev-parse", "HEAD").strip()
        self.set_version("WORKTREE")
        self.write(shared, "LiveSharedSnapshotText must not enter the diff.\n")

        self.build("ldiff", [old, new], "NEW", extra=("--keep", "--main", "main.tex"))
        kept = self.root / DEEP / "main-changes.tex"
        self.assertTrue(kept.is_file())
        content = kept.read_text()
        self.assertIn("OldSharedSnapshotText", content)
        self.assertIn("NewSharedSnapshotText", content)
        self.assertNotIn("LiveSharedSnapshotText", content)
        self.assertRegex(content, r"\\DIFdel\{[^}]*OldSharedSnapshotText")
        self.assertRegex(content, r"\\DIFadd\{[^}]*NewSharedSnapshotText")
        self.assertNotRegex(content, r"\\input\s*(?:\{[^}]*shared-body(?:\.tex)?\}|[^{}\s]*shared-body(?:\.tex)?)")



if __name__ == "__main__":
    unittest.main()
