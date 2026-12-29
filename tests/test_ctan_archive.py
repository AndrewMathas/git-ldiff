"""CTAN uploads contain fresh documentation and a portable, complete runtime."""

from contextlib import redirect_stderr, redirect_stdout
import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(os.environ.get('GIT_LDIFF_ROOT', Path(__file__).resolve().parents[1]))
loader = importlib.machinery.SourceFileLoader('_git_ldiff_archive_tests', str(ROOT / 'check_release'))
spec = importlib.util.spec_from_loader(loader.name, loader)
runner = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = runner
loader.exec_module(runner)


class CtanArchiveTests(unittest.TestCase):
    sources = ('LICENSE.txt', 'git-ldiff', 'git-ldiff.ini', 'git-ldiff.cmd',
               'git-ldiff.py', 'git-lpdf.cmd', 'git-lpdf.py')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='git-ldiff-archive-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for name in self.sources:
            shutil.copy2(ROOT / name, self.root / name)
        shutil.copytree(ROOT / 'doc', self.root / 'doc')
        shutil.copy2(ROOT / 'git-ldiff.tex', self.root / 'git-ldiff.tex')
        self.manual_source = (self.root / 'git-ldiff.tex').read_text(encoding='utf-8')
        self.readme = runner._load_program(self.root)['readme_text']()
        self.metadata = runner._metadata(self.root, readme=self.readme)
        self.relative_archive = f"git-ldiff-{self.metadata['version']}.tar.gz"
        self.archive = self.root / self.relative_archive
        self.documentation = {
            'README.md': self.readme.encode('utf-8'),
            'git-ldiff.tex': self.manual_source.encode('utf-8'),
            'git-ldiff.pdf': b'%PDF-fresh manual\n',
        }
        self.existing_documents = {
            'README.md': b'Keep repository README.\n',
            'git-ldiff.tex': self.manual_source.encode('utf-8'),
            'git-ldiff.pdf': b'%PDF-old manual\n',
        }
        for name, content in self.existing_documents.items():
            (self.root / name).write_bytes(content)

    def build(self):
        with patch.object(runner, '_compile_manual',
                          return_value=self.documentation['git-ldiff.pdf']) as build:
            result = runner.build_ctan_archive(self.root)
        build.assert_called_once_with(self.manual_source)
        return result

    def assert_documents_unchanged(self):
        self.assertEqual({name: (self.root / name).read_bytes()
                          for name in self.existing_documents}, self.existing_documents)

    def seed_previous_archive(self):
        self.archive.parent.mkdir(parents=True, exist_ok=True)
        self.archive.write_bytes(b'Previous complete upload.\n')

    @staticmethod
    def passing_checks():
        return [runner.CheckResult('metadata', 'success', 'Fixture metadata is current')]

    @staticmethod
    def fixture_group(action=None):
        return [('Archive gate fixture', unittest.TestSuite([
            unittest.FunctionTestCase(action or (lambda: None))]))]

    def test_upload_contains_only_complete_runtime_and_fresh_documentation(self):
        for name in ('.git/private-config', 'tests/internal.py', 'git-ldiff.aux',
                     'git-ldiff.log', 'build/unexpected.txt'):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('Do not ship this file.\n', encoding='utf-8')
        originals = {name: (self.root / name).read_bytes() for name in self.sources}
        self.assertEqual(self.build(), [self.relative_archive])
        with tarfile.open(self.archive, 'r:gz') as archive:
            members = archive.getmembers()
            self.assertTrue(all(member.isfile() or member.isdir() for member in members))
            files = {member.name: member for member in members if member.isfile()}
            expected = {f'git-ldiff/{name}' for name in (*self.sources, *self.documentation)}
            self.assertEqual(set(files), expected)
            for name, original in originals.items():
                self.assertEqual(archive.extractfile(files['git-ldiff/' + name]).read(), original)
            readme = archive.extractfile(files['git-ldiff/README.md']).read().decode('utf-8')
            self.assertNotIn('## Development', readme)
            self.assertIn('Version ' + self.metadata['version'], readme)
            for heading in ('## Installation', '## Authors', '## Licence'):
                self.assertIn(heading, readme)
            for name in ('git-ldiff.tex', 'git-ldiff.pdf'):
                self.assertEqual(archive.extractfile(files['git-ldiff/' + name]).read(),
                                 self.documentation[name])
            for name in ('git-ldiff', 'git-ldiff.py', 'git-lpdf.py'):
                self.assertEqual(files['git-ldiff/' + name].mode, 0o755)
            self.assertEqual(files['git-ldiff/README.md'].mode, 0o644)
        self.assert_documents_unchanged()

    def test_archive_compiles_checked_source_without_regenerating_it_with_pandoc(self):
        with patch.object(runner, '_manual_source',
                          side_effect=AssertionError('CTAN must compile the checked source')):
            self.build()
        with tarfile.open(self.archive, 'r:gz') as archive:
            self.assertEqual(archive.extractfile('git-ldiff/git-ldiff.tex').read(),
                             self.manual_source.encode('utf-8'))
            self.assertEqual(archive.extractfile('git-ldiff/git-ldiff.pdf').read(),
                             self.documentation['git-ldiff.pdf'])

    def test_missing_or_malformed_pdf_cannot_replace_previous_upload(self):
        self.seed_previous_archive()
        for content in (b'', b'Not a PDF document.\n'):
            with self.subTest(pdf=content), \
                    patch.object(runner, '_compile_manual', return_value=content):
                with self.assertRaisesRegex(RuntimeError, r'[Pp][Dd][Ff]'):
                    runner.build_ctan_archive(self.root)
            self.assertEqual(self.archive.read_bytes(), b'Previous complete upload.\n')
            self.assert_documents_unchanged()

    def test_force_cannot_package_a_manual_from_the_wrong_version(self):
        self.seed_previous_archive()
        metadata = self.root / 'git-ldiff.ini'
        metadata.write_text(re.sub(r'^version\s*=.*$', 'version = 9.8.7',
                                   metadata.read_text(encoding='utf-8'), flags=re.MULTILINE),
                            encoding='utf-8')
        output = io.StringIO()
        with patch.object(runner, 'run_checks', return_value=[
                runner.CheckResult('manual', 'failure', 'Manual version mismatch')]), \
                patch.object(runner, 'test_groups', return_value=self.fixture_group()), \
                patch.object(runner, '_compile_manual') as compile_manual, \
                redirect_stdout(output):
            result = runner.main(['--ctan', '--force', '--no-bootstrap'], root=self.root)
        self.assertEqual(result, 1)
        compile_manual.assert_not_called()
        self.assertEqual(self.archive.read_bytes(), b'Previous complete upload.\n')
        self.assertIn('--manual', output.getvalue())

    def test_extracted_python_entry_points_work_without_the_checkout(self):
        self.build()
        destination = self.root / 'unpacked upload'
        with tarfile.open(self.archive, 'r:gz') as archive:
            for member in archive.getmembers():
                if not member.isfile():
                    continue
                path = destination / member.name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.extractfile(member).read())
        package = destination / 'git-ldiff'
        for name, usage in (('git-ldiff', 'usage: git ldiff'),
                            ('git-ldiff.py', 'usage: git ldiff'),
                            ('git-lpdf.py', 'usage: git lpdf')):
            with self.subTest(entry_point=name):
                result = subprocess.run([sys.executable, '-B', str(package / name), '--help'],
                                        cwd=destination, capture_output=True, text=True,
                                        encoding='utf-8', errors='replace', timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
                self.assertIn(usage, result.stdout)

    def test_missing_required_source_preserves_previous_upload(self):
        self.seed_previous_archive()
        (self.root / 'git-lpdf.cmd').unlink()
        with patch.object(runner, '_compile_manual', return_value=self.documentation['git-ldiff.pdf']):
            with self.assertRaises((OSError, RuntimeError, ValueError)):
                runner.build_ctan_archive(self.root)
        self.assertEqual(self.archive.read_bytes(), b'Previous complete upload.\n')
        self.assert_documents_unchanged()

    def test_nonregular_source_is_rejected_without_replacing_previous_upload(self):
        self.seed_previous_archive()
        path = self.root / 'git-lpdf.py'
        path.unlink()
        path.mkdir()
        with patch.object(runner, '_compile_manual', return_value=self.documentation['git-ldiff.pdf']):
            with self.assertRaises((OSError, RuntimeError, ValueError)):
                runner.build_ctan_archive(self.root)
        self.assertEqual(self.archive.read_bytes(), b'Previous complete upload.\n')

    def test_symlinked_source_is_rejected_without_following_its_target(self):
        self.seed_previous_archive()
        path = self.root / 'git-lpdf.py'
        path.unlink()
        target = self.root / 'private.py'
        target.write_bytes(b'Private file outside the upload manifest.\n')
        try:
            path.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest('Creating symlinks is unavailable on this platform')
        with patch.object(runner, '_compile_manual', return_value=self.documentation['git-ldiff.pdf']):
            with self.assertRaises((OSError, RuntimeError, ValueError)):
                runner.build_ctan_archive(self.root)
        self.assertEqual(self.archive.read_bytes(), b'Previous complete upload.\n')

    def test_failed_manual_build_preserves_previous_upload_and_repository_documents(self):
        self.seed_previous_archive()
        before = set(self.root.iterdir())
        with patch.object(runner, '_compile_manual',
                          side_effect=RuntimeError('Manual compiler failed')):
            with self.assertRaisesRegex(RuntimeError, 'Manual compiler failed'):
                runner.build_ctan_archive(self.root)
        self.assertEqual(self.archive.read_bytes(), b'Previous complete upload.\n')
        self.assertEqual(set(self.root.iterdir()), before)
        self.assert_documents_unchanged()

    def test_failed_archive_replacement_preserves_previous_upload_and_cleans_temporary_file(self):
        self.seed_previous_archive()
        before = set(self.root.iterdir())
        with patch.object(runner, '_compile_manual', return_value=self.documentation['git-ldiff.pdf']), \
                patch.object(runner.os, 'replace', side_effect=OSError('Cannot replace upload')):
            with self.assertRaisesRegex(OSError, 'Cannot replace upload'):
                runner.build_ctan_archive(self.root)
        self.assertEqual(self.archive.read_bytes(), b'Previous complete upload.\n')
        self.assertEqual(set(self.root.iterdir()), before)
        self.assert_documents_unchanged()

    def test_packaging_is_reproducible_despite_checkout_timestamps_and_modes(self):
        self.build()
        original = self.archive.read_bytes()
        for number, name in enumerate(self.sources):
            path = self.root / name
            os.utime(path, (100000 + number, 200000 + number))
            path.chmod(0o644)
        self.build()
        self.assertEqual(self.archive.read_bytes(), original)
        with tarfile.open(self.archive, 'r:gz') as archive:
            for member in archive.getmembers():
                self.assertEqual((member.uid, member.gid, member.uname, member.gname),
                                 (0, 0, '', ''))
                self.assertEqual(member.mtime, 0)

    def test_archive_filename_comes_from_current_release_metadata(self):
        metadata = self.root / 'git-ldiff.ini'
        metadata.write_text(re.sub(r'^version\s*=.*$', 'version = 9.8.7',
                                   metadata.read_text(encoding='utf-8'), flags=re.MULTILINE),
                            encoding='utf-8')
        current = runner._metadata(self.root, readme=self.readme)
        source = runner._render_manual_template(self.root, current, 'Release documentation.\n')
        (self.root / 'git-ldiff.tex').write_text(source, encoding='utf-8')
        with patch.object(runner, '_compile_manual', return_value=self.documentation['git-ldiff.pdf']):
            result = runner.build_ctan_archive(self.root)
        self.assertEqual(result, ['git-ldiff-9.8.7.tar.gz'])
        self.assertTrue((self.root / result[0]).is_file())

    def test_cli_builds_archive_with_both_option_names(self):
        for option in ('--ctan', '--ctan-archive'):
            output = io.StringIO()
            events = []

            def checks(root):
                self.assertEqual(root, self.root)
                events.append('checks')
                return self.passing_checks()

            def compile_manual(source):
                self.assertEqual(source, self.manual_source)
                self.assertEqual(events, ['checks', 'tests'])
                events.append('build')
                return self.documentation['git-ldiff.pdf']

            with self.subTest(option=option), \
                    patch.object(runner, '_compile_manual', side_effect=compile_manual), \
                    patch.object(runner, 'run_checks', side_effect=checks), \
                    patch.object(runner, 'test_groups', return_value=self.fixture_group(
                        lambda: events.append('tests'))), \
                    redirect_stdout(output):
                result = runner.main([option, '--no-bootstrap'], root=self.root)
            self.assertEqual(result, 0)
            self.assertEqual(events, ['checks', 'tests', 'build'])
            self.assertTrue(self.archive.is_file())
            self.assertIn(self.relative_archive, output.getvalue())

    def test_cli_reports_failed_build_without_a_traceback(self):
        output = io.StringIO()
        with patch.object(runner, 'run_checks', return_value=self.passing_checks()), \
                patch.object(runner, 'test_groups', return_value=self.fixture_group()), \
                patch.object(runner, '_compile_manual', side_effect=RuntimeError('Manual compiler failed')), \
                redirect_stdout(output):
            result = runner.main(['--ctan', '--no-bootstrap'], root=self.root)
        self.assertEqual(result, 1)
        self.assertIn('Manual compiler failed', output.getvalue())
        self.assertNotIn('Traceback', output.getvalue())
        self.assertFalse(self.archive.exists())

    def test_failed_test_blocks_archive_creation(self):
        output = io.StringIO()

        def fail():
            raise AssertionError('Fixture regression failed')

        with patch.object(runner, 'run_checks', return_value=self.passing_checks()), \
                patch.object(runner, 'test_groups', return_value=self.fixture_group(fail)), \
                patch.object(runner, 'build_ctan_archive') as build, redirect_stdout(output):
            result = runner.main(['--ctan', '--no-bootstrap'], root=self.root)
        self.assertEqual(result, 1)
        build.assert_not_called()
        self.assertFalse(self.archive.exists())
        self.assertIn('Fixture regression failed', output.getvalue())
        self.assertIn('Fixture regression failed',
                      (self.root / '.test-results/last-run.log').read_text())

    def test_failed_check_blocks_archive_replacement_and_still_runs_tests(self):
        self.seed_previous_archive()
        tests_run = []
        checks = [runner.CheckResult('metadata', 'failure', 'Fixture metadata failed')]
        with patch.object(runner, 'run_checks', return_value=checks), \
                patch.object(runner, 'test_groups', return_value=self.fixture_group(
                    lambda: tests_run.append('ran'))), \
                patch.object(runner, 'build_ctan_archive') as build, redirect_stdout(io.StringIO()):
            result = runner.main(['--ctan', '--no-bootstrap'], root=self.root)
        self.assertEqual(result, 1)
        self.assertEqual(tests_run, ['ran'])
        build.assert_not_called()
        self.assertEqual(self.archive.read_bytes(), b'Previous complete upload.\n')
        self.assert_documents_unchanged()

    def test_failed_test_discovery_blocks_archive_creation(self):
        output = io.StringIO()
        with patch.object(runner, 'run_checks', return_value=self.passing_checks()), \
                patch.object(runner, 'test_groups', side_effect=ValueError('Fixture discovery failed')), \
                patch.object(runner, 'build_ctan_archive') as build, redirect_stdout(output):
            result = runner.main(['--ctan', '--no-bootstrap'], root=self.root)
        self.assertEqual(result, 1)
        build.assert_not_called()
        self.assertFalse(self.archive.exists())
        self.assertIn('Fixture discovery failed', output.getvalue())

    def test_absence_of_tests_blocks_archive_creation(self):
        with patch.object(runner, 'run_checks', return_value=self.passing_checks()), \
                patch.object(runner, 'test_groups', return_value=[]), \
                patch.object(runner, 'build_ctan_archive') as build, redirect_stdout(io.StringIO()):
            result = runner.main(['--ctan', '--no-bootstrap'], root=self.root)
        self.assertEqual(result, 1)
        build.assert_not_called()
        self.assertFalse(self.archive.exists())

    def test_both_force_options_build_despite_failed_checks_and_tests(self):
        for force in ('-f', '--force'):
            output = io.StringIO()
            tests_run = []

            def fail():
                tests_run.append('ran')
                raise AssertionError('Forced fixture regression failed')

            checks = [runner.CheckResult('metadata', 'failure', 'Forced fixture check failed')]
            with self.subTest(force=force), \
                    patch.object(runner, 'run_checks', return_value=checks), \
                    patch.object(runner, 'test_groups', return_value=self.fixture_group(fail)), \
                    patch.object(runner, '_compile_manual',
                                 return_value=self.documentation['git-ldiff.pdf']), \
                    redirect_stdout(output):
                result = runner.main(['--ctan', force, '--no-bootstrap'], root=self.root)
            self.assertEqual(result, 0)
            self.assertEqual(tests_run, ['ran'])
            self.assertTrue(self.archive.is_file())
            with tarfile.open(self.archive, 'r:gz') as package:
                self.assertIsNotNone(package.getmember('git-ldiff/README.md'))
            self.assertIn('Forced fixture check failed', output.getvalue())
            self.assertIn('Forced fixture regression failed', output.getvalue())
            self.assertRegex(output.getvalue().lower(), r'forc')

    def test_force_does_not_hide_archive_build_failures(self):
        self.seed_previous_archive()
        output = io.StringIO()
        with patch.object(runner, 'run_checks', return_value=[
                runner.CheckResult('metadata', 'failure', 'Fixture check failed')]), \
                patch.object(runner, 'test_groups', return_value=self.fixture_group()), \
                patch.object(runner, '_compile_manual', side_effect=RuntimeError('Manual compiler failed')), \
                redirect_stdout(output):
            result = runner.main(['--ctan', '--force', '--no-bootstrap'], root=self.root)
        self.assertEqual(result, 1)
        self.assertEqual(self.archive.read_bytes(), b'Previous complete upload.\n')
        self.assertIn('Manual compiler failed', output.getvalue())
        self.assertNotIn('Traceback', output.getvalue())

    def test_force_is_rejected_without_archive_mode(self):
        for arguments in (['-f'], ['--force'], ['--docs', '--force'], ['--tests-only', '-f']):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as error:
                runner.main([*arguments, '--no-bootstrap'], root=self.root)
            self.assertEqual(error.exception.code, 2)

    def test_archive_option_cannot_be_combined_with_another_build_mode(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            runner.main(['--ctan', '--manual', '--no-bootstrap'], root=self.root)
        self.assertEqual(error.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
