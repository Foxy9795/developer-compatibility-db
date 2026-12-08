# Repository consolidation

Each tool was imported as an unchanged Git tree under `tools/`, with its original commit as a merge parent. Each keeps its own license, examples, tests, and instructions. The original public repositories were deleted after consolidation. The linked commits preserve imported Git history here; repository-level records such as releases and discussions were not migrated. The root workflows run each imported suite from its tool directory. This is a single maintenance home, not a combined package.

| Original repository | Imported commit | Current path |
| --- | --- | --- |
| wheel-relay | [`2c30b88bc60a71ff9291eab8527a138c2655963d`](https://github.com/Foxy9795/developer-compatibility-db/commit/2c30b88bc60a71ff9291eab8527a138c2655963d) | [tool README](tools/wheel-relay/README.md) |
| checkout-lens | [`8552827b53fd8cb017d5731c6a0c9f9068af4873`](https://github.com/Foxy9795/developer-compatibility-db/commit/8552827b53fd8cb017d5731c6a0c9f9068af4873) | [tool README](tools/checkout-lens/README.md) |
| env-contract-check | [`77258ce57dc362337fb916b7d988127bfb488296`](https://github.com/Foxy9795/developer-compatibility-db/commit/77258ce57dc362337fb916b7d988127bfb488296) | [tool README](tools/env-contract-check/README.md) |
| api-breakcheck | [`202ac4fd0765481f7b429176e68f0527604fe680`](https://github.com/Foxy9795/developer-compatibility-db/commit/202ac4fd0765481f7b429176e68f0527604fe680) | [tool README](tools/api-breakcheck/README.md) |
