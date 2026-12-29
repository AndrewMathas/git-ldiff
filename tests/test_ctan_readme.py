"""CTAN documentation omits development instructions without losing examples."""

import importlib.machinery
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(os.environ.get('GIT_LDIFF_ROOT', Path(__file__).resolve().parents[1]))
loader = importlib.machinery.SourceFileLoader('_git_ldiff_ctan_tests', str(ROOT / 'check_release'))
spec = importlib.util.spec_from_loader(loader.name, loader)
runner = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = runner
loader.exec_module(runner)


class CtanReadmeTests(unittest.TestCase):
    def test_development_and_nested_headings_are_omitted(self):
        readme = ('# git-ldiff\n\n## Installation\nInstall instructions.\n\n'
                  '## Development\nDeveloper commands.\n### Testing\nTest instructions.\n\n'
                  '## Feature requests and bug reports\nReport here.\n\n'
                  '## Authors\nAuthor credit.\n')
        result = runner.ctan_readme_text(readme)
        self.assertNotIn('## Development', result)
        self.assertNotIn('Developer commands.', result)
        self.assertNotIn('### Testing', result)
        self.assertNotIn('Test instructions.', result)
        self.assertIn('## Installation\nInstall instructions.', result)
        self.assertIn('## Feature requests and bug reports\nReport here.', result)
        self.assertIn('## Authors\nAuthor credit.', result)

    def test_development_heading_inside_fenced_example_is_preserved(self):
        readme = ('## Examples\n\n```markdown\n## Development\nAn example heading.\n```\n\n'
                  '## Authors\nCredit.\n')
        self.assertEqual(runner.ctan_readme_text(readme), readme)

    def test_nested_development_heading_does_not_shorten_omitted_section(self):
        readme = ('## Development\n### Development\nNested notes.\n'
                  '### Tests\nDeveloper tests.\n## Authors\nCredit.\n')
        self.assertEqual(runner.ctan_readme_text(readme), '## Authors\nCredit.\n')

    def test_fenced_heading_does_not_end_omitted_section(self):
        readme = ('# Tool\n\n## Development\n```markdown\n## Usage\n'
                  'A heading in developer documentation.\n```\n'
                  'Still developer instructions.\n\n## Licence\nGPL.\n')
        result = runner.ctan_readme_text(readme)
        self.assertEqual(result, '# Tool\n\n## Licence\nGPL.\n')

    def test_tilde_fences_and_longer_closing_fences_are_respected(self):
        readme = ('## Examples\n~~~~markdown\n## Development\n~~~\n'
                  'Still fenced.\n~~~~~\n## Authors\nCredit.\n')
        self.assertEqual(runner.ctan_readme_text(readme), readme)

    def test_indented_example_and_related_heading_are_preserved(self):
        readme = ('## Development notes\nUser-facing notes.\n\n'
                  '    ## Development\n    An indented example.\n\n'
                  '## Installation\nInstall.\n')
        self.assertEqual(runner.ctan_readme_text(readme), readme)

    def test_case_and_closing_hashes_are_supported(self):
        readme = '## DEVELOPMENT ###\nDeveloper notes.\n## Authors\nCredit.\n'
        self.assertEqual(runner.ctan_readme_text(readme), '## Authors\nCredit.\n')

    def test_export_preserves_repository_readme_and_needs_no_external_tools(self):
        with tempfile.TemporaryDirectory(prefix='git-ldiff-ctan-test-') as directory:
            root = Path(directory)
            for name in ('git-ldiff', 'check_release', 'git-ldiff.ini'):
                shutil.copy2(ROOT / name, root / name)
            repository_readme = root / 'README.md'
            repository_readme.write_bytes(b'Keep this repository README unchanged.\n')
            before = repository_readme.read_bytes()
            with patch.object(runner.subprocess, 'run', side_effect=AssertionError('Unexpected external process')), \
                    patch.object(runner.sys, 'platform', 'linux'):
                paths = runner.build_ctan_readme(root)
            self.assertEqual(paths, ['doc/README.ctan.md'])
            self.assertFalse((root / 'README.ctan.md').exists())
            self.assertFalse((root / 'dist').exists())
            self.assertEqual(repository_readme.read_bytes(), before)
            exported = (root / paths[0]).read_text(encoding='utf-8')
            self.assertIn('## Installation', exported)
            self.assertNotIn('## Development', exported)
            self.assertIn('## Authors', exported)
            self.assertIn('## Licence', exported)
            generated = runner._load_program(root)['readme_text']()
            self.assertIn('## Development', generated)

    def test_export_can_start_without_a_repository_readme(self):
        with tempfile.TemporaryDirectory(prefix='git-ldiff-ctan-test-') as directory:
            root = Path(directory)
            shutil.copy2(ROOT / 'git-ldiff', root / 'git-ldiff')
            runner.build_ctan_readme(root)
            self.assertFalse((root / 'README.md').exists())
            self.assertTrue((root / 'doc/README.ctan.md').is_file())
            self.assertFalse((root / 'README.ctan.md').exists())
            self.assertFalse((root / 'dist').exists())


if __name__ == '__main__':
    unittest.main()
