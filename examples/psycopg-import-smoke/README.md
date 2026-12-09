# Prove that a Psycopg wheelhouse serves the application import

This is a small, opt-in companion to Wheel Relay's [generic first check](../../docs/wheel-relay-first-check.md). That example catches an omitted metadata dependency. This one uses released Psycopg wheels to show a different failure: an internally consistent environment can contain only the binary helper distribution yet be missing the module your application imports.

[Psycopg documents installing `psycopg[binary]`](https://www.psycopg.org/psycopg3/docs/basic/install.html). Installing only `psycopg-binary` is not the same request. [Psycopg #1171](https://github.com/psycopg/psycopg/issues/1171) describes real installation confusion; it is closed. This experiment does **not** reproduce the issue's distroless image, use SQLAlchemy, contact a database, or imply a Psycopg bug or adoption.

## Controlled replay

Run a trusted copy of this reviewed script on a trusted OS with trusted Bash and system utilities on `PATH`, on Linux x86-64 with glibc, **CPython 3.12.16**, and functioning user/network namespaces. On an approved connected machine, obtain these exact wheels via the listed sources; bring the reviewed checksums and verifier through a trusted path independent of any wheelhouse being evaluated. The pinned versions are a reproducibility fixture, not recommendations for a current deployment.

| Place | Exact wheel | Source |
| --- | --- | --- |
| `bootstrap/` | `wheel_relay-0.2.0-py3-none-any.whl` | [Wheel Relay release](https://github.com/Foxy9795/developer-compatibility-db/releases/expanded_assets/wheel-relay-v0.2.0) |
| `bootstrap/` | `packaging-26.4-py3-none-any.whl` | [PyPI](https://pypi.org/project/packaging/26.4/#files) |
| `seed/` | `psycopg-3.3.3-py3-none-any.whl` | [PyPI](https://pypi.org/project/psycopg/3.3.3/#files) |
| `seed/` | `psycopg_binary-3.3.3-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl` | [PyPI](https://pypi.org/project/psycopg-binary/3.3.3/#files) |
| `seed/` | `typing_extensions-4.16.0-py3-none-any.whl` | [PyPI](https://pypi.org/project/typing-extensions/4.16.0/#files) |

In a fresh private scratch directory with those two input folders owned by you and kept unchanged throughout the run (the SHA checks do not lock the files against concurrent writers), set `PYTHON` to the absolute path of the approved interpreter. Run the independently reviewed script (not a script from the seed folder):

```sh
PYTHON=/absolute/path/to/python3.12 bash /path/to/reviewed/psycopg-import-smoke.sh
```

The script checks the pinned SHA-256 values, installs only the two verifier wheels with no index, and writes only into a new `proof-run/` directory. The independently pinned good lock is the flattened target set for this fixture; the deliberately wrong lock is created separately and never becomes deployment authority. The Wheel Relay base audit does not infer requested extras or module names.

| In the lock | Integrity and base-dependency checks | Target proof with `--smoke-import psycopg` |
| --- | --- | --- |
| Only `psycopg-binary` | Pass | Fails with `No module named 'psycopg'`; no receipt |
| Main `psycopg`, binary backend, and target `typing-extensions` | Pass | Fresh install, `pip check`, and requested import pass; receipt written |

The script clears inherited `PYTHONPATH`, `PYTHONHOME`, and `PSYCOPG_IMPL`, and runs the verifier with Python isolated mode. This is not a defense against a compromised interpreter or host. The verifier bootstrap uses pip with `--no-index` and exact local files; that bootstrap is not OS-isolated. The subsequent proof runs guarded subprocesses in a fresh Linux network namespace with at most loopback, not a filesystem or full host sandbox. Only execute trusted wheels. The receipt verifies the specified import on this target, not the choice of backend, PostgreSQL connectivity, production readiness, or another platform. Keep an application-specific test after this gate.
