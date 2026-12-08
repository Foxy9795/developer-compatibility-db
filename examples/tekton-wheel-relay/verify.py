"""Read the real Kubernetes outcomes of the two named Tekton PipelineRuns."""
import argparse
import json
import subprocess


def kubectl(config, context, ns, *args):
    return subprocess.check_output(
        ["kubectl", "--kubeconfig", config, "--context", context, "-n", ns, *args],
        text=True,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kubeconfig", required=True)
    p.add_argument("--context", required=True)
    p.add_argument("--namespace", required=True)
    p.add_argument("--runner-image", required=True)
    a = p.parse_args()
    if not a.namespace.startswith("wheel-relay-e2e-"):
        p.error("require an isolated test namespace")
    cases = {
        "complete": ("True", 0),
        "incomplete": ("False", 1),
    }
    for case, (expected_condition, expected_exit) in cases.items():
        name = f"wheel-relay-{case}"
        sub = lambda *args: kubectl(a.kubeconfig, a.context, a.namespace, *args)
        run = json.loads(sub("get", "pipelinerun", name, "-o", "json"))
        matched = [c for c in run["status"]["conditions"] if c["type"] == "Succeeded"]
        if len(matched) != 1 or matched[0]["status"] != expected_condition:
            raise ValueError(f"{case}: unexpected PipelineRun condition: {matched!r}")
        tasks = json.loads(sub("get", "taskrun", "-l", f"tekton.dev/pipelineRun={name}",
                               "-o", "json"))["items"]
        if len(tasks) != 1 or not any(
            parent["uid"] == run["metadata"]["uid"]
            for parent in tasks[0]["metadata"].get("ownerReferences", [])
        ):
            raise ValueError(f"{case}: cannot establish unique owning PipelineRun")
        pod_name = tasks[0]["status"]["podName"]
        pod = json.loads(sub("get", "pod", pod_name, "-o", "json"))
        if not any(ref["uid"] == tasks[0]["metadata"]["uid"]
                   for ref in pod["metadata"].get("ownerReferences", [])):
            raise ValueError(f"{case}: cannot establish Pod ownership")
        stage = next(c for c in pod["status"]["containerStatuses"] if c["name"] == "step-stage-fixture")
        if stage["state"]["terminated"]["exitCode"] != 0:
            raise ValueError(f"{case}: staging did not succeed")
        step = "step-check-dependencies"
        container = next(c for c in pod["spec"]["containers"] if c["name"] == step)
        status = next(c for c in pod["status"]["containerStatuses"] if c["name"] == step)
        if container["image"] != a.runner_image:
            raise ValueError(f"{case}: expected tested runner image not present")
        observed_exit = status["state"]["terminated"]["exitCode"]
        if observed_exit != expected_exit:
            raise ValueError(f"{case}: exit {observed_exit!r}, expected {expected_exit!r}")
        log = sub("logs", pod_name, "-c", step).strip()
        if case == "complete":
            receipt = json.loads(log)
            if receipt["runtime_proven"] is not False or receipt["active_dependency_edges"] != 1:
                raise ValueError(f"{case}: unexpected successful receipt: {log}")
        elif "missing required relay-demo-dep==1.0" not in log:
            raise ValueError(f"{case}: pipeline failed for the wrong reason: {log}")
        print(f"{case}: PipelineRun Succeeded={expected_condition}; check exit={observed_exit}")
        print(log)


if __name__ == "__main__":
    main()
