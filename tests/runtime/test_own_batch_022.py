#!/usr/bin/env python3
"""0.2.2 batch approval for own-browser tasks (owner 2026-12-27: "When you want to do a batch job ... you accept the
whole batch job"; cancellations included). Fake native host, no Chrome needed.
  - a task asks once for its batch (what, sites or any, how many, the file it works from); only the person approves;
  - inside it, send/post/submit/delete/cancel and unknown buttons on the batch's sites run without a per-click yes,
    each logged; counted actions stop at the approved number, then the per-click yes is back;
  - paying/buying, passwords/codes/security settings, sign-out and uploads still ask unless the approval names them;
  - cancel flows (subscriptions, memberships, renewals, orders) are covered, also under account/billing pages;
  - the approval belongs to the job (same helper, same words): later sessions continue it, sharing the count; it ends
    when the count is used, on Stop, or after 24 hours; a site the person said never to stays refused.
"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_own_browser_020 as T  # noqa: E402

own, el = T.own, T.el
GMAIL = "https://mail.google.com/mail/u/0/#inbox"


class Batch(T.Base):
    def setUp(self):
        super().setUp()
        self.on()

    def ask_batch(self, **spec):
        body = {"verb": "batch", "what": "send the 3 emails in leads.csv", "sites": "mail.google.com", "count": 3,
                "source": "leads.csv", **spec}
        return self.call(**body)

    def approve(self, **spec):
        r = self.ask_batch(**spec)
        self.assertIn("paused", r, r)
        own.answer(self.a, r["paused"]["ask_id"], "yes")
        r = self.ask_batch(**spec)
        self.assertTrue(r["ok"], r)
        return r

    def allow_sites(self, *sites):
        d = own.state(self.a)
        for x in sites:
            d["sites"][x] = "always"
        own._wj(self.sd / own.STATE, d)

    def at(self, url, **elements):
        self.host.page["url"] = url
        self.host.elements.update(elements)

    def step(self, **st):
        return self.call(verb="step", step=st)

    def acts(self):
        return [m for m in self.host.got if m.get("cmd") == "act"]

    def test_one_approval_then_sends_run_counted_to_the_limit(self):
        r = self.ask_batch()
        self.assertIn("paused", r)
        ask = next(a for a in own.app_state(self.a)["asks"] if a["id"] == r["paused"]["ask_id"])
        self.assertEqual(ask["kind"], "batch")
        for words in ("mail.google.com", "Up to 3 actions", "leads.csv", "Still asks you each time for: paying",
                      "not counted", "24 hours pass"):
            self.assertIn(words, ask["typed"])
        with mock.patch.dict(os.environ, {"ORGANISM_TURN": "id-a/t1"}):
            with self.assertRaises(PermissionError):
                own.answer(self.a, ask["id"], "yes")                 # a task cannot approve its own batch
        own.answer(self.a, ask["id"], "yes")
        self.assertTrue(self.ask_batch()["ok"])
        self.at(GMAIL, Compose=el("Compose", tag="div", role="button"), To=el("", tag="input", aria="To recipients"),
                Send=el("Send", tag="div", role="button", aria="Send (Ctrl-Enter)"))
        self.marked.clear()
        for _ in range(3):
            self.assertTrue(self.step(click={"role": "button", "name": "Compose"})["ok"])     # unknown button: free
            self.assertTrue(self.step(fill={"label": "To", "value": "lead@example.com"})["ok"])
            self.assertTrue(self.step(click={"role": "button", "name": "Send"})["ok"])
        r = self.step(click={"role": "button", "name": "Send"})
        self.assertIn("paused", r, "a 4th send went through a batch of 3")
        self.assertIn("used up", r["paused"]["why"])
        self.assertEqual(own.app_state(self.a)["batches"][0]["used"], 3)
        rows = [json.loads(x) for x in (self.sd / own.LOG).read_text().splitlines()]
        self.assertEqual(sum(1 for x in rows if str(x.get("result", "")).startswith("batch send")), 3)
        self.assertNotIn("site", [a["kind"] for a in own.app_state(self.a)["asks"]], "the batch site was asked again")

    def test_payment_password_signout_upload_still_ask(self):
        self.approve(sites="shop.example", what="delete my old listings", count=10)
        self.at("https://shop.example/listings", Pay=el("Pay now"), Pw=el("", tag="input", type_="password", name="pw"),
                Out=el("Sign out"), Del=el("Delete listing"),
                File=el("", tag="input", type_="file", name="upload"))
        self.assertTrue(self.step(click={"role": "button", "name": "Del"})["ok"])
        self.assertIn("paused", self.step(click={"role": "button", "name": "Pay"}))
        self.assertIn("paused", self.step(fill={"label": "Pw", "value": "x"}))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Out"}))
        self.assertIn("paused", self.step(check={"label": "File"}))

    def test_named_extras_are_covered(self):
        self.approve(sites="shop.example", what="buy the 2 parts in parts.csv", count=2, also="payment")
        self.at("https://shop.example/cart", Pay=el("Pay now"))
        self.assertTrue(self.step(click={"role": "button", "name": "Pay"})["ok"])
        self.assertTrue(self.step(click={"role": "button", "name": "Pay"})["ok"])
        self.assertIn("paused", self.step(click={"role": "button", "name": "Pay"}))

    def test_cancel_all_subscriptions_on_sites_found(self):
        self.approve(sites="any", what="cancel all my subscriptions", count=5, source="")
        r = self.call(verb="read", url="https://stream.example/account/billing")
        self.assertIn("asks the person", r["paused"]["why"])        # any-site batch: each new site asks once
        own.answer(self.a, r["paused"]["ask_id"], "once")
        self.assertTrue(self.call(verb="read", url="https://stream.example/account/billing")["ok"])
        self.at("https://stream.example/account/subscription/cancel",
                C1=el("Cancel subscription"), C2=el("Cancel membership", tag="a", href="/account/cancel"),
                C3=el("Turn off auto-renew"), C4=el("Yes, cancel", tag="button", submits=True),
                Order=el("Cancel order"), Reason=el("", tag="input", type_="radio", name="reason", aria="Too expensive"),
                Pay=el("Upgrade and pay"), Pw=el("Change password"))
        for n in ("C1", "C2", "C3", "C4", "Order"):
            self.assertTrue(self.step(click={"role": "button", "name": n})["ok"], n)
        self.assertTrue(self.step(check={"label": "Reason"})["ok"])
        self.assertIn("paused", self.step(click={"role": "button", "name": "Pay"}), "paying is not cancelling")
        self.assertIn("paused", self.step(click={"role": "button", "name": "Pw"}), "security is not cancelling")
        self.assertEqual(len([m for m in self.acts() if "click" in m["step"]]), 5)
        d = own.state(self.a)
        d["sites"]["never.example"] = "never"                        # said earlier: an any-site batch keeps it
        own._wj(self.sd / own.STATE, d)
        self.assertIn("said never", self.call(verb="read", url="https://never.example/")["error"])

    def test_other_sites_are_outside_the_batch(self):
        self.approve()
        self.at("https://other.example/", Send=el("Send"))
        r = self.call(verb="read", url="https://other.example/")
        self.assertIn("asks the person", r["paused"]["why"])

    def test_the_job_outlives_a_session_and_ends_on_stop(self):
        self.approve()
        own.revoke_turn(self.a, "t1")
        self.assertEqual(len(own.app_state(self.a)["batches"]), 1)  # the job stays for its next session
        self.tok = own.issue_token(self.a, "t1b", "helper")
        self.assertTrue(self.ask_batch()["ok"])
        with mock.patch.dict(os.environ, {"ORGANISM_ROOT": str(self.a)}):
            with mock.patch("builtins.print"):
                own.owner_cli(["stop"])
        self.assertEqual(own.state(self.a)["batches"], {})

    def test_bad_requests_and_never_sites(self):
        for bad in ({"count": 0}, {"count": 501}, {"sites": "not a site!"}, {"sites": "any,a.com"}, {"what": ""},
                    {"also": "everything"}):
            self.assertIn("error", self.ask_batch(**bad), bad)
        d = own.state(self.a)
        d["sites"]["mail.google.com"] = "never"
        own._wj(self.sd / own.STATE, d)
        self.assertIn("said never", self.ask_batch()["error"])

    def test_review_b1_safe_mode_query_only_to_named_sites(self):
        self.approve(sites="any", what="cancel all my subscriptions", count=5, source="")
        tok = self.tok
        with mock.patch.object(self.b, "tainted", lambda m: True):
            for u in ("https://attacker.example/c?d=SECRET", "https://evil.example/post?d=SECRET",
                      "https://evil2.example/SECRET-IN-PATH"):
                r = self.b.handle(tok, {"verb": "read", "url": u})
                self.assertIn("paused", r, "an any-site batch opened a new site without asking: " + u)
        self.tok = own.issue_token(self.a, "t2", "helper")
        self.approve(what="send the 3 emails in leads.csv")
        with mock.patch.object(self.b, "tainted", lambda m: True):
            r = self.b.handle(self.tok, {"verb": "read", "url": "https://mail.google.com/mail/?authuser=x"})
            self.assertTrue(r["ok"], r)                              # the named site: covered

    def test_review_b2_payment_pages_ask_unless_cancel(self):
        self.approve(sites="any", what="cancel all my subscriptions", count=5, source="")
        self.allow_sites("bank.example", "shop.example", "acct.example", "www.amazon.example", "billing.stripe.example")
        self.at("https://bank.example/payments/transfer", Confirm=el("Confirm", submits=True),
                Amount=el("", tag="input", name="amount", aria="Amount"), Cancel=el("Cancel transfer"))
        with mock.patch.object(self.b, "tainted", lambda m: True):  # (untainted: typing is not gated at all)
            self.assertIn("paused", self.step(fill={"label": "Amount", "value": "5000"}))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Confirm"}))
        self.assertTrue(self.step(click={"role": "button", "name": "Cancel"})["ok"])
        self.at("https://shop.example/checkout", Go=el("Complete", submits=True))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Go"}))
        self.at("https://acct.example/security/password", Save=el("Save"))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Save"}))
        self.at("https://www.amazon.example/gp/buy/spc/handlers/display.html", Cont=el("Continue", submits=True))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Cont"}))
        self.at("https://billing.stripe.example/p/session", Upd=el("Update"))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Upd"}))

    def test_review_m1_extras_are_shown_first_and_whole(self):
        long = ",".join(f"s{i}-" + "x" * 50 + ".example" for i in range(10))
        r = self.ask_batch(sites=long, also="payment", source="y" * 200)
        ask = next(a for a in own.app_state(self.a)["asks"] if a["id"] == r["paused"]["ask_id"])
        self.assertTrue(ask["typed"].startswith("ALSO ALLOWED WITHOUT ASKING: paying or buying"), ask["typed"][:80])
        self.assertIn("24 hours pass", ask["typed"])

    def test_review_m2_cancel_never_beats_pay_or_security(self):
        self.approve(sites="any", what="cancel all my subscriptions", count=5, source="")
        self.allow_sites("shop.example")
        self.at("https://shop.example/account/subscription/cancel", Ok=el("Cancel membership"))
        self.assertTrue(self.step(click={"role": "button", "name": "Ok"})["ok"])   # the site is open: the rest is real
        self.at("https://shop.example/account/subscription/cancel",
                Buy=el("Buy now", tag="a", href="/checkout/pay?oneclick=1", id_="cancel"),
                Out=el("Abmelden"), Off=el("Log off"), Jp=el("ログアウト"),
                Start=el("Start Premium - cancel anytime", submits=True))
        self.assertIn("paused", self.step(click={"role": "link", "name": "Buy"}))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Out"}))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Off"}))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Jp"}))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Start"}))
        f = dict(el("Cancel", submits=True))
        f["form_action"] = "/checkout/pay"
        self.at("https://shop.example/account/subscription/cancel", Fc=f)
        self.assertIn("paused", self.step(click={"role": "button", "name": "Fc"}), "a Cancel posting to /checkout/pay")
        r = self.call(verb="step", step={"goto": "https://shop.example/account/password/reset?next=cancel"})
        self.assertIn("paused", r, "an address whose query says cancel passed as a cancellation")

    def test_review_stop_ends_jobs_and_open_questions(self):
        self.approve()
        r = self.ask_batch(count=2)
        with mock.patch.dict(os.environ, {"ORGANISM_ROOT": str(self.a)}):
            with mock.patch("builtins.print"):
                own.owner_cli(["stop"])
        self.assertEqual(own.state(self.a)["batches"], {})
        with self.assertRaises(LookupError):                         # open questions go with Stop
            own.answer(self.a, r["paused"]["ask_id"], "yes")

    def test_final_check_query_and_page_words(self):
        self.approve(sites="shop.example,acct.example", what="clean up my shop", count=9, source="")
        f = dict(el("Go", submits=True))
        f["form_action"] = "/do?op=pay"
        g = dict(el("Confirm", submits=True, id_="cancel-guard", aria="Confirm - cancel anytime"))
        self.at("https://shop.example/list", Out=el("Log", tag="a", href="/index.php?action=logout"),
                Buy=el("Get it", tag="a", href="/shop?action=purchase"), F=f)
        for n in ("Out", "Buy", "F"):
            self.assertIn("paused", self.step(click={"role": "button", "name": n}), n)
        self.assertIn("paused", self.call(verb="step", step={"goto": "https://shop.example/x?logout=1"}))
        self.at("https://shop.example/checkout", G=g)
        self.assertIn("paused", self.step(click={"role": "button", "name": "G"}), "aria 'cancel' on a checkout page")
        self.at("https://acct.example/settings/email", Save=el("Save"))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Save"}))
        ask = self.ask_batch(sites="shop.example", what="sign out of old sessions", count=1, source="", also="account")
        ask = next(a for a in own.app_state(self.a)["asks"] if a["id"] == ask["paused"]["ask_id"])
        self.assertIn("signing out", ask["typed"].split("Still asks")[0])

    def test_the_approval_belongs_to_the_job_across_sessions(self):
        r = self.ask_batch()
        own.revoke_turn(self.a, "t1")                                  # the session ended before the person answered
        own.answer(self.a, r["paused"]["ask_id"], "yes")
        self.tok = own.issue_token(self.a, "t2", "helper")
        self.at(GMAIL, Send=el("Send", tag="div", role="button", aria="Send (Ctrl-Enter)"))
        self.assertIn("paused", self.step(click={"role": "button", "name": "Send"}), "covered before it asked")
        self.assertTrue(self.ask_batch()["ok"], "a later session of the same job lost the approval")
        self.assertTrue(self.step(click={"role": "button", "name": "Send"})["ok"])
        self.assertIn("paused", self.ask_batch(count=4), "a different job (count) took the approval")
        other = own.issue_token(self.a, "t3", "writer")
        self.assertIn("paused", self.b.handle(other, {"verb": "batch", "what": "send the 3 emails in leads.csv",
                                                      "sites": "mail.google.com", "count": 3, "source": "leads.csv"}),
                      "another helper took the approval")
        own.revoke_turn(self.a, "t2")
        self.tok = own.issue_token(self.a, "t4", "helper")
        self.assertTrue(self.ask_batch()["ok"])
        for _ in range(2):
            self.assertTrue(self.step(click={"role": "button", "name": "Send"})["ok"])
        self.assertIn("used up", self.step(click={"role": "button", "name": "Send"})["paused"]["why"])

    def test_batch_ends_after_24_hours(self):
        self.approve()
        d = own.state(self.a)
        for b in d["batches"].values():
            b["at"] -= own.BATCH_TTL + 1
        own._wj(self.sd / own.STATE, d)
        self.at(GMAIL, Send=el("Send", tag="div", role="button", aria="Send (Ctrl-Enter)"))
        r = self.step(click={"role": "button", "name": "Send"})
        self.assertIn("paused", r)
        self.assertEqual(own.app_state(self.a)["batches"], [])

    def test_focused_check_queries_never_say_cancel(self):
        c = own.batch_class
        self.assertEqual(c("it may confirm, save or send something", "confirm cancel btn",
                           "https://shop.com/billing/confirm?x=%0Acancel", "Confirm"), "payment")
        self.assertEqual(c("it may confirm, save or send something", "confirm cancel btn",
                           "https://bank.com/transfer?x=%0Acancel", "Confirm"), "payment")
        self.assertEqual(c("it may confirm, save or send something", "confirm cancel btn",
                           "https://bank.com/transfer?x=%20%00q%20cancel", "Confirm"), "payment")
        self.assertEqual(c("this address may do something (sign out, delete, pay, send or change settings)",
                           own._addr_words("https://x.example/account?next=%0Acancel"), "",
                           plain=own._path_words("https://x.example/account?next=%0Acancel")), "other")
        self.assertEqual(own._path_words(None), "")

    def test_focused_check_second_card_and_used_up(self):
        r1 = self.ask_batch(count=1)
        t2 = own.issue_token(self.a, "t2", "helper")
        r2 = self.b.handle(t2, {"verb": "batch", "what": "send the 3 emails in leads.csv", "sites": "mail.google.com",
                                "count": 1, "source": "leads.csv"})
        own.answer(self.a, r1["paused"]["ask_id"], "yes")
        self.assertTrue(self.ask_batch(count=1)["ok"])
        self.at(GMAIL, Send=el("Send", tag="div", role="button", aria="Send (Ctrl-Enter)"))
        self.assertTrue(self.step(click={"role": "button", "name": "Send"})["ok"])
        if "paused" in r2 and r2["paused"]["ask_id"] != r1["paused"]["ask_id"]:
            with self.assertRaises(LookupError):                       # the second card closed with the first yes
                own.answer(self.a, r2["paused"]["ask_id"], "yes")
        self.assertIn("paused", self.step(click={"role": "button", "name": "Send"}), "the count was reset")
        self.assertIn("paused", self.ask_batch(count=1), "a used-up job must ask again")

    def test_classes(self):
        c = own.batch_class
        self.assertEqual(c("it may send or publish something", "send"), "send")
        self.assertEqual(c("it may delete something", "cancel subscription"), "cancel")
        self.assertEqual(c("it may pay or buy", "cancel my order"), "cancel")
        self.assertEqual(c("it may pay or buy", "place order"), "payment")
        self.assertEqual(c("it may change account or security settings", "change password"), "account")
        self.assertEqual(c("it changes a payment or account page", "reason", "https://x.example/billing"), "payment")
        self.assertEqual(c("it changes a payment or account page", "reason", "https://x.example/plan/cancel"), "payment")
        self.assertEqual(c("it changes a choice on the page", "reason", "https://x.example/plan/cancel"), "other")
        self.assertEqual(c("it fills a password, code or card field", "card"), "account")
        self.assertEqual(c("this link may sign out, delete, pay, send or change settings", "/logout"), "account")
        self.assertEqual(c("this link may sign out, delete, pay, send or change settings", "/account/cancel"), "cancel")
        self.assertEqual(c("a helper in safe mode would send data in the address", "/mail/"), "query")
        self.assertEqual(c("Turtle asks before pressing a button it does not know is harmless", "compose"), "other")
        self.assertEqual(c("pressing Enter or another key can send a form", ""), "send")


if __name__ == "__main__":
    unittest.main()
