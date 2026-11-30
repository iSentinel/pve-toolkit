#!/usr/bin/python3
"""Upload release files to the GitLab Generic Package Registry."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen


def _required(value: str | None, name: str) -> str:
    """Return a required CI value or fail with a clear message."""
    if not value:
        raise ValueError(f"Missing required GitLab value: {name}")
    return value


def upload(path: Path, api: str, project: str, token: str, package: str, version: str) -> None:
    """Upload one file to the GitLab Generic Package Registry."""
    parts = [quote(project, safe=""), quote(package, safe=""), quote(version, safe=""), quote(path.name, safe="")]
    url = f"{api.rstrip('/')}/projects/{parts[0]}/packages/generic/{parts[1]}/{parts[2]}/{parts[3]}"
    request = Request(url, data=path.read_bytes(), method="PUT", headers={"JOB-TOKEN": token})
    with urlopen(request, timeout=120) as response:
        if response.status not in {200, 201}:
            raise RuntimeError(f"GitLab upload failed for {path.name}: HTTP {response.status}")


def main() -> int:
    """Upload selected release files using protected GitLab CI credentials."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--package", default="pve-toolkit")
    parser.add_argument("--version", default=os.environ.get("CI_COMMIT_TAG", "").lstrip("v"))
    args = parser.parse_args()
    api = _required(os.environ.get("CI_API_V4_URL"), "CI_API_V4_URL")
    project = _required(os.environ.get("CI_PROJECT_ID"), "CI_PROJECT_ID")
    token = _required(os.environ.get("CI_JOB_TOKEN"), "CI_JOB_TOKEN")
    version = _required(args.version, "package version")
    for path in args.files:
        upload(path, api, project, token, args.package, version)
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
