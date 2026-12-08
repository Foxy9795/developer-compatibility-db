# Design and trust boundaries

1. `model.py` strictly validates versioned input structures. Names and guard fields have bounded sizes and syntax. `requirements.py` supports a small, non-executable input format.
2. `bundle.py` selects by executable target tag preference then filename (deterministic tie-break). Locked hashes take precedence over any filename claim. It checks archive identity and common path hazards without extracting the supplied archive. Then it separately verifies the assembled staging copy before moving it into the requested output path. Use a private working parent directory, not one where other processes can race writes.
3. `install.py` authenticates against an independent trusted lock and checks actual interpreter tags before creating a blank venv. The selected wheels are recopied into a private staging directory and hashed again. Pip runs with local wheels, explicitly pinned hashes, no index, no cache, scrubbed config, and no source builds. It checks transitive dependencies, confirms the installed inventory, and can explicitly exercise trusted imports.
4. On Linux the strict runner wraps **every** subprocess with a separate network namespace. Before execution a trusted guard checks that the network namespace changed and sees only loopback. If Linux or the required privilege configuration is unavailable, strict mode stops. Non-Linux runtime verification should be done with the explicitly labeled weak mode or with networking independently disabled by the operator.
5. `cli.py` exposes target capture, lock conversion, bundle construction, independent artifact verification, temporary proof, and persistent install. Failed persistent installs are reported with their path for operator cleanup, not recursively deleted by the program.

## Non-goals

- No resolver, registry mirror, build farm, network download, package registry publishing, or automation server. Contribute new target regressions and fixtures instead of weakening verification rules.
- This is not designed to execute hostile package code. It does not sandbox filesystem access, certify publisher identity, verify cryptographic signatures, guarantee all archive members are safe to execute, certify native shared libraries, or compare deployments on unlike targets.
- No source builds, editable packages, direct web references, automatic extras inference, reuse of ambient packages, cross-target install claims, management of the pip bootstrap, or relocation of an installed virtual environment.
- The strongest declaration is one actual successful fresh install for a captured interpreter and verified wheel inventory. Add real import checks or a separate application smoke test on a representative target to exercise native libraries and optional behavior.

## Standards and dependencies

- [Python packaging platform compatibility tags](https://packaging.python.org/en/latest/specifications/platform-compatibility-tags/)
- [pip secure installs](https://pip.pypa.io/en/stable/topics/secure-installs/)
- [venv](https://docs.python.org/3/library/venv.html)
