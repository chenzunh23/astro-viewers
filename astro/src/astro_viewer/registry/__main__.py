"""Agent-facing client for the live local registry; never launches science jobs."""

import argparse
import json
from urllib.request import Request, urlopen
from urllib.parse import urlencode


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default="http://127.0.0.1:8770")
    sub = p.add_subparsers(dest="command", required=True)
    register = sub.add_parser("register")
    register.add_argument("--spec", required=True)
    register.add_argument("--dry-run", action="store_true")
    register.add_argument("--expected-version", type=int)
    report = sub.add_parser("register-report")
    report.add_argument("--spec", required=True)
    report.add_argument("--dry-run", action="store_true")
    reports = sub.add_parser("reports")
    reports.add_argument("--checkpoint-id")
    reports.add_argument("--model-id")
    reports.add_argument("--archived", action="store_true")
    reports.add_argument("--offset", type=int, default=0)
    bundle = sub.add_parser("register-bundle")
    bundle.add_argument("--run-id", required=True)
    bundle.add_argument("--path", required=True)
    bundle.add_argument("--dry-run", action="store_true")
    status = sub.add_parser("status")
    status.add_argument("--id")
    refresh = sub.add_parser("refresh")
    refresh.add_argument("--id")
    for command in ("pause", "resume"):
        q = sub.add_parser(command)
        q.add_argument("--id", required=True)
        q.add_argument("--version", type=int, required=True)
    a = p.parse_args()
    body = None
    if a.command in ("register", "register-report"):
        with open(a.spec) as f:
            spec = json.load(f)
        endpoint = "register" if a.command == "register" else "reports"
        body = dict(spec=spec, dry_run=a.dry_run)
        if a.command == "register":
            body["expected_version"] = a.expected_version
    elif a.command == "reports":
        endpoint = "reports?" + urlencode(
            {
                k: v
                for k, v in dict(
                    checkpoint_id=a.checkpoint_id,
                    model_id=a.model_id,
                    archived="true" if a.archived else None,
                    offset=a.offset,
                ).items()
                if v is not None
            }
        )
    elif a.command == "register-bundle":
        endpoint = "bundle"
        body = dict(run_id=a.run_id, path=a.path, dry_run=a.dry_run)
    elif a.command == "refresh":
        endpoint = "refresh"
        body = {"id": a.id}
    elif a.command in ("pause", "resume"):
        endpoint = "pause"
        body = {"id": a.id, "paused": a.command == "pause", "version": a.version}
    else:
        endpoint = "overview"
    request = Request(
        a.url + "/api/registry/" + endpoint,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=120) as r:
        result = json.load(r)
    if a.command == "status":
        result = [x for x in result["registrations"] if not a.id or x["id"] == a.id]
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
