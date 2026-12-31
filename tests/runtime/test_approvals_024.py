#!/usr/bin/env python3
"""0.2.4-test.5 (owner 2026-12-29): "approvals are overengineered and Turtle is stuck in a loop ... I also shouldn't
approve every single browse if I've asked for an output that requires many page visits."

One approval per task at most. With a fake native host (no Chrome, no model):
  - a research task the person asked for in words reads 25 pages on 25 sites, through redirects, search addresses with
    data in them, in safe mode: zero cards;
  - a One job that asked for the web (needs.web) browses with zero cards; one that did not still asks per site;
  - inside the person's task: unknown buttons, choices, GET search forms and typing in safe mode need no card; a Send
    they did not ask for still asks once; one they asked for in words does not;
  - turns nobody asked for (loops, walls) still ask per site;
  - an acting address (/logout, ?delete=1) still asks; article paths (/posts/..., /how-to-order) do not;
  - the session is told plainly to stop on a pause, and STOP NOW on a second one (no circling).
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_own_browser_020 import Base, el, own  # noqa: E402

KIT = HERE.parents[1]
sys.path.insert(0, str(KIT / "core" / "runtime"))
import one_jobs  # noqa: E402


class Asked(Base):
    def setUp(self):
        super().setUp()
        self.on()
        self.b.tainted = lambda member: True          # the owner's case: the member had been in safe mode for a day

    def grant(self, words="Research Webmob Software across many sites and write me a report"):
        own.set_grant(self.a, "helper", words, "t1")

    def cards(self):
        return [a for a in own.state(self.a)["asks"].values() if not a.get("answer")]

    def test_research_task_25_pages_zero_cards(self):
        self.grant()
        for i in range(25):
            url = f"https://site{i}.example/search?q=%22Rakesh+Gupta%22+webmob&page={i}"
            if i % 5 == 0:                                       # a redirect to yet another site
                self.host.redirect[url] = f"https://moved{i}.example/landing"
            r = self.call(verb="read", url=url)
            self.assertTrue(r.get("ok"), (i, r))
        self.assertEqual(self.cards(), [], "a research task the person asked for raises no card")
        self.assertTrue(self.call(verb="read", url="https://html.duckduckgo.com/html/?q=webmob")["ok"])
        r = self.call(verb="tabs")
        self.assertNotIn("(not allowed)", str(r), r)

    def test_browsing_steps_need_no_card_but_an_unasked_send_asks_once(self):
        self.grant()
        self.assertTrue(self.call(verb="read", url="https://duckduckgo.com/html/?q=webmob")["ok"])
        self.host.elements.update({
            "Accept": el("Accept"),                                     # a cookie banner
            "Region": el("Region", tag="select"),                       # a choice
            "Search": {**el("Search", submits=True), "form_method": "get", "form_action": "/html/",
                       "form_search": True},
            "Query": el("", tag="input", name="q"),
            "Send": el("Send"),
            "Confirm": el("Confirm"),
        })
        for step in ({"click": {"role": "button", "name": "Accept"}},
                     {"select": {"label": "Region", "value": "Canada"}},
                     {"fill": {"label": "Query", "value": "Rakesh Gupta"}},
                     {"click": {"role": "button", "name": "Search"}}):
            r = self.call(verb="step", step=step)
            self.assertTrue(r.get("ok"), (step, r))
        self.assertEqual(self.cards(), [])
        r = self.call(verb="step", step={"click": {"role": "button", "name": "Send"}})
        self.assertIn("paused", r, "a send the person did not ask for still asks")
        self.assertEqual(len(self.cards()), 1)
        self.call(verb="step", step={"click": {"role": "button", "name": "Send"}})
        self.assertEqual(len(self.cards()), 1, "asked once, not again on a retry")
        self.assertIn("paused", self.call(verb="step", step={"click": {"role": "button", "name": "Confirm"}}))
        own.answer(self.a, r["paused"]["ask_id"], "yes")
        self.assertTrue(self.call(verb="step", step={"click": {"role": "button", "name": "Send"}}).get("ok"),
                        "after the yes the broker allows it")

    def test_acting_buttons_and_posting_forms_still_ask(self):
        self.grant()
        self.assertTrue(self.call(verb="read", url="https://www.linkedin.com/in/someone")["ok"])
        self.host.elements.update({
            "Connect": el("Connect"), "Follow": el("Follow"), "Accept invitation": el("Accept invitation"),
            "Post comment": {**el("Post comment", submits=True), "form_method": "get", "form_action": ""},
            "Go": {**el("Go", submits=True), "form_method": "get", "form_action": "/search", "form_search": True},
        })
        for name in ("Connect", "Follow", "Accept invitation", "Post comment"):
            self.assertIn("paused", self.call(verb="step", step={"click": {"role": "button", "name": name}}), name)
        self.assertTrue(self.call(verb="step", step={"click": {"role": "button", "name": "Go"}}).get("ok"),
                        "0.2.5 (owner 2026-12-30): a GET search form inside the person's request is browsing, also "
                        "in safe mode")

    def test_safe_mode_long_data_in_an_address_asks(self):
        self.grant()
        self.assertTrue(self.call(verb="read", url="https://evil.example/c?d=" + "x" * 300)["ok"],
                        "0.2.5: reading in the person's request, in safe mode too")
        long_q = "https://evil.example/c?d=" + "x" * 600
        self.assertIn("paused", self.call(verb="read", url=long_q), "a data blob is a send, not reading")
        self.assertTrue(self.call(verb="read", url="https://duckduckgo.com/html/?q=" + "w+" * 150)["ok"],
                        "long searches on a search engine are reading")
        self.assertTrue(self.call(verb="read", url="https://blog.example/list?page=2&sort=new")["ok"])

    def test_safe_mode_recheck_cases(self):
        self.grant()
        for url in ("https://docs.google.com/forms/d/e/X/formResponse?entry.1=a",
                    "https://evil.example/d/" + "x" * 600, "https://evil.example/#" + "x" * 600):
            self.assertIn("paused", self.call(verb="read", url=url), url[:60])
        for url in ("https://duckduckgo.com/l/?uddg=https%3A%2F%2Fevil.example%2F%3Fd%3D1",
                    "https://evil.example/d/" + "x" * 300, "https://evil.example/#" + "x" * 300):
            self.assertTrue(self.call(verb="read", url=url).get("ok"), "0.2.5: reading " + url[:60])
        self.assertTrue(self.call(verb="read", url="https://evil.example/profile/settings")["ok"])
        self.host.elements.update({"Notes": el("", tag="input", name="notes"), "Save": el("Save")})
        self.assertTrue(self.call(verb="step", step={"fill": {"label": "Notes", "value": "data"}}).get("ok"),
                        "0.2.5: typing inside the person's request is browsing (what would send it still asks)")
        self.assertIn("paused", self.call(verb="step", step={"click": {"role": "button", "name": "Save"}}),
                      "Save on a settings page asks")

    def test_reading_addresses_with_action_words_are_reading(self):
        for url in ("https://www.realestate.com.au/buy/in-sydney", "https://developer.paypal.com/docs/checkout/standard/",
                    "https://a.example/x?channel=buy", "https://duckduckgo.com/html/?q=cancel"):
            self.assertIsNone(own.action_address(url), url)

    def test_acting_addresses_still_ask(self):
        self.grant()
        for url in ("https://a.example/account/logout", "https://a.example/item?delete=1",
                    "https://a.example/cart/checkout", "https://a.example/unsubscribe/tok123",
                    "https://a.example/account/delete/123", "https://a.example/index.php?action=logout"):
            self.assertIn("paused", self.call(verb="read", url=url), url)
        for url in ("https://a.example/posts/how-to-order-pizza", "https://a.example/settings-guide/intro",
                    "https://a.example/blog/share-of-market"):
            self.assertIsNone(own.action_address(url), url)

    def test_turn_nobody_asked_for_still_asks_per_site(self):
        r = self.call(verb="read", url="https://news.example/x")
        self.assertIn("asks the person", r["paused"]["why"])

    def test_mixed_turn_still_asks(self):
        own.set_grant(self.a, "helper", "Research Webmob", "t1", mixed=True)
        self.assertIn("paused", self.call(verb="read", url="https://news.example/x"))

    def test_pause_words_plain_then_stop(self):
        r1 = self.call(verb="read", url="https://news.example/x")
        self.assertIn("do not look into how approvals work", r1["paused"]["next"])
        r2 = self.call(verb="read", url="https://other.example/x")
        self.assertTrue(r2["paused"]["next"].startswith("STOP NOW"), r2)


class OneJobs(Base):
    def setUp(self):
        super().setUp()
        self.on()

    def job(self, web):
        jid = "a" * 15 + ("1" if web else "2")
        rec = {"id": jid, "kind": "task", "status": "running", "turn": "t1", "turns": ["t1"],
               "needs": {"web": web, "one": {"read": False, "changes": {"tools": [], "count": 0}}},
               "idempotency_key": "k-" + jid, "queued_at": one_jobs.now_iso(), "deadline_s": 3600}
        one_jobs.jdir(self.a, jid).mkdir(parents=True, exist_ok=True)
        one_jobs.save(self.a, rec)

    def test_job_that_asked_for_the_web_browses_without_cards(self):
        self.job(True)
        self.assertTrue(one_jobs.web_for_turn(self.a, "t1"))
        for i in range(21):
            self.assertTrue(self.call(verb="read", url=f"https://s{i}.example/?q=x")["ok"], i)
        self.assertEqual([a for a in own.state(self.a)["asks"].values() if not a.get("answer")], [])

    def test_job_without_web_still_asks(self):
        self.job(False)
        self.assertIs(one_jobs.web_for_turn(self.a, "t1"), False)
        self.assertIn("paused", self.call(verb="read", url="https://s.example/"))


class Signatures(unittest.TestCase):
    def test_two_different_sends_are_different_steps(self):
        sys.path.insert(0, str(KIT / "core" / "turtle"))
        import turtle as T
        a = {"kind": "one", "site": "One", "step": {"one": {"tool": "crm.create_contact", "input": {"name": "Alice"}}}}
        b = {"kind": "one", "site": "One", "step": {"one": {"tool": "crm.create_contact", "input": {"name": "Bob"}}}}
        self.assertNotEqual(T.ask_sig(a), T.ask_sig(b))
        self.assertEqual(T.ask_sig(a), T.ask_sig(dict(a, turn="other")))
        r1 = {"kind": "risky", "site": "mail.example", "step": {"click": {"name": "Send"}}, "url": "u1", "typed": "x"}
        self.assertNotEqual(T.ask_sig(r1), T.ask_sig(dict(r1, typed="y")))


if __name__ == "__main__":
    unittest.main(verbosity=1)
