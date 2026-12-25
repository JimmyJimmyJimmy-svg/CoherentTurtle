#!/usr/bin/env python3
"""0.2 M6 Mesh value: "what this connection gave you", counted on this Mac from the records Turtle already keeps
(core/mesh/value.py; `organism mesh value`, and `mesh shared` carries it for the app's sheet). Two real turtles on a
folder link, the real CLI as the app calls it (the M3 harness, tests/runtime/test_share_020.py)."""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_share_020 as T  # noqa: E402
import value as V  # noqa: E402

Q, al = T.Q, T.al


class Value(T.Base):
    def test_nothing_yet_for_a_new_link(self):
        la, lb = self.link()
        v = self.mesh_("a", "value")["links"][la]
        self.assertEqual(v["name"], "Bob")
        self.assertTrue(all(v[k] == 0 for k in V.FIELDS), v)
        self.assertEqual((v["days"], v["first"], v["last"], v["summary"]), (0, None, None, "Nothing yet."))
        self.assertEqual(self.mesh_("a", "shared", la)["value"]["summary"], "Nothing yet.")

    def test_items_messages_opened_saved_counted_both_sides(self):
        la, lb = self.link()
        a1 = self.art("a", "one.png", T.png_with_text())
        self.mesh_("a", "share", "send", a1, "--to", la, "--note", "secret words in a note")
        self.mesh_("b", "sync")
        self.mesh_("a", "sync")
        a2 = self.art("a", "two.png", T.png_with_text(7))
        self.mesh_("a", "share", "send", a2, "--to", la)
        self.mesh_("b", "sync")
        self.mesh_("a", "sync")
        self.mesh_("a", "message", la, "--text", "hello there, private text")
        self.mesh_("b", "sync")
        self.mesh_("b", "message", lb, "--text", "thanks")
        self.mesh_("a", "sync")
        sd = self.w / "b" / "turtle"
        items = Q.overview(sd)["items"]
        self.assertEqual(len(items), 2)
        Q.opened(sd, items[0]["id"])
        Q.opened(sd, items[0]["id"])                    # opened twice = one item opened
        Q.opened(sd, items[1]["id"])
        Q.save_copy(sd, items[0]["id"], self.w / "home")
        vb = self.mesh_("b", "value", lb)["links"]
        self.assertEqual(list(vb), [lb])
        b = vb[lb]
        self.assertEqual((b["received"], b["opened"], b["saved"], b["used_in_task"], b["refused"]), (2, 2, 1, 0, 0))
        self.assertEqual((b["messages_received"], b["messages_sent"], b["shared_with_them"]), (1, 1, 0))
        self.assertGreater(b["bytes_received"], 0)
        self.assertEqual(b["days"], 1)
        self.assertEqual(b["first"], b["last"])
        self.assertEqual(b["summary"], "Gave you 2 items (2 opened, 1 saved) and 1 message.")
        a = self.mesh_("a", "value", la)["links"][la]
        self.assertEqual(a["summary"], "Gave you 1 message. You shared 2 items with them.")
        self.assertEqual((a["shared_with_them"], a["received"], a["messages_sent"], a["messages_received"]),
                         (2, 0, 1, 1))
        self.assertEqual(a["bytes_sent"], b["bytes_received"])
        # numbers and dates only: no titles, notes, message text or hashes in what the app gets
        blob = json.dumps([a, b])
        for word in ("secret words", "private text", "thanks", "One", "Two", "png"):
            self.assertNotIn(word, blob)
        # the sheet carries the same numbers
        self.assertEqual(self.mesh_("b", "shared", lb)["value"], b)

    def test_refused_items_are_a_cost_not_a_gift(self):
        la, lb = self.link()
        a1 = self.art("a", "x.png", T.png_with_text())
        self.mesh_("b", "share", "ask-first", lb, "on")
        o = self.mesh_("a", "share", "send", a1, "--to", la)["offers"][0]["offer"]
        self.mesh_("b", "sync")
        inn = self.lists("b")["in"][0]
        self.mesh_("b", "share", "decline", inn["offer"])
        self.mesh_("a", "sync")
        del o
        b = self.mesh_("b", "value", lb)["links"][lb]
        self.assertEqual((b["received"], b["refused"]), (0, 0))      # declined by the person: neither gift nor cost
        self.assertEqual(b["summary"], "Nothing yet.")
        # a refused offer (breaks the rules) counts as refused
        with M_store(self.w / "b" / "mesh") as st:
            st.log(lb, "in", "offer", "refused", offer="f" * 16, why="its description does not add up")
        b = self.mesh_("b", "value", lb)["links"][lb]
        self.assertEqual(b["refused"], 1)
        self.assertEqual(b["summary"], "Nothing yet. 1 item from them refused.")

    def test_unknown_link_is_refused_and_damaged_lines_are_skipped(self):
        la, lb = self.link()
        self.assertIn("mesh:", self.mesh_("a", "value", "nope", ok=False))
        led = self.w / "a" / "mesh" / "ledger.jsonl"
        with open(led, "a") as f:
            f.write('{"kind": "msg", torn\n')
            f.write(json.dumps({"link": la, "dir": "out", "kind": "msg", "result": "sent", "at": 5}) + "\n")
            f.write(json.dumps({"link": la, "dir": "in", "kind": "share", "result": "received", "at": "x",
                                "offer": ["bad"]}) + "\n")
        a = self.mesh_("a", "value", la)["links"][la]
        self.assertEqual((a["messages_sent"], a["received"], a["days"]), (1, 1, 0))

    def test_given_to_a_task_counts_and_records_of_other_links_do_not_mix(self):
        la, lb = self.link()
        sd = self.w / "b" / "turtle"
        sd.mkdir(parents=True, exist_ok=True)
        al._append(sd, [{"op": "add", "id": "a_1", "key": "k1", "origin": "shared", "link": lb, "kind": "image"},
                        {"op": "add", "id": "a_2", "key": "k2", "origin": "shared", "link": "other", "kind": "image"},
                        {"op": "add", "id": "a_3", "key": "k3", "origin": "own", "kind": "image"},
                        {"op": "used", "id": "a_1", "t": "2026-12-25T00:00:00Z"},
                        {"op": "opened", "id": "a_2", "t": "2026-12-25T00:00:00Z"},
                        {"op": "opened", "id": "a_3", "t": "2026-12-25T00:00:00Z"}])
        b = self.mesh_("b", "value")["links"][lb]
        self.assertEqual((b["used_in_task"], b["opened"]), (1, 0))

    def test_summary_words(self):
        z = {k: 0 for k in V.FIELDS}
        self.assertEqual(V.summary({**z, "days": 0}), "Nothing yet.")
        self.assertEqual(V.summary({**z, "received": 1, "used_in_task": 1, "parts_accepted": 2, "messages_received": 3,
                                    "shared_with_them": 1, "days": 4, "refused": 2}),
                         "Gave you 1 item (1 given to a task), 2 project parts you accepted and 3 messages, on 4 "
                         "different days. You shared 1 item with them. 2 items from them refused.")
        self.assertEqual(V.summary({**z, "shared_with_them": 2, "days": 1}),
                         "Nothing from them yet. You shared 2 items with them.")


def M_store(root):
    return T.M.Store(Path(root))


if __name__ == "__main__":
    os.environ.pop("ORGANISM_ROOT", None)
    unittest.main()
