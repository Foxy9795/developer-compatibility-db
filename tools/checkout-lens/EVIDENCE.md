# Controlled comparison

Identical synthetic cases were written as real Git commits. Checkout Lens and
`git fsck --strict` read the bare repo; pre-commit’s case hook was invoked on
the same committed snapshot in a Linux worktree, with all exact path arguments
and `core.quotepath=false`. Its output is not a claim of hook misbehavior: it
checks case-insensitivity, not Unicode normalization. The illegal Windows name
hook is defined as `language: fail` with one path filter. The comparison ran
its exact upstream path filter from the pinned manifest, not end-to-end
pre-commit installation overhead.

| Committed fixture | Checkout Lens | Git fsck --strict | pre-commit case hook | Windows-name hook filter |
|---|---|---|---|---|
| ReadMe.txt + readme.txt | Flags | Passes | Flags | Passes |
| Composed + decomposed Café.txt | Flags | Passes | Passes | Passes |
| NUL.txt | Flags | Passes | Passes | Flags |
| 1,800 portable files | Passes | Passes | Passes | Passes |

On five local warm runs of the clean fixture, bare Checkout Lens median was
57 ms; the case hook's checkout-present median was 40 ms; fsck median was
7 ms. These include CLI process startup, exclude preparing the worktree, and
cover different scopes. No speedup claim.

In a separate controlled native Windows reproduction using Git
2.55.0.windows.3, `git fsck --strict` and native checkout both exited 0
for the ASCII collision. Only `readme.txt` appeared in the case-insensitive
working volume even though the tree contained both names. No native APFS
collision or exact per-volume Windows rule equivalence was verified.

[Official Git FAQ](https://git-scm.com/docs/gitfaq) documents cross-platform
case-folding differences; [Apple’s APFS FAQ](https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/APFS_Guide/FAQ/FAQ.html)
documents normalization-insensitive APFS behavior; [Microsoft’s filename reference](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file)
lists Windows reserved device names and characters.
The [upstream hook manifest is pinned](https://github.com/pre-commit/pre-commit-hooks/blob/cc3b3aa750dede728c7b218135ccb7d4fe36a59f/.pre-commit-hooks.yaml).

## Reproduce

```sh
python -m venv /tmp/checkout-lens-hook-env
/tmp/checkout-lens-hook-env/bin/python -m pip install 'pre-commit-hooks==6.0.0'
git clone https://github.com/pre-commit/pre-commit-hooks.git /tmp/pre-commit-hook-src
git -C /tmp/pre-commit-hook-src checkout cc3b3aa750dede728c7b218135ccb7d4fe36a59f
python compare_hooks.py --hook-python /tmp/checkout-lens-hook-env/bin/python \
  --windows-hook-manifest /tmp/pre-commit-hook-src/.pre-commit-hooks.yaml
```

The raw measured comparison is in [comparison.json](comparison.json).
Twelve offline tests verify exit statuses, baseline gating, bare-object reads,
Unicode/case aliases, filename policy, reference errors, and preservation of
refs and the index. The platform CI matrix is provided but was not run before
the archive was delivered.
