#!/usr/bin/env python3
"""Tests for dsm. Run: ./test.sh   (or: python3 -m unittest discover -s tests)"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DSM = REPO / "bin" / "dsm"


def load_dsm():
    """Import bin/dsm (no .py extension) as a module named `dsm_mod`."""
    loader = importlib.machinery.SourceFileLoader("dsm_mod", str(DSM))
    spec = importlib.util.spec_from_loader("dsm_mod", loader)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    # dataclasses resolves the module through sys.modules during class creation
    sys.modules["dsm_mod"] = mod
    loader.exec_module(mod)
    return mod


dsm = load_dsm()


class FakeRoot:
    """A scratch Debian root to exercise read/write paths without root."""

    def __init__(self, codename: str = "bookworm", content: str | None = None) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "etc/apt").mkdir(parents=True)
        (self.root / "etc/os-release").write_text(
            f"ID=debian\nVERSION_CODENAME={codename}\n", "utf-8"
        )
        self.sources = self.root / "etc/apt/sources.list"
        self.sources.write_text(
            content
            if content is not None
            else "deb http://deb.debian.org/debian bookworm main\n",
            "utf-8",
        )

    def cleanup(self) -> None:
        self._tmp.cleanup()


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(DSM), *args],
        capture_output=True,
        text=True,
        timeout=120,
    )


class TestDetection(unittest.TestCase):
    def test_detect_codename(self) -> None:
        fr = FakeRoot("trixie")
        try:
            d = dsm.detect_distro(fr.root, None)
            self.assertEqual(d.codename, "trixie")
            self.assertEqual(d.id, "debian")
        finally:
            fr.cleanup()

    def test_codename_override(self) -> None:
        fr = FakeRoot("trixie")
        try:
            d = dsm.detect_distro(fr.root, "bookworm")
            self.assertEqual(d.codename, "bookworm")
        finally:
            fr.cleanup()

    def test_current_mirror_official(self) -> None:
        fr = FakeRoot()
        try:
            d = dsm.detect_distro(fr.root, None)
            key = dsm.current_mirror_key(d, dsm.all_mirrors())
            self.assertEqual(key, "official")
        finally:
            fr.cleanup()

    def test_current_mirror_unknown(self) -> None:
        fr = FakeRoot(content="deb http://mirror.nowhere.invalid/debian bookworm main\n")
        try:
            d = dsm.detect_distro(fr.root, None)
            key = dsm.current_mirror_key(d, dsm.all_mirrors())
            self.assertTrue(key is not None and key.startswith("custom:"))
        finally:
            fr.cleanup()

    def test_extract_urls_handles_deb822(self) -> None:
        text = (
            "Types: deb\n"
            "URIs: https://mirrors.tuna.tsinghua.edu.cn/debian\n"
            "Suites: trixie\n"
        )
        urls = dsm._extract_urls(text)
        self.assertEqual(urls, ["https://mirrors.tuna.tsinghua.edu.cn/debian/"])


class TestGenerate(unittest.TestCase):
    def _gen(self, key: str = "tuna", codename: str = "bookworm") -> str:
        distro = dsm.Distro(id="debian", codename=codename, root=Path("/"))
        return dsm.generate_sources(distro, dsm.BUILTIN_MIRRORS[key])

    def test_all_suites_present(self) -> None:
        out = self._gen()
        for suite in ("bookworm", "bookworm-updates", "bookworm-backports"):
            self.assertIn(f"tuna.tsinghua.edu.cn/debian/ {suite} ", out)
        self.assertIn("bookworm-security", out)

    def test_deb_and_deb_src(self) -> None:
        out = self._gen()
        self.assertIn("deb https://", out)
        self.assertIn("deb-src https://", out)

    def test_components(self) -> None:
        self.assertIn("main non-free-firmware", self._gen())

    def test_security_uses_security_host(self) -> None:
        out = self._gen()
        sec = [l for l in out.splitlines() if "security" in l and not l.startswith("#")]
        self.assertTrue(sec)
        for line in sec:
            self.assertIn("debian-security", line)

    def test_roundtrip_detect(self) -> None:
        """Generated content must be recognized as the same mirror."""
        fr = FakeRoot()
        try:
            distro = dsm.detect_distro(fr.root, None)
            content = dsm.generate_sources(distro, dsm.BUILTIN_MIRRORS["ustc"])
            fr.sources.write_text(content, "utf-8")
            self.assertEqual(dsm.current_mirror_key(distro, dsm.all_mirrors()), "ustc")
        finally:
            fr.cleanup()


class TestCli(unittest.TestCase):
    def test_list_json(self) -> None:
        fr = FakeRoot()
        try:
            r = run("--root", str(fr.root), "--json", "list")
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data["codename"], "bookworm")
            self.assertEqual(data["current"], "official")
            keys = {m["key"] for m in data["mirrors"]}
            self.assertIn("tuna", keys)
            self.assertIn("official", keys)
        finally:
            fr.cleanup()

    def test_use_dry_run_writes_nothing(self) -> None:
        fr = FakeRoot()
        try:
            before = fr.sources.read_text()
            r = run("--root", str(fr.root), "use", "aliyun", "--dry-run")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("aliyun", r.stdout)
            self.assertEqual(fr.sources.read_text(), before)
            self.assertEqual(list(fr.root.glob("etc/apt/*dsm-bak*")), [])
        finally:
            fr.cleanup()

    def test_use_writes_and_backs_up(self) -> None:
        fr = FakeRoot()
        try:
            r = run("--root", str(fr.root), "use", "ustc")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("mirrors.ustc.edu.cn", fr.sources.read_text())
            baks = list(fr.root.glob("etc/apt/sources.list.dsm-bak.*"))
            self.assertEqual(len(baks), 1)
            self.assertIn("deb.debian.org", baks[0].read_text())
        finally:
            fr.cleanup()

    def test_restore(self) -> None:
        fr = FakeRoot()
        try:
            original = fr.sources.read_text()
            self.assertEqual(run("--root", str(fr.root), "use", "ustc").returncode, 0)
            self.assertEqual(run("--root", str(fr.root), "restore").returncode, 0)
            self.assertEqual(fr.sources.read_text(), original)
        finally:
            fr.cleanup()

    def test_current_command(self) -> None:
        fr = FakeRoot()
        try:
            run("--root", str(fr.root), "use", "nju")
            r = run("--root", str(fr.root), "current")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("mirror: nju", r.stdout)
        finally:
            fr.cleanup()

    def test_use_unknown_mirror_fails(self) -> None:
        fr = FakeRoot()
        try:
            r = run("--root", str(fr.root), "use", "does-not-exist")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("unknown mirror", r.stderr)
        finally:
            fr.cleanup()

    def test_restore_without_backup_fails(self) -> None:
        fr = FakeRoot()
        try:
            r = run("--root", str(fr.root), "restore")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("no dsm backups", r.stderr)
        finally:
            fr.cleanup()


class TestCustomMirrors(unittest.TestCase):
    def test_add_remove_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "cfg"
            env = dict(os.environ, XDG_CONFIG_HOME=tmp)
            cfg_file = Path(tmp) / "dsm/mirrors.json"

            r = subprocess.run(
                [
                    sys.executable,
                    str(DSM),
                    "add",
                    "mysrv",
                    "https://mirror.example.cn/debian",
                    "https://mirror.example.cn/debian-security",
                ],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(cfg_file.read_text())
            self.assertIn("mysrv", data["mirrors"])

            r = subprocess.run(
                [sys.executable, str(DSM), "remove", "mysrv"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("mysrv", json.loads(cfg_file.read_text())["mirrors"])

    def test_cannot_shadow_builtin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_CONFIG_HOME=tmp)
            r = subprocess.run(
                [sys.executable, str(DSM), "add", "tuna", "https://x/debian"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("built-in", r.stderr)


class TestBuiltinMirrors(unittest.TestCase):
    def test_all_have_archive(self) -> None:
        for key, m in dsm.BUILTIN_MIRRORS.items():
            with self.subTest(key=key):
                self.assertTrue(m.get("archive"), f"{key} missing archive")
                self.assertTrue(m["archive"].startswith(("http://", "https://")))

    def test_all_have_security(self) -> None:
        for key, m in dsm.BUILTIN_MIRRORS.items():
            with self.subTest(key=key):
                self.assertTrue(m.get("security"), f"{key} missing security")

    def test_probe_urls_are_wellformed(self) -> None:
        d = dsm.Distro(id="debian", codename="trixie", root=Path("/"))
        for key, m in dsm.BUILTIN_MIRRORS.items():
            with self.subTest(key=key):
                url = dsm.mirror_probe_url(m, d)
                self.assertTrue(url.startswith(("http://", "https://")))
                self.assertIn("/dists/trixie/Release", url)


if __name__ == "__main__":
    unittest.main(verbosity=2)
