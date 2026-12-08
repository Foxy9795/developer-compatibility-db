# Repository consolidation

Each tool was imported as an unchanged Git tree under `tools/`, with its original commit as a merge parent. Each keeps its own license, examples, tests, and instructions. The original GitHub repositories retain their releases, tags, and discussion history. The root workflows run each imported suite from its tool directory. This is a single maintenance home, not a combined package.

| Source | Imported commit | New path |
| --- | --- | --- |
| [wheel-relay](https://github.com/Foxy9795/wheel-relay) | `2c30b88bc60a71ff9291eab8527a138c2655963d` | [source](tools/wheel-relay/) |
| [checkout-lens](https://github.com/Foxy9795/checkout-lens) | `8552827b53fd8cb017d5731c6a0c9f9068af4873` | [source](tools/checkout-lens/) |
| [env-contract-check](https://github.com/Foxy9795/env-contract-check) | `77258ce57dc362337fb916b7d988127bfb488296` | [source](tools/env-contract-check/) |
| [api-breakcheck](https://github.com/Foxy9795/api-breakcheck) | `202ac4fd0765481f7b429176e68f0527604fe680` | [source](tools/api-breakcheck/) |
