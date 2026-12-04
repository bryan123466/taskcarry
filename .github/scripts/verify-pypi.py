"""Check that the tag, release manifest and Python distributions identify one build."""
import argparse
import hashlib
import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


def check_index(version, server_name, expected):
    url = f"https://pypi.org/pypi/taskcarry/{version}/json"
    for attempt in range(10):
        try:
            with urlopen(url, timeout=15) as response:
                release = json.load(response)
            files = {row["filename"]: row["digests"]["sha256"] for row in release["urls"]}
            if expected.keys() <= files.keys():
                break
        except (HTTPError, URLError) as error:
            if isinstance(error, HTTPError) and error.code != 404 and error.code < 500:
                raise
        if attempt == 9:
            raise SystemExit("The two distributions have not appeared on PyPI.")
        time.sleep(5)
    marker = f"<!-- mcp-name: {server_name} -->"
    if (release["info"]["version"] != version or marker not in release["info"]["description"].splitlines()
            or files != expected):
        raise SystemExit("The public PyPI description or distribution hashes differ from the release.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--directory", type=Path)
    mode.add_argument("--pypi", action="store_true")
    args = parser.parse_args()
    server = json.loads(Path("server.json").read_text("utf-8"))
    manifest = json.loads(args.manifest.read_text("utf-8"))
    version = server["version"]
    if (os.environ["GITHUB_REF_NAME"] != f"v{version}" or manifest["version"] != version
            or manifest["source_commit"] != os.environ["GITHUB_SHA"]):
        raise SystemExit("The tag, commit and release manifest must match server.json.")
    names = {f"taskcarry-{version}-py3-none-any.whl", f"taskcarry-{version}.tar.gz"}
    expected = {row["name"]: row["sha256"] for row in manifest["artifacts"] if row["name"] in names}
    if expected.keys() != names:
        raise SystemExit("The release manifest must include the wheel and sdist.")
    if args.pypi:
        check_index(version, server["name"], expected)
    else:
        actual = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in args.directory.iterdir()}
        if actual != expected:
            raise SystemExit("The files selected for upload differ from the release manifest.")
    print(f"Verified both Python distributions for {version}.")


if __name__ == "__main__":
    main()
