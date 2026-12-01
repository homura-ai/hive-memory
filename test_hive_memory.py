"""Tests for hive-memory. Run: python3 -m unittest test_hive_memory.py

Every test uses a throwaway store with made-up facts.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOOL = Path(__file__).with_name("hive-memory")


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "store"
        self.env = {**os.environ, "HIVE_MEMORY_DIR": str(self.root),
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
        self.run_ok("init")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmd(self, *args):
        return subprocess.run([sys.executable, str(TOOL), *args], env=self.env,
                              capture_output=True, text=True)

    def run_ok(self, *args):
        r = self.run_cmd(*args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def git_log(self):
        return subprocess.run(["git", "-C", str(self.root), "log", "--format=%s"],
                              capture_output=True, text=True).stdout.splitlines()

    def test_init_is_private(self):
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)

    def test_add_creates_file_indexes_and_commits(self):
        self.run_ok("add", "gardening", "Grows tomatoes on a balcony", "--kind", "topic",
                    "--desc", "Gardening hobby")
        p = self.root / "topics" / "gardening.md"
        self.assertIn("- Grows tomatoes on a balcony", p.read_text())
        self.assertEqual(p.stat().st_mode & 0o077, 0)
        self.assertIn("[[gardening]] — Gardening hobby", self.run_ok("index"))
        self.assertTrue(self.git_log()[0].startswith("gardening: add"))
        self.assertIn("ok", self.run_ok("check"))

    def test_add_to_missing_file_needs_kind_and_desc(self):
        r = self.run_cmd("add", "nowhere", "fact")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--kind", r.stderr)

    def test_near_duplicate_refused(self):
        self.run_ok("add", "food", "Likes spicy ramen with extra egg", "--kind", "topic", "--desc", "Food")
        r = self.run_cmd("add", "food", "likes spicy ramen with extra eggs")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("near-duplicate", r.stderr)
        self.run_ok("add", "food", "likes spicy ramen with extra eggs", "--force")

    def test_forget_blocks_add_and_flags_existing(self):
        self.run_ok("add", "hobbies", "Collects vintage stamps", "--kind", "topic", "--desc", "Hobbies")
        out = self.run_ok("forget", "vintage stamps")
        self.assertIn("Still in the store", out)
        r = self.run_cmd("add", "hobbies", "Bought more vintage stamps")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("deleted item", r.stderr)
        r = self.run_cmd("check")
        self.assertEqual(r.returncode, 1)

    def test_broken_link_rejected_on_commit(self):
        self.run_ok("add", "music", "Plays piano", "--kind", "topic", "--desc", "Music")
        p = self.root / "topics" / "music.md"
        p.write_text(p.read_text() + "- See [[nonexistent]]\n")
        r = self.run_cmd("commit", "-m", "edit", str(p))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("broken link", r.stderr)
        p.write_text(p.read_text().replace("[[nonexistent]]", "[[profile]]"))
        self.run_ok("add", "profile", "Lives somewhere sunny")
        self.run_ok("commit", "-m", "edit", "topics/music.md")
        self.assertEqual(self.git_log()[0], "edit")

    def test_commit_only_named_files(self):
        self.run_ok("add", "a-topic", "Fact A", "--kind", "topic", "--desc", "A")
        self.run_ok("add", "b-topic", "Fact B", "--kind", "topic", "--desc", "B")
        for n in ("a-topic", "b-topic"):
            p = self.root / "topics" / f"{n}.md"
            p.write_text(p.read_text() + f"- more about {n}\n")
        self.run_ok("commit", "-m", "only a", "topics/a-topic.md")
        status = subprocess.run(["git", "-C", str(self.root), "status", "--porcelain"],
                                capture_output=True, text=True).stdout
        self.assertIn("topics/b-topic.md", status)
        self.assertNotIn("a-topic", status)

    def test_concurrent_adds_all_land(self):
        self.run_ok("add", "log", "entry 0 zebra", "--kind", "area", "--desc", "Log")
        words = ["apple", "banana", "cherry", "damson", "elder", "fig", "grape", "huckleberry",
                 "imbe", "jackfruit", "kiwi", "lime"]
        with ThreadPoolExecutor(len(words)) as ex:
            results = list(ex.map(lambda w: self.run_cmd("add", "log", f"Planted a {w} tree in {w}ville", "--force"),
                                  words))
        for r in results:
            self.assertEqual(r.returncode, 0, r.stderr)
        text = (self.root / "areas" / "log.md").read_text()
        for w in words:
            self.assertIn(f"Planted a {w} tree", text)
        self.assertNotIn("error:", self.run_ok("check"))
        self.assertEqual(len(self.git_log()), len(words) + 2)

    def test_search_show_aliases(self):
        (self.root / "topics" / "pets.md").write_text(
            "---\nname: pets\ndescription: Pets\naliases: [cats, animals]\n---\n\n- Has a cat named Miso\n")
        self.run_ok("commit", "-m", "pets", "topics/pets.md")
        self.assertIn("topics/pets.md:7", self.run_ok("search", "cat", "miso"))
        self.assertIn("Miso", self.run_ok("show", "cats"))
        self.assertEqual(self.run_cmd("search", "nothing-here").returncode, 1)

    def _export(self, base: Path):
        (base / "topics").mkdir(parents=True)
        (base / "profile.md").write_text('---\nname: "profile"\ndescription: "Who"\n---\n\n- Lives on the moon\n')
        (base / "topics" / "pets.md").write_text(
            "---\nname: pets\ndescription: Pets\n---\n\n- Has a cat named Miso\n- Wants a dog\n")
        (base / "topics" / "secret.md").write_text("---\nname: secret\ndescription: S\n---\n\n- forgotten thing\n")
        return base

    def test_import_reports_only_new_and_respects_deleted(self):
        self.run_ok("add", "pets", "Has a cat named Miso", "--kind", "topic", "--desc", "Pets")
        self.run_ok("forget", "secret")
        exp = self._export(Path(self.tmp.name) / "export")
        out = self.run_ok("import", str(exp))
        self.assertIn("- Wants a dog", out)
        self.assertNotIn("- Has a cat named Miso", out)
        self.assertIn("- Lives on the moon", out)
        self.assertIn("secret.md (deleted: secret)", out)

    def test_import_zip(self):
        exp = self._export(Path(self.tmp.name) / "export")
        z = Path(self.tmp.name) / "export.zip"
        with zipfile.ZipFile(z, "w") as zf:
            for p in exp.rglob("*.md"):
                zf.write(p, "memory/" + str(p.relative_to(exp)))
            zf.writestr("../evil.md", "---\nname: evil\ndescription: x\n---\n- nope\n")
            zf.writestr("memory/README.md", "---\nname: readme\ndescription: x\n---\n- not memory\n")
        out = self.run_ok("import", str(z))
        self.assertIn("NEW FILE topics/pets.md", out)
        self.assertNotIn("nope", out)
        self.assertNotIn("not memory", out)

    def test_add_refuses_file_with_uncommitted_edits(self):
        self.run_ok("add", "music", "Plays piano", "--kind", "topic", "--desc", "Music")
        p = self.root / "topics" / "music.md"
        p.write_text(p.read_text() + "- half-finished edit by another agent\n")
        r = self.run_cmd("add", "music", "Also plays violin")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("uncommitted edits", r.stderr)
        self.assertIn("half-finished", p.read_text())
        self.assertNotIn("violin", p.read_text())

    def test_failed_add_restores_file_bytes(self):
        self.run_ok("add", "music", "Plays piano", "--kind", "topic", "--desc", "Music")
        p = self.root / "topics" / "music.md"
        before = p.read_text()
        r = self.run_cmd("add", "music", "See [[missing-file]]")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(p.read_text(), before)

    def test_commit_of_deleted_file_checks_incoming_links(self):
        self.run_ok("add", "music", "Plays piano", "--kind", "topic", "--desc", "Music")
        self.run_ok("add", "profile", "Musical; see [[music]]")
        (self.root / "topics" / "music.md").unlink()
        r = self.run_cmd("commit", "-m", "drop music", "topics/music.md")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("broken link [[music]]", r.stderr)

    def test_commit_rejects_directories_and_non_memory_paths(self):
        for bad in ("topics", "README.md", "../x.md"):
            r = self.run_cmd("commit", "-m", "x", bad)
            self.assertNotEqual(r.returncode, 0, bad)

    def test_malformed_frontmatter_rejected(self):
        (self.root / "topics" / "bad.md").write_text(
            '---\nname: bad\ndescription: "unterminated\nname: bad\n---\n\n- x\n')
        r = self.run_cmd("commit", "-m", "bad", "topics/bad.md")
        self.assertIn("malformed frontmatter", r.stderr)
        self.assertIn("duplicate frontmatter key", r.stderr)

    def test_forget_after_file_without_final_newline(self):
        d = self.root / "DELETED.md"
        d.write_text(d.read_text() + "- first thing")
        self.run_ok("forget", "second thing")
        r = self.run_cmd("add", "profile", "Has a second thing")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.run_cmd("forget", "  ").returncode, 1)

    def test_import_reports_fact_that_extends_an_existing_one(self):
        self.run_ok("add", "food", "Likes black coffee", "--kind", "topic", "--desc", "Food")
        exp = Path(self.tmp.name) / "export"
        (exp / "topics").mkdir(parents=True)
        (exp / "topics" / "food.md").write_text(
            "---\nname: food\ndescription: Food\n---\n\n- No longer likes black coffee\n- likes black coffee\n")
        out = self.run_ok("import", str(exp))
        self.assertIn("- No longer likes black coffee", out)
        self.assertIn("closest", out)
        self.assertNotIn("\n- likes black coffee", out)

    def test_import_skipped_section_does_not_echo_deleted_facts(self):
        self.run_ok("forget", "moon")
        exp = self._export(Path(self.tmp.name) / "export")
        out = self.run_ok("import", str(exp))
        self.assertNotIn("Lives on the moon", out)

    def test_round2_edge_cases(self):
        # whole-token containment: "tea" is not inside "teaching"
        self.run_ok("add", "hobbies", "Likes teaching kids", "--kind", "topic", "--desc", "Hobbies")
        exp = Path(self.tmp.name) / "export2"
        (exp / "topics").mkdir(parents=True)
        (exp / "topics" / "hobbies.md").write_text("---\nname: hobbies\ndescription: H\n---\n\n- Likes tea and cake\n")
        self.assertIn("- Likes tea and cake", self.run_ok("import", str(exp)))
        # a description starting with an apostrophe round-trips
        self.run_ok("add", "nineties", "Likes grunge", "--kind", "topic", "--desc", "'90s music")
        # unclosed quote inside an alias list is rejected
        (self.root / "topics" / "al.md").write_text('---\nname: al\ndescription: A\naliases: ["piano, keys]\n---\n\n- x\n')
        self.assertIn("malformed", self.run_cmd("commit", "-m", "x", "topics/al.md").stderr)
        (self.root / "topics" / "al.md").unlink()
        # symlinked memory file is rejected
        outside = Path(self.tmp.name) / "outside.md"
        outside.write_text("---\nname: link\ndescription: L\n---\n\n- y\n")
        (self.root / "topics" / "link.md").symlink_to(outside)
        self.assertIn("symlink", self.run_cmd("commit", "-m", "x", "topics/link.md").stderr)
        self.assertIn("symlink", self.run_cmd("add", "link", "z").stderr)
        self.assertNotIn("- z", outside.read_text())

    def test_edit_replaces_and_removes_one_fact(self):
        self.run_ok("add", "food", "Likes black coffee", "--kind", "topic", "--desc", "Food")
        self.run_ok("add", "food", "Orders pizza on Fridays")
        p = self.root / "topics" / "food.md"
        self.run_ok("edit", "food", "black coffee", "--new", "No longer drinks coffee")
        self.assertIn("- No longer drinks coffee", p.read_text())
        self.assertNotIn("black coffee", p.read_text())
        self.assertTrue(self.git_log()[0].startswith("food: edit"))
        self.run_ok("edit", "food", "pizza")
        self.assertNotIn("pizza", p.read_text())
        r = self.run_cmd("edit", "food", "nothing like this")
        self.assertIn("exactly one fact", r.stderr)
        before = p.read_text()
        r = self.run_cmd("edit", "food", "coffee", "--new", "See [[missing]]")
        self.assertIn("broken link", r.stderr)
        self.assertEqual(p.read_text(), before)
        self.run_ok("forget", "tea")
        self.assertIn("deleted item", self.run_cmd("edit", "food", "coffee", "--new", "Drinks tea").stderr)

    def test_mcp_server(self):
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "add", "arguments": {
                "name": "pets", "fact": "Has a cat named Miso", "kind": "topic", "description": "Pets"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "search", "arguments": {"terms": ["miso"]}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "edit", "arguments": {
                "name": "pets", "old": "Miso", "new": "Has two cats, Miso and Natto"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "show", "arguments": {"names": ["pets"]}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "show", "arguments": {"names": ["nope"]}}},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "search", "arguments": {"terms": ["zzz"]}}},
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "add", "arguments": {"name": "pets"}}},
            {"jsonrpc": "2.0", "id": 10, "method": "bogus"},
        ]
        r = subprocess.run([sys.executable, str(TOOL), "mcp"], env=self.env, text=True, capture_output=True,
                           input="".join(json.dumps(m) + "\n" for m in msgs), timeout=60)
        out = {m["id"]: m for m in map(json.loads, r.stdout.splitlines())}
        self.assertEqual(sorted(out), list(range(1, 11)))
        self.assertEqual(out[1]["result"]["serverInfo"]["name"], "hive-memory")
        names = {t["name"] for t in out[2]["result"]["tools"]}
        self.assertEqual(names, {"index", "show", "search", "add", "edit", "forget", "check"})
        self.assertFalse(out[3]["result"]["isError"], out[3])
        self.assertIn("Miso", out[4]["result"]["content"][0]["text"])
        self.assertFalse(out[5]["result"]["isError"], out[5])
        self.assertIn("Miso and Natto", out[6]["result"]["content"][0]["text"])
        self.assertTrue(out[7]["result"]["isError"])
        self.assertEqual(out[8]["result"]["content"][0]["text"], "no matches")
        self.assertTrue(out[9]["result"]["isError"])
        self.assertEqual(out[10]["error"]["code"], -32601)

    def test_edit_can_remove_one_of_several_deleted_facts(self):
        self.run_ok("add", "food", "Ate moon cheese", "--kind", "topic", "--desc", "Food")
        self.run_ok("add", "food", "Dreams of moon pie")
        self.run_ok("forget", "moon")
        self.run_ok("edit", "food", "moon cheese")
        self.run_ok("edit", "food", "moon pie")
        self.assertNotIn("moon", (self.root / "topics" / "food.md").read_text())

    def test_edit_cannot_add_a_second_copy_of_an_existing_error(self):
        self.run_ok("add", "food", "Fact one", "--kind", "topic", "--desc", "Food")
        self.run_ok("add", "food", "Fact two")
        p = self.root / "topics" / "food.md"
        p.write_text(p.read_text().replace("Fact one", "See [[gone]]"))
        subprocess.run(["git", "-C", str(self.root), "commit", "-qam", "seed broken"], env=self.env)
        r = self.run_cmd("edit", "food", "Fact two", "--new", "Also [[gone]]")
        self.assertIn("broken link", r.stderr)
        self.assertIn("Fact two", p.read_text())

    def test_edit_rejects_blank_selector_and_blank_replacement(self):
        self.run_ok("add", "food", "Only fact", "--kind", "topic", "--desc", "Food")
        self.assertIn("empty", self.run_cmd("edit", "food", "   ").stderr)
        self.assertIn("empty", self.run_cmd("edit", "food", "Only", "--new", "  ").stderr)
        self.assertIn("Only fact", (self.root / "topics" / "food.md").read_text())

    def _mcp(self, msgs):
        r = subprocess.run([sys.executable, str(TOOL), "mcp"], env=self.env, text=True, capture_output=True,
                           input="".join(json.dumps(m) + "\n" for m in msgs), timeout=60)
        return {m["id"]: m for m in map(json.loads, r.stdout.splitlines())}

    def test_mcp_rejects_bad_arguments_and_survives(self):
        self.run_ok("add", "food", "Likes help desks", "--kind", "topic", "--desc", "Food")
        call = lambda i, name, args: {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                      "params": {"name": name, "arguments": args}}
        out = self._mcp([
            call(1, "search", ["x"]),
            call(2, "search", {"terms": "cat"}),
            call(3, "search", {"terms": ["--help"]}),
            call(4, "edit", {"name": "food", "old": "--help"}),
            call(5, "add", {"name": "food", "fact": "x", "kind": "bogus"}),
            {"jsonrpc": "2.0", "id": 6, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}},
            {"jsonrpc": "2.0", "id": 7, "method": "ping"},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/list", "params": False},
        ])
        self.assertEqual(out[8]["error"]["code"], -32602)
        self.assertTrue(out[1]["result"]["isError"])
        self.assertIn("must be a array", out[2]["result"]["content"][0]["text"])
        self.assertEqual(out[3]["result"]["content"][0]["text"], "topics/food.md:6: - Likes help desks")
        self.assertTrue(out[4]["result"]["isError"])
        self.assertIn("exactly one fact", out[4]["result"]["content"][0]["text"])
        self.assertTrue(out[5]["result"]["isError"])
        self.assertEqual(out[6]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(out[7]["result"], {})


if __name__ == "__main__":
    unittest.main()
