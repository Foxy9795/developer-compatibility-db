# Checkout Lens

Catch Git paths that may collide or fail on another operating system **before**
someone checks them out. Compare candidate and baseline Git trees directly,
including on a server using a bare repository. Checkout Lens does not change
the worktree, the index, or any ref.

The [Git FAQ](https://git-scm.com/docs/gitfaq)
documents case-folding differences across platforms. On a case-insensitive
Windows test volume, Git successfully checked out a commit containing both
`ReadMe.txt` and `readme.txt` but wrote only one file. Checking the Git object
store with `git fsck --strict` did not identify the objectionable pair.

## Use

Python 3.10+ and Git supporting `rev-parse --end-of-options` are required.
No Python runtime dependencies.

From the root of the Developer Compatibility DB checkout, install Checkout
Lens specifically (installing `.` there installs the umbrella's Compat DB
tool instead). Point `--repo` at the repository you want to inspect:

```sh
python -m pip install ./tools/checkout-lens
checkout-lens --repo /path/to/worktree --ref HEAD
checkout-lens --repo /path/to/repo.git --base main --ref feature --format json
checkout-lens --repo /path/to/worktree --ref HEAD --profile mac-default
```

Without installing, the same CLI is available as
`python tools/checkout-lens/checkout_lens.py` from the umbrella root.

Exit code **0** means no new findings, **1** means new findings were detected,
and **2** means input or Git processing failed. Omitting `--base` reports every
finding as new. JSON keeps `new`, `existing`, and `resolved` separate. If a
collision group gains another path, the new group is treated as a new finding.
Pass the actual candidate merge commit and its base branch ref to audit merge
results. It only examines objects available locally; it never fetches.

- **Windows profile** checks approximated case aliases, trailing dots/spaces,
  device names, forbidden characters, and invalid UTF-8.
- **Default macOS profile** checks canonical Unicode normalization and
  case-folding aliases, plus invalid UTF-8. Neither profile tries to match every
  lookup rule of a specific volume.
- Directories are scanned as Git tree entries. Aliasing directories can be
  reported even when none of their individual filenames match.
- This checks filenames, not contents, symlink targets, mount configuration,
  Windows long-path policies, network filesystem semantics, or Git security.
  Case-sensitive filesystems may accept paths a profile flags.

## Try a baseline comparison without checking out anything

From the umbrella root, with the CLI installed, run this POSIX shell example.
It creates a scratch bare repository, so the example paths are never written
to a worktree. The Windows profile is a model, not a native Windows test.

```sh
scratch=$(mktemp -d)
PYTHONPATH=tools/checkout-lens python - "$scratch/fixture.git" <<'PYTHON'
import sys
from fixture import make

make(sys.argv[1], {
    "baseline": ["notes.txt", "NUL.txt"],
    "unrelated": ["notes.txt", "NUL.txt", "ordinary.txt"],
    "changed": ["notes.txt", "report?.txt"],
})
PYTHON
checkout-lens --repo "$scratch/fixture.git" --base baseline --ref unrelated --profile windows
checkout-lens --repo "$scratch/fixture.git" --base baseline --ref changed --profile windows --format json
```

The first command exits **0**: `NUL.txt` was already present in the baseline.
The second intentionally exits **1**: JSON shows `report?.txt` as new and
`NUL.txt` as resolved. For your own audit, use the base and candidate refs
available in the repository you named, not the illustrative ref names here.
When finished, remove only the scratch directory created for this example.

## Compared with existing tools

Use `git fsck` for Git object integrity and pre-commit's filename hooks for a
developer-side check. Checkout Lens is a complementary gate for two already
committed trees or a bare checkout-free runner, not a replacement. See
[the comparison](EVIDENCE.md) for the exact copied fixtures, outcomes, reproducible
commands and limitations.

```sh
python -m unittest -v
```
