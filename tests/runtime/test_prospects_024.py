#!/usr/bin/env python3
# test-timeout: 300
"""0.2.4-test.8 (owner 2026-12-29: "Find prospects ... scrape for publicly available contacts / emails at scale, filter
low quality / irrelevant contacts"): core/research/prospects.py on recorded pages of invented businesses, no network.
  people(): named people with titles, their own published emails and LinkedIn from a company's team pages;
  check(): every prospect needs a source page and a real business (site opens, not parked or for sale), not a site
  One already has, no one twice; emails only business addresses on the company's own domain that take mail, never a
  shared inbox when a named person is kept; LinkedIn only theirs; fit score + reason; how_many_more; the cursor."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "research"), str(KIT / "tests" / "runtime")]
os.environ["RESEARCH_NO_DNS"] = "1"
os.environ["RESEARCH_NO_SEARCH"] = "1"
import research as R  # noqa: E402
import prospects as P  # noqa: E402
import test_research_playbook_024 as PB  # noqa: E402

PASS = FAIL = 0


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}", flush=True)
    else:
        FAIL += 1
        print(f"  FAIL {name} {str(extra)[:900]}", flush=True)


B = PB.B
PARKED_SITE = "https://quietharbor-dental.example"
OTHER = "https://northgate-roofing.example"


def replay() -> dict:
    r = PB.replay()
    r[f"{PARKED_SITE}/"] = {"status": 200, "final": f"{PARKED_SITE}/",
                            "body": "<title>quietharbor-dental.example is for sale</title><p>Buy this domain</p>"}
    r[f"{OTHER}/"] = {"status": 200, "final": f"{OTHER}/", "body": "<title>Northgate Roofing</title>"}
    return r


def main() -> int:
    print("1. people on a company's own site")
    out = P.people(B, fetcher=R.Fetcher(replay=replay()))
    ppl = {p["name"]: p for p in out["people"]}
    ok("the site and its company name", out["site"] == B and out["company"].startswith("Bluefinch"), out)
    ok("named people with their titles", ppl.get("Tomas Reyne", {}).get("title", "").startswith("Founder") and
       ppl.get("Mara Quill", {}).get("title") == "Operations Director", ppl)
    ok("their own published email and LinkedIn, with the page", ppl["Mara Quill"]["email"] ==
       "mara.quill@bluefinch-roofing.example" and ppl["Tomas Reyne"]["linkedin"].endswith("tomas-reyne-4410a") and
       all(s.startswith(B) for p in ppl.values() for s in p["sources"]), ppl)
    ok("headings and menu words are not people", not any(n in ppl for n in ("Our Team", "Contact Us", "Our team")),
       list(ppl))
    ok("a parked domain lists nobody", not P.people(PARKED_SITE, fetcher=R.Fetcher(replay=replay()))["people"])

    print("2. the quality gate")
    good = {"name": "Mara Quill", "title": "Operations Director", "company": "Bluefinch Roofing", "company_website": B,
            "email": "mara.quill@bluefinch-roofing.example", "phone": "555.201.4401",
            "linkedin": "https://www.linkedin.com/in/tomas-reyne-4410a", "location": "Riverton, ON",
            "sources": [f"{B}/our-team"]}
    page = {"prospects": [
        good,
        dict(good, name="Tomas Reyne", email="info@bluefinch-roofing.example", linkedin="", title="Managing Director"),
        dict(good, name="Ray Desk", email="", linkedin="", title="Receptionist"),
        dict(good, name="Mara Quill"),                                                    # twice
        dict(good, name="Ann Lee", sources=[]),                                           # no source
        dict(good, name="Dee Park", company_website=PARKED_SITE, email="dee@quietharbor-dental.example"),
        dict(good, name="Cy North", company_website=OTHER, email="cy.north@" + sorted(R.FREE_MAIL)[0]),
        dict(good, name="Jo Pell", email="jo.pell@another-firm.example", linkedin="", fit_score=81,
             fit_reason="estimator in the region"),
        dict(good, name="Bo Ray", company_website="https://gone.example", email=""),     # site does not open
        dict(good, name="Lu Fen", company_website="https://known.example"),               # in the CRM
        "not a prospect"],
        "dropped": [{"name": "X", "reason": "not a roofer"}], "cursor": "page 2 of the roofing directory"}
    req = {"looking_for": {"who": "roofing companies", "role": "director", "region": "Riverton"},
           "how_many_more": 10, "cursor": None, "skip_websites": ["known.example"]}
    res = P.check(page, req, fetcher=R.Fetcher(replay=replay()), today="2026-12-30")
    kept = {p["name"]: p for p in res["prospects"]}
    why = {d["name"]: d["reason"] for d in res["dropped"]}
    ok("kept: Mara, Tomas, Jo, Cy", set(kept) == {"Mara Quill", "Tomas Reyne", "Jo Pell", "Cy North"}, (kept, why))
    ok("a role that does not fit is dropped", "does not fit" in why.get("Ray Desk", ""), why)
    ok("dropped with reasons", why.get("Ann Lee") == "no page it came from" and "parked" in why.get("Dee Park", "")
       and why.get("Bo Ray") == "its website does not open" and why.get("Lu Fen") == "the company is already in your CRM"
       and why.get("X") == "not a roofer", why)
    ok("no one twice", sum(1 for d in res["dropped"] if d["reason"] == "listed twice") == 1, res["dropped"])
    ok("a shared inbox is left out when a named person is kept", kept["Tomas Reyne"]["email"] == "", kept["Tomas Reyne"])
    ok("a free-mail address is left out", kept["Cy North"]["email"] == "")
    ok("an address on another company's domain is left out", kept["Jo Pell"]["email"] == "")
    ok("a LinkedIn that is not theirs is left out; theirs stays", kept["Mara Quill"]["linkedin"] == "" and
       not kept["Tomas Reyne"]["linkedin"], kept["Mara Quill"])
    ok("the business address on the company's domain stays", kept["Mara Quill"]["email"] ==
       "mara.quill@bluefinch-roofing.example")
    ok("fit: the session's score kept; computed from the description otherwise",
       kept["Jo Pell"]["fit_score"] == 81 and kept["Mara Quill"]["fit_score"] >= 90 and
       "role matches" in kept["Mara Quill"]["fit_reason"], (kept["Jo Pell"], kept["Mara Quill"]))
    ok("found_on and the cursor", kept["Mara Quill"]["found_on"] == "2026-12-30" and
       res["cursor"] == "page 2 of the roofing directory")
    ok("a plain summary", "kept" in P.summary(res) and "dropped" in P.summary(res), P.summary(res))
    R_mx = R.mx_ok
    R.mx_ok = lambda d, timeout=3.0: False
    res2 = P.check({"prospects": [good]}, req, fetcher=R.Fetcher(replay=replay()))
    R.mx_ok = R_mx
    ok("an email whose domain takes no mail is left out", res2["prospects"][0]["email"] == "", res2)
    res3 = P.check({"prospects": [dict(good, name=f"{n} Quill", email="", linkedin="")
                                    for n in ("Ada", "Ben", "Cal", "Dot", "Eve")]},
                   dict(req, how_many_more=2), fetcher=R.Fetcher(replay=replay()))
    ok("never more than how_many_more", len(res3["prospects"]) == 2, len(res3["prospects"]))
    for junk in (None, [], "x", {"prospects": "x"}, {"prospects": [{"name": {"a": 1}, "sources": "nope"}]}):
        try:
            P.check(junk, {}, fetcher=R.Fetcher(replay={}))
            good_ = True
        except Exception as e:      # noqa: BLE001
            good_ = e
        ok(f"a malformed page never breaks the check ({str(junk)[:30]})", good_ is True, good_)
    print("3. One's own schema (a list type for the cursor)")
    sys.path.insert(0, str(KIT / "core" / "runtime"))
    import one_jobs as J
    sch = {"type": "object", "properties": {
        "prospects": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "fit_score": {"type": "number"}, "sources": {"type": "array",
                                                                                     "items": {"type": "string"}}},
            "required": ["sources"]}},
        "dropped": {"type": "array"}, "cursor": {"type": ["string", "null"]}}, "required": ["prospects"]}
    job = {"output": {"format": "json", "schema": sch, "max_chars": 16000}}
    ok("a page with cursor null or text fits; a number cursor does not (no crash)",
       J.shape_result(job, {"json": {"prospects": [{"name": "a", "sources": ["https://x.example/"]}],
                                     "cursor": None}})["json"]["cursor"] is None and
       J.check_schema({"prospects": [], "cursor": "p2"}, sch) is None and
       "string or null" in (J.check_schema({"prospects": [], "cursor": 3}, sch) or ""))
    print("4. check of test.8")
    one = lambda **kw: P.check({"prospects": [dict(good, **kw)]}, req, fetcher=R.Fetcher(replay=replay()))  # noqa
    r1 = one(fit_score=float("inf"))
    ok("an infinite fit score never breaks the page", len(r1["prospects"]) == 1 and r1["prospects"][0]["fit_score"] >= 0)
    ok("an email that is not made of their name is left out (never a guess)",
       one(email="bob.smith@bluefinch-roofing.example")["prospects"][0]["email"] == "")
    ok("their first-name address stays", one(email="mara@bluefinch-roofing.example")["prospects"][0]["email"] ==
       "mara@bluefinch-roofing.example")
    ok("info.toronto@ and sales-team@ are shared inboxes",
       one(email="info.toronto@bluefinch-roofing.example")["prospects"][0]["email"] == "" and
       one(email="sales-team@bluefinch-roofing.example")["prospects"][0]["email"] == "")
    ok("a street address in the location is cut to city and region",
       one(location="12 Elm Street, Riverton, ON K0A 1A0")["prospects"][0]["location"] == "Riverton, ON" and
       one(location="St. Catharines, ON")["prospects"][0]["location"] == "St. Catharines, ON",
       one(location="12 Elm Street, Riverton, ON K0A 1A0")["prospects"][0]["location"])
    ok("a fraction score is a percentage; a future date is today",
       one(fit_score=0.7)["prospects"][0]["fit_score"] == 70 and
       one(found_on="2099-12-31")["prospects"][0]["found_on"] != "2099-12-31" and
       one(found_on="2026-99-99")["prospects"][0]["found_on"] != "2026-99-99")
    many = P.check({"prospects": [dict(good, name=f"{n} Quill", email="", linkedin="") for n in ("Ada", "Ben", "Cal")]},
                   dict(req, how_many_more=1), fetcher=R.Fetcher(replay=replay()))
    ok("over the page's count: listed as dropped, never lost",
       len(many["prospects"]) == 1 and sum(d["reason"] == "more than this page asked for" for d in many["dropped"]) == 2)
    forms = P.check({"prospects": [dict(good, name="Jose Garcia", company_website=u, email="", linkedin="")
                                   for u in ("https://www.bluefinch-roofing.example", B + ".", B + ":443")]},
                    dict(req, skip_websites=[]), fetcher=R.Fetcher(replay=replay()))
    ok("www, a trailing dot and :443 are the same site (one Jose Garcia)", len(forms["prospects"]) == 1,
       forms["dropped"])
    skipf = P.check({"prospects": [dict(good, company_website=B + ":443")]},
                    dict(req, skip_websites=["bluefinch-roofing.example"]), fetcher=R.Fetcher(replay=replay()))
    ok("and the CRM's skip list sees through them", not skipf["prospects"], skipf)
    late = P.check({"prospects": [good]}, req, fetcher=R.Fetcher(replay=replay(), deadline=0.0))
    ok("out of time: 'not checked', never a false reason, never kept",
       not late["prospects"] and "ran out of time" in late["dropped"][-1]["reason"], late["dropped"])
    pf = P.PLATFORMS[0]
    plat = P.check({"prospects": [dict(good, company_website=f"https://bob.{pf}", email=f"mara.quill@{pf}")]},
                   req, fetcher=R.Fetcher(replay={f"https://bob.{pf}/": {
                       "status": 200, "body": "<title>Bob</title>", "final": f"https://bob.{pf}/"}}))
    ok("a platform's own domain is not the company's (bob.hostsite -> @hostsite)", plat["prospects"][0]["email"] == "",
       plat)
    team = {f"{B}/": {"status": 200, "final": f"{B}/", "body": "<title>Bluefinch Roofing</title><a href='/team'>Team</a>"},
            f"{B}/team": {"status": 200, "final": f"{B}/team", "body": "".join(f"<p>{x}</p>" for x in (
                "John Smith", "Office Manager", "Jane Smith", "Project Manager", "jsmith@bluefinch-roofing.example",
                "What our clients say", "\u201cGreat roof, on time.\u201d", "Mary Major", "CEO, Major Homes Inc",
                "Toronto Ontario", "Office Manager", "Tom Hardy", "Director, Hardy Logistics"))}}
    pp = {x["name"]: x for x in P.people(B, fetcher=R.Fetcher(replay=team))["people"]}
    ok("jsmith@ for two Smiths is nobody's", not pp.get("John Smith", {}).get("email") and
       not pp.get("Jane Smith", {}).get("email"), pp)
    ok("reviewers, clients and cities are not staff", not any(n in pp for n in ("Mary Major", "Tom Hardy",
                                                                                 "Toronto Ontario")), list(pp))
    print("5. re-check of test.8")
    rr = lambda role, title: P.check({"prospects": [dict(good, title=title)]}, dict(req, role=None, looking_for={  # noqa
        "who": "x", "role": role}), fetcher=R.Fetcher(replay=replay()))["prospects"]
    ok("an owner is the CEO; a CEO is the Chief Executive Officer; the marketing director is the CMO",
       rr("Owner", "Founder & CEO") and rr("CEO", "Chief Executive Officer") and rr("Marketing Director", "CMO")
       and rr("General Manager", "GM") and not rr("CEO", "Receptionist"))
    shop = {"https://shop.bluefinch-roofing.example/": {"status": 200, "body": "<title>Bluefinch Roofing shop</title>",
                                                       "final": "https://shop.bluefinch-roofing.example/"}}
    ok("the company's own parent domain is theirs (shop.acme -> @acme)", P.check(
        {"prospects": [dict(good, company_website="https://shop.bluefinch-roofing.example")]}, req,
        fetcher=R.Fetcher(replay=shop))["prospects"][0]["email"] == "mara.quill@bluefinch-roofing.example")
    ok("a skip entry written as a full address still skips", not P.check({"prospects": [good]}, dict(
        req, skip_websites=["https://www.bluefinch-roofing.example/"]), fetcher=R.Fetcher(replay=replay()))["prospects"])
    ok("a yes/no is not a score", one(fit_score=True)["prospects"][0]["fit_score"] != 100 or
       one(fit_score=True)["prospects"][0]["fit_reason"] != "")
    two = P.check({"prospects": [dict(good, name="John Smith", email="jsmith@bluefinch-roofing.example", linkedin=""),
                                 dict(good, name="Jane Smith", email="jsmith@bluefinch-roofing.example", linkedin="")]},
                  req, fetcher=R.Fetcher(replay=replay()))
    ok("one address handed for two people: both kept, the address for neither",
       [x["name"] for x in two["prospects"]] == ["John Smith", "Jane Smith"] and
       all(x["email"] == "" for x in two["prospects"]), two)
    ok("compound and hyphenated names' own addresses", all(P._mine(l, n) for l, n in (
        ("jane-doe", "Jane Doe"), ("jeanluc.picard", "Jean-Luc Picard"), ("maryann.smith", "Mary Ann Smith"),
        ("anna.vanderberg", "Anna van der Berg"), ("jane.d", "Jane Doe"))) and not P._mine("bob.smith", "Jane Doe"))
    team2 = {f"{B}/": {"status": 200, "final": f"{B}/", "body": "<title>Bluefinch Roofing</title><a href='/team'>Team</a>"},
             f"{B}/team": {"status": 200, "final": f"{B}/team", "body": "".join(f"<p>{x}</p>" for x in (
                 "Home", "Services", "Reviews", "Contact", "We put our clients first", "Our Team", "Jane Doe",
                 "Owner, Licensed Plumber", "Edward Jones", "Operations Manager", "Georgia Smith", "Office Manager"))}}
    pp2 = {x["name"]: x for x in P.people(B, fetcher=R.Fetcher(replay=team2))["people"]}
    ok("menus with 'Reviews', 'our clients', a qualifier after the title and place-like names do not hide staff",
       {"Jane Doe", "Edward Jones", "Georgia Smith"} <= set(pp2), list(pp2))
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
