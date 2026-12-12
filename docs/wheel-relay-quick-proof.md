# Wheel Relay 0.3.1: prove a two-wheel bundle

Start in a fresh active Python 3.11+ virtual environment. Installation requires
package-index access; the synthetic demo wheel files and the proof do not.
Wheel Relay's runtime dependency is `packaging`. Downloading its wheel by
itself is not an offline installation plan.

    python -m pip install "wheel-relay==0.3.1"
    wheel-relay --version
    python -m pip check

From the corresponding Developer Compatibility DB source checkout root, use
the checked-in demo fixture. `relay-lesson` must not already exist. These
commands use a POSIX shell and require Linux with working `unshare -Urn` for
the proof:

    set -e
    mkdir relay-lesson
    python tools/wheel-relay/examples/make_demo.py relay-lesson/source
    wheel-relay target --output relay-lesson/target.json
    wheel-relay bundle --wheelhouse relay-lesson/source/wheelhouse --lock relay-lesson/source/trusted-lock.json --target relay-lesson/target.json --output relay-lesson/bundle
    mv relay-lesson/bundle "relay-lesson/moved bundle"
    wheel-relay verify --bundle "relay-lesson/moved bundle" --trusted-lock relay-lesson/source/trusted-lock.json
    wheel-relay prove --bundle "relay-lesson/moved bundle" --trusted-lock relay-lesson/source/trusted-lock.json --smoke-import relay_demo_app --receipt relay-lesson/proof.json

The receipt should report `network_isolated: true`, `pip_check: pass`, the
two installed packages, and a successful smoke import. The result covers
this Linux interpreter, not every target. Test the negative control in a
disposable copy:

    cp -r "relay-lesson/moved bundle" relay-lesson/incomplete
    rm relay-lesson/incomplete/wheels/relay_demo_dep-1.0-py3-none-any.whl
    wheel-relay verify --bundle relay-lesson/incomplete --trusted-lock relay-lesson/source/trusted-lock.json

Verification must exit nonzero and identify the missing wheel. Do not modify
your trust inputs to make a broken bundle pass. Run cross-platform
`verify` to check files and use native Linux `prove` when you need network
isolation; `prove --isolation pip` is explicitly weaker. A file/layout check
or target dependency audit is not a successful installation on a deployment target.
