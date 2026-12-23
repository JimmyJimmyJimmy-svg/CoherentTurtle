import XCTest
@testable import TurtleCore

/// 0.1.8-test.1: the frontier-model screens read `organism router ... --json` as it is (JSON below printed by
/// core/router/router.py on the box, ROUTER_FAKE_KEYCHAIN test mode, loopback provider; folder renamed), run the right
/// verbs, and never put the API key in the arguments.
final class RouterTests: XCTestCase {
    static let statusEmpty = #"""
    {
     "providers": [
      {"id": "openrouter", "name": "OpenRouter", "connected": false, "since": null},
      {"id": "openai", "name": "OpenAI (API key)", "connected": false, "since": null},
      {"id": "anthropic", "name": "Anthropic (API key)", "connected": false, "since": null},
      {"id": "google", "name": "Google AI Studio (API key)", "connected": false, "since": null}
     ],
     "not_offered": {
      "claude subscription": "Anthropic does not allow other apps to use Claude plan sign-ins",
      "gemini subscription": "Google does not allow other apps to use Gemini app sign-ins"
     },
     "caps": {},
     "spent": {"week_usd": 0.0, "job_usd": 0.0, "damaged": false},
     "prices": {},
     "standing": {},
     "waiting": 0
    }
    """#

    static let statusFull = #"""
    {
     "providers": [
      {"id": "openrouter", "name": "OpenRouter", "connected": true, "since": "2026-12-22T00:02:33Z"},
      {"id": "openai", "name": "OpenAI (API key)", "connected": false, "since": null}
     ],
     "not_offered": {"claude subscription": "Anthropic does not allow other apps to use Claude plan sign-ins"},
     "caps": {"job_usd": 0.4, "week_usd": 2.4},
     "spent": {"week_usd": 0.0312, "job_usd": 0.0, "damaged": false},
     "prices": {"openrouter/anthropic/claude-sonnet-4.5": {"in": 2.75, "out": 13.75, "long": [], "source": "api",
                                                            "checked_at": "2026-12-23T09:12:00Z"},
                "openai/gpt-5-mini": {"in": 0.35, "out": 2.75}},
     "price_sources": {"openrouter": {"source": "api", "checked_at": "2026-12-23T09:12:00Z", "models": 488,
                                      "priced": 479, "error": null, "error_at": null},
                       "openai": {"source": "list", "checked_at": "2026-12-23T09:12:03Z", "models": 40, "priced": 12,
                                  "error": "could not reach OpenAI (API key): check the internet connection",
                                  "as_of": "2026-12-23", "page": "https://developers.openai.com/api/docs/pricing"}},
     "standing": {
      "/Users/you/Projects/snake|openrouter": {
       "ask_sha": "484e245bf187b27c4cb8ed48", "list_id": "34fef7905fe4cdad", "model": "anthropic/claude-sonnet-4.5",
       "owns": ["src/test_a.py"], "files": ["src/a.py"], "at": "2026-12-22T00:02:39Z"
      }
     },
     "waiting": 1
    }
    """#

    static let askHead = #"""
     "job": "part-ui-1", "provider": "openrouter", "provider_name": "OpenRouter", "model": "anthropic/claude-sonnet-4.5",
     "files": [{"path": "src/a.py", "bytes": 9, "sha256": "cc42155088fca5730758db72b2a5bca33112a941dfaa2d43098ec422ce4ea213"}],
     "left_out": [{"path": ".env", "why": "key, password or settings file: never sent"}],
     "root": "/Users/you/Projects/snake", "list_id": "34fef7905fe4cdad", "brief": "Write the tests.\n",
     "brief_sha": "f2acc8078896c3ec", "owns": ["src/test_a.py"],
     "estimate": {"tokens_in_max": 3050, "tokens_out_max": 16384, "usd_max": 0.2337},
     "caps": {"job_usd": 0.4, "week_usd": 2.4}, "spent": {"week_usd": 0.0, "job_usd": 0.0, "damaged": false},
     "add_ignored": [], "made": "2026-12-22T00:02:34Z", "ask_sha": "484e245bf187b27c4cb8ed48",
    """#

    static func live(blocked: String = "null", estimate: String = #"{"tokens_in_max": 3050, "tokens_out_max": 16384, "usd_max": 0.2337}"#,
                     spentWeek: Double = 0.0, spentJob: Double = 0.0, connected: Bool = true) -> String {
        #"""
        "live": {"caps": {"job_usd": 0.4, "week_usd": 2.4},
                 "spent": {"week_usd": \#(spentWeek), "job_usd": \#(spentJob), "damaged": false},
                 "connected": \#(connected), "blocked": \#(blocked), "estimate": \#(estimate)}
        """#
    }

    static func ask(_ tail: String) -> RouterAsk? {
        try? RouterAsk.decode(Data(("{" + askHead + tail + "}").utf8))
    }

    static let waiting = ask(#""agreed": null, "# + live())
    static let standing = ask(#""agreed": "standing", "# + live())
    static let noPrice = ask(#""agreed": null, "#
        + live(blocked: #""OpenRouter gives no price for anthropic/claude-sonnet-4.5, so the most it could cost can't be worked out; it is not sent""#,
               estimate: "null"))
    static let done = ask(#""agreed": "2026-12-22T00:02:48Z", "sent": "2026-12-22T00:02:48Z", "result": {"files": ["src/test_a.py"], "dropped": ["HANDOFF.md"], "#
        + #""usd": 0.0312, "#
        + #""staged": "/Users/you/Turtle/.organism/router/staged/part-ui-1", "at": "2026-12-22T00:02:48Z"}, "#
        + live(spentWeek: 0.0312, spentJob: 0.0312))
    static let failed = ask(#""agreed": "2026-12-22T00:02:48Z", "sent": "2026-12-22T00:02:48Z", "result": {"error": "could not reach OpenRouter: timed out", "at": "2026-12-22T00:12:48Z"}, "#
        + live())

    // MARK: decoding

    func testStatusEmptyAndFull() throws {
        let e = try RouterStatus.decode(Data(Self.statusEmpty.utf8))
        XCTAssertEqual(e.providers.map(\.id), ["openrouter", "openai", "anthropic", "google"])
        XCTAssertFalse(e.providers[0].connected)
        XCTAssertNil(e.providers[0].since)
        XCTAssertNil(e.caps.jobUsd)
        XCTAssertFalse(e.caps.complete)
        XCTAssertEqual(e.waiting, 0)
        XCTAssertNil(Router.spentLine(e))
        XCTAssertEqual(Router.notOfferedRows(e).map(\.name), ["Claude subscription", "Gemini subscription"])

        let f = try RouterStatus.decode(Data(Self.statusFull.utf8))
        XCTAssertTrue(f.providers[0].connected)
        XCTAssertEqual(f.providers[0].since, "2026-12-22T00:02:33Z")
        XCTAssertEqual(f.caps, RouterCaps(jobUsd: 0.4, weekUsd: 2.4))
        XCTAssertTrue(f.caps.complete)
        XCTAssertEqual(f.waiting, 1)
        XCTAssertEqual(Router.spentLine(f), "Spent this week: $0.03 of $2.40")
        XCTAssertEqual(f.providerName("openrouter"), "OpenRouter")
        XCTAssertEqual(f.providerName("nope"), "nope")

        let prices = Router.priceRows(f)
        XCTAssertEqual(prices.map(\.provider), ["openai", "openrouter"])
        XCTAssertEqual(prices[1].model, "anthropic/claude-sonnet-4.5")
        XCTAssertEqual(prices[1].price.inPerM, 2.75)
        XCTAssertEqual(Router.priceLine(prices[1].price), "Input $2.75 · output $13.75, per million")
        XCTAssertEqual(Router.perMillion(0.075), "$0.075")

        let st = Router.standingRows(f)
        XCTAssertEqual(st.count, 1)
        XCTAssertEqual(st[0].root, "/Users/you/Projects/snake")
        XCTAssertEqual(st[0].provider, "openrouter")
        XCTAssertEqual(st[0].entry.files, ["src/a.py"])
        XCTAssertEqual(Router.standingLine(st[0], providerName: "OpenRouter"),
                       "OpenRouter · anthropic/claude-sonnet-4.5 · 1 file")
    }

    func testAskWaiting() throws {
        let a = try XCTUnwrap(Self.waiting)
        XCTAssertEqual(a.job, "part-ui-1")
        XCTAssertEqual(a.providerName, "OpenRouter")
        XCTAssertEqual(a.files.map(\.path), ["src/a.py"])
        XCTAssertEqual(a.files[0].bytes, 9)
        XCTAssertEqual(a.leftOut.first?.why, "key, password or settings file: never sent")
        XCTAssertEqual(a.brief, "Write the tests.\n")
        XCTAssertEqual(a.owns, ["src/test_a.py"])
        XCTAssertEqual(a.askSha, "484e245bf187b27c4cb8ed48")
        XCTAssertNil(a.agreed)
        XCTAssertNil(a.sent)
        XCTAssertNil(a.result)
        XCTAssertFalse(a.byRememberedList)
        let live = try XCTUnwrap(a.live)
        XCTAssertEqual(live.estimate?.usdMax, 0.2337)
        XCTAssertNil(live.blocked)
        XCTAssertTrue(Router.canSend(a))
        XCTAssertNil(Router.blockedLine(a))
        XCTAssertEqual(Router.mostLine(live), "Most this can cost: $0.24")
        XCTAssertEqual(Router.leftLine(live), "Left this job: $0.40 · this week: $2.40")
        XCTAssertEqual(Router.filesLine(a), "1 file, 9 bytes in all")
    }

    func testAskStandingAndNoPrice() throws {
        let s = try XCTUnwrap(Self.standing)
        XCTAssertEqual(s.agreed, "standing")
        XCTAssertTrue(s.byRememberedList)
        XCTAssertTrue(Router.canSend(s))

        let n = try XCTUnwrap(Self.noPrice)
        XCTAssertNil(n.live?.estimate)
        XCTAssertFalse(Router.canSend(n))
        XCTAssertEqual(Router.blockedLine(n), "OpenRouter gives no price for anthropic/claude-sonnet-4.5, so the most it "
                       + "could cost can't be worked out; it is not sent")
        XCTAssertEqual(Router.mostLine(n.live!), "Most this can cost: not known (no price is known for this model)")
        XCTAssertNil(n.live?.price)
    }

    func testAskSentWithResultOrError() throws {
        let d = try XCTUnwrap(Self.done)
        XCTAssertNotNil(d.sent)
        XCTAssertFalse(Router.canSend(d))          // live.blocked is null after a send: sent still disables Send
        XCTAssertNil(Router.blockedLine(d))
        let r = try XCTUnwrap(d.result)
        XCTAssertEqual(r.files, ["src/test_a.py"])
        XCTAssertEqual(r.dropped, ["HANDOFF.md"])
        XCTAssertEqual(r.usd, 0.0312)
        XCTAssertNil(r.error)
        XCTAssertEqual(Router.resultLine(r), "1 file came back; Turtle checks them before they join the project.")
        XCTAssertEqual(Router.droppedLine(r), "1 file it was not allowed to write was left out.")
        XCTAssertEqual(Router.historyOutcome(d), "$0.03")

        let f = try XCTUnwrap(Self.failed)
        XCTAssertEqual(f.result?.error, "could not reach OpenRouter: timed out")
        XCTAssertEqual(Router.resultLine(f.result!), "The send did not work: Could not reach OpenRouter: timed out")
        XCTAssertNil(Router.droppedLine(f.result!))
        XCTAssertEqual(Router.historyOutcome(f), "Could not reach OpenRouter: timed out")
    }

    func testBlockedByCapOrConnection() throws {
        let a = try XCTUnwrap(Self.ask(#""agreed": null, "#
            + Self.live(blocked: #""this would pass the weekly cap""#, spentWeek: 2.25)))
        XCTAssertFalse(Router.canSend(a))
        XCTAssertEqual(Router.blockedLine(a), "This would pass the weekly cap")
        XCTAssertEqual(Router.leftThisWeek(a.live!)!, 0.15, accuracy: 1e-9)
        let c = try XCTUnwrap(Self.ask(#""agreed": null, "#
            + Self.live(blocked: #""OpenRouter is not connected""#, connected: false)))
        XCTAssertFalse(Router.canSend(c))
        XCTAssertFalse(c.live!.connected)
    }

    func testAskListSkipsAnUnreadableAsk() throws {
        let one = "{" + Self.askHead + #""agreed": null, "# + Self.live() + "}"
        let json = #"{"asks": [\#(one), {"nonsense": true}, null, \#(one)]}"#
        let l = try JSONDecoder().decode(RouterAskList.self, from: Data(json.utf8))
        XCTAssertEqual(l.asks.count, 2)
        XCTAssertEqual(Router.waitingAsks(l.asks).count, 2)
        XCTAssertEqual(Router.sentAsks(l.asks).count, 0)
    }

    /// Fail closed (check 018 #11): an ask whose files, left-out list or brief don't decode, or that the toolkit
    /// marks unreadable, is shown as not sendable instead of as "no files".
    func testAskThatDoesNotDecodeInFullIsNeverSendable() throws {
        let ok = try XCTUnwrap(Self.waiting)
        XCTAssertFalse(ok.unreadable)
        let flagged = try XCTUnwrap(Self.ask(#""agreed": null, "unreadable": true, "# + Self.live()))
        XCTAssertTrue(flagged.unreadable)
        XCTAssertFalse(Router.canSend(flagged))
        XCTAssertEqual(Router.blockedLine(flagged), "Turtle can't read this ask in full, so it can't be sent. Cancel it.")
        let head = Self.askHead.replacingOccurrences(of: #""files": ["#, with: #""files": 7, "was": ["#)
        if head != Self.askHead {
            let bad = try XCTUnwrap(try? RouterAsk.decode(Data(("{" + head + #""agreed": null, "# + Self.live() + "}").utf8)))
            XCTAssertTrue(bad.unreadable)
            XCTAssertFalse(Router.canSend(bad))
        }
    }

    // MARK: commands

    func testCommands() {
        XCTAssertEqual(RouterCommands.status, ["router", "status", "--json"])
        XCTAssertEqual(RouterCommands.asks, ["router", "asks", "--json"])
        XCTAssertEqual(RouterCommands.connect("openrouter"), ["router", "connect", "openrouter", "--json"])
        XCTAssertEqual(RouterCommands.revoke("openai"), ["router", "revoke", "openai", "--json"])
        XCTAssertEqual(RouterCommands.cap(job: 0.4, week: 7), ["router", "cap", "--job", "0.4", "--week", "7", "--json"])
        XCTAssertEqual(RouterCommands.cap(job: nil, week: 9), ["router", "cap", "--week", "9", "--json"])
        XCTAssertEqual(RouterCommands.pricesRefresh(), ["router", "prices", "refresh", "--keys-stdin", "--json"])
        XCTAssertEqual(RouterCommands.pricesRefresh(provider: "openai"),
                       ["router", "prices", "refresh", "openai", "--keys-stdin", "--json"])
        XCTAssertEqual(RouterCommands.pricesRefresh(ifOlder: true),
                       ["router", "prices", "refresh", "--if-older", "--keys-stdin", "--json"])
        XCTAssertEqual(RouterCommands.number(0.000001), "0.000001")
        XCTAssertEqual(RouterCommands.number(0.075), "0.075")
        XCTAssertEqual(RouterCommands.forget(root: "/Users/you/Projects/snake", provider: "openrouter"),
                       ["router", "forget", "/Users/you/Projects/snake", "openrouter", "--json"])
        XCTAssertEqual(RouterCommands.agree("part-ui-1", askSha: "484e245bf187b27c4cb8ed48"),
                       ["router", "agree", "part-ui-1", "--ask-sha", "484e245bf187b27c4cb8ed48", "--json"])
        XCTAssertEqual(RouterCommands.agree("part-ui-1", askSha: "abc", remember: true),
                       ["router", "agree", "part-ui-1", "--ask-sha", "abc", "--remember", "--json"])
        XCTAssertEqual(RouterCommands.send("part-ui-1"), ["router", "send", "part-ui-1", "--keys-stdin", "--json"])
        XCTAssertEqual(RouterCommands.legacyKeys, ["router", "keys", "legacy", "--json"])
        XCTAssertEqual(RouterCommands.forgetLegacyKeys, ["router", "keys", "legacy", "--forget", "--json"])
        XCTAssertEqual(RouterCommands.cancel("part-ui-1"), ["router", "cancel", "part-ui-1", "--json"])
        XCTAssertGreaterThan(RouterCommands.sendTimeout, 600)
    }

    func testConnectNeverPutsTheKeyInArguments() {
        let key = ["sk", "or", "v1", String(repeating: "x", count: 40)].joined(separator: "-")   // built here (secret scan)
        for p in ["openrouter", "openai", "anthropic", "google"] {
            let args = RouterCommands.connect(p)
            XCTAssertFalse(args.contains(where: { $0.contains(key) || $0.contains("sk-") }))
        }
        let input = Router.keyInput("  " + key + "\n")
        XCTAssertEqual(String(decoding: input, as: UTF8.self), key + "\n")      // one line on stdin
        XCTAssertLessThanOrEqual(input.count, Toolkit.inputMax)
    }

    /// The runner passes stdin (the key's only way in) and still gives an empty stdin when none is given.
    func testRunnerPassesStdin() {
        let cat = URL(fileURLWithPath: "/bin/cat"), here = URL(fileURLWithPath: NSTemporaryDirectory())
        let r = Toolkit.execBlocking(cat, [], env: [:], cwd: here, timeout: 10, input: Router.keyInput("abc-123"))
        XCTAssertEqual(r.code, 0)
        XCTAssertEqual(r.out, "abc-123\n")
        let none = Toolkit.execBlocking(cat, [], env: [:], cwd: here, timeout: 10)
        XCTAssertEqual(none.code, 0)
        XCTAssertEqual(none.out, "")
        let big = Toolkit.execBlocking(cat, [], env: [:], cwd: here, timeout: 10,
                                       input: Data(repeating: 65, count: Toolkit.inputMax + 1))
        XCTAssertEqual(big.code, 2)
        XCTAssertEqual(big.out, "")
    }

    // MARK: helpers

    func testErrorSentenceFromStderrJSON() {
        let r = CommandResult(code: 1, out: "",
                              err: #"{"error": "the ask changed after it was shown to you: look at it again"}"# + "\n",
                              timedOut: false)
        XCTAssertEqual(Router.errorSentence(r), "The ask changed after it was shown to you: look at it again")
        let (v, e) = Router.reply(r, as: RouterAsk.self)
        XCTAssertNil(v)
        XCTAssertEqual(e, "The ask changed after it was shown to you: look at it again")
        let k = CommandResult(code: 1, out: "", err: #"{"error": "that does not look like an API key"}"#, timedOut: false)
        XCTAssertEqual(Router.errorSentence(k), "That does not look like an API key")
        let plainText = CommandResult(code: 2, out: "", err: "usage: organism router\nrouter: bad thing\n", timedOut: false)
        XCTAssertEqual(Router.errorSentence(plainText), "Bad thing")
        let slow = CommandResult(code: 15, out: "", err: "", timedOut: true)
        XCTAssertEqual(Router.errorSentence(slow), "Turtle took too long to answer. Try again in a moment.")
        let ok = CommandResult(code: 0, out: #"{"connected": "openrouter"}"#, err: "", timedOut: false)
        XCTAssertEqual(Router.reply(ok, as: RouterConnected.self).0?.connected, "openrouter")
    }

    func testMoney() {
        XCTAssertEqual(Router.money(0.4), "$0.40")
        XCTAssertEqual(Router.money(7), "$7.00")
        XCTAssertEqual(Router.money(0.0312), "$0.03")
        XCTAssertEqual(Router.money(0.001), "under 1 cent")
        XCTAssertEqual(Router.money(0), "$0.00")
        XCTAssertEqual(Router.money(-0.0), "$0.00")
        XCTAssertEqual(Router.moneyUp(0.2337), "$0.24")
        XCTAssertEqual(Router.moneyUp(0.07), "$0.07")              // 0.07 * 100 is 7.000000000000001
        XCTAssertEqual(Router.moneyUp(0.35), "$0.35")
        XCTAssertEqual(Router.moneyUp(0.0201), "$0.03")
        XCTAssertEqual(Router.moneyUp(0), "$0.00")
    }

    func testParseUSD() {
        XCTAssertEqual(Router.parseUSD("0.4"), 0.4)
        XCTAssertEqual(Router.parseUSD(" $7 "), 7)
        XCTAssertEqual(Router.parseUSD("0,75"), 0.75)
        XCTAssertEqual(Router.parseUSD("9 USD"), 9)
        XCTAssertEqual(Router.parseUSD("0"), 0)
        for bad in ["", "abc", "-1", "1.2.3", "1,000.50", "nan", "inf", "1e3", "$"] {
            XCTAssertNil(Router.parseUSD(bad), bad)
        }
    }

    func testLeftNeverBelowZeroAndMissingCaps() throws {
        let over = try XCTUnwrap(Self.ask(#""agreed": null, "# + Self.live(spentWeek: 5, spentJob: 1)))
        XCTAssertEqual(Router.leftThisJob(over.live!), 0)
        XCTAssertEqual(Router.leftThisWeek(over.live!), 0)
        let noCaps = try XCTUnwrap(Self.ask(#""agreed": null, "live": {"caps": {}, "spent": {"week_usd": 0.0, "job_usd": 0.0, "damaged": false}, "connected": true, "blocked": "set a spend cap per job and per week first", "estimate": null}"#))
        XCTAssertNil(Router.leftThisJob(noCaps.live!))
        XCTAssertEqual(Router.leftLine(noCaps.live!), "Left this job: no cap set · this week: no cap set")
        XCTAssertFalse(Router.canSend(noCaps))
        XCTAssertEqual(Router.blockedLine(noCaps), "Set a spend cap per job and per week first")
    }

    func testPricesAreReadOnlyWithTheirSource() throws {
        let utc = TimeZone(identifier: "UTC")!
        let f = try RouterStatus.decode(Data(Self.statusFull.utf8))
        let or = try XCTUnwrap(f.prices["openrouter/anthropic/claude-sonnet-4.5"])
        XCTAssertEqual(Router.priceSourceLine(or, providerName: "OpenRouter", timeZone: utc),
                       "Price from OpenRouter, checked 23 Dec 2026, 09:12")
        let typed = try XCTUnwrap(f.prices.first(where: { $0.key.hasPrefix("openai/") })?.value)   // no source
        XCTAssertNil(Router.priceSourceLine(typed, providerName: "OpenAI"))
        let src = Router.priceSourceRows(f)
        XCTAssertEqual(src.map(\.provider), ["openai", "openrouter"])
        XCTAssertEqual(Router.sourceLine(src[1].source, providerName: "OpenRouter", timeZone: utc),
                       "Prices from OpenRouter, checked 23 Dec 2026, 09:12 (479 of 488 models)")
        XCTAssertEqual(Router.sourceLine(src[0].source, providerName: "OpenAI", timeZone: utc),
                       "Listed prices as of 23 Dec 2026 (12 of the 40 models this key can use)")
        XCTAssertEqual(src[0].source.error, "could not reach OpenAI (API key): check the internet connection")
        let empty = try RouterStatus.decode(Data(Self.statusEmpty.utf8))
        XCTAssertTrue(empty.priceSources.isEmpty)

        let listed = try JSONDecoder().decode(RouterPrice.self, from: Data(#"""
        {"in": 0.75, "out": 3.75, "long": [], "source": "list", "as_of": "2026-12-23",
         "next_change": {"from": "2027-01-01", "in": 1.5, "out": 7.5}}
        """#.utf8))
        XCTAssertEqual(Router.priceSourceLine(listed, providerName: "Google"), "Listed price as of 23 Dec 2026")
        XCTAssertEqual(Router.nextChangeLine(listed), "From 1 Jan 2027: input $1.50 · output $7.50, per million")
        let long = try JSONDecoder().decode(RouterPrice.self, from: Data(#"""
        {"in": 2.5, "out": 15, "long": [{"over": 271999, "in": 5, "out": 22.5}], "per_request": 0.04, "source": "api"}
        """#.utf8))
        XCTAssertEqual(Router.priceLine(long), "Input $2.50 · output $15.00, per million; prompts over 272K tokens: "
                       + "input $5.00 · output $22.50; plus $0.04 per request")
        XCTAssertNil(Router.nextChangeLine(long))
        XCTAssertEqual(Router.priceSourceLine(long, providerName: "OpenRouter"), "Price from OpenRouter")
        XCTAssertEqual(Router.tokens(100000), "100K")
        XCTAssertEqual(Router.tokens(1_000_000), "1M")
        XCTAssertEqual(Router.tokens(1500), "1500")

        let priced = try XCTUnwrap(Self.ask(#""agreed": null, "live": {"caps": {"job_usd": 0.4, "week_usd": 2.4}, "#
            + #""spent": {"week_usd": 0, "job_usd": 0, "damaged": false}, "connected": true, "blocked": null, "#
            + #""estimate": {"tokens_in_max": 3050, "tokens_out_max": 16384, "usd_max": 0.2337}, "#
            + #""price": {"in": 2.75, "out": 13.75, "long": [], "source": "api", "checked_at": "2026-12-23T09:12:00Z"}}"#))
        XCTAssertEqual(priced.live?.price?.inPerM, 2.75)
        XCTAssertTrue(Router.canSend(priced))
    }

    func testWords() {
        XCTAssertEqual(Router.waitingLine(1), "1 send waiting for your yes")
        XCTAssertEqual(Router.waitingLine(3), "3 sends waiting for your yes")
        XCTAssertEqual(Router.size(1), "1 byte")
        XCTAssertEqual(Router.size(2310), "2.3 KB")
        XCTAssertEqual(Router.plain("no price set for x: set it first (organism router price ...)"),
                       "No price set for x: set it first")
        XCTAssertEqual(Router.plain("router: that is all"), "That is all")
    }
}

/// 0.1.8-test.6: the keys reach a command only on stdin, as one JSON line, and only the providers asked for.
final class KeyStoreInputTests: XCTestCase {
    func testInputLineHoldsOnlyAskedProvidersWithAKey() throws {
        let held = ["openai": "sk-abc123", "openrouter": "sk-or-xyz"]
        let d = KeyStore.input(["openai", "google"], lookup: { held[$0] })
        XCTAssertEqual(d.last, 0x0A)
        let o = try JSONSerialization.jsonObject(with: d.dropLast()) as? [String: [String: String]]
        XCTAssertEqual(o?["keys"], ["openai": "sk-abc123"])
        XCTAssertEqual(String(decoding: KeyStore.input([], lookup: { held[$0] }), as: UTF8.self), "{\"keys\":{}}\n")
    }

    func testLegacyRepliesDecode() throws {
        let k = try JSONDecoder().decode(RouterLegacyKeys.self, from: Data(#"{"keys": {"openai": "sk-1"}}"#.utf8))
        XCTAssertEqual(k.keys, ["openai": "sk-1"])
        let f = try JSONDecoder().decode(RouterLegacyForgotten.self, from: Data(#"{"forgotten": ["openai"]}"#.utf8))
        XCTAssertEqual(f.forgotten, ["openai"])
    }
}
