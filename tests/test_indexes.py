"""Local, offline regression tests. All records here are fictional."""
import hashlib
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_indexes import check


class IndexTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "journal").mkdir()
        (self.root / "events").mkdir()
        self.put("INDEX.md", "[Todo](indexes/todo.md) [Done](indexes/done.md) [Files](indexes/documents.md)\n")
        self.put("indexes/todo.md", "# Todo\n")
        self.put("indexes/done.md", "# Done\n")
        self.put("indexes/documents.md", "# Files\n")

    def put(self, path, text, append=False):
        f = self.root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a" if append else "w", encoding="utf-8") as out:
            out.write(text)

    def add(self, path, text):
        self.put(path, text, True)

    def topic(self, key="work", link="../events/a.md", parent="INDEX.md", file=None):
        file = file or f"indexes/{key}.md"
        rel = Path(file).relative_to(Path(parent).parent).as_posix()
        self.add(parent, f"| {key} | {key} | about {key} | [{key}]({rel}) |\n")
        self.put(file, f"---\nid: {key}\ntitle: {key}\n---\n# {key}\n\n## 收录范围\n\nabout {key}\n")
        if link:
            self.add(file, f"- [entry]({link})\n")

    def event(self, extra="indexes: [work]", path="events/a.md", key="a"):
        self.put(path, f"---\nid: {key}\ntype: task\n{extra}\n---\n# Item\n")

    def findings(self):
        return [entry.split()[0] for entry in check(self.root)]

    def clean(self):
        self.assertEqual(check(self.root), [])

    def test_public_template(self):
        self.assertEqual(check(ROOT), [])

    def test_initial_library(self):
        self.clean()

    def test_empty_indexes_on_long_term_record(self):
        self.event("indexes: []")
        self.assertIn("needs-topic", self.findings())

    def test_empty_indexes_on_short_task(self):
        self.event("status: pending\nindexes: []")
        self.add("indexes/todo.md", "[a](../events/a.md)\n")
        self.clean()

    def test_multi_topic_and_journal(self):
        self.event("indexes:\n  - work\n  - life")
        self.topic()
        self.topic("life", "../events/a.md#part")
        self.put("journal/2026/01/2026-01-01.md", "[a](../../../events/a.md)")
        self.clean()

    def test_subtopic(self):
        self.event("indexes: [design]")
        self.topic(link="")
        self.topic("design", "../../events/a.md", "indexes/work.md", "indexes/work/design.md")
        self.clean()

    def test_missing_reverse_link_and_extra_topic(self):
        self.event()
        self.topic(link="")
        self.topic("life")
        self.assertCountEqual(self.findings(), ["missing-reference", "undeclared-reference"])

    def test_topic_removed(self):
        self.event()
        self.assertIn("unknown-topic", self.findings())

    def test_dead_link(self):
        self.topic()
        self.assertIn("broken-link", self.findings())

    def test_duplicate_reference(self):
        self.event()
        self.topic()
        self.add("indexes/work.md", "[again](../events/a.md#part)")
        self.assertIn("duplicate-reference", self.findings())

    def test_id_collision(self):
        self.event()
        self.event(path="events/b.md")
        self.topic()
        self.assertIn("duplicate-event-id", self.findings())

    def test_topic_id_collision(self):
        self.topic(link="")
        self.topic(link="", file="indexes/extra.md")
        self.assertIn("duplicate-topic-id", self.findings())

    def test_parent_cycle(self):
        self.topic(link="")
        self.topic("life", link="")
        self.add("indexes/work.md", "| life | Life | Items | [life](life.md) |\n")
        self.add("indexes/life.md", "| work | Work | Items | [work](work.md) |\n")
        self.assertIn("topic-cycle", self.findings())
        self.assertIn("missing-or-duplicate-parent", self.findings())

    def test_missing_registration(self):
        self.topic(link="")
        self.put("INDEX.md", "[Todo](indexes/todo.md) [Done](indexes/done.md)\n")
        self.assertIn("unreachable-topic", self.findings())

    def test_wrong_registration(self):
        self.topic(link="")
        self.put("INDEX.md", "| other | Other | Items | [work](indexes/work.md) |\n")
        self.assertIn("bad-registration", self.findings())

    def test_done_and_reopen(self):
        self.event("indexes: [work]\nstatus: completed")
        self.topic()
        self.add("indexes/done.md", "[2026](done/2026.md)\n")
        self.put("indexes/done/2026.md", "[finished](../../events/a.md)\n")
        self.clean()
        self.add("indexes/todo.md", "[again](../events/a.md)\n")
        self.assertIn("task-mismatch", self.findings())
        self.event("indexes: [work]\nstatus: in_progress")
        self.put("indexes/done/2026.md", "")
        self.clean()

    def test_annual_directory(self):
        self.put("indexes/done/2026.md", "")
        self.assertIn("missing-or-duplicate-year", self.findings())

    def test_untracked_record_on_todo(self):
        self.event()
        self.topic()
        self.add("indexes/todo.md", "[wrong](../events/a.md)\n")
        self.assertIn("task-mismatch", self.findings())

    def test_schedule_needs_topic_even_if_closed(self):
        self.event("indexes: []\nstatus: completed\nschedule:\n  - id: a1\n    kind: activity")
        self.add("indexes/done.md", "[2026](done/2026.md)")
        self.put("indexes/done/2026.md", "[a](../../events/a.md)")
        self.assertEqual(self.findings(), ["needs-topic"])

    def test_legacy_header(self):
        self.event("tags: [work]")
        self.topic()
        self.assertEqual(self.findings(), ["review-legacy"])

    def test_merge_stub(self):
        self.event()
        self.topic()
        self.event("merged_into: a", path="events/stub.md", key="old")
        self.clean()

    def test_duplicate_key_and_invalid_list(self):
        self.event("indexes: [work]\nindexes: todo")
        self.assertIn("duplicate-field:indexes", self.findings())
        self.assertIn("unsupported-indexes", self.findings())

    def test_reserved_and_duplicate_ids(self):
        self.event("indexes: [work, work, todo]")
        self.assertIn("invalid-topic-id", self.findings())
        self.assertIn("duplicate-topic-id", self.findings())

    def test_unicode_link_and_code(self):
        self.event(path="events/开 会.md")
        self.topic(link="../events/开%20会.md#topic")
        self.add("indexes/work.md", "`[sample](no.md)`\n```markdown\n[missing](../events/no.md)\n```\n")
        self.add("indexes/work.md", "[online](https://invalid.example/example.md)\n")
        self.clean()

    def test_no_read_through_symlink(self):
        (self.root / "events/link.md").symlink_to(self.root.parent / "not-a-record.md")
        self.assertIn("unsafe-path", self.findings())

    def test_traversal(self):
        self.topic(link="../../other.md")
        self.assertIn("unsafe-link", self.findings())

    def test_localized_description(self):
        self.event()
        self.topic()
        self.put("indexes/work.md", "---\nid: work\ntitle: Projet\nscope: mes projets\n---\n[entry](../events/a.md)\n")
        self.clean()

    def test_topic_scope(self):
        self.topic(link="")
        self.put("indexes/work.md", "---\nid: work\ntitle: Work\n---\n# Work\n")
        self.assertIn("missing-topic-description", self.findings())

    def test_stub_cycle(self):
        self.event("merged_into: b")
        self.event("merged_into: a", path="events/b.md", key="b")
        self.assertEqual(self.findings().count("bad-merge-target"), 2)

    def test_lost_status(self):
        self.event("indexes: [work]\nstatus: scheduled")
        self.topic()
        self.assertEqual(self.findings(), ["task-mismatch"])

    def test_fixed_record(self):
        self.event("title: Profile", path="events/profile.md")
        self.clean()

    def test_no_topics_in_new_library(self):
        self.assertEqual({p.name for p in (ROOT / "indexes").iterdir()}, {"todo.md", "done.md", "documents.md"})
        self.assertFalse((ROOT / "events/documents.md").exists())

    def test_documents_fixed(self):
        self.put("INDEX.md", "[Todo](indexes/todo.md) [Done](indexes/done.md)\n")
        self.assertEqual(self.findings(), ["missing-fixed-link"])
        (self.root / "indexes/documents.md").unlink()
        self.assertIn("missing-list", self.findings())

    def test_documents_not_a_topic(self):
        self.event("indexes: [documents]")
        self.add("indexes/documents.md", "[entry](../events/a.md)")
        self.assertIn("invalid-topic-id", self.findings())
        self.assertIn("needs-topic", self.findings())

    def test_attachment_coverage_and_nested_fields(self):
        self.event("indexes: [work]\nattachments: # note\n  # files\n  - id: a\n    status: verified\n  - id: b")
        self.topic()
        self.add("indexes/documents.md", "`[example](../events/a.md)`\n")
        self.assertEqual(self.findings(), ["missing-attachment-entry"])
        self.add("indexes/documents.md", "[group](../events/a.md)\n")
        self.clean()
        self.add("indexes/documents.md", "[receipt](../events/a.md#receipt)\n")
        self.clean()

    def test_attachment_lists(self):
        self.topic()
        for value in ("[]", "[ ] # empty", "null", "~", "\n# empty", ""):
            with self.subTest(value=value):
                self.event(f"attachments: {value}\nindexes: [work]")
                self.clean()
        for value in ("[{id: test}]", "\n- id: receipt", "\n  -\n    id: receipt"):
            with self.subTest(value=value):
                self.event(f"attachments: {value}\nindexes: [work]")
                self.assertEqual(self.findings(), ["missing-attachment-entry"])

    def test_document_pages_must_be_reachable(self):
        self.topic()
        self.event("indexes: [work]\nattachments: [{id: paper}]")
        self.put("indexes/documents/research.md", "[entry](../../events/a.md) [back](../documents.md)")
        self.assertCountEqual(self.findings(), ["unreachable-document-page", "missing-attachment-entry"])
        self.add("indexes/documents.md", "[papers](documents/research.md)")
        self.clean()

    def test_document_file_links(self):
        self.add("indexes/documents.md", "[pdf](../documents/报告%20A.pdf) [cloud](<https://example.org/a>)")
        self.assertEqual(self.findings(), ["broken-link"])
        self.put("documents/报告 A.pdf", "fixture")
        self.clean()
        self.add("indexes/documents.md", "[unsafe](../../outside.pdf)")
        self.assertEqual(self.findings(), ["unsafe-link"])

    def test_legacy_registry(self):
        self.put("events/documents.md", "---\nid: documents\ntype: attachment_registry\n---\n[files](../indexes/documents.md)")
        self.add("indexes/documents.md", "[old](../events/documents.md#section)")
        self.clean()

    def test_nonsensical_path(self):
        self.topic(link="bad%00name.md")
        self.assertIn("unsafe-link", self.findings())

    def test_consistent_omission_is_semantic(self):
        # Only a human or an agent can know that 'life' may also apply.
        self.event()
        self.topic()
        self.topic("life", link="")
        self.clean()

    def test_tool_read_only_and_exit_status(self):
        self.event()
        def snapshot():
            return {f: hashlib.sha256(f.read_bytes()).hexdigest()
                    for f in self.root.rglob("*") if f.is_file()}
        before = snapshot()
        cmd = [sys.executable, "-B", str(ROOT / "tools/check_indexes.py"), str(self.root)]
        run = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn("unknown-topic", run.stdout)
        self.assertEqual(before, snapshot())
        self.topic()
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
