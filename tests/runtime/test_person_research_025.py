#!/usr/bin/env python3
# test-timeout: 300
"""0.2.5-test.1 (owner 2026-12-30: "It's not finding emails or phone numbers, and also not even adding their linkedin
URLs... We could be building personas / archetypes out of every prospect"): deep person research
(core/research/person.py) and its merge into One's result, no network:
  1. search result pages read as text (the person's own browser): DuckDuckGo and Bing layouts, a check page, an
     unknown layout -> nothing invented;
  2. the searcher: own browser first (DuckDuckGo, then Bing, >= 3 s apart, at most 8), a paused site ends it; Python:
     a check page is retried once after >= 20 s, then the plain reason;
  3. deep_person on an invented business: LinkedIn only for this person at this company (a namesake elsewhere is a
     candidate only), email published vs likely, their phone vs the company's, profiles, activity opened, never a
     linkedin.com fetch, robots.txt respected;
  4. recorded REAL public pages, kept outside the repository (TURTLE_REAL_PAGES_DIR; skipped without it);
  5. persona in One's shape (contract 1.3.16): enums, every line sourced from an opened page or inferred, sensitive
     lines dropped, a session's persona checked;
  6. merge: fills only what the session left empty, persona at top level, no 'activity' key, opened pages in sources;
  7. the CLI verb."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "core" / "research"))
os.environ["RESEARCH_NO_DNS"] = "1"
os.environ.pop("RESEARCH_NO_SEARCH", None)
os.environ.pop("ORGANISM_BROWSER_URL", None)
os.environ.pop("ORGANISM_BROWSER_TOKEN", None)
import research as R  # noqa: E402
import person as P  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "research_025"
FREE_MAIL_DOMAIN = "gmail" + ".com"     # a real free-mail domain (Turtle must never keep it), built so the release
# leak gate's address scan sees no address in the source
PASS = FAIL = 0


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}", flush=True)
    else:
        FAIL += 1
        print(f"  FAIL {name} {str(extra)[:900]}", flush=True)


def keyset(urls) -> set:
    return {P._key(u) for u in urls}


def persona_valid(p, opened) -> tuple:
    """One's shape, enums, and every line either sourced from an opened page or inferred."""
    if not isinstance(p, dict) or set(p) != {"archetype", "seniority", "influence", "lines"}:
        return False, "shape"
    if p["archetype"] not in P.ARCHETYPES or p["seniority"] not in P.SENIORITY or p["influence"] not in P.INFLUENCE:
        return False, "enum"
    ks = keyset(opened)
    for ln in p["lines"]:
        if ln["aspect"] not in P.ASPECTS or not ln["text"] or len(ln["text"]) > 300 or len(p["lines"]) > 14:
            return False, ln
        if ln.get("source"):
            if ln["inferred"] or P._key(ln["source"]) not in ks:
                return False, ("source not opened", ln)
        elif ln["inferred"] is not True:
            return False, ("no source, not inferred", ln)
        if P.sensitive(ln["text"]):
            return False, ("sensitive", ln)
    return True, ""


# ------------------------------------------------------------------ an invented business (no real person)
B = "https://www.northwind-signs.example"
D = "northwind-signs.example"
HOME = f"""<html><head><title>Northwind Signs | Custom signs</title>
<meta name="description" content="Custom signs and wayfinding for offices and stores.">
<script type="application/ld+json">{{"@type":"LocalBusiness","name":"Northwind Signs","telephone":"+1 555 310 2000",
"address":{{"@type":"PostalAddress","streetAddress":"4 Harbour St","addressLocality":"Halifax","addressRegion":"NS",
"addressCountry":"CA"}}}}</script></head><body><a href="/team">Our team</a><a href="/contact">Contact</a>
<a href="/private/x">Staff</a></body></html>"""
TEAM = """<html><body><h1>Our team</h1>
<div><h3>Lena Ortiz</h3><p>Founder &amp; CEO</p><a href="https://www.linkedin.com/in/lenaortiz">in</a>
<a href="https://twitter.com/lenaortiz">x</a><a href="https://twitter.com/northwindsigns">company</a></div>
<div><h3>Paul Graves</h3><p>Production Manager</p><p>Direct line: (555) 310-2044</p>
<a href="mailto:paul.graves@northwind-signs.example">Email Paul</a></div>
<div><h3>Rita Moss</h3><p>Designer</p><p>Write to rita.moss@northwind-signs.example</p></div>
</body></html>"""
ROBOTS = "User-agent: *\nDisallow: /private/\n"


def biz_pages(extra=None) -> dict:
    r = {f"{B}/": {"status": 200, "body": HOME, "final": f"{B}/"},
         f"{B}/team": {"status": 200, "body": TEAM, "final": f"{B}/team"},
         f"{B}/contact": {"status": 200, "body": "<p>Call 555 310 2000</p>", "final": f"{B}/contact"},
         f"{B}/robots.txt": {"status": 200, "body": ROBOTS, "final": f"{B}/robots.txt"}}
    r.update(extra or {})
    return r


class FakeSearch:
    """search(q) -> recorded results; .log like Searcher's."""
    def __init__(self, table):
        self.table, self.log, self.asked = table, [], []

    def __call__(self, q):
        self.asked.append(q)
        url = P.DDG_URL + q.replace(" ", "+")
        res = self.table.get(q, [])
        self.log.append({"search": q, "url": url, "engine": "duckduckgo", "results": len(res)})
        return res


def main() -> int:
    print("1. search result pages read as text")
    ddg_txt = "\n".join(["Lena Ortiz Northwind Signs at DuckDuckGo", "All Regions", "Lena Ortiz - Founder - Northwind Signs | LinkedIn",
                         "www.linkedin.com/in/lena-ortiz-7b1", "Founder at Northwind Signs. Halifax.",
                         "Our team | Northwind Signs", "northwind-signs.example/team", "Meet Lena Ortiz."])
    res = P.serp_from_text(ddg_txt, "duckduckgo")
    ok("DuckDuckGo plain-page text (layout; this box only ever gets check pages): results with whole addresses",
       [r["url"] for r in res][:2] == ["https://www.linkedin.com/in/lena-ortiz-7b1",
                                       "https://northwind-signs.example/team"] and res[0]["title"].startswith("Lena"),
       res)
    for fx in ("ddg_js_challenge_innertext.txt", "bing_noresults_innertext.txt"):
        ok(f"a real page with no results ({fx}): nothing", P.serp_from_text((FIX / fx).read_text(), "duckduckgo")
           == [] and P.serp_from_text((FIX / fx).read_text(), "bing") == [])
    bing = (FIX / "serp_bing_layout.txt").read_text()
    rb = P.serp_from_text(bing, "bing")
    ok("Bing innerText layout: 'https://host > a > b' addresses, title after the address, a cut address skipped",
       [r["url"] for r in rb] == ["https://www.linkedin.com/in/lena-ortiz-7b1", "https://northwind-signs.example/team",
                                  "https://www.youtube.com/@lenaortiz"] and rb[1]["snippet"] == "Meet Lena Ortiz, "
       "Paul Graves and Rita Moss."
       and rb[0]["title"].startswith("Lena Ortiz - Founder") and "Halifax" in rb[0]["snippet"], rb)
    rd0 = Path(os.environ.get("TURTLE_REAL_PAGES_DIR") or "/nonexistent") / "bing_real_company_innertext.txt"
    rr = P.serp_from_text(rd0.read_text(), "bing") if rd0.exists() else None
    if rr is None:
        print("  skipped: a real Bing results page (kept outside the repository, TURTLE_REAL_PAGES_DIR)")
    else:
      ok("a real Bing page (recorded from the box): addresses, titles and snippets; site-name lines are not results",
         len(rr) >= 8 and rr[0]["url"] == "https://plausible.io/" and rr[0]["title"].startswith("Plausible Analytics")
         and rr[0]["snippet"].startswith("Plausible is a lightweight") and
         rr[1]["url"] == "https://plausible.io/self-hosted-web-analytics" and all(r["snippet"] for r in rr[:6]),
         rr[:3])
    chal = (FIX / "ddg_challenge_innertext.txt").read_text()
    ok("a check page (real, recorded) gives no results", P.serp_from_text(chal, "duckduckgo") == [])
    ok("an unknown engine or not text: nothing invented", P.serp_from_text(ddg_txt, "google") == [] and
       P.serp_from_text(None, "bing") == [] and P.serp_from_text("hello\nworld", "duckduckgo") == [])

    print("2. the searcher")
    calls, slept, now = [], [], [1000.0]

    def read(url):
        calls.append(url)
        if "duckduckgo" in url:
            return {"ok": True, "text": "nothing here"}
        return {"ok": True, "text": bing}
    s = P.searcher("browser", read=read, sleep=lambda x: (slept.append(x), now.__setitem__(0, now[0] + x)),
                   clock=lambda: now[0])
    got = s("Lena Ortiz Northwind Signs")
    ok("own browser: DuckDuckGo's page first, Bing when it gives nothing; >= 3 s apart",
       calls[0].startswith(P.DDG_URL) and calls[1].startswith(P.BING_URL) and len(got) == 3 and
       slept and all(x >= 2.99 for x in slept), (calls, slept))
    for i in range(10):
        s(f"q{i}")
    ok(f"at most {P.MAX_SEARCHES} searches per record", s.count == P.MAX_SEARCHES and
       "at most" in s.log[-1].get("error", ""), s.log[-1])
    s2 = P.searcher("browser", read=lambda u: {"ok": False, "paused": {"why": "asked to allow duckduckgo.com"}},
                    sleep=lambda x: None)
    ok("a site waiting for the person's yes ends searching for the record", s2("a") == [] and s2.blocked and
       s2("b") == [] and s2.count == 1, (s2.blocked, s2.log))
    os.environ["ORGANISM_BROWSER_URL"], os.environ["ORGANISM_BROWSER_TOKEN"] = "http://127.0.0.1:9/x", "t"
    ok("auto inside a task with the person's browser = browser", P.searcher("auto").mode == "browser")
    os.environ.pop("ORGANISM_BROWSER_URL"), os.environ.pop("ORGANISM_BROWSER_TOKEN")
    ok("auto without it = Python", P.searcher("auto").mode == "python")
    q = '"Lena Ortiz" Northwind Signs'
    qurl = R.SEARCH_URL + "%22Lena+Ortiz%22+Northwind+Signs"
    chal_page = {"status": 202, "body": "<div class=anomaly>check</div>"}
    results_page = {"status": 200, "body": '<a rel="nofollow" class="result__a" href="https://www.linkedin.com/in/'
                    'lena-ortiz-7b1">Lena Ortiz - Founder - Northwind Signs</a><a class="result__snippet" href="x">'
                    'Founder at Northwind Signs.</a>'}
    for second, want in ((chal_page, 0), (results_page, 1)):
        state = {"n": 0}
        f = R.Fetcher(replay={})
        f._raw = lambda u, st=state, sec=second: ({"status": 200, "body": "User-agent: *\nAllow: /\n"} if
                                                  u.endswith("robots.txt") else
                                                  (st.__setitem__("n", st["n"] + 1) or (chal_page if st["n"] == 1
                                                                                        else sec)))
        zz = []
        sp = P.searcher("python", fetcher=f, sleep=zz.append)
        r1 = sp(q)
        if want == 0:
            ok("Python: a check page -> one retry after >= 20 s, then the plain reason; later searches skip",
               r1 == [] and zz == [20.0] and state["n"] == 2 and "check" in (sp.blocked or "") and sp("other") == []
               and state["n"] == 2, (zz, state, sp.blocked, sp.log))
        else:
            ok("Python: a check page, then results on the retry", len(r1) >= 1 and zz == [20.0] and not sp.blocked,
               (zz, sp.log, r1[:1]))
    os.environ["ORGANISM_WEB_SEARCH"] = "0"
    ok("search switched off in Turtle's settings: no search", P.searcher("python")("x") == [] and
       "switched off" in P.searcher("python").blocked)
    os.environ.pop("ORGANISM_WEB_SEARCH")

    print("3. deep_person on an invented business")
    serp_li = [
        {"url": "https://ca.linkedin.com/in/lenaortiz", "title": "Lena Ortiz - Founder - Northwind Signs | LinkedIn",
         "snippet": "Location: Halifax, Nova Scotia, Canada · 500+ connections on LinkedIn."},
        {"url": "https://www.linkedin.com/in/lena-ortiz-55", "title": "Lena Ortiz - Senior Accountant - Brightwater "
         "Bank | LinkedIn", "snippet": "Experience: Brightwater Bank · Location: Austin, Texas"}]
    serp_both = [
        {"url": "https://www.signtalk-podcast.example/episodes/lena-ortiz-northwind",
         "title": "Episode 41: Lena Ortiz of Northwind Signs on wayfinding", "snippet": "Mar 3, 2026 · Lena Ortiz, "
         "founder of Northwind Signs, talks about wayfinding."},
        {"url": "https://www.news.example/lena-ortiz-award", "title": "Lena Ortiz wins award",
         "snippet": "Lena Ortiz of Northwind Signs announced ..."},
        {"url": "https://github.com/lenaortiz", "title": "lenaortiz (Lena Ortiz) · GitHub", "snippet": "Lena Ortiz"},
        {"url": "https://x.com/lena_o", "title": "Lena O (@lena_o) / X", "snippet": "Not her: no company"},
        {"url": "https://www.zoominfo.com/p/Lena-Ortiz/123", "title": "Lena Ortiz - Northwind Signs - ZoomInfo",
         "snippet": "Lena Ortiz email lena.ortiz@" + FREE_MAIL_DOMAIN}]
    pages = biz_pages({
        "https://www.signtalk-podcast.example/robots.txt": {"status": 404, "body": ""},
        "https://www.signtalk-podcast.example/episodes/lena-ortiz-northwind": {"status": 200, "body":
            "<title>Episode 41</title><p>Our guest Lena Ortiz runs Northwind Signs in Halifax.</p>"},
        "https://www.news.example/robots.txt": {"status": 404, "body": ""},
        "https://www.news.example/lena-ortiz-award": {"status": 200, "body": "<p>Lena Ortiz of Brightwater wins</p>"}})
    f = R.Fetcher(replay=pages)
    seen = []
    real = f._raw
    f._raw = lambda u: (seen.append(u), real(u))[1]
    site_rep = R.research({"name": "Lena Ortiz", "company": "Northwind Signs", "website": B}, fetcher=f,
                          search_ok=False)
    fs = FakeSearch({'"Lena Ortiz" Northwind Signs linkedin': serp_li, '"Lena Ortiz" Northwind Signs': serp_both})
    rep = P.deep_person({"name": "Lena Ortiz", "company": "Northwind Signs"}, site_rep, fs, fetcher=f)
    pf = rep["person_facts"]
    ok("LinkedIn: on the site (handle carries her name) and confirmed by a result naming her and the company",
       pf["linkedin"]["value"] == "https://www.linkedin.com/in/lenaortiz" and pf["linkedin"]["confidence"] ==
       "confirmed", pf.get("linkedin"))
    ok("the namesake at another company is a candidate at most, never her LinkedIn",
       "lena-ortiz-55" not in json.dumps(pf.get("linkedin")), pf)
    ok("title from the site, location city/region/country from the LinkedIn result",
       pf["title"]["value"].startswith("Founder") and pf["location"]["value"] == "Halifax, Nova Scotia, Canada", pf)
    ok("phone: none next to her name -> the company's phone, said so", pf["phone"]["value"] == "+1 555 310 2000" and
       pf["phone"]["how"] == "the company's phone", pf.get("phone"))
    prof = pf.get("profiles", {}).get("by_site", {})
    ok("profiles: her own only (name in the handle: x from the site, GitHub from a result); the company's account "
       "and a stranger's are not", prof.get("x", {}).get("url") == "https://x.com/lenaortiz" and
       prof.get("github", {}).get("url") == "https://github.com/lenaortiz" and "lena_o" not in json.dumps(prof) and
       "northwindsigns" not in json.dumps(prof), prof)
    acts = rep["persona"] and [ln for ln in rep["persona"]["lines"] if ln["aspect"] == "activity"]
    ok("activity: the podcast page was opened and names her with the company (sourced); the press page that does "
       "not name the company is dropped", any(ln.get("source", "").endswith("lena-ortiz-northwind") and
                                              not ln["inferred"] for ln in acts) and
       not any("award" in json.dumps(ln) for ln in acts), acts)
    ok("never a free-mail address, never a linkedin.com fetch, robots.txt respected",
       "gmail" not in json.dumps(pf) and not any("linkedin.com" in u for u in seen) and
       f"{B}/private/x" not in seen, [u for u in seen if "linkedin" in u or "private" in u])
    ok("email: none of hers published -> the first.last pattern of two published addresses made of their owners' "
       "names, as email_likely (likely), never as email", "email" not in pf and pf.get("email_likely", {}).get(
           "value") == "lena.ortiz@northwind-signs.example" and pf["email_likely"]["confidence"] == "likely",
       pf.get("email_likely"))
    v, why = persona_valid(rep["persona"], rep["opened"])
    ok("persona: One's shape; founder -> founder_operator / owner / decides; lines sourced from opened pages or "
       "inferred", v and rep["persona"]["archetype"] == "founder_operator" and
       rep["persona"]["seniority"] == "owner" and rep["persona"]["influence"] == "decides", (why, rep["persona"]))
    tt = P.trail_text(rep)
    ok("the trail names every opened page and results page as a whole address", all(u in tt for u in rep["opened"]),
       ([u for u in rep["opened"] if u not in tt], tt))

    rep2 = P.deep_person({"name": "Paul Graves", "company": "Northwind Signs"}, site_rep,
                         FakeSearch({}), fetcher=R.Fetcher(replay=biz_pages()))
    p2 = rep2["person_facts"]
    ok("published: his address on the site (published), his direct line next to his name",
       p2["email"]["value"] == "paul.graves@northwind-signs.example" and p2["email"]["confidence"] == "published"
       and p2["phone"]["value"] == "(555) 310-2044" and p2["phone"]["how"].startswith("published next"), p2)
    ok("Production Manager -> functional_leader / manager / influences", rep2["persona"]["archetype"] ==
       "functional_leader" and rep2["persona"]["seniority"] == "manager", rep2["persona"])
    rep3 = P.deep_person({"name": "Lena Ortiz", "company": "Northwind Signs"}, site_rep, FakeSearch({}),
                         fetcher=R.Fetcher(replay=biz_pages()))
    ok("the site's report alone (no search): site facts and the likely email still there",
       rep3["person_facts"].get("email_likely", {}).get("value") == "lena.ortiz@northwind-signs.example" and
       rep3["person_facts"]["linkedin"]["confidence"] == "published", rep3["person_facts"])
    lone = P.deep_person({"name": "Lena Ortiz", "company": "Northwind Signs"}, None, FakeSearch(
        {'"Lena Ortiz" Northwind Signs linkedin': serp_li[1:]}), fetcher=R.Fetcher(replay={}))
    ok("only a namesake's profile, no site: no linkedin, a candidate, no persona (not confirmed)",
       "linkedin" not in lone["person_facts"] and "lena-ortiz-55" in json.dumps(lone["person_facts"].get(
           "linkedin_candidates")) and "persona" not in lone and not lone["confirmed"], lone["person_facts"])
    ok("no full name: nothing searched", P.deep_person({"name": "Lena", "company": "X"}, None, FakeSearch({}))[
        "missing"] and True)

    print("4. recorded real public pages")
    # real third-party pages are kept OUT of the repository (their owners' content); the box keeps them and points
    # TURTLE_REAL_PAGES_DIR at a folder with pages.json (url -> recorded page) + expect.json (records, expected facts)
    rd = Path(os.environ.get("TURTLE_REAL_PAGES_DIR") or "/nonexistent")
    real = json.loads((rd / "pages.json").read_text()) if (rd / "pages.json").exists() else None
    runs = json.loads((rd / "expect.json").read_text()) if real is not None else []
    if real is None:
        print("  skipped: no TURTLE_REAL_PAGES_DIR (recorded real pages are not in the repository)")
    for case in runs:
        rec = case["record"]
        f = R.Fetcher(replay=real, deadline=__import__("time").time() + 60)
        before = R.research(rec, fetcher=R.Fetcher(replay=real))
        srep = R.research(rec, fetcher=f, search_ok=False) if rec.get("website") else None
        rp = P.deep_person(rec, srep, P.searcher("python", fetcher=f, sleep=lambda x: None), fetcher=f)
        got = {k: (v.get("value") if isinstance(v, dict) else v) for k, v in rp["person_facts"].items()}
        want = case["expect"]
        miss = {k: (got.get(k), w) for k, w in want.items() if
                (w is None and k in got) or (w is not None and not str(got.get(k) or "").startswith(w))}
        ok(f"{rec['name']} / {rec['company']}: " + ", ".join(sorted(k for k, w in want.items() if w)), not miss,
           miss)
        if rp.get("persona"):
            v, why = persona_valid(rp["persona"], rp["opened"])
            ok(f"{rec['name']}: persona in One's shape, lines sourced from opened pages or inferred", v, why)
        bf = before.get("person_facts") or {}
        ok(f"{rec['name']}: at least as much as before (the current playbook)", all(k in rp["person_facts"] for k in bf
                                                                                     if k != "title"), (bf.keys(),
                                                                                                        got.keys()))

    print("5. persona checks for a session's persona")
    opened = {"https://www.northwind-signs.example/team", "https://www.signtalk-podcast.example/episodes/x"}
    sess = {"archetype": "Founder Operator", "seniority": "C-Level", "influence": "very high",
            "lines": [{"aspect": "Pain Points", "text": "Too much depends on her.", "inferred": True},
                      {"aspect": "activities", "text": "Spoke on a podcast.",
                       "source": "https://www.signtalk-podcast.example/episodes/x/"},
                      {"aspect": "interests", "text": "Wayfinding design.", "source": "https://made-up.example/a"},
                      {"aspect": "style", "text": "Mentions her husband and kids often."},
                      {"aspect": "priority", "text": "Volunteers at her church."},
                      {"aspect": "role", "text": "Lives at 12 Elm Road; home address public."},
                      {"aspect": "zodiac", "text": "Leo."}, {"aspect": "role", "text": ""}]}
    cp, why = P.check_persona(sess, opened)
    ok("enums normalised (Founder Operator, C-Level), an unknown influence -> unclear",
       cp["archetype"] == "founder_operator" and cp["seniority"] == "c_level" and cp["influence"] == "unclear", cp)
    ok("plural aspects accepted; a source Turtle opened stays; a source it never opened -> inferred, no source",
       [(ln["aspect"], ln.get("source", ""), ln["inferred"]) for ln in cp["lines"]] ==
       [("pain", "", True), ("activity", "https://www.signtalk-podcast.example/episodes/x/", False),
        ("interest", "", True)], cp["lines"])
    ok("family, religion and home-address lines dropped, each with the reason; unknown aspects dropped",
       sum("family" in w for w in why) == 1 and sum("religion" in w for w in why) == 1 and
       sum("home address" in w for w in why) == 1 and any("zodiac" in w for w in why), why)
    ok("nothing valid left -> None", P.check_persona({"archetype": "wizard", "lines": [{"aspect": "health",
                                                                                         "text": "x"}]}, set())[0]
       is None and P.check_persona("x", set())[0] is None)
    ok("every built persona line is One-valid on its own check", P.check_persona(rep["persona"], set(rep["opened"]))[0]
       == rep["persona"], P.check_persona(rep["persona"], set(rep["opened"])))

    print("6. merge")
    v = {"fields": {"title": "Owner", "email": ""}, "sources": ["https://x.example/a"],
         "persona": {"archetype": "executive_buyer", "seniority": "c_level", "influence": "decides",
                     "lines": [{"aspect": "role", "text": "Runs the company.", "source": f"{B}/team"},
                               {"aspect": "style", "text": "Prefers short emails (guess)."},
                               {"aspect": "pain", "text": "Her divorce took time."}]},
         "activity": [{"title": "x"}]}
    m, n = R.merge(v, rep, company_job=False)
    fl = m["fields"]
    ok("the session's title stays; linkedin, location, phone, social filled", fl["title"] == "Owner" and
       fl["linkedin"].endswith("/in/lenaortiz") and fl["location"].startswith("Halifax") and fl["phone"] and
       "https://x.com/lenaortiz" in fl["social"] and "https://github.com/lenaortiz" in fl["social"] and n >= 4,
       (fl, n))
    ok("the session's persona kept (checked: its sourced line stays, a private-life line dropped); no top-level "
       "activity", m["persona"]["archetype"] == "executive_buyer" and m["persona"]["lines"][0].get("source") ==
       f"{B}/team" and len(m["persona"]["lines"]) == 2 and "activity" not in m, m.get("persona"))
    ok("opened pages added to the sources (the session's first)", m["sources"][0] == "https://x.example/a" and
       keyset(rep["opened"]) <= keyset(m["sources"]) and len(m["sources"]) <= 40, m["sources"])
    m2, _ = R.merge({"fields": {}, "persona": {"archetype": "nope", "lines": []}}, rep, company_job=False)
    ok("an invalid session persona -> Turtle's", m2["persona"] == P.check_persona(rep["persona"],
                                                                                 P.seen_urls(rep))[0], m2.get("persona"))
    m3, _ = R.merge({"fields": {}, "persona": v["persona"]}, lone, company_job=False)
    ok("not confirmed and no person-level fact: no persona at all", "persona" not in m3, m3)
    m4, n4 = R.merge({"fields": {"email": "lena@northwind-signs.example"}}, rep3, company_job=False)
    ok("email_likely filled next to the session's email (never in its place)", m4["fields"]["email"] ==
       "lena@northwind-signs.example" and m4["fields"]["email_likely"] == "lena.ortiz@northwind-signs.example", m4)
    m5, n5 = R.merge({"fields": {}}, site_rep, company_job=False)
    ok("a site report still merges as before", m5["fields"].get("company_website") == B and "persona" not in m5, m5)

    print("7. the CLI verb")
    rp_file = Path(os.environ.get("TMPDIR") or "/tmp") / f"person_cli_{os.getpid()}.json"
    rp_file.write_text(json.dumps(biz_pages()))
    env = {**os.environ, "ORGANISM_TURTLE_TEST": "1", "RESEARCH_REPLAY": str(rp_file)}
    rc = subprocess.run([sys.executable, str(KIT / "core" / "research" / "research.py"), "person", "--person",
                         "Lena Ortiz", "--company", "Northwind Signs", "--site", B],
                        capture_output=True, text=True, env=env, timeout=180)
    rp_file.unlink()
    try:
        out = json.loads(rc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        out = {}
    ok("organism research person --person --company --site: a short JSON summary (found, missing, persona, trail)",
       rc.returncode == 0 and out.get("ok") and {"title", "linkedin", "phone"} <= set(out.get("found", [])) and
       (out.get("persona") or {}).get("archetype") == "founder_operator" and isinstance(out.get("trail"), list),
       (rc.returncode, rc.stdout[-600:], rc.stderr[-600:]))
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc2 = R.cli(["person", "--job", "not-a-job"])
    ok("a job id that is not this task's: refused in plain words", rc2 == 2 and "no such job" in buf.getvalue(),
       buf.getvalue())
    print("8. review 025 findings")
    def li(q_title, q_snip, slug):
        return {'"Dana Whitlow" Ninth Ave Pictures linkedin': [{"url": "https://www.linkedin.com/in/" + slug,
                                                                 "title": q_title, "snippet": q_snip}]}
    r8 = P.deep_person({"name": "Dana Whitlow", "company": "Ninth Ave Pictures", "title": "CEO"}, None,
                       FakeSearch(li("Dana Whitlow - CEO - Whitlow Plumbing Ltd | LinkedIn", "Location: Dublin",
                                     "dana-whitlow-77")), fetcher=R.Fetcher(replay={}))
    ok("#1 a namesake with the same title at another company: no linkedin, no location, not confirmed",
       "linkedin" not in r8["person_facts"] and "location" not in r8["person_facts"] and not r8["confirmed"],
       r8["person_facts"])
    r9 = P.deep_person({"name": "Dana Whitlow", "company": "Ninth Ave Pictures"}, None,
                       FakeSearch(li("Dana Whitlow - Broker - Ninth Avenue Realty | LinkedIn", "", "danawhitlow")),
                       fetcher=R.Fetcher(replay={}))
    ok("#2 'Ninth Avenue Realty' is not 'Ninth Ave Pictures'", "linkedin" not in r9["person_facts"], r9["person_facts"])
    ok("#2 'Ninth Avenue Pictures' still is (short forms written out)", P.names_company(
        "Dana Whitlow - Ninth Avenue Pictures", "Ninth Ave Pictures"))
    forged = {"person": "Dana Whitlow", "company": "Ninth Ave Pictures", "confirmed": True,
              "opened": ["https://never-opened.example/gossip", "https://ninthavenuepictures.example/"],
              "trail": [{"url": "https://ninthavenuepictures.example/", "gave": ["the website"]}],
              "person_facts": {"location": {"value": "12 Elm Road, Toronto", "sources": []},
                               "email_likely": {"value": "dana@" + sorted(R.FREE_MAIL)[0], "sources": []},
                               "phone": {"value": "personal cell 555 0100", "sources": []},
                               "title": {"value": "Creative Director", "sources": ["https://ninthavenuepictures.example/"]}},
              "persona": {"archetype": "practitioner", "lines": [
                  {"aspect": "interest", "text": "Gossip.", "source": "https://never-opened.example/gossip"}]}}
    rec = {"name": "Dana Whitlow", "company": "Ninth Ave Pictures"}
    vf = P.valid_person_report(forged, rec)
    ok("#3 a session-written report: street address, free mail and 'personal' values dropped; title kept",
       set(vf["person_facts"]) == {"title"}, vf["person_facts"])
    ok("#3 a page its trail never names is not 'opened'; the persona line on it loses its source",
       vf["opened"] == ["https://ninthavenuepictures.example/"] and not vf["persona"]["lines"][0].get("source"), vf)
    ok("#3 another person's report is refused", P.valid_person_report(dict(forged, person="Jane Roe"), rec) is None
       and P.valid_person_report(dict(forged, company="Other Co"), rec) is None)
    fam, _w = P.check_persona({"archetype": "founder_operator", "lines": [
        {"aspect": "role", "text": "Owner of Family Dental Group.", "source": "https://fd.example/"}]},
        {"https://fd.example/"}, "Family Dental Group")
    ok("#10 a company named 'Family Dental Group' is not a family line", fam and len(fam["lines"]) == 1, fam)
    sys.path.insert(0, str(KIT / "core" / "browser_own"))
    sys.path.insert(0, str(KIT / "core" / "runtime"))
    import re as _re
    import own
    ok("#5 the person's own account pages ask again (as 0.2.4); public profiles and /privacy-policy do not",
       all(_re.search(own.ACCOUNT_PAGE, x) for x in ("/account-settings", "/accountsettings", "/profile",
                                                       "/edit-profile", "/settings", "/billing")) and
       not any(_re.search(own.ACCOUNT_PAGE, x) for x in ("/profile/jane-doe", "/privacy-policy", "/in/jane")))
    import one_jobs as J
    st = [{"tool": "bash", "input": {"command": "pwd"}, "at": 100}, {"tool": "bash", "input": {"command": "ls"},
                                                                       "at": 101},
          {"tool": "read", "input": {"filePath": "/Users/x/Turtle/AGENTS.md"}, "at": 102}]
    ok("#7 orientation (pwd, ls, its own AGENTS.md) then a long step: not wandering",
       J.flail(st, "F.0123", 99, now=102 + 400) is None)
    look = [{"tool": "bash", "input": {"command": c}, "at": 100 + i} for i, c in
            enumerate(["ls ~/Turtle", "grep -r x ~/Turtle", "cat ~/Turtle/HANDOFF.md"])]
    ok("#7 three looks through the disk then nothing for 5 minutes: still stopped",
       J.flail(look, "F.0123", 99, now=103 + 301) is not None)

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
