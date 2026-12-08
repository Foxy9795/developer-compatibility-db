#!/usr/bin/env bash
set -euo pipefail
test "${RUNNER_OS:-}" = Linux
test "${RUNNER_ARCH:-}" = X64
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
readonly source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
readonly work="$(mktemp -d "${RUNNER_TEMP:?}/wheel-relay-tekton.XXXXXX")"
suffix="${work##*.}"
readonly cluster="wr-${suffix,,}"
readonly context="kind-${cluster}"
readonly ns="wheel-relay-e2e-hosted"
export KUBECONFIG="$work/kubeconfig"
mkdir "$work/wheels" "$work/bin"
export PATH="$work/bin:$PATH"

fetch() {
  local url=$1 sha=$2 out=$3
  curl --fail --silent --show-error --location --max-time 90 --retry 2 \
    -H "Accept: ${4:-*/*}" "$url" -o "$out"
  printf '%s  %s\n' "$sha" "$out" | sha256sum -c -
}
readonly image=python@sha256:2986c55feb36e6cae00fa1fefb454283e4b33f35e75ff8bdd123b134130be301
readonly node=kindest/node:v1.35.0@sha256:452d707d4862f52530247495d180205e029056831160e22870e37e3f6c1ac31f
fetch https://github.com/kubernetes-sigs/kind/releases/download/v0.31.0/kind-linux-amd64 eb244cbafcc157dff60cf68693c14c9a75c4e6e6fedaf9cd71c58117cb93e3fa "$work/bin/kind"
chmod +x "$work/bin/kind"
fetch https://github.com/tektoncd/pipeline/releases/download/v1.19.0/release.yaml 2e82bd13e2a297208e82c5119b3a3a0249f20c9f5041b9bb9d3cde584ad5399f "$work/tekton.yaml"
fetch https://api.github.com/repos/Foxy9795/developer-compatibility-db/releases/assets/849774453 420a055a7ed58ab849a5f836f8042b38d2fc3d8d4cd9d2ac6641a80518b178b5 "$work/wheels/wheel_relay-0.2.0-py3-none-any.whl" application/octet-stream
fetch https://files.pythonhosted.org/packages/20/12/38679034af332785aac8774540895e234f4d07f7545804097de4b666afd8/packaging-25.0-py3-none-any.whl 29572ef2b1f17581046b3a2227d5c611fb25ec70ca1ba8554b24b0e69331a484 "$work/wheels/packaging-25.0-py3-none-any.whl"
# Use release kubectl to avoid relying on a potentially skewed runner-supplied client.
fetch https://dl.k8s.io/release/v1.35.0/bin/linux/amd64/kubectl a2e984a18a0c063279d692533031c1eff93a262afcc0afdc517375432d060989 "$work/bin/kubectl"
chmod +x "$work/bin/kubectl"

docker pull "$image"
docker run --rm --network none --read-only --tmpfs /tmp:rw --user "$(id -u):$(id -g)" \
  --env HOME=/tmp --volume "$work:/work" --volume "$source_dir:/fixture:ro" \
  "$image" sh -ec '
    python -m pip --disable-pip-version-check install --no-index --no-deps --no-cache-dir --target /work/relay /work/wheels/*.whl
    export PYTHONPATH=/work/relay PATH="/work/relay/bin:$PATH"
    python /fixture/generate.py --demo-helper /fixture/make_demo.py --runner-image "$1" --namespace "$2" --out /work/generated
    python /fixture/add_runtime.py /work/generated/resources.json /work/wheels "$2"
  ' sh "$image" "$ns"

trap 'kind delete cluster --name "$cluster" --kubeconfig "$KUBECONFIG"' EXIT
kind create cluster --name "$cluster" --image "$node" --kubeconfig "$KUBECONFIG" --wait 3m
k() { kubectl --kubeconfig "$KUBECONFIG" --context "$context" "$@"; }
k apply -f "$work/tekton.yaml"
for component in tekton-pipelines-controller tekton-pipelines-webhook; do
  k -n tekton-pipelines rollout status "deployment/$component" --timeout=240s
done
k wait --for=condition=Established crd/pipelineruns.tekton.dev --timeout=120s
k create namespace "$ns"
k -n "$ns" create -f "$work/generated/resources.json"
k -n "$ns" create -f "$work/generated/runs.json"
k -n "$ns" wait --for=condition=Succeeded=True pipelinerun/wheel-relay-complete --timeout=480s
k -n "$ns" wait --for=condition=Succeeded=False pipelinerun/wheel-relay-incomplete --timeout=480s
python3 "$source_dir/verify.py" --kubeconfig "$KUBECONFIG" --context "$context" --namespace "$ns" --runner-image "$image"
