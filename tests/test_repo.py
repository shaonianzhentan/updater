"""Tests for the repository helpers. No Home Assistant is required."""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tarfile
import tempfile
import types
import unittest

COMPONENT_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "custom_components", "updater")
)


def _load_repo_module():
    """Load const.py and repo.py as a stand-alone package."""
    package = types.ModuleType("updater_pkg")
    package.__path__ = [COMPONENT_DIR]
    sys.modules["updater_pkg"] = package
    for name in ("const", "repo"):
        spec = importlib.util.spec_from_file_location(
            f"updater_pkg.{name}", os.path.join(COMPONENT_DIR, f"{name}.py")
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[f"updater_pkg.{name}"] = module
        spec.loader.exec_module(module)
    return sys.modules["updater_pkg.repo"]


repo = _load_repo_module()

LIVE = os.environ.get("UPDATER_LIVE") == "1"

SHA_MAIN = "a" * 40
SHA_DEV = "b" * 40


def _pkt(payload: bytes) -> bytes:
    return f"{len(payload) + 4:04x}".encode() + payload


def _build_archive(path: str, root: str = "updater-dev") -> None:
    files = {
        f"{root}/custom_components/demo/manifest.json": json.dumps(
            {"domain": "demo", "name": "Demo", "version": "1.2.3"}
        ),
        f"{root}/custom_components/demo/__init__.py": "",
        f"{root}/custom_components/demo/translations/en.json": "{}",
        f"{root}/README.md": "hello",
    }
    with tarfile.open(path, "w:gz") as archive:
        for name, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


class RepoUrlTests(unittest.TestCase):
    def test_full_url(self):
        self.assertEqual(
            repo.parse_repo_url("https://github.com/shaonianzhentan/updater"),
            ("shaonianzhentan", "updater"),
        )
        self.assertEqual(
            repo.parse_repo_url("https://github.com/shaonianzhentan/updater.git"),
            ("shaonianzhentan", "updater"),
        )
        self.assertEqual(
            repo.parse_repo_url("https://github.com/shaonianzhentan/updater/"),
            ("shaonianzhentan", "updater"),
        )

    def test_invalid_urls(self):
        for value in (
            "shaonianzhentan/updater",
            "http://github.com/shaonianzhentan/updater",
            "https://github.com/shaonianzhentan/updater/tree/dev/custom_components/updater",
            "https://gitee.com/shaonianzhentan/updater",
            "",
        ):
            with self.assertRaises(repo.InvalidRepoError, msg=value):
                repo.parse_repo_url(value)


class MirrorTests(unittest.TestCase):
    def test_direct(self):
        self.assertEqual(repo.resolve_mirror_prefix("直连（GitHub 官方）"), "")

    def test_presets(self):
        self.assertEqual(repo.resolve_mirror_prefix("ghfast.top"), "https://ghfast.top/")

    def test_custom(self):
        self.assertEqual(
            repo.resolve_mirror_prefix("自定义", "https://mirror.example.com"),
            "https://mirror.example.com/",
        )

    def test_custom_invalid(self):
        with self.assertRaises(repo.InvalidMirrorError):
            repo.resolve_mirror_prefix("自定义", "")
        with self.assertRaises(repo.InvalidMirrorError):
            repo.resolve_mirror_prefix("自定义", "mirror.example.com")


class RefsParsingTests(unittest.TestCase):
    def test_parse_advertisement(self):
        payload = (
            _pkt(b"# service=git-upload-pack\n")
            + b"0000"
            + _pkt(
                SHA_MAIN.encode()
                + b" refs/heads/main\x00symref=HEAD:refs/heads/main agent=git/2.0\n"
            )
            + _pkt(SHA_DEV.encode() + b" refs/heads/dev\n")
            + b"0000"
        )
        info = repo.parse_refs_payload(payload)
        self.assertEqual(info.branches, ["dev", "main"])
        self.assertEqual(info.default_branch, "main")
        self.assertEqual(info.head("dev"), SHA_DEV)

    def test_fallback_default_branch(self):
        payload = b"0000" + _pkt(SHA_MAIN.encode() + b" refs/heads/master\n")
        info = repo.parse_refs_payload(payload)
        self.assertEqual(info.default_branch, "master")


class ArchiveTests(unittest.TestCase):
    def test_list_extract_validate_install(self):
        with tempfile.TemporaryDirectory() as workdir:
            archive = os.path.join(workdir, "source.tar.gz")
            _build_archive(archive)

            self.assertEqual(repo.list_components(archive), ["demo"])

            extracted = repo.extract_component(archive, workdir, "demo")
            manifest = repo.validate_component(extracted, "demo")
            self.assertEqual(manifest["version"], "1.2.3")
            self.assertTrue(os.path.isfile(os.path.join(extracted, "__init__.py")))

            target = os.path.join(workdir, "custom_components", "demo")
            os.makedirs(target)
            with open(os.path.join(target, "stale.py"), "w", encoding="utf-8") as handle:
                handle.write("old")

            repo.install_component(extracted, target)

            self.assertFalse(os.path.exists(os.path.join(target, "stale.py")))
            self.assertTrue(os.path.isfile(os.path.join(target, "manifest.json")))

    def test_domain_mismatch(self):
        with tempfile.TemporaryDirectory() as workdir:
            archive = os.path.join(workdir, "source.tar.gz")
            _build_archive(archive)
            extracted = repo.extract_component(archive, workdir, "demo")
            with self.assertRaises(repo.ComponentError):
                repo.validate_component(extracted, "other")

    def test_unknown_domain(self):
        with tempfile.TemporaryDirectory() as workdir:
            archive = os.path.join(workdir, "source.tar.gz")
            _build_archive(archive)
            with self.assertRaises(repo.ComponentError):
                repo.extract_component(archive, workdir, "missing")


@unittest.skipUnless(LIVE, "set UPDATER_LIVE=1 to run the live GitHub test")
class LiveTests(unittest.TestCase):
    def test_live_repository(self):
        info = repo.fetch_refs("", "shaonianzhentan", "updater")
        self.assertIn("dev", info.branches)
        repo.check_tarball("", "shaonianzhentan", "updater", info.default_branch)

        with tempfile.TemporaryDirectory() as workdir:
            archive = os.path.join(workdir, "source.tar.gz")
            repo.download_tarball(
                "", "shaonianzhentan", "updater", info.head("dev"), archive
            )
            self.assertEqual(repo.list_components(archive), ["updater"])
            extracted = repo.extract_component(archive, workdir, "updater")
            manifest = repo.validate_component(extracted, "updater")
            self.assertEqual(manifest["domain"], "updater")


if __name__ == "__main__":
    unittest.main()
