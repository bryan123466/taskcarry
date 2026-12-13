"""Permit the named public tutorial without opening arbitrary host paths."""
import hashlib
import json
import posixpath
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from scripts.build_trial import (
    FIRST_USE_TEMPLATE, ROOT, __version__, archive_members, build, product_contents,
    reviewed_example_path, screen_content, snapshot,
)


class ExampleReleaseScreenTests(unittest.TestCase):
    def test_product_first_use_and_manifest_resolve_from_the_extracted_root(self):
        source, _ = snapshot()
        version = "taskcarry-" + __version__
        toolkit = "TaskCarry/toolkit/" + version + "/"
        with tempfile.TemporaryDirectory() as temporary:
            wheel = Path(temporary) / "synthetic.whl"
            wheel.write_bytes(b"synthetic wheel bytes")
            product = archive_members(product_contents(source), "product", wheel, None)
            source_zip = archive_members(source, "source", wheel, None)
        outer = "TaskCarry/START_HERE.md"
        self.assertEqual({outer}, {name for name in product if not name.startswith(toolkit)})
        self.assertNotIn(toolkit + FIRST_USE_TEMPLATE, product)
        core_guides = {"README.md", "README.zh-CN.md", "README.zh-TW.md"}
        core_guides.update(f"docs/{language}/{guide}.md" for language in ("en", "zh-CN", "zh-TW")
                           for guide in ("getting-started", "operation-manual", "updating"))
        for path in core_guides:
            with self.subTest(path=path):
                self.assertEqual(product[toolkit + path], source[path])
                with self.assertRaisesRegex(RuntimeError, "complete project onboarding"):
                    product_contents({key: value for key, value in source.items() if key != path})
        members = {name.removeprefix(toolkit): data for name, data in product.items() if name.startswith(toolkit)}
        manifest = json.loads(members.pop("RELEASE_MANIFEST.json"))
        self.assertEqual(manifest["first_use_entry"], {"archive_path": outer, "bytes": len(product[outer]),
                                                       "sha256": hashlib.sha256(product[outer]).hexdigest()})
        self.assertEqual(manifest["files"], [{"path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                                             for path, data in sorted(members.items())])
        checksum, wheel_path = members["SHA256SUMS.txt"].decode().strip().split("  ")
        self.assertEqual(checksum, hashlib.sha256(members[wheel_path]).hexdigest())
        entry = product[outer].decode("utf-8")
        targets = {posixpath.normpath(posixpath.join("TaskCarry", link))
                   for link in re.findall(r'\[[^\]]*\]\(([^)]+)\)', entry)}
        self.assertTrue(targets.issubset(product.keys()))
        example_root = "C:" + "/TaskCarry"
        toolkit_placeholders = {"en": "[toolkit path]", "zh-CN": "[安装包解压路径]", "zh-TW": "[套件解壓縮路徑]"}
        for language in ("en", "zh-CN", "zh-TW"):
            for guide in ("windows-example", "updating"):
                self.assertIn(toolkit + "docs/" + language + "/" + guide + ".md", targets)
            guide = members["docs/" + language + "/windows-example.md"].decode("utf-8")
            first_prompt = next(line for line in guide.splitlines() if line.startswith("> "))
            self.assertIn(first_prompt, entry)
            self.assertIn(toolkit_placeholders[language], first_prompt)
            fallback = members[f"docs/{language}/manual-setup.md"].decode("utf-8")
            controls = re.findall(r"--project '([^']+)'", fallback)
            self.assertTrue(controls)
            self.assertEqual(set(controls), {example_root + "/control"})
        self.assertEqual(set(source_zip), {version + "/" + p for p in (*source, "RELEASE_MANIFEST.json")})

    def test_invalid_simulation_digest_stops_build_before_creating_artifacts(self):
        import json
        read_bytes = Path.read_bytes
        def incorrect_digest(path):
            data = read_bytes(path)
            if path == ROOT / 'examples/vision-drone-governance/simulation/case-manifest.json':
                manifest = json.loads(data)
                manifest['files'][0]['sha256'] = '0' * 64
                data = json.dumps(manifest).encode('utf-8')
            return data
        with tempfile.TemporaryDirectory(prefix='taskcarry-case-digest-') as temporary:
            destination = Path(temporary) / 'product'
            with patch.object(Path, 'read_bytes', incorrect_digest):
                with self.assertRaisesRegex(RuntimeError, 'Simulation manifest differs from packaged bytes'):
                    build(destination, profile='product')
            self.assertFalse(destination.exists())
            self.assertEqual(list(Path(temporary).iterdir()), [])

    def test_only_named_simulation_verifiers_and_ignore_file_are_included(self):
        from scripts import build_trial as release
        with tempfile.TemporaryDirectory(prefix='taskcarry-simulation-membership-') as temporary:
            root = Path(temporary)
            for name in release.REVIEWED_EXAMPLE_RESOURCES | {
                'examples/other/unknown.mjs', 'examples/other/unknown.cjs',
                'examples/other/.gitignore',
                'examples/vision-drone-governance/simulation/local/private.json',
            }:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('synthetic content\n', encoding='utf-8')
            with patch.object(release, 'ROOT', root):
                selected = {p.relative_to(root).as_posix() for p in release.files()}
            self.assertEqual(selected, release.REVIEWED_EXAMPLE_RESOURCES)
        for name in release.REVIEWED_EXAMPLE_RESOURCES:
            with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, 'unreviewed_absolute_path'):
                screen_content({name: ('C:' + '/Users/example/private.txt').encode()})

    def test_private_discovery_inventory_never_enters_release_membership(self):
        from scripts import build_trial as release
        with tempfile.TemporaryDirectory(prefix='taskcarry-private-discovery-') as temporary:
            root = Path(temporary)
            public = root / 'docs/guide.md'
            public.parent.mkdir()
            public.write_text('Public guide\n', encoding='utf-8')
            for parent in (root, root / 'docs', root / 'examples/demo'):
                inventory = parent / '.taskcarry-onboarding/discovery/private/00000001.json'
                inventory.parent.mkdir(parents=True)
                inventory.write_text('{"private_title":"synthetic private inventory"}', encoding='utf-8')
            with patch.object(release, 'ROOT', root):
                selected = {path.relative_to(root).as_posix() for path in release.files()}
            self.assertEqual(selected, {'docs/guide.md'})

    def test_offline_endpoint_cache_and_outbox_never_enter_release_membership(self):
        from scripts import build_trial as release
        with tempfile.TemporaryDirectory(prefix='taskcarry-private-endpoint-') as temporary:
            root = Path(temporary)
            public = root / 'docs/guide.md'
            public.parent.mkdir()
            public.write_text('Public guide\n', encoding='utf-8')
            private_names = []
            for parent in (root, root / 'docs', root / 'examples/demo'):
                for name in ('connection.json', 'cache/view.json', 'receipts/reply.json',
                             'plans/selected.json', 'outbox/reply.tcpack'):
                    target = parent / '.taskcarry-endpoint' / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(b'Synthetic private member state')
                    private_names.append(target.relative_to(root).as_posix())
            with patch.object(release, 'ROOT', root):
                selected = {path.relative_to(root).as_posix() for path in release.files()}
            self.assertEqual(selected, {'docs/guide.md'})
            self.assertFalse(any(release._allowed_committed_path(name) for name in private_names))

    def test_old_download_link_stops_build_before_creating_artifacts(self):
        read_bytes = Path.read_bytes
        def stale_entry(path):
            data = read_bytes(path)
            if path == ROOT / 'START_HERE.md':
                # Official tags and locally supplied candidate filenames both carry the version.
                current = __version__.encode()
                self.assertIn(current, data)
                data = data.replace(current, b'0.0.0rc1')
            return data
        with tempfile.TemporaryDirectory(prefix='taskcarry-download-guard-') as temporary:
            destination = Path(temporary) / 'product'
            with patch.object(Path, 'read_bytes', stale_entry):
                with self.assertRaisesRegex(RuntimeError, 'download entry must match'):
                    build(destination, profile='product')
            self.assertFalse(destination.exists())
            self.assertEqual(list(Path(temporary).iterdir()), [])

    def test_missing_update_route_stops_build_before_creating_artifacts(self):
        read_bytes = Path.read_bytes
        def missing_route(path):
            data = read_bytes(path)
            if path == ROOT / 'START_HERE.md':
                data = data.replace(b'](docs/zh-TW/updating.md)', b'](docs/zh-TW/windows-example.md)')
            return data
        with tempfile.TemporaryDirectory(prefix='taskcarry-update-route-') as temporary:
            destination = Path(temporary) / 'product'
            with patch.object(Path, 'read_bytes', missing_route):
                with self.assertRaisesRegex(RuntimeError, 'both user routes'):
                    build(destination, profile='product')
            self.assertFalse(destination.exists())
            self.assertEqual(list(Path(temporary).iterdir()), [])

    def test_product_document_links_resolve_inside_the_download(self):
        contents = product_contents(snapshot()[0])
        failures = []
        for name, data in contents.items():
            if not name.endswith(('.md', '.html')):
                continue
            text = data.decode('utf-8-sig')
            links = re.findall(r'\[[^\]]*\]\(([^)]+)\)', text)
            links += re.findall(r'(?:href|src)=[\"\x27]([^\"\x27]+)', text)
            for link in links:
                link = link.split(' "', 1)[0].strip('<>')
                parsed = urlsplit(link)
                if parsed.scheme or parsed.netloc or not parsed.path:
                    continue
                target = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(parsed.path)))
                if target not in contents and not any(p.startswith(target.rstrip('/') + '/') for p in contents):
                    failures.append((name, link))
        self.assertEqual(failures, [], 'Downloaded user documentation must not link to excluded maintenance files')

    def test_only_named_tutorial_resources_allow_the_synthetic_root(self):
        root = "C:" + "/TaskCarry"
        for name in ("docs/en/windows-example.md", "docs/zh-CN/windows-example.md", "docs/zh-TW/windows-example.md",
                     "docs/en/manual-setup.md", "docs/zh-CN/manual-setup.md", "docs/zh-TW/manual-setup.md",
                     "docs/en/user-feedback-examples.md", "docs/zh-CN/user-feedback-examples.md", "docs/zh-TW/user-feedback-examples.md",
                     "examples/windows_quickstart/bootstrap.py"):
            for path in (root, root + "/runtime/Scripts/python.exe", root + "/control/"):
                with self.subTest(name=name, path=path):
                    self.assertTrue(reviewed_example_path(name, path))
                    screen_content({name: path.encode()})
        with self.assertRaises(RuntimeError):
            screen_content({"taskcarry/core.py": root.encode()})

    def test_other_roots_and_escapes_remain_rejected(self):
        root = "C:" + "/TaskCarry"
        for path in (root + "Other/file.md", root + "/../private.md",
                     root + "/./private.md", root + "/control/../../private.md",
                     "D:" + "/TaskCarry", "C:" + "/Users/example/private.md"):
            for name in ("docs/en/windows-example.md", "docs/en/user-feedback-examples.md",
                         "docs/zh-CN/user-feedback-examples.md", "docs/zh-TW/user-feedback-examples.md"):
                with self.subTest(name=name, path=path), self.assertRaises(RuntimeError):
                    screen_content({name: path.encode()})

    def test_complete_quoted_paths_and_standalone_lines_are_allowed(self):
        root = "C:" + "/TaskCarry"
        path = root + "/runtime/Scripts/python.exe"
        for text in ("Use `" + path + "` now.", "& '" + path + "' -m taskcarry",
                     'Run "' + path + '" next.', "  " + path + "  \r\n"):
            with self.subTest(text=text):
                screen_content({"docs/en/windows-example.md": text.encode()})

    def test_quoted_paths_are_checked_in_full_including_spaces_and_parentheses(self):
        root = "C:" + "/TaskCarry"
        for path in (root + "/with space/../../Users/example/private.md",
                     root + "/(scratch)/../../Users/example/private.md"):
            for quote in ('"', "'", "`"):
                with self.subTest(path=path, quote=quote), self.assertRaisesRegex(RuntimeError, "unreviewed_absolute_path"):
                    screen_content({"docs/en/windows-example.md": (quote + path + quote).encode()})

    def test_unquoted_paths_cannot_allow_a_truncated_prefix(self):
        root = "C:" + "/TaskCarry"
        for text in (root + "/with space/../../Users/example/private.md",
                     root + "/(scratch)/../../Users/example/private.md",
                     "Use " + root + "/control here.",
                     "Use " + root + "; this is an unquoted narrative path."):
            with self.subTest(text=text), self.assertRaisesRegex(RuntimeError, "unreviewed_absolute_path"):
                screen_content({"docs/en/windows-example.md": text.encode()})

    def test_secret_and_private_token_screens_still_apply_to_tutorial(self):
        root = "C:" + "/TaskCarry"
        with self.assertRaises(RuntimeError):
            screen_content({"docs/en/windows-example.md": (root + " PRIVATE_TOKEN").encode()},
                           ["PRIVATE_TOKEN"])
        with self.assertRaises(RuntimeError):
            screen_content({"docs/en/windows-example.md": (root + " sk-" + "a" * 40).encode()})

    def test_reviewed_image_cannot_be_replaced_or_allow_other_binary_assets(self):
        for name in ("docs/assets/workspace-sidebar-example.png", "taskcarry/board_assets/taskcarry-icon.ico"):
            with self.subTest(name=name):
                path = Path(__file__).resolve().parents[1] / name
                content = path.read_bytes()
                screen_content({name: content})
                with self.assertRaisesRegex(RuntimeError, "reviewed_asset_changed"):
                    screen_content({name: content + b"unreviewed change"})
                with self.assertRaisesRegex(RuntimeError, "unexpected_binary"):
                    screen_content({str(Path(name).with_stem("unreviewed").as_posix()): content})


if __name__ == "__main__":
    unittest.main()
