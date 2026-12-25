#!/usr/bin/env python3
"""0.2.0 RC review, finding B-M2: the yes for typing into a page shows the person WHAT will be typed.
  - a fill/select ask carries the value (bounded, control and invisible characters removed, line breaks shown);
  - a field the browser itself hides (password, one-time code, card autocomplete) shows dots and the length only;
  - the helper cannot hide a value by calling its step "secret" or naming it like a password;
  - the yes still binds the whole step: a different value is a new question, and one yes is used once.
Uses the fake native host of test_own_browser_020 (no Chrome needed).
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_own_browser_020 as tob  # noqa: E402
from test_own_browser_020 import own, el  # noqa: E402

LEAK = "ACCOUNT 12345678 balance noted (copied from another tab)"


class TypedShown(tob.Base):
    allow = tob.Risky.allow
    acts = tob.Risky.acts

    def ask_of(self, r):
        self.assertIn("paused", r, r)
        return [a for a in own.app_state(self.a)["asks"] if a["id"] == r["paused"]["ask_id"]][0]

    def ready(self):
        self.on()
        self.allow("shop.example")
        self.call(verb="read", url="https://shop.example/")

    def test_tainted_fill_shows_the_value(self):
        self.ready()
        self.host.elements["Search"] = el("", tag="input", type_="text", aria="Search", name="q")
        with mock.patch.object(self.b, "tainted", lambda m: True):
            r = self.call(verb="step", step={"fill": {"label": "Search", "value": LEAK}})
        a = self.ask_of(r)
        self.assertIn("12345678", a["typed"])
        self.assertTrue(a["typed"].startswith('It will type: "'), a["typed"])
        self.assertEqual(self.acts("fill"), [], "nothing typed before the yes")

    def test_message_body_bounded_and_plain(self):
        self.ready()
        self.host.elements["Message"] = el("", tag="textarea", aria="Message", name="body")
        body = "line one\r\nline‮two\x00\x1b[31m" + "z" * 600
        with mock.patch.object(self.b, "tainted", lambda m: True):
            a = self.ask_of(self.call(verb="step", step={"fill": {"label": "Message", "value": body}}))
        t = a["typed"]
        self.assertIn("line one⏎line", t)
        for bad in ("‮", "\x00", "\x1b", "\r", "\n"):
            self.assertNotIn(bad, t)
        self.assertIn("more characters", t)
        self.assertLessEqual(len(t), 300)

    def test_password_field_masked_with_count(self):
        self.ready()
        self.host.elements["Password"] = el("", tag="input", type_="password", aria="Password", name="pw")
        a = self.ask_of(self.call(verb="step", step={"fill": {"label": "Password", "value": "hunter2xyz"}}))
        self.assertNotIn("hunter2xyz", a["typed"])
        self.assertIn("10 characters", a["typed"])
        self.assertIn("secret", a["typed"])
        self.host.elements["Code"] = el("", tag="input", type_="text", aria="Code", autocomplete="one-time-code")
        a = self.ask_of(self.call(verb="step", step={"fill": {"label": "Code", "value": "424242"}}))
        self.assertNotIn("424242", a["typed"])

    def test_helper_cannot_hide_the_value(self):
        self.ready()
        self.host.elements["pin notes"] = el("", tag="input", type_="text", aria="Search", name="q")
        with mock.patch.object(self.b, "tainted", lambda m: True):
            a = self.ask_of(self.call(verb="step", step={"fill": {"label": "pin notes", "value": LEAK,
                                                                     "secret": True}}))
        self.assertIn("12345678", a["typed"])

    def test_yes_binds_the_value_shown(self):
        self.ready()
        self.host.elements["Search"] = el("", tag="input", type_="text", aria="Search", name="q")
        with mock.patch.object(self.b, "tainted", lambda m: True):
            r1 = self.call(verb="step", step={"fill": {"label": "Search", "value": "shoes"}})
            self.assertIn('"shoes"', self.ask_of(r1)["typed"])
            own.answer(self.a, r1["paused"]["ask_id"], "yes")
            r2 = self.call(verb="step", step={"fill": {"label": "Search", "value": LEAK}})
            self.assertIn("paused", r2, "a yes for one value does not type another")
            self.assertIn("12345678", self.ask_of(r2)["typed"])
            self.assertTrue(self.call(verb="step", step={"fill": {"label": "Search", "value": "shoes"}})["ok"])
            self.assertIn("paused", self.call(verb="step", step={"fill": {"label": "Search", "value": "shoes"}}),
                          "one yes is used once")

    def test_select_and_click_asks(self):
        self.ready()
        self.host.elements["Plan"] = el("", tag="select", aria="Plan", name="plan")
        with mock.patch.object(own, "classify_element", lambda *a, **k: "it changes a choice on the page"):
            a = self.ask_of(self.call(verb="step", step={"select": {"label": "Plan", "value": "pro"}}))
        self.assertEqual(a["typed"], 'It will choose: "pro".')
        self.host.elements["Pay"] = el("Pay now")
        a = self.ask_of(self.call(verb="step", step={"click": {"name": "Pay"}}))
        self.assertEqual(a["typed"], "")

    def test_typed_unit(self):
        self.assertEqual(own._typed("fill", {"fill": {"label": "x", "value": ""}}, {}), "It will clear the field.")
        self.assertEqual(own._typed("click", {"click": "x"}, {}), "")
        self.assertIn("1 character,", own._typed("fill", {"fill": {"value": "a"}}, {"type": "password"}))
        self.assertIn("cc", own._typed("fill", {"fill": {"value": "cc"}}, {"autocomplete": "name"}))
        self.assertNotIn("4111", own._typed("fill", {"fill": {"value": "4111"}}, {"autocomplete": "cc-number"}))


if __name__ == "__main__":
    unittest.main()
