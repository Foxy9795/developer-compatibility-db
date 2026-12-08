"""Build, render and apply exact-input release evidence."""
import hashlib
import html
import json
from pathlib import Path


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def evidence(issues, baseline_hash, candidate_hash):
    rows = []
    for issue in issues:
        stable = json.dumps(issue, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        rows.append({**issue, "id": sha256(stable.encode("ascii"))})
    return {"report_version": 1, "status": "blocked" if rows else "pass",
            "baseline_sha256": baseline_hash, "candidate_sha256": candidate_hash,
            "issues": rows, "approved": []}


def apply_policy(report, path, unique_json):
    with Path(path).open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("approval policy exceeds 1 MiB")
    policy = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_json)
    if (type(policy) is not dict or
            set(policy) != {"report_version", "baseline_sha256", "candidate_sha256", "approvals"}):
        raise ValueError("invalid approval policy fields")
    if type(policy["report_version"]) is not int or policy["report_version"] != report["report_version"]:
        raise ValueError("unsupported approval policy report_version")
    for label in ("baseline_sha256", "candidate_sha256"):
        if policy[label] != report[label]:
            raise ValueError(f"approval policy {label} does not match this input")
    if not isinstance(policy["approvals"], list):
        raise ValueError("approval policy approvals must be a list")
    findings = {i["id"]: i for i in report["issues"]}
    approvals = {}
    for approval in policy["approvals"]:
        if type(approval) is not dict or set(approval) != {"id", "reason"}:
            raise ValueError("invalid approval entry fields")
        key, reason = approval["id"], approval["reason"]
        if (not isinstance(key, str) or key not in findings or key in approvals or
                not isinstance(reason, str) or not reason.strip() or len(reason) > 500):
            raise ValueError("unknown, duplicate or incomplete approval entry")
        approvals[key] = reason.strip()
    report["approved"] = [{**i, "reason": approvals[i["id"]]} for i in report["issues"]
                          if i["id"] in approvals]
    report["issues"] = [i for i in report["issues"] if i["id"] not in approvals]
    report["status"] = "blocked" if report["issues"] else "pass"


def readable(text):
    return html.escape(ascii(text)[1:-1]).replace("|", "&#124;")


def render(report, output):
    if output == "json":
        return json.dumps(report, ensure_ascii=True, indent=2)
    if output == "markdown":
        body = ["# API Breakcheck release evidence", "", "**Status:** " + report["status"].upper()]
        if report["status"] == "unsupported":
            return "\n".join(body + ["", f"<code>{readable(report['error'])}</code>"])
        body += ["", f"- Baseline SHA-256: <code>{report['baseline_sha256']}</code>",
                 f"- Candidate SHA-256: <code>{report['candidate_sha256']}</code>"]
        for heading, key in (("Open findings", "issues"), ("Approved findings", "approved")):
            body += ["", f"## {heading} ({len(report[key])})"]
            for item in report[key]:
                body += ["", f"- {item['severity']} / {item['rule']} at <code>{readable(item['location'])}</code>",
                         f"  - <code>{readable(item['detail'])}</code>", f"  - ID: <code>{item['id']}</code>"]
                if "reason" in item:
                    body.append(f"  - Approval: <code>{readable(item['reason'])}</code>")
        body += ["", "A pass applies only to the documented checks, not all consumer behavior."]
        return "\n".join(body)
    if report["status"] == "unsupported":
        return f"NOT CHECKED: {ascii(report['error'])}"
    lines = [f"{ascii(i['location'])} [{i['severity']}/{i['rule']}] {ascii(i['detail'])}"
             for i in report["issues"]]
    lines.extend(f"APPROVED {ascii(i['location'])} [{i['rule']}] {ascii(i['reason'])}"
                 for i in report["approved"])
    if report["status"] == "pass":
        lines.append("PASS: no blocking changes detected within supported scope."
                     if not report["approved"] else "PASS: all findings explicitly approved for these exact inputs.")
    return "\n".join(lines)
