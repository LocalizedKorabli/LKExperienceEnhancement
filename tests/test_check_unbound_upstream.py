"""Unit tests for scripts/check_unbound_upstream.py and repo config integrity."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ub2parser import parse, serialize, tokenize

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import check_unbound_upstream as chk  # noqa: E402


def _init_temp_git_repo(root: Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=str(root), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test Bot"], cwd=str(root), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(root), check=True, capture_output=True)


def _commit_all(root: Path, message: str) -> str:
    subprocess.run(["git", "add", "-A"], cwd=str(root), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", message], cwd=str(root), check=True, capture_output=True)
    proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(root), check=True, capture_output=True, text=True)
    return proc.stdout.strip()


class TestCheckUnboundUpstream(unittest.TestCase):
    def test_manifest_and_upstream_watch_integrity(self) -> None:
        manifest = json.loads((REPO_ROOT / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema_version"], 1)

        watch_cfg = chk.load_watch_config(REPO_ROOT / "upstream_watch.json")
        watched_mod_files = set()
        discovered_names = []

        for entry in watch_cfg["watches"]:
            mod_file = entry["mod_file"]
            mod_path = REPO_ROOT / mod_file
            self.assertTrue(mod_path.is_file(), f"Missing mod_file: {mod_file}")

            # Verify ub2parser round-trip fidelity on every local mod .unbound file
            raw = mod_path.read_text(encoding="utf-8")
            toks = tokenize(raw)
            doc = parse(toks)
            self.assertEqual(serialize(doc, toks), raw, f"Round-trip failed for {mod_file}")

            syms = chk.extract_mod_symbols(mod_path)
            self.assertTrue(syms, f"No definitions discovered in {mod_file}")
            discovered_names.extend((s["kind"], s["name"]) for s in syms)
            watched_mod_files.add(mod_file)

        profile_unbounds = {
            p.relative_to(REPO_ROOT).as_posix()
            for p in (REPO_ROOT / "profiles").rglob("*.unbound")
        }
        self.assertEqual(profile_unbounds, watched_mod_files)
        self.assertEqual(
            discovered_names,
            [
                ("constant", "CAROUSEL_ITEM_SMALL_WIDTH"),
                ("constant", "CAROUSEL_ITEM_DEFAULT_WIDTH"),
                ("constant", "COLUMN_SHIP_WIDTH"),
                ("constant", "COLUMN_SHIP_WIDTH_ONE_TEAM"),
                ("constant", "COLUMN_EMOJI_WIDTH"),
                ("element", "AircraftForsage"),
                ("element", "PayloadProgressBar"),
                ("element", "SpeedPointer"),
            ],
        )

    def test_extract_symbol_block_constant_and_element(self) -> None:
        sample = """
# (def constant CAROUSEL_ITEM_SMALL_WIDTH 999)
(def constant CAROUSEL_ITEM_SMALL_WIDTH\t\t256)
(def constant CAROUSEL_ITEM_SMALL_WIDTH_WITH_OFFSET "CAROUSEL_ITEM_SMALL_WIDTH + 1")
(def element FooBar (_x:number=1)
  (scope
    (var label:str = "a ) b ( # not comment") # real comment with )
    (var icon:str = 'x)y')
  )
  (tf (text = "label"))
)
(def constant TRAILING 1)
"""
        const_blk = chk.extract_symbol_block(sample, "constant", "CAROUSEL_ITEM_SMALL_WIDTH")
        self.assertIsNotNone(const_blk)
        assert const_blk is not None
        self.assertEqual(const_blk["start_line"], 3)
        self.assertEqual(const_blk["text"], "(def constant CAROUSEL_ITEM_SMALL_WIDTH\t\t256)")

        elem_blk = chk.extract_symbol_block(sample, "element", "FooBar")
        self.assertIsNotNone(elem_blk)
        assert elem_blk is not None
        self.assertEqual(elem_blk["start_line"], 5)
        self.assertEqual(elem_blk["end_line"], 11)
        self.assertIn("a ) b ( # not comment", elem_blk["text"])
        self.assertNotIn("TRAILING", elem_blk["text"])

        self.assertIsNone(chk.extract_symbol_block(sample, "element", "DoesNotExist"))

    def test_multiline_def_single_line_change_detected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            up = Path(tmp)
            _init_temp_git_repo(up)
            f = up / "res" / "gui" / "unbound2" / "pc" / "battle" / "telegraph.unbound"
            f.parent.mkdir(parents=True)
            f.write_text(
                "(def element SpeedPointer ()\n"
                "  (style\n"
                "    (position = \"absolute\")\n"
                "    (width = \"CRUISE_ITEM_WIDTH\")\n"
                "    (top = 18px)\n"
                "  )\n"
                ")\n",
                encoding="utf-8",
            )
            base_sha = _commit_all(up, "base")

            f.write_text(
                "(def element SpeedPointer ()\n"
                "  (style\n"
                "    (position = \"absolute\")\n"
                "    (width = \"CRUISE_ITEM_WIDTH\")\n"
                "    (top = 22px)\n"
                "  )\n"
                ")\n",
                encoding="utf-8",
            )
            head_sha = _commit_all(up, "tweak top offset")

            cfg = {
                "schema_version": 1,
                "upstream_repo": "OpenKorabli/KorabliUnbound",
                "path_prefixes": ["res/gui/unbound2/", "unbound2/"],
                "issue_label": "upstream-unbound",
                "watches": [
                    {
                        "mod_file": "telegraph.unbound",
                        "upstream_path": "pc/battle/telegraph.unbound",
                        "symbols": [{"kind": "element", "name": "SpeedPointer"}],
                    }
                ],
            }
            report = chk.build_report(cfg, up, head_sha=head_sha, base_sha=base_sha)
            self.assertEqual(report["affected_count"], 1)
            self.assertEqual(report["direct_count"], 1)
            item = report["affected"][0]
            self.assertEqual(item["severity"], "direct")
            self.assertEqual(item["symbols"][0]["status"], "changed")
            self.assertIn("-(top = 18px)".replace("(", "    ("), item["symbols"][0]["diff"])
            self.assertIn("+(top = 22px)".replace("(", "    ("), item["symbols"][0]["diff"])

            _, body = chk.render_issue(report)
            self.assertIn(
                f"https://github.com/OpenKorabli/KorabliUnbound/blob/{base_sha}/res/gui/unbound2/pc/battle/telegraph.unbound#L1-L7",
                body,
            )
            self.assertIn(
                f"https://github.com/OpenKorabli/KorabliUnbound/blob/{head_sha}/res/gui/unbound2/pc/battle/telegraph.unbound#L1-L7",
                body,
            )

    def test_whitespace_and_comment_only_change_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            up = Path(tmp)
            _init_temp_git_repo(up)
            f = up / "res" / "gui" / "unbound2" / "pc" / "battle" / "telegraph.unbound"
            f.parent.mkdir(parents=True)
            f.write_text(
                "# old comment\n"
                "(def element SpeedPointer ()\n"
                "  (style\n"
                "    (top = 18px)\n"
                "  )\n"
                ")\n",
                encoding="utf-8",
            )
            base_sha = _commit_all(up, "base")

            f.write_text(
                "# updated comment\n\n"
                "(def element SpeedPointer ()\n"
                "\t(style  # inline comment\n"
                "\t\t(top = 18px)\n"
                "\t)\n"
                ")\n",
                encoding="utf-8",
            )
            head_sha = _commit_all(up, "reformat only")

            cfg = {
                "schema_version": 1,
                "upstream_repo": "OpenKorabli/KorabliUnbound",
                "path_prefixes": ["res/gui/unbound2/", "unbound2/"],
                "issue_label": "upstream-unbound",
                "watches": [
                    {
                        "mod_file": "telegraph.unbound",
                        "upstream_path": "pc/battle/telegraph.unbound",
                        "symbols": [{"kind": "element", "name": "SpeedPointer"}],
                    }
                ],
            }
            report = chk.build_report(cfg, up, head_sha=head_sha, base_sha=base_sha)
            self.assertEqual(report["affected_count"], 0)
            self.assertEqual(report["affected"], [])

    def test_migration_without_content_change_no_alert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            up = Path(tmp)
            _init_temp_git_repo(up)
            old_file = up / "unbound2" / "pc" / "carousel" / "carousel.unbound"
            old_file.parent.mkdir(parents=True)
            old_file.write_bytes(b"(def constant CAROUSEL_ITEM_SMALL_WIDTH 256)\r\n")
            base_sha = _commit_all(up, "old layout")

            old_file.unlink()
            new_file = up / "res" / "gui" / "unbound2" / "pc" / "carousel" / "carousel.unbound"
            new_file.parent.mkdir(parents=True)
            new_file.write_bytes(b"(def constant CAROUSEL_ITEM_SMALL_WIDTH 256)\n")
            head_sha = _commit_all(up, "migrate to res/gui/unbound2")

            cfg = {
                "schema_version": 1,
                "upstream_repo": "OpenKorabli/KorabliUnbound",
                "path_prefixes": ["res/gui/unbound2/", "unbound2/"],
                "issue_label": "upstream-unbound",
                "watches": [
                    {
                        "mod_file": "profiles/common/carousel.unbound",
                        "upstream_path": "pc/carousel/carousel.unbound",
                        "symbols": [{"kind": "constant", "name": "CAROUSEL_ITEM_SMALL_WIDTH"}],
                    }
                ],
            }
            report = chk.build_report(cfg, up, head_sha=head_sha, base_sha=base_sha)
            self.assertEqual(report["affected_count"], 0)
            self.assertEqual(report["affected"], [])

    def test_direct_symbol_change_and_file_only_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            up = Path(tmp)
            _init_temp_git_repo(up)
            carousel = up / "res" / "gui" / "unbound2" / "pc" / "carousel" / "carousel.unbound"
            telegraph = up / "res" / "gui" / "unbound2" / "pc" / "battle" / "telegraph.unbound"
            carousel.parent.mkdir(parents=True)
            telegraph.parent.mkdir(parents=True)
            carousel.write_text("(def constant CAROUSEL_ITEM_SMALL_WIDTH 256)\n", encoding="utf-8")
            telegraph.write_text(
                "(def element OtherElement () (style (width = 10)))\n"
                "(def element SpeedPointer () (style (width = 20)))\n",
                encoding="utf-8",
            )
            base_sha = _commit_all(up, "base")

            carousel.write_text("(def constant CAROUSEL_ITEM_SMALL_WIDTH 272)\n", encoding="utf-8")
            telegraph.write_text(
                "(def element OtherElement () (style (width = 15)))\n"
                "(def element SpeedPointer () (style (width = 20)))\n",
                encoding="utf-8",
            )
            head_sha = _commit_all(up, "update 26.10")

            cfg = {
                "schema_version": 1,
                "upstream_repo": "OpenKorabli/KorabliUnbound",
                "path_prefixes": ["res/gui/unbound2/", "unbound2/"],
                "issue_label": "upstream-unbound",
                "watches": [
                    {
                        "mod_file": "carousel.unbound",
                        "upstream_path": "pc/carousel/carousel.unbound",
                        "symbols": [{"kind": "constant", "name": "CAROUSEL_ITEM_SMALL_WIDTH"}],
                        "notes": "carousel",
                    },
                    {
                        "mod_file": "telegraph.unbound",
                        "upstream_path": "pc/battle/telegraph.unbound",
                        "symbols": [{"kind": "element", "name": "SpeedPointer"}],
                        "notes": "telegraph",
                    },
                ],
            }
            report = chk.build_report(cfg, up, head_sha=head_sha, base_sha=base_sha)
            self.assertEqual(report["affected_count"], 2)
            self.assertEqual(report["direct_count"], 1)

            by_mod = {item["mod_file"]: item for item in report["affected"]}
            self.assertEqual(by_mod["carousel.unbound"]["severity"], "direct")
            self.assertEqual(by_mod["carousel.unbound"]["symbols"][0]["status"], "changed")
            self.assertEqual(by_mod["telegraph.unbound"]["severity"], "file_only")
            self.assertEqual(by_mod["telegraph.unbound"]["symbols"][0]["status"], "unchanged")

            title, body = chk.render_issue(report)
            self.assertIn("update 26.10", title)
            self.assertIn(f"<!-- korabli-unbound-sha: {head_sha} -->", body)
            self.assertIn("🔴 覆盖符号变更", body)
            self.assertIn("🟡 同文件其他变更", body)
            self.assertIn("-(def constant CAROUSEL_ITEM_SMALL_WIDTH 256)", body)
            self.assertIn("+(def constant CAROUSEL_ITEM_SMALL_WIDTH 272)", body)
            self.assertIn(
                f"https://github.com/OpenKorabli/KorabliUnbound/blob/{base_sha}/res/gui/unbound2/pc/carousel/carousel.unbound",
                body,
            )
            self.assertIn(
                f"https://github.com/OpenKorabli/KorabliUnbound/blob/{head_sha}/res/gui/unbound2/pc/carousel/carousel.unbound",
                body,
            )
            self.assertIn(
                f"https://github.com/OpenKorabli/KorabliUnbound/blob/{base_sha}/res/gui/unbound2/pc/carousel/carousel.unbound#L1",
                body,
            )
            self.assertIn(
                f"https://github.com/OpenKorabli/KorabliUnbound/blob/{head_sha}/res/gui/unbound2/pc/carousel/carousel.unbound#L1",
                body,
            )
            self.assertIn(
                f"https://github.com/OpenKorabli/KorabliUnbound/blob/{base_sha}/res/gui/unbound2/pc/battle/telegraph.unbound",
                body,
            )
            self.assertIn(
                f"https://github.com/OpenKorabli/KorabliUnbound/blob/{head_sha}/res/gui/unbound2/pc/battle/telegraph.unbound",
                body,
            )

    def test_deleted_upstream_file_detected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            up = Path(tmp)
            _init_temp_git_repo(up)
            f = up / "res" / "gui" / "unbound2" / "pc" / "carousel" / "carousel.unbound"
            f.parent.mkdir(parents=True)
            f.write_text("(def constant CAROUSEL_ITEM_SMALL_WIDTH 256)\n", encoding="utf-8")
            base_sha = _commit_all(up, "base")

            f.unlink()
            head_sha = _commit_all(up, "remove carousel")

            cfg = {
                "schema_version": 1,
                "upstream_repo": "OpenKorabli/KorabliUnbound",
                "path_prefixes": ["res/gui/unbound2/", "unbound2/"],
                "issue_label": "upstream-unbound",
                "watches": [
                    {
                        "mod_file": "carousel.unbound",
                        "upstream_path": "pc/carousel/carousel.unbound",
                        "symbols": [{"kind": "constant", "name": "CAROUSEL_ITEM_SMALL_WIDTH"}],
                    }
                ],
            }
            report = chk.build_report(cfg, up, head_sha=head_sha, base_sha=base_sha)
            self.assertEqual(report["affected_count"], 1)
            self.assertEqual(report["affected"][0]["status"], "deleted")
            self.assertEqual(report["affected"][0]["severity"], "direct")
            _, body = chk.render_issue(report)
            self.assertIn("🚨 上游文件已删除", body)
            self.assertIn(
                f"[改动前](https://github.com/OpenKorabli/KorabliUnbound/blob/{base_sha}/res/gui/unbound2/pc/carousel/carousel.unbound)",
                body,
            )
            self.assertNotIn("[改动后](", body)

    def test_added_upstream_file_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            up = Path(tmp)
            _init_temp_git_repo(up)
            (up / "README.md").write_text("init\n", encoding="utf-8")
            base_sha = _commit_all(up, "base")

            f = up / "res" / "gui" / "unbound2" / "pc" / "carousel" / "carousel.unbound"
            f.parent.mkdir(parents=True)
            f.write_text("(def constant CAROUSEL_ITEM_SMALL_WIDTH 256)\n", encoding="utf-8")
            head_sha = _commit_all(up, "add carousel")

            cfg = {
                "schema_version": 1,
                "upstream_repo": "OpenKorabli/KorabliUnbound",
                "path_prefixes": ["res/gui/unbound2/", "unbound2/"],
                "issue_label": "upstream-unbound",
                "watches": [
                    {
                        "mod_file": "carousel.unbound",
                        "upstream_path": "pc/carousel/carousel.unbound",
                        "symbols": [{"kind": "constant", "name": "CAROUSEL_ITEM_SMALL_WIDTH"}],
                    }
                ],
            }
            report = chk.build_report(cfg, up, head_sha=head_sha, base_sha=base_sha)
            self.assertEqual(report["affected_count"], 1)
            self.assertEqual(report["affected"][0]["status"], "added")
            _, body = chk.render_issue(report)
            self.assertIn("🟢 上游文件新增", body)
            self.assertIn(
                f"[改动后](https://github.com/OpenKorabli/KorabliUnbound/blob/{head_sha}/res/gui/unbound2/pc/carousel/carousel.unbound)",
                body,
            )
            self.assertNotIn("[改动前](", body)

    def test_body_truncation_respects_github_limit(self) -> None:
        affected = []
        huge_diff = "\n".join(f"+ line {i} " + ("x" * 100) for i in range(120))
        for i in range(15):
            affected.append(
                {
                    "mod_file": f"mod_{i}.unbound",
                    "upstream_path": f"pc/mod_{i}.unbound",
                    "base_repo_path": f"res/gui/unbound2/pc/mod_{i}.unbound",
                    "head_repo_path": f"res/gui/unbound2/pc/mod_{i}.unbound",
                    "notes": "huge",
                    "status": "modified",
                    "severity": "direct",
                    "symbols": [
                        {
                            "kind": "element",
                            "name": f"Elem{i}",
                            "status": "changed",
                            "diff": huge_diff,
                        }
                    ],
                    "file_diff": huge_diff,
                    "file_diff_truncated": True,
                }
            )
        report = {
            "upstream_repo": "OpenKorabli/KorabliUnbound",
            "issue_label": "upstream-unbound",
            "head_sha": "a" * 40,
            "base_sha": "b" * 40,
            "commit_subject": "huge update",
            "commit_date": "2026-12-25T00:00:00Z",
            "watched_count": 15,
            "affected_count": 15,
            "direct_count": 15,
            "affected": affected,
        }
        _, body = chk.render_issue(report)
        self.assertLessEqual(len(body), chk.MAX_BODY_LEN)
        self.assertIn("已截断", body)


if __name__ == "__main__":
    unittest.main()
