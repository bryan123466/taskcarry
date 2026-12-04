"""Keep the published entrypoint, package version and ownership proof in sync."""
import json
from pathlib import Path
import tomllib
import unittest

from taskcarry import __version__


ROOT = Path(__file__).resolve().parents[1]


class DiscoveryMetadataTests(unittest.TestCase):
    def test_registry_name_package_and_launcher(self):
        server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        package, = server["packages"]
        self.assertIn(f'<!-- mcp-name: {server["name"]} -->', readme.splitlines())
        self.assertEqual(server["version"], __version__)
        self.assertEqual(package["version"], project["version"])
        self.assertEqual(package["version"], server["version"])
        self.assertEqual(package["identifier"], project["name"])
        self.assertIn(package["identifier"], project["scripts"])
        self.assertEqual(package["registryType"], "pypi")
        self.assertEqual(package["transport"]["type"], "stdio")
        control, action = package["packageArguments"]
        self.assertEqual((control["type"], control["name"], control["format"], control["isRequired"]),
                         ("named", "--project", "filepath", True))
        self.assertEqual((action["type"], action["value"]), ("positional", "mcp"))
