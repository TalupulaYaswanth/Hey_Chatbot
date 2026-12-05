"""Unit tests for local DiscussionsStore and analytics charts."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))

from storage.discussions_store import DiscussionsStore  # noqa: E402


class TestDiscussionsStore(unittest.TestCase):
    def test_create_append_analytics_and_delete_local_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            store = DiscussionsStore(
                db_path=tmp / "discussions.db",
                files_dir=tmp / "discussions",
            )

            rec1 = store.create_discussion(
                user_id="yash_01",
                title="DP on Trees Practice",
                category="CODING_MENTOR",
                initial_message="Walk me through tree rerooting.",
            )
            store.append_message(rec1.discussion_id, "assistant", "Start with subtree sizes.")
            store.create_discussion(
                user_id="yash_01",
                title="Internship Sync",
                category="MEETING_INVITE",
                initial_message="Prepare questions for team.",
            )

            json_file = Path(rec1.file_path)
            md_file = json_file.with_suffix(".md")
            self.assertTrue(json_file.is_file())
            self.assertTrue(md_file.is_file())
            parsed = json.loads(json_file.read_text(encoding="utf-8"))
            self.assertEqual(len(parsed["messages"]), 2)

            analytics = store.get_analytics("yash_01")
            self.assertEqual(analytics["totalDiscussions"], 2)
            self.assertEqual(analytics["totalMessages"], 3)
            self.assertEqual(analytics["byCategory"]["CODING_MENTOR"], 1)
            self.assertEqual(analytics["byCategory"]["MEETING_INVITE"], 1)
            self.assertEqual(len(analytics["last7Days"]), 7)

            store.delete_discussion(rec1.discussion_id)
            self.assertFalse(json_file.is_file())
            self.assertFalse(md_file.is_file())
            self.assertEqual(store.get_analytics("yash_01")["totalDiscussions"], 1)

            triggered = store.save_chat_and_trigger(
                user_id="yash_01",
                prompt="Save staff note: submit OS lab assignment Friday",
                reply="Saved your staff note locally.",
                actions=[{"type": "save_discussion", "label": "Save Note Locally", "target": ""}],
            )
            self.assertIsNotNone(triggered)
            self.assertEqual(triggered.category, "ACADEMIC")
            self.assertIn("OS lab assignment Friday", store.build_local_context_summary("yash_01"))

            from storage.triggers_store import AppTriggersStore, is_safe_https_trigger_url

            self.assertTrue(is_safe_https_trigger_url("https://meet.google.com/abc-defg-hij"))
            self.assertFalse(is_safe_https_trigger_url("http://meet.google.com/abc-defg-hij"))
            self.assertFalse(is_safe_https_trigger_url("https://127.0.0.1/meet"))

            trig_store = AppTriggersStore(
                db_path=tmp_path / "triggers.db",
                files_dir=tmp_path / "triggers",
            )
            link_trig = trig_store.add_link_trigger(
                user_id="yash_01",
                title="Placement Meet",
                url="https://meet.google.com/xyz-abcd-efg",
                action_mode="OPEN_WITH_ALARM",
            )
            self.assertEqual(link_trig.kind, "LINK")

            app_trig = trig_store.add_app_trigger(
                user_id="yash_01",
                title="Open Code Editor",
                app_name="VS Code",
                app_target="Code.exe",
                action_mode="OPEN_NOW",
                trigger_phrase="open coding",
            )
            self.assertEqual(app_trig.kind, "APP")
            self.assertEqual(trig_store.find_matching_trigger("yash_01", "please open coding now").trigger_id, app_trig.trigger_id)
            trig_store.delete_trigger("yash_01", link_trig.trigger_id)
            self.assertEqual(len(trig_store.list_triggers("yash_01")), 1)


if __name__ == "__main__":
    unittest.main()
