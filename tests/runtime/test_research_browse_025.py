#!/usr/bin/env python3
"""0.2.5-test.1 (owner 2026-12-30): "still getting browser_risky for normal browsing during research, interrupting
research tasks". In 0.2.4 the cards came from the safe-mode address check (a path part over 60 characters) on
article addresses a One Research job read (www.einpresswire.com/article/<id>/<long slug>,
business.times-online.com/times-online/article/<long slug>).

With a fake native host (no Chrome, no model), in safe mode (the owner's member had been tainted for days):
  - the owner's exact addresses from the 0.2.4 logs: zero cards, in a One job that asked for the web and in a task the
    person asked for in words;
  - a fuzz of 600 research page flows (search pages of 4 engines with long tracking parameters, result clicks through
    redirect links, LinkedIn / directory / press / news / blog / podcast / company pages with long slugs, tracking
    parameters, cookie banners, scrolling, plain links, site search forms, typing a query): zero cards;
  - still asked once: an acting address (/logout), a form answer sent by address (formResponse), a data blob of 512+
    characters off a search engine, a Send button, a POST form.
"""
import random
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_own_browser_020 import Base, el, own  # noqa: E402

KIT = HERE.parents[1]
sys.path.insert(0, str(KIT / "core" / "runtime"))
import one_jobs  # noqa: E402

OWNER_CASES = (   # the addresses the 0.2.4 logs show as browser_risky cards in requested research (public pages)
    "https://www.einpresswire.com/article/715652291/fifth-avenue-animate-revolutionizes-business-marketing-with-"
    "unique-explainer-videos",
    "https://business.times-online.com/times-online/article/fifth-avenue-animate-launches-new-website-to-highlight-"
    "expertise-in",
    "https://html.duckduckgo.com/html/?q=%22Arun+Mehta%22+%22Bytecraft+Software+Solutions%22",
    "https://duckduckgo.com/html/?q=%22Arun+Mehta%22+%22Bytecraft+Software+Solutions%22",
)

WORDS = ("ninth avenue pictures explainer video studio saas ai marketing founder creative director toronto mississauga "
         "software solutions bytecraft development agency team about leadership interview podcast keynote conference "
         "press release launches new website highlight expertise revolutionizes business unique growth series funding "
         "partner client case study 2026 award winning best top rated reviews").split()


def slug(r, lo, hi):
    out = []
    while len("-".join(out)) < lo:
        out.append(r.choice(WORDS))
    return "-".join(out)[:hi].strip("-")


def tracking(r):
    ps = []
    if r.random() < .5:
        ps += [f"utm_source={r.choice(['linkedin', 'newsletter', 'twitter'])}", "utm_medium=social",
               f"utm_campaign={slug(r, 10, 50)}"]
    if r.random() < .3:
        ps.append("fbclid=IwAR" + "".join(r.choice("abcdefghijklmnopqrstuvwxyzABCDEFGHIJ0123456789_-") for _ in range(90)))
    if r.random() < .2:
        ps.append("gclid=" + "".join(r.choice("abcdefABCDEF0123456789") for _ in range(80)))
    return ("?" + "&".join(ps)) if ps else ""


def pages(r):
    """One research flow: a list of ('read', url) / ('step', step)."""
    name, co = r.choice([("Dana Whitlow", "Ninth Avenue Pictures"), ("Arun Mehta", "Bytecraft Software Solutions"),
                         ("Olga P.", "Right Away Development")])
    q = '"' + name + '" ' + co + r.choice(["", " linkedin", " email", " phone", " podcast", " press"])
    qq = q.replace(" ", "+").replace('"', "%22")
    cvid = "".join(r.choice("0123456789ABCDEF") for _ in range(32))
    out = [("read", r.choice([f"https://html.duckduckgo.com/html/?q={qq}", f"https://lite.duckduckgo.com/lite/?q={qq}",
                              f"https://www.bing.com/search?q={qq}&form=QBRE&sp=-1&ghc=1&lq=0&pq={qq[:40]}&sc=12-40&qs=n"
                              f"&sk=&cvid={cvid}",
                              f"https://www.google.com/search?q={qq}&oq={qq[:30]}&gs_lcrp=EgZjaHJvbWUyBggAEEUYOdIBCDQ1NjFqMGo3"
                              "qAIAsAIA&sourceid=chrome&ie=UTF-8",
                              f"https://search.brave.com/search?q={qq}&source=web"]))]
    host = r.choice(["ninthavenuepictures.example", "bytecraftsoftwaresolutions.com", "rightawaydev.com"])
    targets = [
        f"https://www.linkedin.com/in/{slug(r, 8, 30)}-{r.randrange(10**8, 10**9):x}/" + r.choice(
            ["", "?trk=public_profile_browsemap", "?originalSubdomain=ca"]),
        f"https://www.linkedin.com/company/{slug(r, 8, 40)}/about/",
        f"https://www.crunchbase.com/organization/{slug(r, 8, 40)}",
        f"https://theorg.com/org/{slug(r, 8, 30)}/org-chart/{slug(r, 8, 30)}",
        f"https://clutch.co/profile/{slug(r, 8, 40)}#highlights",
        f"https://www.einpresswire.com/article/{r.randrange(10**8, 10**9)}/{slug(r, 60, 140)}",
        f"https://business.times-online.com/times-online/article/{slug(r, 60, 120)}",
        f"https://www.prnewswire.com/news-releases/{slug(r, 60, 160)}-{r.randrange(10**8, 10**9)}.html",
        f"https://medium.com/@{slug(r, 6, 20)}/{slug(r, 40, 110)}-{''.join(r.choice('0123456789abcdef') for _ in range(12))}",
        f"https://www.youtube.com/watch?v={''.join(r.choice('abcdefghijkABCDEFG0123456789_-') for _ in range(11))}",
        f"https://podcasts.apple.com/us/podcast/{slug(r, 30, 90)}/id{r.randrange(10**9, 10**10)}?i={r.randrange(10**12, 10**13)}",
        f"https://x.com/{slug(r, 4, 15).replace('-', '')}/status/{r.randrange(10**17, 10**18)}",
        f"https://github.com/{slug(r, 4, 20)}",
        f"https://{host}/" + r.choice(["", "about", "about-us", "team", "contact-us", "blog/" + slug(r, 40, 150)]),
        f"https://www.facebook.com/{slug(r, 6, 30).replace('-', '')}/about/",
        f"https://rocketreach.co/{slug(r, 10, 40)}-email_{r.randrange(10**8, 10**9)}",
    ]
    for _ in range(r.randint(3, 9)):
        u = r.choice(targets) + (tracking(r) if r.random() < .4 else "")
        if r.random() < .25:     # a result click through the engine's redirect link
            u = "https://duckduckgo.com/l/?uddg=" + __import__("urllib.parse").parse.quote(u, safe="") + "&rut=" + \
                "".join(r.choice("0123456789abcdef") for _ in range(64))
        out.append(("read", u))
        for _ in range(r.randint(0, 3)):
            out.append(("step", r.choice([{"scroll": "down"}, {"click": {"role": "button", "name": "Accept"}},
                                          {"click": {"role": "link", "name": "About"}},
                                          {"click": {"role": "link", "name": "Team"}},
                                          {"click": {"role": "button", "name": "Search"}},
                                          {"fill": {"label": "Query", "value": name}},
                                          {"click": {"role": "button", "name": "Show more"}}])))
    return out


class Flows(Base):
    def setUp(self):
        super().setUp()
        self.on()
        self.b.tainted = lambda member: True          # the owner's member: in safe mode for days
        self.host.elements.update({
            "Accept": el("Accept"), "Show more": el("Show more"),
            "About": el("About", tag="a", href="/about"), "Team": el("Our team", tag="a", href="/team"),
            "Search": {**el("Search", submits=True), "form_method": "get", "form_action": "/search",
                       "form_search": True},
            "Query": el("", tag="input", name="q"),
            "Send": el("Send"), "Contact": {**el("Send message", submits=True), "form_method": "post",
                                            "form_action": "/contact"},
        })

    def cards(self):
        return [a for a in own.state(self.a)["asks"].values() if not a.get("answer")]

    def as_one_job(self):
        jid = "b" * 16
        rec = {"id": jid, "kind": "task", "status": "running", "turn": "t1", "turns": ["t1"],
               "needs": {"web": True, "one": {"read": False, "changes": {"tools": [], "count": 0}}},
               "idempotency_key": "k-" + jid, "queued_at": one_jobs.now_iso(), "deadline_s": 3600}
        one_jobs.jdir(self.a, jid).mkdir(parents=True, exist_ok=True)
        one_jobs.save(self.a, rec)

    def as_words(self):
        own.set_grant(self.a, "helper", "Research Dana Whitlow at Ninth Avenue Pictures: LinkedIn, email, phone", "t1")

    def run_flow(self, flow):
        for kind, x in flow:
            r = self.call(verb="read", url=x) if kind == "read" else self.call(verb="step", step=x)
            self.assertNotIn("paused", r, (kind, x, r))

    def test_owner_cases_zero_cards_one_job(self):
        self.as_one_job()
        for u in OWNER_CASES:
            self.assertTrue(self.call(verb="read", url=u).get("ok"), u)
        self.assertEqual(self.cards(), [])

    def test_owner_cases_zero_cards_asked_in_words(self):
        self.as_words()
        for u in OWNER_CASES:
            self.assertTrue(self.call(verb="read", url=u).get("ok"), u)
        self.assertEqual(self.cards(), [])

    def test_fuzz_600_research_flows_zero_cards(self):
        r = random.Random(20261230)
        n_reads = 0
        for i in range(600):
            if i % 2:
                self.as_one_job()
            else:
                self.as_words()
            flow = pages(r)
            n_reads += sum(1 for k, _x in flow if k == "read")
            self.run_flow(flow)
        self.assertEqual(self.cards(), [], "no card in 600 research flows")
        self.assertGreater(n_reads, 2000)

    def test_outside_actions_still_ask(self):
        self.as_one_job()
        for u in ("https://a.example/account/logout", "https://docs.google.com/forms/d/e/X/formResponse?entry.1=x",
                  "https://evil.example/c?d=" + "x" * 600):
            self.assertIn("paused", self.call(verb="read", url=u), u)
        self.assertTrue(self.call(verb="read", url="https://ninthavenuepictures.example/contact-us").get("ok"))
        for name in ("Send", "Contact"):
            self.assertIn("paused", self.call(verb="step", step={"click": {"role": "button", "name": name}}), name)


if __name__ == "__main__":
    unittest.main(verbosity=1)
