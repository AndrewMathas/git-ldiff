"""Windows command launchers and portable dispatch behavior."""

from contextlib import redirect_stdout
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(os.environ.get("GIT_LDIFF_ROOT", Path(__file__).resolve().parents[1]))
loader = importlib.machinery.SourceFileLoader("_git_ldiff_windows_tests", str(ROOT / "git-ldiff"))
spec = importlib.util.spec_from_loader(loader.name, loader)
app = importlib.util.module_from_spec(spec)
loader.exec_module(app)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="git-ldiff-launcher-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.source = self.base / "checkout with spaces unicódigo 日本語" / "git-ldiff"
        self.source.parent.mkdir()
        self.source.write_bytes((ROOT / "git-ldiff").read_bytes())
        self.destination = self.base / "commands with spaces & ! %"
        self.destination.mkdir()

    def install(self, link=False, source=None):
        with patch.object(app.sys, "platform", "win32"), \
                patch.object(app, "__file__", str(source or self.source)), \
                patch.object(Path, "symlink_to", side_effect=AssertionError("Unexpected symlink")), \
                redirect_stdout(io.StringIO()):
            app.install(str(self.destination), link=link)

    def test_hidden_mode_selects_lpdf_help_and_diagnostic_name(self):
        output = io.StringIO()
        with patch.object(sys, "argv", ["git-ldiff.py", "--mode=lpdf", "--help"]), redirect_stdout(output):
            self.assertEqual(app.prog_name(), "lpdf")
            with self.assertRaises(SystemExit) as result:
                app.main()
        self.assertEqual(result.exception.code, 0)
        self.assertIn("usage: git lpdf", output.getvalue())
        self.assertIn("COMMIT", output.getvalue())
        self.assertNotIn("--old-main", output.getvalue())

    def test_python_entry_points_select_both_modes_from_an_independent_directory(self):
        for mode in ("ldiff", "lpdf"):
            with self.subTest(mode=mode):
                result = subprocess.run([sys.executable, str(ROOT / f"git-{mode}.py"), "--help"],
                                        cwd=self.base, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"usage: git {mode}", result.stdout)

    def test_copy_install_creates_native_and_git_launchers_without_symlinks(self):
        self.install()
        runtime = self.destination / "git-ldiff.py"
        self.assertEqual(runtime.read_bytes(), self.source.read_bytes())
        for mode in ("ldiff", "lpdf"):
            native = (self.destination / f"git-{mode}.cmd").read_bytes()
            self.assertIn(b"DisableDelayedExpansion\r\n", native)
            self.assertIn(f'python "%~dp0git-ldiff.py" --mode={mode} %*'.encode(), native)
            self.assertIn(b"exit /b %errorlevel%", native)
            shell = (self.destination / f"git-{mode}").read_bytes()
            self.assertTrue(shell.startswith(b"#!/bin/sh\n"))
            self.assertNotIn(b"\r", shell)
            self.assertIn(b'"$@"', shell)

    @unittest.skipIf(os.name == "nt", "Regression for existing Unix symlink launchers")
    def test_existing_launcher_symlinks_are_replaced_without_touching_their_target(self):
        before = self.source.read_bytes()
        (self.destination / "git-lpdf").symlink_to(self.source)
        (self.destination / "git-ldiff.cmd").symlink_to(self.source)
        self.install()
        self.assertEqual(self.source.read_bytes(), before)
        self.assertFalse((self.destination / "git-lpdf").is_symlink())
        self.assertFalse((self.destination / "git-ldiff.cmd").is_symlink())

    def test_link_install_creates_launchers_pointing_to_checkout(self):
        self.install(link=True)
        runtime = self.destination / "git-ldiff.py"
        self.assertTrue(runtime.is_file())
        self.assertFalse(runtime.is_symlink())
        self.assertIn(ascii(str(self.source)), runtime.read_text(encoding="ascii"))
        self.assertEqual(self.source.read_bytes(), (ROOT / "git-ldiff").read_bytes())
        native = (self.destination / "git-lpdf.cmd").read_text()
        self.assertIn("%~dp0git-ldiff.py", native)
        self.assertNotIn(str(self.source), native)
        self.assertIn("--mode=lpdf", native)

    def test_link_bootstrap_executes_unicode_checkout_with_forwarded_mode(self):
        self.install(link=True)
        result = subprocess.run([sys.executable, str(self.destination / "git-ldiff.py"),
                                 "--mode=lpdf", "--help"],
                                cwd=self.base, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: git lpdf", result.stdout)

    def test_link_reinstall_from_local_runtime_avoids_a_self_reference(self):
        self.install()
        runtime = self.destination / "git-ldiff.py"
        before = runtime.read_bytes()
        self.install(link=True, source=runtime)
        self.assertEqual(runtime.read_bytes(), before)

    def test_reinstall_from_installed_runtime_preserves_running_source(self):
        self.install()
        runtime = self.destination / "git-ldiff.py"
        before = runtime.read_bytes()
        self.install(source=runtime)
        self.assertEqual(runtime.read_bytes(), before)

    def test_install_into_source_directory_is_rejected_before_modifying_source(self):
        before = self.source.read_bytes()
        with patch.object(app.sys, "platform", "win32"), patch.object(app, "__file__", str(self.source)):
            with self.assertRaisesRegex(app.GitLPDFError, "outside the source checkout"):
                app.install(str(self.source.parent), link=False)
        self.assertEqual(self.source.read_bytes(), before)

    def test_windows_default_viewer_uses_shell_association(self):
        pdf = self.base / "a document.pdf"
        with patch.object(app.sys, "platform", "win32"), \
                patch.object(app.os, "startfile", create=True) as startfile, patch.object(app, "run") as run:
            app.open_output("start", pdf)
        startfile.assert_called_once_with(str(pdf))
        run.assert_not_called()

    def test_windows_custom_viewer_remains_an_argument_list(self):
        pdf = self.base / "a document.pdf"
        with patch.object(app.sys, "platform", "win32"), patch.object(app, "run") as run:
            app.open_output("viewer.exe", pdf)
        run.assert_called_once_with(["viewer.exe", pdf], check=False, capture=True)

    def test_windows_custom_engine_uses_windows_command_quoting(self):
        source = self.base / "main.tex"
        source.write_text("A document")
        engine = r"C:\Program Files\TeX\custom.exe"
        commands = []
        def execute(command, **kwargs):
            commands.append(command)
            source.with_suffix(".pdf").write_bytes(b"%PDF-test")
            return subprocess.CompletedProcess(command, 0, b"", b"")
        with patch.object(app.sys, "platform", "win32"), \
                patch.object(app.shutil, "which", return_value="latexmk"), patch.object(app, "run", side_effect=execute):
            app.compile_tex(SimpleNamespace(root=self.base), source, self.base, engine, [])
        self.assertIn(f'-pdflatex={subprocess.list2cmdline([engine])} %O %S', commands[0])

    @unittest.skipIf(os.name == "nt", "Portable shell check; native Windows dispatch tested separately")
    def test_git_shell_launchers_forward_mode_and_exit_status(self):
        self.install()
        python = self.base / "python shim" / "python"
        python.parent.mkdir()
        python.write_text("#!/bin/sh\nexec " + shlex.quote(sys.executable) + ' "$@"\n')
        python.chmod(0o755)
        environment = dict(os.environ, PATH=str(python.parent) + os.pathsep + os.environ["PATH"])
        wrapper = self.destination / "git-lpdf"
        result = subprocess.run(["sh", str(wrapper), "--help"], env=environment, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: git lpdf", result.stdout)
        error = subprocess.run(["sh", str(wrapper), "--unknown-option"], env=environment, capture_output=True, text=True, timeout=30)
        self.assertEqual(error.returncode, 2)


@unittest.skipUnless(os.name == "nt", "Native Windows launcher integration")
class NativeWindowsLauncherTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="git-ldiff-native-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.source = self.base / "checkout with spaces unicódigo 日本語" / "git-ldiff"
        self.source.parent.mkdir()
        self.source.write_bytes((ROOT / "git-ldiff").read_bytes())
        self.bin = self.base / "commands with spaces & !"
        self.bin.mkdir()
        self.environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.environment.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                                GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                                PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        self.environment["PATH"] = os.pathsep.join((str(self.bin), str(Path(sys.executable).parent), self.environment["PATH"]))
        result = self.run_process([sys.executable, str(self.source), "--install", self.bin.name])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def run_process(self, arguments):
        return subprocess.run(arguments, cwd=self.base, env=self.environment,
                              capture_output=True, text=True, timeout=30)

    def run_cmd(self, launcher, *arguments):
        # /s strips this explicit outside quote pair; quote each argument to
        # keep cmd metacharacters inside their original argument.
        command = " ".join('"' + str(value) + '"' for value in (launcher, *arguments))
        comspec = os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe")
        return self.run_process(f'"{comspec}" /d /s /c "{command}"')

    def probe(self):
        runtime = self.bin / "git-ldiff.py"
        runtime.write_text("import json, sys\nprint(json.dumps(sys.argv))\nraise SystemExit(37)\n")

    def test_direct_cmd_help_selects_both_modes(self):
        for mode in ("ldiff", "lpdf"):
            with self.subTest(mode=mode):
                result = self.run_cmd(self.bin / f"git-{mode}.cmd", "--help")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f"usage: git {mode}", result.stdout)

    def test_source_cmd_launcher_selects_lpdf(self):
        result = self.run_cmd(ROOT / "git-lpdf.cmd", "--help")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("usage: git lpdf", result.stdout)

    def test_git_dispatch_selects_both_installed_modes(self):
        for mode in ("ldiff", "lpdf"):
            with self.subTest(mode=mode):
                result = self.run_process(["git", mode, "-h"])
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f"usage: git {mode}", result.stdout)

    def test_cmd_forwards_arguments_and_nonzero_exit_status(self):
        self.probe()
        arguments = ("argument with spaces", "A&B", "literal!mark")
        result = self.run_cmd(self.bin / "git-lpdf.cmd", *arguments)
        self.assertEqual(result.returncode, 37, result.stdout + result.stderr)
        received = json.loads(result.stdout)
        self.assertEqual(Path(received[0]), self.bin / "git-ldiff.py")
        self.assertEqual(received[1:], ["--mode=lpdf", *arguments])

    def test_git_dispatch_forwards_arguments_and_nonzero_exit_status(self):
        self.probe()
        arguments = ("argument with spaces", "A&B", "literal!mark")
        result = self.run_process(["git", "lpdf", *arguments])
        self.assertEqual(result.returncode, 37, result.stdout + result.stderr)
        received = json.loads(result.stdout)
        self.assertEqual(Path(received[0]), self.bin / "git-ldiff.py")
        self.assertEqual(received[1:], ["--mode=lpdf", *arguments])

    def test_link_install_handles_unicode_checkout_without_symlink_privileges(self):
        result = self.run_process([sys.executable, str(self.source), "--linkinstall", str(self.bin)])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        runtime = self.bin / "git-ldiff.py"
        self.assertIn(ascii(str(self.source)), runtime.read_text(encoding="ascii"))
        result = self.run_cmd(self.bin / "git-lpdf.cmd", "--help")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("usage: git lpdf", result.stdout)
        for command in (["git", "lpdf", "-h"], ["git", "ldiff", "-h"]):
            result = self.run_process(command)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
