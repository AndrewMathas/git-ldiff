# git-ldiff and git-lpdf

[![Version](https://img.shields.io/github/v/tag/AndrewMathas/git-ldiff?color=success&label=git-ldiff)](https://github.com/AndrewMathas/git-ldiff/releases)
[![CTAN](https://img.shields.io/ctan/v/git-ldiff?color=blue)](https://ctan.org/pkg/git-ldiff)
![Release date](https://img.shields.io/github/release-date/AndrewMathas/git-ldiff?label=released&color=red)
[![Requires Python 3.10+](https://img.shields.io/badge/requires-python3.10%2B-important)](https://www.python.org/)
[![LaTeX](https://img.shields.io/badge/LaTeX-008080?logo=latex&logoColor=fff&style=flat)](https://latex-project.org/)
[![GPLv3](https://img.shields.io/badge/licence-GPL--3.0-blue?style=flat)](https://www.gnu.org/licenses/gpl-3.0.html)

A Python script for producing PDF files from a Git repository that tracks
LaTeX documents. There are two modes:

- `git ldiff`: uses latexdiff to produce a PDF that highlights the differences
  between two commits
- `git lpdf`: produces a PDF file for a given commit in the repository

In both cases the commit information is printed as a banner down the
left-hand margin of every page of the PDF. This script is partially
motivated by [git-latexdiff](https://github.com/git-latexdiff/git-latexdiff).
Run it from inside a Git repository.
The executable names are `git-ldiff` and `git-lpdf`; Git's external-command
convention also makes them available as `git ldiff` and `git lpdf`.

```sh
git ldiff <commit>            # Compare a commit with the working copy
git ldiff <commit1> <commit2> # Compare two commits
git lpdf <commit>             # Typeset one commit
```

Documents spread over several directories are supported. The repository's
directory structure is preserved and LaTeX runs beside the main file, so
relative `\input` and `\includegraphics` paths resolve correctly.

## Installation

Git and Python 3.10 or later are required. Clone the repository, or download
the script. On Linux or macOS, run either:

```sh
./git-ldiff --install [directory]      # defaults to $HOME/bin
./git-ldiff --linkinstall [directory]  # defaults to $HOME/bin
```

The destination directory must already exist and be on your `PATH`.
`--install` copies the script to `<directory>/git-ldiff` and links
`<directory>/git-lpdf` to it. `--linkinstall` links both commands to the
script in this checkout. The installed commands are also available as
`git ldiff` and `git lpdf`.

On Windows, use Python from Command Prompt or PowerShell, with an existing
destination directory on your `PATH`:

```powershell
python git-ldiff --install "C:\Tools\bin"
# Or keep using the script in this checkout:
python git-ldiff --linkinstall "C:\Tools\bin"
```

This creates launchers for both native Windows commands and Git for Windows
without requiring symbolic-link privileges. Python and Git must be on your
`PATH`. The installed commands remain `git ldiff` and `git lpdf`.
The `git-ldiff.py` and `git-lpdf.py` entry points are also suitable targets
for TeX Live's standard Windows executable wrappers; those wrappers are
supplied by the TeX distribution.

The script uses the [background](https://ctan.org/pkg/background) package,
[latexmk](https://ctan.org/pkg/latexmk), and
[latexdiff](https://ctan.org/pkg/latexdiff). Install these with your TeX
distribution. When latexmk is unavailable, the script runs the selected
LaTeX engine and BibTeX directly. No third-party Python packages are needed.
Use `--open ""` to build without opening a PDF viewer.

## Usage for `git ldiff`

```text
usage: git ldiff [-h] [-b BANNER] [-d] [-l LATEX] [--latex-opt OPT]
                 [-m TEXFILE] [--strict] [--live-inputs] [-n] [-o COMMAND]
                 [--output PATH] [-t DIR] [--old-main TEXFILE] [-k] [-s] [-S]
                 [-T TYPE] [--add-colour RGB] [--install [DIR]]
                 [--linkinstall [DIR]] [--readme]
                 [OLD] [NEW]

Produce a PDF showing the differences between two versions of a LaTeX document
in a git repository, with the versions being compared printed down the margin
of every page.

positional arguments:
  OLD                   the older version [HEAD]
  NEW                   the newer version [the working copy]

options:
  -h, --help            show this help message and exit
  -b, --banner BANNER   the banner printed in the left-hand margin
  -d, --debug           print what the script is doing
  -l, --latex LATEX     the latex executable [pdflatex]
  --latex-opt OPT       an option passed to latex, repeatable; options that
                        start with a dash need the equals form: --latex-
                        opt=-shell-escape
  -m, --main TEXFILE    the main LaTeX file, relative to the current directory
  --strict              fail on any compiler or BibTeX error, even if output
                        exists
  --live-inputs         also search the live repository for missing support
                        files
  -n, --nocleaning      keep the temporary directory
  -o, --open COMMAND    the command used to open the PDF ("" to not open it)
  --output PATH         where to write the PDF [beside the latex file]
  -t, --tmp DIR         parent directory for a fresh, preserved build
                        directory
  --old-main TEXFILE    the old main file when its path differs from --main
  -k, --keep            keep the latexdiff LaTeX file
  -s, --safe            more robust diff of mathematics
  -S, --verysafe        very robust diff of mathematics
  -T, --latexdiff-type TYPE
                        the type of diff used by latexdiff [CULINECHBAR]
  --add-colour RGB      rgb colour for added text, "" to leave it blue
                        [0.13,0.545,0.13]
  --install [DIR]       install the script into DIR [$HOME/bin]
  --linkinstall [DIR]   link to the script from DIR [$HOME/bin]
  --readme              regenerate README.md

examples:
  git ldiff                    compare the last commit with the working copy
  git ldiff <commit>           compare <commit> with the working copy
  git ldiff <commit1> <commit2>
  git ldiff <directory> HEAD   compare a copy of the repository with HEAD

OLD and NEW are commits, or `--` for the working copy, or a directory holding
a copy of the repository. If latexdiff struggles with your mathematics then try
the --safe and --verysafe options.
```

## Usage for `git lpdf`

```text
usage: git lpdf [-h] [-b BANNER] [-d] [-l LATEX] [--latex-opt OPT]
                [-m TEXFILE] [--strict] [--live-inputs] [-n] [-o COMMAND]
                [--output PATH] [-t DIR] [--install [DIR]]
                [--linkinstall [DIR]] [--readme]
                [COMMIT]

Produce a PDF of a LaTeX document in a git repository, with the commit
information printed down the margin of every page.

positional arguments:
  COMMIT               the commit to typeset [the working copy]

options:
  -h, --help           show this help message and exit
  -b, --banner BANNER  the banner printed in the left-hand margin
  -d, --debug          print what the script is doing
  -l, --latex LATEX    the latex executable [pdflatex]
  --latex-opt OPT      an option passed to latex, repeatable; options that
                       start with a dash need the equals form: --latex-
                       opt=-shell-escape
  -m, --main TEXFILE   the main LaTeX file, relative to the current directory
  --strict             fail on any compiler or BibTeX error, even if output
                       exists
  --live-inputs        also search the live repository for missing support
                       files
  -n, --nocleaning     keep the temporary directory
  -o, --open COMMAND   the command used to open the PDF ("" to not open it)
  --output PATH        where to write the PDF [beside the latex file]
  -t, --tmp DIR        parent directory for a fresh, preserved build directory
  --install [DIR]      install the script into DIR [$HOME/bin]
  --linkinstall [DIR]  link to the script from DIR [$HOME/bin]
  --readme             regenerate README.md

examples:
  git lpdf                     PDF of the current working copy, date stamped
  git lpdf b675cdf             PDF of the main LaTeX file as of commit b675cdf
  git lpdf --main paper/ms.tex HEAD~3
  git lpdf <directory>         PDF of the copy of the repository in <directory>
```

## Development

From the repository root, run:

```sh
./check_release
```

The first run creates a reusable project-local `.venv` using only Python's
standard library. No package downloads or environment activation are needed.
The checker inspects Git status, staged and unstaged whitespace, metadata,
Python syntax, both command help pages, generated README freshness, and the
manual's version, release date and layout against the INI file and template.
An uncommitted working tree fails the release check.

Regression tests use temporary repositories and mocked build commands, run
offline, and leave the checkout's documents untouched. Results are grouped;
failures show diagnostics, and the full test output is saved in
`.test-results/last-run.log`.

```sh
./check_release --checks-only  # Project checks without regression tests
./check_release -t             # Regression tests without project checks
./check_release --verbose      # Include full test output
./check_release -d             # Regenerate the repository README.md
./check_release --ctan-readme   # Export doc/README.ctan.md without Development
./check_release -m             # Build README.md and git-ldiff.tex/git-ldiff.pdf
./check_release --ctan         # Check/test, then build the CTAN archive in the project root
./check_release --ctan --force # Build the archive even if checks or tests fail
python3 -B check_release --no-bootstrap  # Use the current Python environment
python3 -B -m unittest discover -s tests -v
GIT_LDIFF_TEX_TESTS=1 ./check_release --tests-only  # Real TeX integration builds
```

`./git-ldiff --readme` also regenerates this Markdown README. Help is formatted
at a fixed width so regenerating it is independent of terminal dimensions.
The short options `-t`, `-d` and `-m` are aliases for `--tests-only`, `--docs`
and `--manual`. The optional `doc/README.ctan.md` export is only a preview; the
CTAN archive constructs its own `git-ldiff/README.md` directly and does not
use a staging directory.

GitHub Actions runs the release checks on Python 3.10 and 3.14 on Ubuntu and
Windows, plus Python 3.14 on macOS. Windows tests exercise copied and checkout
installations, native launchers, and Git command dispatch. A separate Ubuntu
job installs Pandoc and TeX, builds the manual, and runs the nested-document,
historical-source, and bibliography integration tests.

The PDF manual is generated from this README, using BibUpdate-style section
headings and indented option descriptions. It omits the Installation and
Development sections and web badges, and retains GitLdiff's sunset header.
Building it requires Pandoc, latexmk, and pdfLaTeX. Its standalone LaTeX source includes the version
metadata and can be compiled without the checkout's INI file or template.
The generated `git-ldiff.tex` is tracked for review and CTAN distribution;
the PDF remains an untracked build output. After changing the version, date,
help text or template, run `./check_release --manual` and commit the refreshed
LaTeX source with the change. The ordinary release checks validate its release
metadata and layout without requiring Pandoc or TeX.

Use `./check_release --ctan` to run the release checks and regression tests,
then prepare `git-ldiff-VERSION.tar.gz` in the repository's top directory only
if they pass. A failed check or test leaves any existing archive unchanged.
Use `./check_release --ctan -f` or `./check_release --ctan --force` to build
despite failures; the checks and tests still run and report their results.
A forced build returns success if the archive is created, but missing package
files or a failed manual build still stop archive creation.

Archive creation requires latexmk and pdfLaTeX, and always compiles the checked
`git-ldiff.tex` in a temporary directory to produce a fresh PDF. Pandoc is
needed only when regenerating the LaTeX source with `--manual`. A missing PDF
or a manual with incorrect release metadata always prevents packaging, even
with `--force`. The archive contains a single
`git-ldiff/` directory with the
program, Windows and Python launchers, release metadata, the GPL licence text,
the standalone LaTeX/PDF manual, and a README without Development. The CTAN
README also records the version and release date as plain text. Repository
documentation is left unchanged. This build option does not upload the archive.

The Windows `.cmd` launchers retain CRLF line endings. When submitting the
archive, ask CTAN to preserve those line endings in the upload form's
Administrative notes, as described in the
[CTAN upload guidance](https://ctan.org/file/help/ctan/CTAN-upload-addendum).

## Selecting a document

Main-file discovery scans the selected source for `.tex` files containing an
uncommented `\documentclass`. Included chapters and other fragments do not
count as main documents. Paths and directory structure are preserved at every
nesting depth.

If there is more than one main document, the script searches from the directory
where you invoked it toward the repository root. The first scope containing a
unique main document selects it. Multiple main documents in that scope produce
an error listing the candidates; use `--main` to choose explicitly. For example:

```sh
cd papers/algebra/chapters/deep
# Find the main document in this paper's nearest enclosing directory:
git lpdf HEAD
# Both explicit paths below are relative to the current directory:
git lpdf HEAD --main ../../main.tex
git ldiff OLD NEW --main ../../current.tex --old-main ../../original.tex
```

For `git lpdf`, discovery runs in the requested commit, directory copy, or
working-tree snapshot. For `git ldiff`, discovery runs in the newer source.
The old main normally has the same repository-relative path; use `--old-main`
when it was renamed. The script never guesses that two unrelated mains should
be compared.

## Source files and build diagnostics

Working-tree snapshots contain tracked files, including their uncommitted
changes. Add new inputs to Git before building. A directory source uses its
own tracked files when it is a Git repository root; otherwise it copies its
own regular files, excluding Git metadata and preserved build directories.
Historical commits are extracted independently of the current file list.

LaTeX, BibTeX, and bibliography-style lookup search the extracted document
folder and source tree before inherited personal TeX paths. They do not fall
back to the live repository. Absolute inherited paths into the live repository
are remapped to the snapshot. Use `--live-inputs` to allow a live-repository
fallback for missing support files. Explicit absolute paths in your documents
or custom TeX configuration can still refer to files outside the snapshot.
Diffs typeset using the newer source's support files.

Before diffing, static `\input` and `\include` targets are resolved separately
in each snapshot so shared files found through TeX's recursive search path are
also expanded by latexdiff. Ambiguous shared filenames produce an error asking
for a more specific input path. Macro-generated input filenames are left to
latexdiff; use explicit static paths when changes in those files must be
expanded and highlighted.

A nonzero compiler or BibTeX status always produces a warning, even if it
created an output PDF. By default that PDF can still be delivered for reviewing
a diff. Use `--strict` to reject any such build before copying or opening its
output. Diagnostic messages identify the failed command, status, TeX `.log`,
and full command transcript in `.build.log`. Error and warning builds preserve
their temporary files.

`--tmp DIR` creates and preserves a fresh build subdirectory under `DIR` for
each run. `--debug` and `--nocleaning` also preserve build files. Successful
builds without these options are cleaned up.

## Feature requests and bug reports

Please submit feature requests and bug reports through the
[Git-ldiff issue tracker](https://github.com/AndrewMathas/git-ldiff/issues).
The [GitHub repository](https://github.com/AndrewMathas/git-ldiff) contains
the source code and release information. Please provide enough detail to
explain the request or reproduce the problem.

For bug reports, please include:

- The exact command, including options and revision names, the expected
  result, and what actually happened.
- The relevant error output or build logs, your operating system, and the
  versions of Git, Python, latexdiff, latexmk, and the LaTeX engine used.
- A minimal reproducible example: a small Git repository containing a main
  `.tex` file and only the supporting files needed to demonstrate the problem.
  For a diff, include both revisions being compared. Preserve nested
  directories when they are relevant.

A short sequence of commands that creates the example repository is also
suitable. A few lines of LaTeX and one or two commits will often be enough.

## Authors

The initial versions of these programs were written by Andrew Mathas in
June 2014 as Bash shell scripts. In September 2026, the code was converted
to Python with assistance from ChatGPT, which was also used to substantially
improve the programs.

In accordance with [TeX Live's AI contribution guidance](https://tug.org/texlive/aipolicy.html),
the package author has manually reviewed all generated code, verified its
compatibility with the package's licence (GNU General Public License,
version 3 or later), and thoroughly tested its functionality.

## Licence

GNU General Public License, version 3 or later.

This program is free software: you can redistribute it and/or modify it under
the terms of the [GNU General Public License](https://www.gnu.org/licenses/gpl-3.0.html)
as published by the Free Software Foundation, either version 3 of the License,
or (at your option) any later version.

This program is distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A
PARTICULAR PURPOSE. See the GNU General Public License for more details.
