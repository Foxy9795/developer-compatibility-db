# Kubespray: check a wheel-only mirror before transfer

This optional publisher-side example uses the public Wheel Relay 0.2.0 CLI.
It adds a non-installing metadata check for the chosen controller before an offline handoff.
It does not change Kubespray, mirror packages, create a registry, contact the cluster,
or install the candidate wheels. If you already run full offline pip resolution against
the same inputs and interpreter, this example does not add a demonstrated dependency
closure benefit.

## Inputs

- Use a reviewed [Wheel Relay 0.2.0 release wheel](https://github.com/Foxy9795/developer-compatibility-db/releases/tag/wheel-relay-v0.2.0)
  and its independently approved runtime dependencies in a separate tool environment.
  The published wheel_relay-0.2.0-py3-none-any.whl SHA-256 is
  420a055a7ed58ab849a5f836f8042b38d2fc3d8d4cd9d2ac6641a80518b178b5.
  Check it against the release checksum. The example does not install its own tooling.
- Use the [v2.32.0 upstream requirements](https://github.com/kubernetes-sigs/kubespray/blob/v2.32.0/requirements.txt)
  for the release of interest as the independent root contract. On a matching controller,
  resolve or obtain a complete, flattened, transitive lock with your existing trusted
  process. Have the lock owner review the pinned roots, exact dependency versions,
  and artifact hashes before transfer. In Wheel Relay's JSON lock, entries come from
  approved name/version/SHA-256 pins, not hashes copied from the received bundle;
  see the [stable lock example](../../tools/wheel-relay/README.md).
- Use the staged wheelhouse from your normal trusted mirror process. Source distributions
  and builds are outside this example. Do not point it at a mutable mirror during
  refresh. The exact input requirements, controller receipt, and lock can contain
  operational metadata; use them only within the intended transfer boundary.
- Record the target profile and marker receipt together using the reviewed tool on the
  representative controller interpreter. Get both through your approved out-of-band
  publisher handoff. Capturing markers on an unrelated publisher does not establish the
  destination environment. The [Kubespray Ansible compatibility table](https://github.com/kubernetes-sigs/kubespray/blob/v2.32.0/docs/ansible/ansible.md#ansible-python-compatibility)
  lists Python 3.11–3.13 for the Ansible Core 2.19 series; only Linux CPython 3.12 was
  exercised here.

    # Representative controller, not an unrelated publisher
    wheel-relay target --output controller.json
    wheel-relay marker-env --output controller-markers.json

    # Publisher with an already installed, independently verified Wheel Relay 0.2.0
    bash examples/kubespray-publisher/check-before-transfer.sh \
      /scratch/staged-wheelhouse /scratch/approved.lock.json \
      /scratch/controller.json /scratch/controller-markers.json /scratch/new-preflight

Use a new path beneath a scratch directory you control. Retain the independently
approved lock and target separately for verification on the receiver. After success,
review the local JSON receipt, then transfer the package bundle under ready/bundle
using your existing process. Files under pending are ineligible for transfer: the
script leaves them for local diagnosis if any command fails, and never reuses or
deletes the publisher's scratch. Do not publish the local logs or receipts.

## What the check establishes

Structural verification proves the selected wheel artifacts matched the approved
hashes and target for this bundle. The separate check-deps receipt evaluates declared
**base metadata** and marker-active dependencies represented in the intended wheel set.
It does not prove that the approved list included every Kubespray requirement, handle
arbitrary extras/sdists, check runtime imports or system libraries, or replace a
receiver-side disconnected install and pip check.
See [Kubespray's offline Python package guidance](https://github.com/kubernetes-sigs/kubespray/blob/v2.32.0/docs/operations/offline-environment.md#install-kubespray-python-packages)
for the existing platform-specific mirror and installation choices.

| Cached, reviewed Linux CPython 3.12 rehearsal | Structural verify | No-deps pip dry run | Publisher metadata audit | Full pip offline dry run |
| --- | --- | --- | --- | --- |
| Complete 14-wheel v2.32.0 fixture | Pass | Not rerun | Pass: 9 active edges, runtime not proven | Not rerun |
| 13-wheel control, missing a declared dependency | Pass | Pass | Exit 1, missing resolvelib required by ansible-core | Exit 1, missing resolvelib |

The negative control intentionally made a **separate scratch copy** of an
independently approved 14-entry lock and omitted its resolvelib entry before
building a new test bundle. This models an incomplete set, not damage in transport.
If you reproduce it, never edit the original approved lock or transfer the negative
bundle. For the pip comparison, use the representative interpreter and the pinned
upstream requirements as -r input. Invoke pip install --dry-run --ignore-installed
--no-index --only-binary=:all: --find-links WHEEL_DIR -r REQUIREMENTS; add --no-deps for
the insufficient control, not as a recommended resolver mode.
No clusters or operator data were used. No live deployment or downstream adoption
is established by this example.
