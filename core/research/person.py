#!/usr/bin/env python3
"""person.py: deep research on the PERSON of a Research job (owner 2026-12-30: "It's not finding emails or phone
numbers, and also not even adding their linkedin URLs... We could be building personas / archetypes out of every
prospect").

research.py reads the company's own site; this goes on to the person, each fact tied to this exact person at this
exact company and kept with the page or search result it came from (a guess is never a fact):
  - the company's website when the record has none (a search, checked against the site's own name, short forms such
    as 'Ninth Ave' = 'Ninth Avenue' included);
  - LinkedIn, ALWAYS looked for: kept only when a result names the person AND their company (or the record's title)
    and the profile address carries their name; otherwise the results are only 'linkedin_candidates';
  - title, location (city / region / country only), email (published: on the site or a result; likely: the domain's
    pattern evidenced by other published addresses made of their owners' names + a mail server), phone (theirs when
    published next to their name, else the company's, said so), profiles on other sites (only their own: their name
    in the handle, or the page names them with the company), recent public activity (talks, posts, articles, press,
    podcasts that name them and the company);
  - a persona in One's shape (contract 1.3.16): archetype / seniority / influence are judgments from the facts; every
    line has a page that was opened, or is marked inferred.
Searching: inside a task with the person's own browser, the search page is read THROUGH that browser (DuckDuckGo's
plain page first, Bing if it gives nothing); otherwise Python reads DuckDuckGo's plain page (robots.txt allows it),
and a check page does not end the record's searching at once: one later retry after >= 20 s, then the plain reason.
Never logs in, never fetches linkedin.com from Python (its robots.txt), robots.txt for every Python fetch, the same
rate limits as research.Fetcher. Professional information only: no home address, personal phone or free-mail email,
family, health, religion, politics, ethnicity or sexuality. Stdlib only, Python 3.8.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import research as R  # noqa: E402

MAX_SEARCHES = 8
BROWSER_GAP_S = 3.0
RETRY_AFTER_S = 20.0
MAX_ACTIVITY = 5
OPEN_ACTIVITY = 3
DDG_URL = "https://html.duckduckgo.com/html/?q="
BING_URL = "https://www.bing.com/search?q="
ARCHETYPES = ("founder_operator", "executive_buyer", "functional_leader", "technical_evaluator", "practitioner",
              "connector", "unclear")
SENIORITY = ("owner", "c_level", "vp_director", "manager", "individual", "unclear")
INFLUENCE = ("decides", "influences", "uses", "unclear")
ASPECTS = ("role", "priority", "pain", "influence", "style", "interest", "activity")
MAX_LINES = 14
PERSON_LEVEL = ("email", "phone", "title", "timezone", "location", "linkedin", "social", "profiles")
NOTE = "Professional information from public pages; internal to your CRM, never published."

# profile sites: kind by host (the person's OWN profile only)
PROFILE_HOSTS = {"twitter.com": "x", "x.com": "x", "github.com": "github", "youtube.com": "youtube",
                 "medium.com": "medium", "substack.com": "substack", "threads.net": "threads",
                 "threads.com": "threads", "bsky.app": "bluesky", "vimeo.com": "vimeo", "behance.net": "behance",
                 "dribbble.com": "dribbble", "instagram.com": "instagram", "crunchbase.com": "crunchbase",
                 "wellfound.com": "wellfound", "angel.co": "wellfound", "gitlab.com": "gitlab", "speakerdeck.com":
                 "speakerdeck", "about.me": "about.me"}
NOT_HANDLES = {"in", "company", "intent", "share", "sharer", "home", "watch", "channel", "c", "user", "p", "search",
               "hashtag", "explore", "status", "pub", "people", "organization", "events", "video", "videos", "tag",
               "topics", "orgs", "sponsors", "login", "signup", "about", "help", "privacy", "terms", "@"}
ENGINE_HOSTS = ("duckduckgo.com", "duck.ai", "bing.com", "microsoft.com", "msn.com", "google.", "bingj.com", "go.microsoft")
ACTIVITY_WORDS = (("podcast", "podcast"), ("episode", "podcast"), ("interview", "interview"), ("webinar", "talk"),
                  ("keynote", "talk"), ("conference", "talk"), ("summit", "talk"), ("talk", "talk"), ("panel", "talk"),
                  ("speaker", "talk"), ("article", "article"), ("blog", "article"), ("op-ed", "article"),
                  ("column", "article"), ("guest post", "article"), ("press release", "press"), ("announces", "press"),
                  ("announced", "press"), ("launches", "press"), ("news", "press"), ("award", "press"),
                  ("featured", "press"))
ACTIVITY_HOSTS = (("youtube.com", "video"), ("youtu.be", "video"), ("vimeo.com", "video"), ("podcasts.apple.com",
                  "podcast"), ("open.spotify.com", "podcast"), ("medium.com", "article"), ("substack.com", "article"),
                  ("prnewswire.com", "press"), ("businesswire.com", "press"), ("globenewswire.com", "press"),
                  ("techcrunch.com", "press"), ("forbes.com", "article"), ("adweek.com", "article"),
                  ("inc.com", "article"), ("entrepreneur.com", "article"), ("speakerdeck.com", "talk"),
                  ("slideshare.net", "talk"), ("eventbrite.", "talk"))
NOT_ACTIVITY = ("zoominfo.com", "rocketreach.co", "apollo.io", "signalhire.com", "contactout.com", "lusha.com",
                "theorg.com", "crunchbase.com", "dnb.com", "bloomberg.com/profile", "pitchbook.com", "glassdoor.",
                "indeed.", "yelp.", "bbb.org", "facebook.com", "instagram.com", "tiktok.com", "x.com", "twitter.com",
                "threads.net", "linkedin.com", "github.com", "wikipedia.org", "yellowpages.", "manta.com")
SENSITIVE = (
    ("a home address", r"\bhome address\b|\blives (?:at|on|in)\b|\bresides\b|\bhouse on\b"),
    ("a personal phone", r"\b(?:personal|home|private)\s+(?:phone|cell|mobile|number)\b|\bcell(?:phone)?\s*:"),
    ("a personal email", r"@(?:" + "|".join(re.escape(d) for d in sorted(R.FREE_MAIL)) + r")\b"),
    ("family", r"\b(?:wife|husband|spouse|partner's|married|divorc\w*|widow\w*|kids?|children|child|daughters?|sons?|"
               r"mother|father|parents?|pregnan\w*|family|baby|babies|grandchild\w*)\b"),
    ("health", r"\b(?:health\s+(?:issue|condition|problem)s?|ill(?:ness)?|disease|cancer|diagnos\w*|disabilit\w*|"
               r"disabled|mental health|depress\w*|anxiety|therapy|medication|adhd|autis\w*|surgery|chronic|"
               r"recover(?:y|ing) from)\b"),
    ("religion", r"\b(?:religio\w*|church|mosque|synagogue|temple|christian|muslim|islam\w*|jewish|judaism|hindu\w*|"
                 r"buddhis\w*|sikh|atheis\w*|faith|pray\w*|bible|quran|torah)\b"),
    ("politics", r"\b(?:politic\w*|democrat\w*|republican\w*|liberal party|conservative party|labou?r party|"
                 r"votes? for|voted|voter|maga|left-wing|right-wing|trump|biden|harris|trudeau|poilievre)\b"),
    ("ethnicity", r"\b(?:ethnic\w*|racial|race|hispanic|latin[oax]|caucasian|african[- ]american|asian[- ]american|"
                  r"indigenous|immigrant|nationality)\b"),
    ("sexuality", r"\b(?:gay|lesbian|bisexual|transgender|queer|lgbt\w*|sexual\w*|straight|homosexual|"
                  r"heterosexual)\b"),
)
SENSITIVE_RE = [(why, re.compile(rx, re.I)) for why, rx in SENSITIVE]


def sensitive(text: str) -> str | None:
    """The category a line touches that a CRM must never keep, else None."""
    for why, rx in SENSITIVE_RE:
        if rx.search(str(text or "")):
            return why
    return None


# ------------------------------------------------------------------ 1. search result pages read as text
_BING_URL_LINE = re.compile(r"^(https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,24})(?::\d+)?((?:\s+›\s+[^›]+)*)$", re.I)
_DDG_URL_LINE = re.compile(r"^(https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,24})(?::\d+)?(/\S*)?$", re.I)


def _url_line(line: str, engine: str) -> str | None:
    """A results page's displayed address line -> the whole address, or None (not an address, or cut short)."""
    ln = line.strip()
    cut = "…" in ln or ln.endswith("...")
    if cut:                            # an address cut short: a result's boundary, never its address
        ln = ln.replace("…", "").rstrip(".").rstrip()
    if not ln or " " in ln and "›" not in ln:
        return None
    if engine == "bing":
        m = _BING_URL_LINE.match(ln)
        # a result's site-name line ("plausible.io") is not its address: Bing shows the address with its scheme or
        # with ' › ' parts (measured on a real Bing page 2026-12-30)
        if not m or not (m[1] or "›" in ln):
            return None
        segs = [s.strip() for s in m[3].split("›") if s.strip()]
        if any(" " in s for s in segs):
            return None
        path = "/" + "/".join(segs) if segs else "/"
    else:
        m = _DDG_URL_LINE.match(ln)
        if not m:
            return None
        path = m[3] or "/"
    host = m[2].lower()
    if any(h in host for h in ENGINE_HOSTS) or not re.search(r"[a-z]", host.rsplit(".", 1)[-1]):
        return None
    return "" if cut else f"{(m[1] or 'https://').lower()}{host}{path}"


# a search engine's check page (measured 2026-12-30 on real pages: DuckDuckGo's "Unfortunately, bots use DuckDuckGo
# too ... complete the following challenge", Bing's "There are no results for"): never results
CHECK_RE = re.compile(r"bots use DuckDuckGo too|complete the following challenge|unusual traffic|verify you are (a )?"
                      r"human|are you a robot|solve the challenge|There are no results for", re.I)


def is_check_page(text: str) -> bool:
    return isinstance(text, str) and bool(CHECK_RE.search(text[:20000]))


def serp_from_text(text: str, engine: str) -> list:
    """A search results page's innerText (what own.py `read` returns) -> [{url, title, snippet}] for engine
    "duckduckgo" (title, address, snippet) or "bing" (site name, address with ' > ' parts, title, snippet). The
    address is the one the page displays; an address cut short is skipped; an unknown layout gives [] (never
    invented)."""
    if engine not in ("duckduckgo", "bing") or not isinstance(text, str) or is_check_page(text):
        return []
    lines = [" ".join(x.split()) for x in text.splitlines()]
    lines = [x for x in lines if x]
    at = [(i, _url_line(x, engine)) for i, x in enumerate(lines)]
    at = [(i, u) for i, u in at if u is not None]          # "" = an address cut short (its result is skipped)
    out: list = []
    for n, (i, u) in enumerate(at):
        nxt = at[n + 1][0] if n + 1 < len(at) else len(lines)
        if engine == "duckduckgo":
            title = lines[i - 1] if i >= 1 and _url_line(lines[i - 1], engine) is None else ""
            end = nxt - 1 if n + 1 < len(at) else len(lines)        # the line before the next address is its title
            body = lines[i + 1:max(i + 1, end)]
        else:
            if i + 1 >= len(lines) or i + 1 == nxt:
                continue
            title = lines[i + 1]
            end = nxt - 1 if n + 1 < len(at) else len(lines)        # the next result's site-name line
            body = lines[i + 2:max(i + 2, end)]
        if not u or not title or len(title) > 300:
            continue
        snippet = " ".join(x for x in body if not re.fullmatch(r"(?:Next|Previous|More results|Feedback|Related "
                                                                  r"searches|People also ask|Privacy|Terms|"
                                                                  r"Page \d+|\d+)", x, re.I))
        snippet = re.sub(r"^Web\s+", "", snippet)[:400]         # Bing's 'Web' label before a snippet
        if any(r["url"] == u for r in out):
            continue
        out.append({"url": u, "title": title[:200], "snippet": snippet})
        if len(out) >= 20:
            break
    return out


# ------------------------------------------------------------------ 2. the searcher
def _browser_read(url: str, max_chars: int = 60000) -> dict:
    """Read a page through the person's own browser (the own-browser broker of this task, see
    core/browser_own/own.py; loopback only)."""
    burl, tok = os.environ.get("ORGANISM_BROWSER_URL", ""), os.environ.get("ORGANISM_BROWSER_TOKEN", "")
    if not burl or not tok:
        return {"ok": False, "error": "the person's browser is not reachable from here"}
    if not burl.startswith("http://127.0.0.1:"):
        return {"ok": False, "error": "the browser broker must be on this Mac's loopback"}
    req = urllib.request.Request(burl, data=json.dumps({"verb": "read", "url": url, "max_chars": max_chars}).encode(),
                                 method="POST", headers={"X-Turtle-Browser": tok, "Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=120) as r:
            out = json.loads(r.read())
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"ok": False, "error": f"the browser broker did not answer ({type(e).__name__})"}
    return out if isinstance(out, dict) else {"ok": False, "error": "the browser broker gave no answer"}


class Searcher:
    """q -> [{url, title, snippet}], at most MAX_SEARCHES per record. .log lists every results page asked for
    ({search, url, engine, results, error?}); .blocked is the plain reason searching ended for this record."""

    def __init__(self, mode: str = "auto", fetcher: "R.Fetcher | None" = None, read=None, sleep=time.sleep,
                 clock=time.time, max_searches: int = MAX_SEARCHES):
        in_task = bool(os.environ.get("ORGANISM_BROWSER_URL") and os.environ.get("ORGANISM_BROWSER_TOKEN"))
        self.mode = ("browser" if in_task or read else "python") if mode == "auto" else mode
        self.f = fetcher
        self.read = read or _browser_read
        self.sleep, self.clock = sleep, clock
        self.max = max_searches
        self.count = 0
        self.log: list = []
        self.blocked: str | None = None
        self.retried = False
        self._last = 0.0
        self._cache: dict = {}
        if os.environ.get("ORGANISM_WEB_SEARCH") == "0" or os.environ.get("RESEARCH_NO_SEARCH") == "1":
            self.blocked = "web search is switched off in Turtle's settings"

    def __call__(self, q: str) -> list:
        q = " ".join(str(q or "").split())
        if not q:
            return []
        if q in self._cache:
            return self._cache[q]
        if self.blocked:
            return []
        if self.count >= self.max:
            self.log.append({"search": q, "results": 0, "error": f"at most {self.max} searches per record"})
            return []
        self.count += 1
        res = self._browser(q) if self.mode == "browser" else self._python(q)
        self._cache[q] = res
        return res

    def _browser(self, q: str) -> list:
        for engine, base in (("duckduckgo", DDG_URL), ("bing", BING_URL)):
            wait = self._last + BROWSER_GAP_S - self.clock()
            if wait > 0:
                self.sleep(wait)
            url = base + urllib.parse.quote_plus(q)
            r = self.read(url)
            self._last = self.clock()
            if r.get("paused"):
                why = str((r.get("paused") or {}).get("why") or "the person was asked to allow the search site")
                self.log.append({"search": q, "url": url, "engine": engine, "results": 0, "error": why[:160]})
                self.blocked = "the search waits for the person's yes in their browser"
                return []
            if not r.get("ok"):
                self.log.append({"search": q, "url": url, "engine": engine, "results": 0,
                                 "error": str(r.get("error") or "not read")[:160]})
                continue
            txt = str(r.get("text") or "")
            res = serp_from_text(txt, engine)
            self.log.append({"search": q, "url": url, "engine": engine, "results": len(res),
                             **({} if res else {"error": "the search page asked for a check" if is_check_page(txt)
                                                else "no results read on the page"})})
            if res:
                return res
        return []

    def _python(self, q: str) -> list:
        f = self.f or R.Fetcher()
        self.f = f
        url = R.SEARCH_URL + urllib.parse.quote_plus(q)
        for attempt in (0, 1):
            f.search_blocked = None
            res = R.search(f, q)
            if res or not f.search_blocked:
                self.log.append({"search": q, "url": url, "engine": "duckduckgo", "results": len(res)})
                return res
            why = f.search_blocked
            f.search_blocked = None          # one check page never ends the record's other steps
            if attempt or self.retried or self.clock() + RETRY_AFTER_S > f.deadline or why == "not recorded":
                self.log.append({"search": q, "url": url, "engine": "duckduckgo", "results": 0, "error": why})
                self.blocked = why + (f"; tried again once after {int(RETRY_AFTER_S)} s" if self.retried else "")
                return []
            self.retried = True
            self.log.append({"search": q, "url": url, "engine": "duckduckgo", "results": 0,
                             "error": f"{why}; trying once more in {int(RETRY_AFTER_S)} s"})
            self.sleep(RETRY_AFTER_S)
        return []


def searcher(mode: str = "auto", fetcher: "R.Fetcher | None" = None, **kw) -> Searcher:
    """mode "auto": the person's own browser inside a task that has it, else Python (DuckDuckGo's plain page);
    "browser" / "python" force one."""
    return Searcher(mode, fetcher=fetcher, **kw)


# ------------------------------------------------------------------ names, handles, companies
def _words(s: str) -> set:
    return set(re.findall(r"[a-z0-9]+", R.fold(str(s or "")).lower()))


ABBREV = {"ave": "avenue", "st": "street", "intl": "international", "mfg": "manufacturing", "bros": "brothers",
          "assoc": "associates", "tech": "technologies", "svcs": "services", "dept": "department", "ctr": "center",
          "mgmt": "management", "natl": "national", "univ": "university", "assn": "association", "hq": "headquarters"}


GENERIC_CO = {"the", "and", "group", "inc", "ltd", "llc", "co", "corp", "company", "solutions", "services", "service",
              "studio", "studios", "agency", "media", "digital", "global", "consulting", "partners", "holdings",
              "software", "analytics", "technology", "technologies", "systems", "labs", "lab", "development",
              "design", "marketing", "creative", "enterprises", "industries", "international", "canada", "usa",
              "north", "south", "east", "west", "new"}


def company_variants(company: str) -> list:
    """The company's name tokens, and the same with short forms written out (Ninth Ave Pictures -> fifth avenue
    animate)."""
    t = R.company_tokens(company)
    out = [t]
    full = [ABBREV.get(x, x) for x in t]
    if full != t:
        out.append(full)
    return out


def names_company(text: str, company: str, domain: str = "") -> bool:
    """A text names the company: all of a 1-2 word name, 2 in 3 of a longer one incl. its first word (short forms
    written out count), the name as one word, or the company's own domain."""
    words = _words(text)
    low = R.fold(str(text or "")).lower()
    if domain and re.search(r"(?<![a-z0-9.-])" + re.escape(domain.lower()) + r"(?![a-z0-9-])", low):
        return True
    for toks in company_variants(company):
        if not toks or all(len(x) < 3 for x in toks) and "".join(toks) not in words:
            continue
        need = len(toks) if len(toks) <= 2 else -(-2 * len(toks) // 3)
        variants = [toks] + ([[ABBREV.get(x, x) for x in toks]] if toks else [])
        for v in variants:
            has = lambda x: x in words or any(x == ABBREV.get(w) for w in words)  # noqa: E731
            if "".join(v) in words:
                return True
            # every distinctive word must be there: 'Ninth Avenue Realty' is not 'Ninth Ave Pictures' (review 025 #2)
            dist = [x for x in v if len(x) >= 3 and x not in GENERIC_CO and x not in ABBREV and x not in ABBREV.values()]
            if dist and not all(has(x) for x in dist):
                continue
            if sum(1 for x in v if has(x)) >= need and has(v[0]):
                return True
    return False


def names_person(text: str, t: list) -> bool:
    w = _words(text)
    return len(t) >= 2 and t[0] in w and t[-1] in w


def handle_names(url: str, t: list) -> bool:
    """A profile address carries the person's name: first and last as parts (dana-whitlow-12a), or run together
    (danawhitlow, dana_whitlow), first + the start of the last (danawhit), initial + last (dwhitlow)."""
    if len(t) < 2:
        return False
    if R.slug_names(url, t):
        return True
    h = re.sub(r"[^a-z0-9]", "", R.fold(_handle(url) or "").lower())
    h = re.sub(r"\d+$", "", h)
    first, last = t[0], t[-1]
    if not h:
        return False
    if h in (first + last, last + first, first[0] + last):
        return True
    if h.startswith(first) and len(h) - len(first) >= 3 and last.startswith(h[len(first):]):
        return True
    return False


def _handle(url: str) -> str | None:
    """The account part of a profile address (x.com/jane, github.com/jane, medium.com/@jane, jane.substack.com,
    youtube.com/@jane, threads.net/@jane, linkedin.com/in/jane)."""
    sp = urllib.parse.urlsplit(url if re.match(r"https?://", url) else "https://" + url)
    host = R._strip_prefix(sp.netloc.lower().split(":")[0], "www.")
    parts = [p for p in sp.path.split("/") if p]
    if host.endswith("linkedin.com"):
        return parts[1] if len(parts) >= 2 and parts[0] == "in" else None
    for suf in (".substack.com", ".medium.com"):
        if host.endswith(suf) and host.count(".") == 2:
            return host.split(".")[0]
    while parts and parts[0].lower() in ("c", "user", "channel") and host.endswith("youtube.com"):
        parts = parts[1:]
    if not parts:
        return None
    h = parts[0].lstrip("@")
    return None if h.lower() in NOT_HANDLES else h


def profile_kind(url: str) -> str | None:
    sp = urllib.parse.urlsplit(url)
    host = R._strip_prefix(sp.netloc.lower().split(":")[0], "www.")
    for h, k in PROFILE_HOSTS.items():
        if host == h or host.endswith("." + h):
            if (h == "medium.com" or h == "substack.com") and host != h:
                return k
            if h == "vimeo.com" and re.fullmatch(r"/\d+/?", sp.path or ""):
                return None                  # a video, not an account
            return k if _handle(url) else None
    return None


def _clean_profile(url: str) -> str:
    sp = urllib.parse.urlsplit(url)
    host = R._strip_prefix(sp.netloc.lower(), "www.")
    if host == "twitter.com":
        host = "x.com"
    h = _handle(url)
    if host.endswith(".substack.com") or host.endswith(".medium.com"):
        return f"https://{host}"
    pre = "@" if host in ("medium.com", "threads.net", "threads.com", "youtube.com") else ""
    return f"https://{host}/{pre}{h}" if h else url


def _is_linkedin(url: str) -> bool:
    return R._strip_prefix(urllib.parse.urlsplit(url).netloc.lower().split(":")[0], "www.").endswith("linkedin.com")


def _domain(site: str | None) -> str:
    return R._strip_prefix(urllib.parse.urlsplit(site).netloc.lower(), "www.") if site else ""


def site_matches(p: "R.Page", company: str, url: str) -> bool:
    """research.matches_company, with the company's short forms written out (Ninth Ave = Ninth Avenue), or the
    site's own address spelling the whole written-out name while its page names the first word."""
    if R.matches_company(p, company, url):
        return True
    toks = R.company_tokens(company)
    full = [ABBREV.get(x, x) for x in toks]
    if full != toks and R.matches_company(p, " ".join(full), url):
        return True
    if R.PARKED.search(R.fold(p.title + " " + p.text[:1500])):
        return False
    label = re.sub(r"[^a-z0-9]", "", _domain(url).split(".")[0])
    names = " ".join([R.site_name(p), p.title, p.meta.get("og:title", ""), p.meta.get("og:site_name", "")])
    return bool(full) and len(full) >= 2 and label == "".join(full) and full[0] in _words(names)


# ------------------------------------------------------------------ 3. deep_person
TITLE_IN_SNIPPET = re.compile(r"(?:^|[\s.·|:-])(?:Title|Position|Role)\s*:\s*([^·|\n.]{3,80})", re.I)
LOC_IN_SNIPPET = re.compile(r"\bLocation\s*:\s*([A-Z][^·|\n;:]{2,80}?)(?=\s*(?:[·|;]|\d+\+? connections|"
                            r"\d+\s+followers|$))")
LOC_LEADING = re.compile(r"^([A-Z][A-Za-z.'\- ]{2,40}(?:,\s*[A-Z][A-Za-z.'\- ]{1,40}){1,2})\s*·")
DATE_RE = re.compile(r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? \d{1,2},? \d{4}|"
                     r"\d{4}-\d{2}-\d{2}|\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{4})\b")


def _place(s: str) -> str | None:
    """City / region / country only: a street, a postcode or a number is never kept."""
    s = " ".join(str(s or "").split()).strip(" ,.")
    if not s or re.search(r"\d", s) or len(s) > 80 or R.STREET_RE.match(s):
        return None
    parts = [x.strip() for x in s.split(",") if x.strip()][:3]
    if not parts or any(len(x.split()) > 4 for x in parts):
        return None
    return ", ".join(parts)


def _title_from_result(r: dict, t: list, company_ok) -> str | None:
    """A job title from a result's title line ('Jane Doe - VP Marketing - Acme | LinkedIn') or its snippet's
    'Title:' / '<title> at <company>' (only when the company is the right one)."""
    parts = [x.strip() for x in re.split(r"\s+[-–—|]\s+", r.get("title") or "") if x.strip()]
    if len(parts) >= 2 and names_person(parts[0], t) and len(_words(parts[0]) - set(t)) <= 1:
        for x in parts[1:]:
            x2 = re.sub(r"\s+(?:at|@)\s+.*$", "", x).strip()
            if x2.lower() in ("linkedin",) or company_ok(x2):
                continue
            tm = R.TITLE_AFTER.match(x2)
            if tm and len(x2) <= 70 and tm.end() >= len(x2) - 1:
                return x2
    sn = r.get("snippet") or ""
    m = TITLE_IN_SNIPPET.search(sn)
    if m and R.TITLE_AFTER.match(m[1].strip()):
        return m[1].strip()
    m = re.search(r"\b(" + R.TITLE_RE.pattern + r")\s+(?:at|@)\s+([A-Z][^·|.,;\n]{1,60})", sn)
    if m and company_ok(m.group(m.lastindex)):
        return m[1].strip()
    return None


def _activity_kind(r: dict) -> str | None:
    u = r["url"].lower()
    if any(h in u for h in NOT_ACTIVITY):
        return None
    for h, k in ACTIVITY_HOSTS:
        if h in urllib.parse.urlsplit(u).netloc:
            return k
    hay = (r.get("title", "") + " " + urllib.parse.urlsplit(u).path.replace("-", " ")).lower()
    for w, k in ACTIVITY_WORDS:
        if re.search(r"\b" + re.escape(w) + r"\b", hay):
            return k
    return None


def deep_person(record: dict, site_rep: dict | None, search, fetcher: "R.Fetcher | None" = None,
                budget_s: float = 120) -> dict:
    """The person of a record, deep: see the module's docstring. search(q) -> [{url, title, snippet}] (a Searcher,
    or anything with that shape). -> the person report (One's facts + persona + the trail of every page opened)."""
    t0 = time.time()
    deadline = t0 + float(budget_s)
    f = fetcher or R.Fetcher(deadline=deadline)
    f.deadline = min(f.deadline, deadline)
    rec = record if isinstance(record, dict) else {}
    person = str(rec.get("name") or rec.get("full_name") or "").strip() if rec.get("kind") != "company" else ""
    if not person and rec.get("first_name"):
        person = f"{rec.get('first_name', '')} {rec.get('last_name', '')}".strip()
    company = str(rec.get("company") or rec.get("company_name") or rec.get("employer") or "").strip()
    rec_title = str(rec.get("title") or rec.get("job_title") or "").strip()
    t = R.name_tokens(person)
    trail: list = []
    opened: list = []
    pf: dict = {}
    cands: list = []
    activity: list = []
    results_seen: list = []            # (search query, result)
    rep = {"version": 1, "kind": "person", "person": person or None, "company": company or None,
           "person_facts": pf, "activity": activity, "persona": None, "trail": trail, "opened": opened,
           "missing": [], "confirmed": False}
    srep = site_rep if isinstance(site_rep, dict) else {}

    def did_open(u):
        if u and u not in opened:
            opened.append(u)

    def get(u: str) -> dict:
        if _is_linkedin(u):            # robots.txt of linkedin.com: never fetched from here
            return {"status": 0, "body": "", "final": u, "error": "linkedin.com is never fetched (its robots.txt)"}
        r = f.get(u)
        if r.get("status") == 200 and r.get("body"):
            did_open(r.get("final") or u)
        return r

    def fact(k, value, sources, how, confidence, **extra):
        if not value or k in pf:
            return
        src = [s for s in dict.fromkeys(sources) if isinstance(s, str) and s.startswith("http")][:5]
        pf[k] = {"value": value, "sources": src, "how": how, "confidence": confidence, **extra}

    def do_search(q: str) -> list:
        if time.time() > deadline:
            trail.append({"search": q, "gave": [], "error": "time"})
            return []
        n0 = len(getattr(search, "log", []) or [])
        try:
            res = list(search(q) or [])
        except Exception as e:      # noqa: BLE001 -- a broken search never ends the record
            res = []
            trail.append({"search": q, "gave": [], "error": type(e).__name__})
            return res
        res = [r for r in res if isinstance(r, dict) and isinstance(r.get("url"), str)
               and r["url"].startswith("http")]
        log = (getattr(search, "log", []) or [])[n0:]
        for x in log:
            if x.get("url") and not x.get("error"):
                did_open(x["url"])
        ent = {"search": q, "url": next((x["url"] for x in reversed(log) if x.get("url") and not x.get("error")),
                                        (log[-1].get("url") if log else None)), "gave": [f"{len(res)} results"]}
        errs = [x["error"] for x in log if x.get("error")]
        if errs and not res:
            ent["error"] = errs[-1]
        elif not log and not res and getattr(search, "blocked", None):
            ent["error"] = "not searched: " + str(search.blocked)
        if not ent["url"]:
            ent.pop("url")
        trail.append(ent)
        out = []
        for r in res:
            r = {"url": r["url"], "title": str(r.get("title") or "")[:200], "snippet": str(r.get("snippet") or "")[:400],
                 "serp": ent.get("url")}
            results_seen.append((q, r))
            out.append(r)
        return out

    def gave(what: str):
        if trail and what not in trail[-1]["gave"]:
            trail[-1]["gave"].append(what)

    if len(t) < 2 or not company:
        rep["missing"] = ["person and company (a full name and a company are needed to tell them from namesakes)"]
        return rep

    # -- the company's site: the site report's, else a search for it (checked against the site's own name)
    site = srep.get("site") if isinstance(srep.get("site"), str) else None
    if site and srep.get("person") and R.name_tokens(str(srep["person"])) != t:
        srep = R.research({**rec, "website": site}, fetcher=f, search_ok=False)    # another person's report
    if site:
        for x in srep.get("trail") or []:
            if isinstance(x, dict) and not x.get("error") and str(x.get("url") or "").startswith("http"):
                did_open(x["url"])
                if not any(y.get("url") == x["url"] for y in trail):
                    trail.append({"url": x["url"], "gave": ["the company's site: " + ", ".join(x.get("gave") or [])
                                                            if x.get("gave") else "the company's site"]})
        did_open(site.rstrip("/") + "/")
    else:
        q = f'"{company}"' + (" official site" if len(R.company_tokens(company)) < 2 else "")
        res = do_search(q)
        tried = 0
        for r in res:
            if R._directory(r["url"]) or tried >= 3:
                continue
            sp = urllib.parse.urlsplit(r["url"])
            u = f"{sp.scheme}://{sp.netloc}/"
            tried += 1
            g = get(u)
            if g.get("status") != 200 or not g.get("body"):
                trail.append({"url": u, "gave": [], "error": g.get("error") or f"HTTP {g.get('status')}"})
                continue
            p = R.parse(g.get("final") or u, g["body"])
            if not site_matches(p, company, g.get("final") or u):
                trail.append({"url": u, "gave": [], "error": "a different business"})
                continue
            fin = g.get("final") or u
            sp2 = urllib.parse.urlsplit(fin)
            site = f"{sp2.scheme}://{sp2.netloc}"
            trail.append({"url": fin, "gave": ["the company's website"]})
            fact("company_website", site, [fin], "a search for the company, checked against the site's own name",
                 "confirmed", query=q)
            break
        if site:                      # read it like research.py does (contact / about / team pages)
            srep = R.research({**rec, "website": site}, fetcher=f, search_ok=False)
            for x in srep.get("trail") or []:
                if isinstance(x, dict) and not x.get("error") and str(x.get("url") or "").startswith("http"):
                    did_open(x["url"])
                    same = next((y for y in trail if y.get("url") == x["url"] and not y.get("error")), None)
                    if same:
                        same["gave"] = list(dict.fromkeys(same["gave"] + [g for g in x.get("gave") or []
                                                                           if g != "the website"]))
                    else:
                        trail.append({"url": x["url"], "gave": list(x.get("gave") or [])})
    domain = _domain(site)
    facts = srep.get("facts") or {}
    spf = srep.get("person_facts") or {}
    site_company = ((facts.get("company_name") or [{}])[0] or {}).get("value") or ""

    def company_ok(text: str) -> bool:
        return names_company(text, company, domain) or (bool(site_company) and
                                                         names_company(text, site_company, ""))

    # -- what the company's own site says about them
    for k, conf in (("email", "published"), ("title", "published"), ("linkedin", "published"),
                    ("email_likely", "likely")):
        x = spf.get(k)
        if isinstance(x, dict) and x.get("value"):
            fact(k, x["value"], x.get("sources") or [], "on the company's site (" + str(x.get("how") or "") + ")",
                 conf, **({"note": x["note"]} if x.get("note") and k == "email_likely" else {}))
    if pf.get("title"):                # 'CEO, Co-Founder' on the site: the founder part is theirs too
        for x in facts.get("person_mentions") or []:
            m = re.search(re.escape(pf["title"]["value"]) + r"\s*(?:,|&|/|and)\s*((?:Co-?)?[Ff]ounder)\b",
                          str(x.get("value") or ""))
            if m and "founder" not in pf["title"]["value"].lower():
                pf["title"]["value"] += ", " + m[1]
                break
    if pf.get("email") and _free_mail(pf["email"]["value"]):
        pf.pop("email")
    for x in facts.get("emails") or []:          # their own address published anywhere on the site
        e = R.norm_email(str(x.get("value") or "")) if isinstance(x, dict) else None
        if e and not _free_mail(e) and R.email_matches_person(e.split("@")[0], person):
            fact("email", e, x.get("sources") or [], "published on the company's site", "published")
    for kind in ("linkedin_person", "twitter", "github", "youtube", "instagram", "facebook"):
        for x in facts.get(kind) or []:
            u = str(x.get("value") or "")
            if not handle_names(u, t):
                continue
            if kind == "linkedin_person":
                fact("linkedin", u, x.get("sources") or [], "a link on the company's site carrying their name",
                     "published")
            elif kind != "facebook":     # a person's Facebook is a private-life profile
                _add_profile(pf, profile_kind(u) or kind, _clean_profile(u), x.get("sources") or [],
                             "a link on the company's site carrying their name")
    mentions = facts.get("person_mentions") or []
    name_rx = re.compile(r"\b" + re.escape(t[0]) + r"\b.{0,40}?\b" + re.escape(t[-1]) + r"\b", re.I)
    for x in mentions:
        snip = str(x.get("value") or "")
        nm = name_rx.search(R.fold(snip))
        for m in R.PHONE_RE.finditer(snip):
            ph = R.norm_phone(m[1])
            near = snip[max(0, m.start() - 40):m.start()]
            if nm and 0 <= m.start() - nm.end() <= 70 and ph and re.search(r"[\s.\-()]", m[1].strip()) and \
                    (R.PHONE_LABEL.search(near) or re.search(r"\b(?:direct|line|ext)\b", near, re.I)) and \
                    not re.search(r"\b(?:home|personal|private)\b", near, re.I):
                fact("phone", ph, x.get("sources") or [], "published next to their name on the company's site",
                     "published")
        for m in R.EMAIL_RE.finditer(snip):
            e = R.norm_email(m[1])
            if e and not _free_mail(e) and R.email_matches_person(e.split("@")[0], person):
                fact("email", e, x.get("sources") or [], "published next to their name on the company's site",
                     "published")
    for pe in srep.get("people_on_site") or []:
        if isinstance(pe, dict) and names_person(pe.get("name", ""), t) and pe.get("telephone"):
            ph = R.norm_phone(str(pe["telephone"]))
            if ph:
                fact("phone", ph, [pe.get("source")], "schema.org Person on the company's site", "published")
    if mentions or spf.get("title"):
        rep["confirmed"] = True       # the company's own site names them

    # -- LinkedIn, always: name + company + linkedin
    res = do_search(f'"{person}" {company} linkedin')
    li_conf = None
    for r in res:
        so = R.profile_of(r["url"])
        if not so or so[0] != "linkedin_person":
            continue
        hay = r["title"] + " " + r["snippet"]
        who = names_person(hay, t)
        where = company_ok(hay)          # never the title alone: "CEO" names every namesake's role (review 025 #1)
        slug = handle_names(so[1], t)
        if who and where and slug:
            if li_conf is None:
                li_conf = (so[1], r)
        elif who or slug:
            cands.append({"url": so[1], "title": r["title"], "why_not": ", ".join(
                w for w, ok in (("does not name them", who), ("does not name the company", where),
                                ("the address does not carry their name", slug)) if not ok)})
    if li_conf:
        u, r = li_conf
        if "linkedin" in pf and pf["linkedin"]["value"].rstrip("/").lower() != u.rstrip("/").lower():
            cands.append({"url": u, "title": r["title"], "why_not": "the company's own site links another profile"})
        elif "linkedin" in pf:
            pf["linkedin"]["sources"] = list(dict.fromkeys(pf["linkedin"]["sources"] + [u]))[:5]
            pf["linkedin"]["confidence"] = "confirmed"
        else:
            fact("linkedin", u, [u] + ([r["serp"]] if r.get("serp") else []), "a search result naming them and "
                 "the company", "confirmed", note=r["title"])
        rep["confirmed"] = True
        gave("linkedin")
        tt = _title_from_result(r, t, company_ok)
        if tt:
            fact("title", tt, [u], "their LinkedIn result's title line", "confirmed")
        lm = LOC_IN_SNIPPET.search(r["snippet"]) or LOC_LEADING.match(r["snippet"])
        loc = _place(lm[1]) if lm else None
        if loc:
            fact("location", loc, [u], "their LinkedIn result", "confirmed")
    if cands and "linkedin" not in pf:
        gave("linkedin candidates only")

    # -- the person and the company together (the same query as research.py's): profiles, activity, title
    res2 = do_search(f'"{person}" {company}'.strip())
    for q, r in [x for x in results_seen]:
        hay = r["title"] + " " + r["snippet"]
        if not names_person(hay, t):
            continue
        kind = profile_kind(r["url"])
        if kind and (handle_names(r["url"], t) or company_ok(hay)) and not _is_linkedin(r["url"]):
            _add_profile(pf, kind, _clean_profile(r["url"]), [r["url"]],
                         "a search result naming them" + (" and the company" if company_ok(hay) else "")
                         + "; their name in the address" * handle_names(r["url"], t))
        if company_ok(hay):
            if "title" not in pf:
                tt = _title_from_result(r, t, company_ok)
                if tt and not _is_linkedin(r["url"]):
                    fact("title", tt, [r["url"]], "a search result naming them and the company", "confirmed")
            for m in R.EMAIL_RE.finditer(hay):
                e = R.norm_email(m[1])
                if e and domain and e.endswith("@" + domain) and R.email_matches_person(e.split("@")[0], person):
                    fact("email", e, [r["url"]], "published in a search result naming them and the company",
                         "published")
                    rep["confirmed"] = True
            ak = _activity_kind(r)
            if ak and not any(a["url"] == r["url"] for a in activity) and len(activity) < MAX_ACTIVITY and \
                    (not domain or _domain(r["url"]) != domain or urllib.parse.urlsplit(r["url"]).path.strip("/")):
                dm = DATE_RE.search(r["snippet"])
                activity.append({"title": r["title"][:160], "url": r["url"], "kind": ak, "opened": False,
                                 **({"date": dm[1]} if dm else {}), **({"seen_in": r["serp"]} if r.get("serp") else {})})
    if res2:
        gave(", ".join(sorted((pf.get("profiles") or {}).get("by_site") or {})) or "no profile of theirs")

    # -- activity pages: opened (robots.txt allowed) to see they name the person and the company
    n_open = 0
    for a in activity:
        if n_open >= OPEN_ACTIVITY or time.time() > deadline:
            break
        if "youtube.com" in a["url"] or "youtu.be" in a["url"]:
            continue                 # a video page's text is in its script, not its HTML
        n_open += 1
        g = get(a["url"])
        if g.get("status") == 200 and g.get("body"):
            p = R.parse(g.get("final") or a["url"], g["body"])
            body = p.title + "\n" + p.text[:200000]
            ok_p, ok_c = names_person(body, t), company_ok(body)
            a["opened"] = ok_p and ok_c
            a["drop"] = not a["opened"]
            trail.append({"url": a["url"], "gave": ["their activity (names them and the company)"] if a["opened"]
                          else [], **({} if a["opened"] else {"error": "the page does not name them with the company"})})
        else:
            trail.append({"url": a["url"], "gave": [], "error": g.get("error") or f"HTTP {g.get('status')}"})
    # kept: opened and naming them with the company, or not opened (robots.txt, time) but seen in a result naming
    # them and the company (its results page was opened: seen_in); dropped: opened and NOT naming them
    activity[:] = [a for a in activity if not a.pop("drop", False)]
    for a in activity:
        if a["opened"]:
            a.pop("seen_in", None)

    # -- email: published (site / results), else the domain's pattern evidenced by other published addresses
    if domain and "email" not in pf and "email_likely" not in pf and time.time() < deadline:
        res3 = do_search(f'"@{domain}"')
        pub = []
        for r in res3:
            hay = r["title"] + " " + r["snippet"]
            for m in R.EMAIL_RE.finditer(hay):
                e = R.norm_email(m[1])
                if not e or not (e.endswith("@" + domain)):
                    continue
                if R.email_matches_person(e.split("@")[0], person) and names_person(hay, t):
                    fact("email", e, [r["url"]], "published in a search result", "published")
                    continue
                if e.split("@")[0] in R.GENERIC_LOCAL:
                    continue
                pub.append({"value": e, "sources": [r["url"]],
                            "note": hay[max(0, m.start() - R.SNIP):m.end() + R.SNIP]})
        pub += [x for x in (facts.get("emails") or []) if isinstance(x, dict)]
        if "email" not in pf:
            pat = R.email_pattern(pub, srep.get("people_on_site") or [])
            if pat and pat["domain"] == domain:
                guess = R.email_forms(t[0], t[-1])[pat["form"]] + "@" + domain
                mx = R.mx_ok(domain)
                if mx is not False:
                    fact("email_likely", guess, pat["sources"], "likely", "likely",
                         note=f"the {pat['form']} pattern of {pat['evidence']} published address(es) on {domain} "
                              f"made of their owners' names; mail server " + ("found" if mx else "not checked")
                              + "; never sent to")
                    gave("email pattern")

    # -- phone: theirs when published next to their name, else the company's (said so)
    if "phone" not in pf:
        x = (facts.get("company_phone") or [None])[0]    # never any number on the site: it may be someone's cell
        if isinstance(x, dict) and x.get("value"):
            fact("phone", x["value"], x.get("sources") or [], "the company's phone", "published")
    # -- title: the record's own as the last resort is never a new fact; location: the company's when theirs is
    # not published
    if "location" not in pf:
        x = (facts.get("location") or [None])[0]
        loc = _place(x.get("value")) if isinstance(x, dict) else None
        if loc:
            fact("location", loc, x.get("sources") or [], "the company's location (their own is not published)",
                 "likely")
    if cands and "linkedin" not in pf:
        pf["linkedin_candidates"] = {"value": ", ".join(c["url"] for c in cands[:5]),
                                     "sources": [c["url"] for c in cands[:5]], "how": "search results that could not "
                                     "be tied to them at this company", "confidence": "likely",
                                     "candidates": cands[:5]}
    if pf.get("profiles"):
        prof = pf["profiles"]
        prof["value"] = ", ".join(v["url"] for v in prof["by_site"].values())
    if (pf.get("email") or {}).get("confidence") == "published" or \
            str((pf.get("phone") or {}).get("how") or "").startswith("published next"):
        rep["confirmed"] = True       # their own address or phone, published next to their name
    for x in trail:
        if x.get("url") and not x.get("error") and x["url"].startswith("http"):
            did_open(x["url"])
    if facts.get("description"):
        rep["company_facts"] = {"description": facts["description"][:1]}
    rep["missing"] = [k for k in ("linkedin", "title", "location", "email", "phone", "profiles")
                      if k not in pf and not (k == "email" and "email_likely" in pf)]
    rep["persona"] = build_persona(rep, rec)
    if rep["persona"] is None:
        rep.pop("persona")
    rep["seconds"] = round(time.time() - t0, 1)
    return rep


def _title_in(title: str, text: str) -> bool:
    w = _words(text)
    tw = [x for x in _words(title) if len(x) >= 2]
    return bool(tw) and all(x in w for x in tw)


def _free_mail(e: str) -> bool:
    return str(e).rsplit("@", 1)[-1].lower() in R.FREE_MAIL


def _add_profile(pf: dict, kind: str, url: str, sources: list, how: str) -> None:
    if not kind or kind in ("facebook", "instagram") and "company" not in how:
        return                       # private-life networks only when tied to the company
    prof = pf.setdefault("profiles", {"value": "", "sources": [], "how": "their own profiles on other sites",
                                      "confidence": "published", "by_site": {}})
    if kind in prof["by_site"]:
        return
    prof["by_site"][kind] = {"url": url, "sources": [s for s in sources if isinstance(s, str)][:3], "how": how}
    prof["sources"] = list(dict.fromkeys(prof["sources"] + [s for s in sources if isinstance(s, str)]))[:8]


# ------------------------------------------------------------------ 4. persona (One contract 1.3.16)
FUNCTIONS = (
    ("marketing", r"marketing|growth|brand|evangelist|content|communications|demand|cmo"),
    ("sales", r"sales|revenue|business development|account|partnerships|commercial|cro"),
    ("engineering", r"engineer|developer|software|technology|technical|cto|it\b|devops|data|security|architect|"
                    r"product(?!ion)"),
    ("creative", r"creative|design|art director|animation|animator|video|producer|editor|content creator"),
    ("operations", r"operations|coo|logistics|supply|office manager|general manager"),
    ("finance", r"finance|financial|cfo|controller|account(?:ant|ing)"),
    ("people", r"\bhr\b|human resources|people|talent|recruit"),
)
PRIORITY = {
    "founder_operator": ("growing the business while keeping its quality and their own time under control",
                         "too much still depends on them personally; little time for anything that is not urgent"),
    "executive_buyer": ("results the whole company can see, and fewer, better vendors",
                        "many demands on their attention; anything new must prove its return quickly"),
    "functional_leader": ("their team's targets and showing results to leadership",
                          "a limited budget and team for what is asked of them"),
    "technical_evaluator": ("tools that fit how their systems already work, are secure and easy to keep",
                            "time lost on integrations and on tools that promise more than they do"),
    "practitioner": ("getting their own work done well with less busywork",
                     "repetitive work and tools that slow them down"),
    "connector": ("relationships and visibility for their company in its community",
                  "many requests for their attention; little patience for generic outreach"),
}
FUNCTION_LINE = {
    "marketing": "pipeline and audience growth they can attribute",
    "sales": "pipeline, conversion and closing more deals",
    "engineering": "reliability and less maintenance work",
    "creative": "work their clients love, delivered on time, and a steady flow of new projects",
    "operations": "smooth delivery and costs under control",
    "finance": "predictable costs and clear returns",
    "people": "hiring and keeping good people",
}


def _seniority(title: str) -> str:
    s = R.fold(title or "").lower()
    if not s.strip():
        return "unclear"
    if re.search(r"\b(co-?founder|founder|owner|proprietor|founding partner)\b", s):
        return "owner"
    if re.search(r"\b(ceo|cto|cfo|coo|cmo|cio|cro|cpo|chief|president)\b", s) and "vice president" not in s:
        return "c_level"
    if re.search(r"\b(vp|svp|evp|vice president|director|head of|managing partner|partner|principal)\b", s):
        return "vp_director"
    if re.search(r"\b(manager|lead|supervisor|team lead)\b", s):
        return "manager"
    return "individual"


def _function(title: str) -> str | None:
    s = R.fold(title or "").lower()
    for name, rx in FUNCTIONS:
        if re.search(r"\b(?:" + rx + r")", s):
            return name
    return None


def _archetype(title: str, sen: str) -> str:
    s = R.fold(title or "").lower()
    fn = _function(title)
    if sen == "owner":
        return "founder_operator"
    if re.search(r"\b(evangelist|advocate|community|partnerships?|business development|ambassador)\b", s):
        return "connector"
    if fn == "engineering" and sen != "c_level":
        return "technical_evaluator"
    if sen == "c_level":
        return "executive_buyer"
    if sen in ("vp_director", "manager"):
        return "functional_leader"
    if sen == "individual":
        return "practitioner"
    return "unclear"


def build_persona(report: dict, record: dict) -> dict | None:
    """Turtle's own persona in One's shape {archetype, seniority, influence, lines[{aspect, text, source?,
    inferred}]}: archetype / seniority / influence are judgments from the title; a line with a source quotes an
    opened page, the others say they are likely and are inferred. None unless the person is confirmed AND at least
    one person-level fact was found."""
    rep = report if isinstance(report, dict) else {}
    rec = record if isinstance(record, dict) else {}
    pf = rep.get("person_facts") or {}
    if not rep.get("confirmed") or not any(k in pf for k in PERSON_LEVEL):
        return None
    opened = set(_key(u) for u in rep.get("opened") or [])
    company = rep.get("company") or rec.get("company") or "their company"
    tf = pf.get("title") or {}
    title = str(tf.get("value") or "").strip()
    sen = _seniority(title)
    arch = _archetype(title, sen)
    infl = {"owner": "decides", "c_level": "decides", "vp_director": "influences", "manager": "influences",
            "individual": "uses"}.get(sen, "unclear")
    lines: list = []

    def src_ok(u):
        return isinstance(u, str) and u.startswith("http") and _key(u) in opened

    def line(aspect, text, source=None):
        text = " ".join(str(text).split())[:300]
        if not text or sensitive(text) or any(x["aspect"] == aspect and x["text"].lower() == text.lower()
                                              for x in lines) or len(lines) >= MAX_LINES:
            return
        if source and src_ok(source):
            lines.append({"aspect": aspect, "text": text, "source": source, "inferred": False})
        else:
            lines.append({"aspect": aspect, "text": text, "inferred": True})

    if title:
        tsrc = next((s for s in tf.get("sources") or [] if src_ok(s)), None)
        line("role", f"{title} at {company}.", tsrc)
    seen_words = {"decides": "likely decides on purchases for the business", "influences": "likely shapes "
                  "purchases in their area and brings them to the final decision-maker", "uses": "likely uses tools "
                  "and services rather than buying them"}
    if infl != "unclear":
        line("influence", f"{seen_words[infl][0].upper()}{seen_words[infl][1:]} (a judgment from the role "
                          f"'{title}', not a published fact).")
    if arch in PRIORITY:
        pri, pain = PRIORITY[arch]
        line("priority", f"Likely priority, from the role: {pri}.")
        fn = _function(title)
        if fn in FUNCTION_LINE:
            line("priority", f"Likely priority, from the {fn} role: {FUNCTION_LINE[fn]}.")
        line("pain", f"Likely pain, from the role: {pain}.")
    facts_desc = None
    for x in (rep.get("company_facts") or {}).get("description") or []:
        facts_desc = x
        break
    if isinstance(facts_desc, dict) and facts_desc.get("value"):
        src = next((s for s in facts_desc.get("sources") or [] if src_ok(s)), None)
        line("interest", f"Their company describes its work as: {facts_desc['value'][:220]}", src)
    acts = [a for a in rep.get("activity") or [] if isinstance(a, dict) and a.get("url")]
    for a in acts[:5]:
        kind = {"podcast": "A podcast", "interview": "An interview", "talk": "A talk", "article": "An article",
                "press": "Press", "video": "A video"}.get(a.get("kind"), "Public activity")
        when = f" ({a['date']})" if a.get("date") else ""
        src = a["url"] if a.get("opened") else (a.get("seen_in") if a.get("seen_in") else None)
        line("activity", f"{kind} naming them and {company}{when}: {a.get('title')}", src)
    kinds = sorted({a.get("kind") for a in acts if a.get("kind")})
    if kinds:
        line("style", "Likely open to a specific, informed note that refers to their public work ("
             + ", ".join(kinds) + "); a guess from their public activity.")
    prof = (pf.get("profiles") or {}).get("by_site") or {}
    if prof:
        line("style", "Has public professional profiles (" + ", ".join(sorted(prof)) + "); likely reachable there "
             "as well as by email (a guess).")
    if not lines and arch == "unclear":
        return None
    return {"archetype": arch, "seniority": sen, "influence": infl, "lines": lines[:MAX_LINES]}


def _key(u: str) -> str:
    """One's address key (verifyPersonaSources): no scheme, www, #/? or trailing punctuation; lower case."""
    k = str(u or "").strip().lower()
    k = re.sub(r"^https?://(www\.)?", "", k)
    k = re.sub(r"[#?].*$", "", k)
    return re.sub(r"[/.:,;)\]]+$", "", k)


ASPECT_ALIASES = {"pain point": "pain", "pain points": "pain", "challenge": "pain", "challenges": "pain",
                  "goal": "priority", "goals": "priority", "communication": "style", "communication style": "style",
                  "style cue": "style", "style cues": "style", "tone": "style", "buying influence": "influence",
                  "buying role": "influence", "seniority": "role", "title": "role", "recent activity": "activity",
                  "recent": "activity", "talk": "activity", "post": "activity", "article": "activity",
                  "press": "activity"}


def _pick(allowed, v) -> str:
    k = re.sub(r"[\s/-]+", "_", v.strip().lower()) if isinstance(v, str) else ""
    return k if k in allowed else "unclear"


def check_persona(p, seen_urls, company: str = "") -> tuple:
    """A persona a SESSION wrote -> (One's shape or None, reasons). Like One's normalizePersona: plural / other
    aspect words accepted, unknown enums -> unclear, at most 14 lines of 300 chars; a source not among the pages
    Turtle opened (seen_urls) is dropped and the line becomes inferred; lines about private life (family, health,
    religion, politics, ethnicity, sexuality, home address, personal phone or email) are dropped."""
    why: list = []
    if not isinstance(p, dict):
        return None, ["not a persona object"]
    seen = {_key(u) for u in (seen_urls or []) if isinstance(u, str)}
    lines, keys = [], set()
    for x in p.get("lines") if isinstance(p.get("lines"), list) else []:
        if not isinstance(x, dict):
            continue
        a0 = x.get("aspect") if isinstance(x.get("aspect"), str) else (x.get("kind") if isinstance(x.get("kind"),
                                                                                                   str) else "")
        a0 = re.sub(r"\s+", " ", re.sub(r"[^a-z ]+", " ", a0.strip().lower())).strip()
        a1 = ASPECT_ALIASES.get(a0) or re.sub(r"(ies|s)$", lambda m: "y" if m[0] == "ies" else "", a0)
        aspect = ASPECT_ALIASES.get(a1, a1)
        if aspect not in ASPECTS:
            why.append(f"a line with an unknown aspect '{a0[:30]}' was dropped")
            continue
        text = " ".join(str(x.get("text") or "").split())[:300] if isinstance(x.get("text"), str) else ""
        if not text or (aspect, text.lower()) in keys:
            continue
        s = sensitive(re.sub(re.escape(company), " ", text, flags=re.I) if company.strip() else text)
        if s:                          # ("Family Dental Group" is the company's name, not their family: review #10)
            why.append(f"a {aspect} line was dropped: it is about {s} (professional information only)")
            continue
        keys.add((aspect, text.lower()))
        src = x.get("source").strip() if isinstance(x.get("source"), str) else ""
        ok_src = bool(re.fullmatch(r"https?://\S+", src)) and _key(src) in seen
        if src and not ok_src:
            why.append(f"a {aspect} line's source was not a page Turtle opened ({src[:80]}): kept as inferred")
        lines.append({"aspect": aspect, "text": text, **({"source": src[:500]} if ok_src else {}),
                      "inferred": (not ok_src) or x.get("inferred") is True})
        if len(lines) >= MAX_LINES:
            break
    out = {"archetype": _pick(ARCHETYPES, p.get("archetype")), "seniority": _pick(SENIORITY, p.get("seniority")),
           "influence": _pick(INFLUENCE, p.get("influence")), "lines": lines}
    if not lines and out["archetype"] == "unclear":
        return None, why + ["nothing valid was left"]
    return out, why


# ------------------------------------------------------------------ 6. for One: fields + what was opened
def person_fields(rep: dict) -> tuple:
    """A person report's facts in One's contact field names (never a guess in a fact's place: the likely email goes
    in email_likely). -> (fields, sources)"""
    pf = rep.get("person_facts") or {}
    f, src = {}, []
    for k in ("linkedin", "title", "location", "email", "email_likely", "phone"):
        x = pf.get(k)
        if isinstance(x, dict) and str(x.get("value") or "").strip():
            f[k] = str(x["value"])
            src.extend(x.get("sources") or [])
    prof = pf.get("profiles") or {}
    by = prof.get("by_site") if isinstance(prof.get("by_site"), dict) else {}
    urls = [v.get("url") for v in by.values() if isinstance(v, dict) and v.get("url")]
    if urls:
        f["social"] = ", ".join(urls)
        src.extend(prof.get("sources") or [])
    cw = pf.get("company_website")
    if isinstance(cw, dict) and cw.get("value"):
        f["company_website"], f["company_domain"] = cw["value"], _domain(cw["value"])
        src.extend(cw.get("sources") or [])
    return f, list(dict.fromkeys(s for s in src if isinstance(s, str) and s.startswith("http")))


def valid_person_report(v, record: dict | None = None) -> dict | None:
    """A person report read back from a session's job folder (the session could have written anything there): only
    its well-formed parts, about the job's own person and company, every value re-checked (place, free mail,
    private-life words), 'opened' limited to the pages its own trail and facts name, the persona re-checked against
    them; or None. (The session can still write such a file by hand: what it names as opened is then its claim.)"""
    if not isinstance(v, dict) or not isinstance(v.get("person_facts"), dict):
        return None
    if isinstance(record, dict) and record:
        nm = str(record.get("name") or record.get("full_name") or
                 f"{record.get('first_name', '')} {record.get('last_name', '')}").strip()
        co = str(record.get("company") or record.get("company_name") or record.get("employer") or "").strip()
        if (nm and R.name_tokens(str(v.get("person") or "")) != R.name_tokens(nm)) or \
                (co and R.company_tokens(str(v.get("company") or "")) != R.company_tokens(co)):
            return None               # another person's or company's report (review 025 #3)
    http = lambda u: isinstance(u, str) and re.match(r"https?://\S+$", u) is not None  # noqa: E731

    def item(x):
        if not isinstance(x, dict) or not isinstance(x.get("value"), (str, int, float)):
            return None
        return {"value": " ".join(str(x["value"]).split())[:300],
                "sources": [u[:2000] for u in (x.get("sources") if isinstance(x.get("sources"), list) else [])
                            if http(u)][:5],
                "how": str(x.get("how") or "")[:80],
                "confidence": x.get("confidence") if x.get("confidence") in ("published", "confirmed", "likely")
                else "likely"}
    pf = {}
    for k, x in v["person_facts"].items():
        if k in ("linkedin", "title", "location", "email", "email_likely", "phone", "company_website"):
            i = item(x)
            if not i or sensitive(i["value"] + " " + i["how"]) or k in ("email", "email_likely") and (
                    _free_mail(i["value"]) or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,24}", i["value"], re.I)):
                continue
            if k == "location":
                i["value"] = _place(i["value"]) or ""
            if k == "linkedin" and not _is_linkedin(i["value"]):
                continue
            if i["value"]:
                pf[k] = i
        elif k == "profiles" and isinstance(x, dict) and isinstance(x.get("by_site"), dict):
            by = {str(s)[:20]: {"url": y["url"][:500], "sources": [u for u in (y.get("sources") or []) if http(u)][:3],
                                "how": str(y.get("how") or "")[:80]}
                  for s, y in list(x["by_site"].items())[:8] if isinstance(y, dict) and http(y.get("url"))}
            if by:
                pf[k] = {"value": "", "sources": [u for u in (x.get("sources") or []) if http(u)][:8],
                         "how": "their own profiles on other sites", "confidence": "published", "by_site": by}
    trail = []
    for t in (v.get("trail") if isinstance(v.get("trail"), list) else [])[:40]:
        if not isinstance(t, dict):
            continue
        e = {"gave": [str(g)[:80] for g in (t.get("gave") if isinstance(t.get("gave"), list) else [])][:12]}
        if isinstance(t.get("search"), str):
            e["search"] = t["search"][:200]
        if http(t.get("url")):
            e["url"] = t["url"][:500]
        if t.get("error"):
            e["error"] = str(t["error"])[:160]
        if "search" in e or "url" in e:
            trail.append(e)
    named = {t.get("url") for t in trail if t.get("url") and not t.get("error")}
    for x in pf.values():
        named |= set(x.get("sources") or [])
    opened = [u[:2000] for u in (v.get("opened") if isinstance(v.get("opened"), list) else []) if http(u)
              and u in named][:60]
    rep = {"version": 1, "kind": "person", "person": str(v.get("person") or "")[:120] or None,
           "company": str(v.get("company") or "")[:200] or None, "person_facts": pf, "trail": trail,
           "opened": opened, "confirmed": v.get("confirmed") is True, "by_session": True,
           "missing": [str(m)[:60] for m in (v.get("missing") if isinstance(v.get("missing"), list) else [])][:10]}
    if isinstance(v.get("persona"), dict):
        rep["persona"], _why = check_persona(v["persona"], set(opened), str(rep.get("company") or ""))
    return rep


def is_person_report(rep) -> bool:
    return isinstance(rep, dict) and (rep.get("kind") == "person" or "opened" in rep)


def seen_urls(rep: dict) -> set:
    """The pages Turtle opened for this report (and the whole addresses in its trail)."""
    out = {u for u in rep.get("opened") or [] if isinstance(u, str)}
    out |= {t.get("url") for t in rep.get("trail") or [] if isinstance(t, dict) and isinstance(t.get("url"), str)
            and t["url"].startswith("http") and not t.get("error")}
    return out


def summary(rep: dict) -> dict:
    pf = rep.get("person_facts") or {}
    per = rep.get("persona") or {}
    return {"ok": True, "found": sorted(k for k in pf if k != "linkedin_candidates"),
            "missing": rep.get("missing") or [],
            "persona": {"archetype": per.get("archetype"), "role": (pf.get("title") or {}).get("value")} if per
            else None, "trail": trail_text(rep).splitlines()}


def trail_text(rep: dict) -> str:
    """Every search and page in plain words, with whole addresses (One counts a source as read only when its page is
    in the job's sources or named whole here)."""
    out = []
    for t in rep.get("trail") or []:
        what = ", ".join(t.get("gave") or []) or "nothing new"
        if t.get("search"):
            head = f"search \"{t['search']}\"" + (f" ({t['url']})" if t.get("url") else "")
        else:
            head = str(t.get("url") or "")
        out.append(f"{head}: " + (f"not read ({t['error']})" if t.get("error") else what))
    return "\n".join(out[:30])
