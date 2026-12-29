"""Manual builds filter README structure and preserve existing outputs on failure."""

from contextlib import redirect_stdout
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(os.environ.get('GIT_LDIFF_ROOT', Path(__file__).resolve().parents[1]))
loader = importlib.machinery.SourceFileLoader('_git_ldiff_manual_tests', str(ROOT / 'check_release'))
spec = importlib.util.spec_from_loader(loader.name, loader)
runner = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = runner
loader.exec_module(runner)


def header(level, text):
    return {'t': 'Header', 'c': [level, ['', [], []], [{'t': 'Str', 'c': text}]]}


def paragraph(text):
    return {'t': 'Para', 'c': [{'t': 'Str', 'c': text}]}


def code_block(text):
    return {'t': 'CodeBlock', 'c': [['', [], []], text]}


class ManualTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='git-ldiff-manual-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for name in ('git-ldiff', 'git-ldiff.ini', 'README.md', 'check_release'):
            shutil.copy2(ROOT / name, self.root / name)
        shutil.copytree(ROOT / 'doc', self.root / 'doc')
        self.metadata = runner._metadata(self.root)
        self.ast = {'pandoc-api-version': [1, 23, 1], 'meta': {}, 'blocks': [
            header(1, 'git-ldiff and git-lpdf'),
            {'t': 'Para', 'c': [{'t': 'Link', 'c': [['', [], []], [
                {'t': 'Image', 'c': [['', [], []], [{'t': 'Str', 'c': 'Version'}],
                                       ['https://example.invalid/badge.svg', '']]}],
                ['https://example.invalid', '']]}]},
            paragraph('Introduction survives.'), header(2, 'Installation'),
            paragraph('Do not put installation details in the manual.'),
            header(3, 'Windows installation'), paragraph('Nested install instructions.'),
            header(2, 'Usage'),
            {'t': 'CodeBlock', 'c': [['', [], []], '## Installation\nAn example heading inside code.']},
            paragraph('Usage explanation survives.'), header(2, 'Licence'), paragraph('GPL.')
        ]}

    def fake_convert(self, command, *, input=None, cwd=None):
        if '--to=json' in command:
            return json.dumps(self.ast)
        if '--to=latex' in command:
            document = json.loads(input)
            contents = repr(document['blocks'])
            self.assertIn('Introduction survives.', contents)
            self.assertNotIn('Do not put installation details', contents)
            self.assertNotIn('Nested install instructions.', contents)
            self.assertNotIn('badge.svg', contents)
            return ('\\subsection*{Usage}\n'
                    '\\paragraph*{\\texttt{--main TEXFILE}}\n'
                    '\\begin{verbatim}\ngit ldiff HEAD\n\\end{verbatim}\n')
        if '-pdf' in command:
            (Path(cwd) / 'git-ldiff.pdf').write_bytes(b'%PDF-test')
            return ''
        raise AssertionError(command)

    def test_filter_omits_complete_installation_section_but_preserves_code(self):
        filtered = runner._manual_blocks(self.ast)
        contents = repr(filtered['blocks'])
        self.assertNotIn('Windows installation', contents)
        self.assertNotIn('Nested install instructions.', contents)
        self.assertIn('## Installation\nAn example heading inside code.',
                      next(block['c'][1] for block in filtered['blocks'] if block['t'] == 'CodeBlock'))
        self.assertIn('Usage explanation survives.', contents)
        self.assertNotIn('badge.svg', contents)
        self.assertNotIn('git-ldiff and git-lpdf', contents)

    def test_filter_preserves_math_only_paragraphs(self):
        math = {'t': 'Para', 'c': [{'t': 'Math', 'c': [{'t': 'DisplayMath'}, 'x^2']}]}
        document = {'blocks': [math]}
        self.assertEqual(runner._manual_blocks(document)['blocks'], [math])

    def test_filter_omits_development_and_nested_maintainer_sections(self):
        document = {'blocks': [
            header(2, 'Usage'), paragraph('User commands survive.'),
            header(2, 'Development'), paragraph('Repository-only instructions.'),
            header(3, 'Tests'), paragraph('Internal test commands.'),
            header(2, 'Feature requests and bug reports'), paragraph('User support survives.')
        ]}
        contents = repr(runner._manual_blocks(document)['blocks'])
        self.assertNotIn('Repository-only instructions.', contents)
        self.assertNotIn('Internal test commands.', contents)
        self.assertIn('User commands survive.', contents)
        self.assertIn('User support survives.', contents)

    def test_cli_help_uses_option_headings_without_losing_wrapped_text_or_examples(self):
        help_text = (
            'usage: git ldiff [-h] [--main TEXFILE] [OLD]\n\n'
            'Produce a PDF showing differences\nbetween two commits.\n\n'
            'positional arguments:\n'
            '  OLD                   older revision [HEAD]\n\n'
            'options:\n'
            '  -h, --help            show this help message and exit\n'
            '  --main TEXFILE        main source relative to the current\n'
            '                        directory\n'
            '  --latexdiff-type TYPE\n'
            '                        choose the diff style\n'
            '  --latex-opt OPT       pass options using --latex-\n'
            '                        opt=-shell-escape\n\n'
            'examples:\n'
            '  git ldiff --main papers/main.tex HEAD\n'
            '  git ldiff OLD NEW\n\n'
            'OLD may be `--` for the working copy.\n'
        )
        blocks = runner._manual_cli_blocks(code_block(help_text))
        headings = [(block['c'][0], runner._manual_inline_text(block['c'][2]))
                    for block in blocks if block['t'] == 'Header']
        for title in ('Arguments', 'Options', 'Examples'):
            self.assertIn((3, title), headings)
        signatures = [title for level, title in headings if level == 4]
        self.assertEqual(signatures, ['OLD', '-h, --help', '--main TEXFILE',
                                      '--latexdiff-type TYPE', '--latex-opt OPT'])
        descriptions = '\n'.join(runner._manual_inline_text(block['c'])
                                 for block in blocks if block['t'] == 'Para')
        self.assertIn('Produce a PDF showing differences between two commits.', descriptions)
        self.assertIn('main source relative to the current directory', descriptions)
        self.assertIn('choose the diff style', descriptions)
        self.assertIn('--latex-opt=-shell-escape', descriptions)
        self.assertIn('OLD may be -- for the working copy.', descriptions)
        commands = [block['c'][1] for block in blocks if block['t'] == 'CodeBlock']
        self.assertTrue(any('git ldiff [-h] [--main TEXFILE] [OLD]' in text for text in commands))
        self.assertTrue(any('git ldiff --main papers/main.tex HEAD' in text and
                            'git ldiff OLD NEW' in text for text in commands))
        raw = [block['c'][1] for block in blocks if block['t'] == 'RawBlock']
        self.assertEqual(raw.count(r'\begin{GitLdiffOptionDescription}'), len(signatures))
        self.assertEqual(raw.count(r'\end{GitLdiffOptionDescription}'), len(signatures))
        self.assertTrue(any(inline['t'] == 'Code' and inline['c'][1] == '--'
                            for block in blocks if block['t'] == 'Para'
                            for inline in block['c']))

    def test_cli_styling_supports_lpdf_and_preserves_unrelated_or_unrecognised_examples(self):
        help_block = code_block(
            'usage: git lpdf [-h] [COMMIT]\n\nTypeset a commit.\n\n'
            'positional arguments:\n  COMMIT                revision to typeset\n\n'
            'optional arguments:\n  -h, --help            show help\n\n'
            'examples:\n  git lpdf HEAD\n'
        )
        blocks = runner._manual_cli_blocks(help_block)
        headings = [runner._manual_inline_text(block['c'][2])
                    for block in blocks if block['t'] == 'Header']
        self.assertIn('COMMIT', headings)
        self.assertIn('-h, --help', headings)
        self.assertTrue(any(block['t'] == 'CodeBlock' and 'git lpdf HEAD' in block['c'][1]
                            for block in blocks))
        for original in (code_block('git ldiff HEAD\n# options:\n'),
                         code_block('usage: another-program [-h]\n\noptions:\n  -h  help\n'),
                         code_block('usage: git ldiff HEAD\n\nAn incomplete help example.\n')):
            with self.subTest(example=original['c'][1]):
                self.assertEqual(runner._manual_cli_blocks(original), [original])

    def test_filter_styles_help_and_keeps_support_and_licence_sections_together(self):
        document = {'blocks': [
            header(2, 'Usage for git lpdf'),
            code_block('usage: git lpdf [-h]\n\nTypeset a commit.\n\n'
                       'options:\n  -h, --help            show help\n'),
            header(2, 'Feature requests and bug reports'), paragraph('Report here.'),
            header(2, 'Authors'), paragraph('Author credit.'),
            header(2, 'Licence'), paragraph('GPL.')
        ]}
        blocks = runner._manual_blocks(document)['blocks']
        self.assertTrue(any(block['t'] == 'Header' and block['c'][0] == 4 and
                            runner._manual_inline_text(block['c'][2]) == '-h, --help'
                            for block in blocks))
        for title, lines in (('Feature requests and bug reports', 8), ('Licence', 12)):
            index = next(index for index, block in enumerate(blocks)
                         if block['t'] == 'Header' and
                         runner._manual_inline_text(block['c'][2]) == title)
            self.assertGreater(index, 0)
            self.assertEqual(blocks[index - 1]['t'], 'RawBlock')
            self.assertRegex(blocks[index - 1]['c'][1],
                             r'\\Needspace\{\s*' + str(lines) + r'\s*\\baselineskip\s*\}')

    def test_manual_build_writes_standalone_source_and_pdf(self):
        with patch.object(runner.shutil, 'which', side_effect=lambda name: name), \
                patch.object(runner, '_manual_run', side_effect=self.fake_convert):
            result = runner.build_documentation(self.root, manual=True)
        self.assertEqual(result, ['README.md', 'git-ldiff.tex', 'git-ldiff.pdf'])
        source = (self.root / 'git-ldiff.tex').read_text()
        self.assertIn(r'\documentclass[a4paper]{amsart}', source)
        self.assertIn(r'\draw[shadowed]', source)
        self.assertIn('Andrew Mathas', source)
        self.assertIn('Version ' + self.metadata['version'], source)
        self.assertIn(self.metadata['release date'], source)
        self.assertNotIn('@@', source)
        self.assertNotIn(r'\input{git-ldiff.ini}', source)
        self.assertIn(r'\begin{Verbatim}[breaklines=true,fontsize=\small]', source)
        self.assertIn(r'\GitLdiffOptionHeading*{\texttt{--main TEXFILE}}', source)
        self.assertNotIn(r'\paragraph*{\texttt{--main TEXFILE}}', source)
        self.assertEqual((self.root / 'git-ldiff.pdf').read_bytes(), b'%PDF-test')

    def test_failed_compiler_leaves_all_existing_documents_unchanged(self):
        originals = {'README.md': b'Old README', 'git-ldiff.tex': b'Old source',
                     'git-ldiff.pdf': b'%PDF-old'}
        for name, value in originals.items():
            (self.root / name).write_bytes(value)
        def fail_compile(command, **keywords):
            if '-pdf' in command:
                raise RuntimeError('latexmk failed: a required TeX package is missing')
            return self.fake_convert(command, **keywords)
        with patch.object(runner.shutil, 'which', side_effect=lambda name: name), \
                patch.object(runner, '_manual_run', side_effect=fail_compile):
            with self.assertRaisesRegex(RuntimeError, 'latexmk failed'):
                runner.build_documentation(self.root, manual=True)
        self.assertEqual({name: (self.root / name).read_bytes() for name in originals}, originals)

    def test_missing_manual_tool_preserves_existing_documents(self):
        old = (self.root / 'README.md').read_bytes()
        for missing in ('pandoc', 'latexmk'):
            with self.subTest(missing=missing), \
                    patch.object(runner.shutil, 'which', side_effect=lambda name: None if name == missing else name), \
                    patch.object(runner, '_manual_run', side_effect=AssertionError('No external tool should run when a dependency is missing')):
                with self.assertRaisesRegex(RuntimeError, 'Pandoc' if missing == 'pandoc' else 'latexmk'):
                    runner.build_documentation(self.root, manual=True)
        self.assertEqual((self.root / 'README.md').read_bytes(), old)
        self.assertFalse((self.root / 'git-ldiff.tex').exists())

    def test_readme_only_build_does_not_require_manual_tools_or_template(self):
        shutil.rmtree(self.root / 'doc')
        (self.root / 'README.md').unlink()
        with patch.object(runner, '_manual_run', side_effect=AssertionError('Unexpected external process')):
            self.assertEqual(runner.build_documentation(self.root), ['README.md'])
        self.assertTrue((self.root / 'README.md').is_file())

    def test_manual_uses_regenerated_readme_when_disk_copy_is_missing(self):
        (self.root / 'README.md').unlink()
        with patch.object(runner.shutil, 'which', side_effect=lambda name: name), \
                patch.object(runner, '_manual_run', side_effect=self.fake_convert):
            runner.build_documentation(self.root, manual=True)
        self.assertTrue((self.root / 'README.md').is_file())

    def test_generated_file_permissions_are_preserved(self):
        target = self.root / 'git-ldiff.tex'
        target.write_bytes(b'Old source')
        target.chmod(0o640)
        original_mode = stat.S_IMODE(target.stat().st_mode)
        with patch.object(runner.shutil, 'which', side_effect=lambda name: name), \
                patch.object(runner, '_manual_run', side_effect=self.fake_convert):
            runner.build_documentation(self.root, manual=True)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), original_mode)

    def test_manual_conversion_command_failures_report_diagnostics(self):
        failure = subprocess.CompletedProcess(['pandoc'], 2, stdout='', stderr='Invalid document input')
        with patch.object(runner.subprocess, 'run', return_value=failure):
            with self.assertRaisesRegex(RuntimeError, 'pandoc failed.*') as error:
                runner._manual_run(['pandoc', '--from=gfm'], input='broken')
        self.assertIn('Invalid document input', str(error.exception))


if __name__ == '__main__':
    unittest.main()
