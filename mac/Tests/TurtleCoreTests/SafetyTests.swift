import XCTest
@testable import TurtleCore

/// 0.2 M4: Turtle's safety checks in the app (Safety.swift; contract core/turtle/immune.py app_state()).
final class SafetyTests: XCTestCase {
    static let sample = """
    {"v": 1, "safety": {"v": 1,
      "checks": {"last_at": "2026-12-24T10:00:00Z", "late": false, "took_s": 0.4, "period_s": 300},
      "alerts": [
        {"id": "a3", "at": "2026-12-24T09:58:00Z", "sensor": "browser", "severity": "critical",
         "text": "A page gave orders to an AI.", "action": {"kind": "stop_browser"}, "can_put_back": false},
        {"id": "a2", "at": "2026-12-24T09:50:00Z", "sensor": "dna", "severity": "elevated",
         "text": "Files changed while no task was running.", "action": {"kind": "put_back"}, "can_put_back": true},
        {"id": "a1", "at": "2026-12-24T09:00:00Z", "sensor": "unasked", "severity": "elevated",
         "text": "Your turtle ran 14 tasks nobody asked for.", "action": {"kind": "pause_member", "member": "coder"},
         "can_put_back": false}],
      "changes": [
        {"at": "2026-12-24T09:49:00Z", "by": "not a task", "path": "CLAUDE.md", "how": "changed", "where": "root"},
        {"at": "2026-12-24T09:40:00Z", "by": "coder", "path": "members/coder/CLAUDE.md", "how": "added"},
        {"at": "2026-12-24T09:30:00Z", "by": "you", "path": "rules/rules.yaml", "how": "put back"}],
      "unasked_day": {"total": 14, "by_member": {"coder": 9, "writer": 5, "idle": 0}, "alert_at": 12}}}
    """

    func state(_ json: String) throws -> AppState { try AppState.decode(Data(json.utf8)) }

    // MARK: decoding

    func testDecodesTheContract() throws {
        let s = try XCTUnwrap(try state(Self.sample).safety)
        XCTAssertEqual(s.checks?.late, false)
        XCTAssertEqual(s.checks?.periodS, 300)
        XCTAssertEqual(s.alerts.map { $0.id }, ["a3", "a2", "a1"])
        XCTAssertEqual(s.alerts[1].canPutBack, true)
        XCTAssertEqual(s.alerts[2].action?.member, "coder")
        XCTAssertEqual(s.changes.count, 3)
        XCTAssertEqual(s.changes[0].where_, "root")
        XCTAssertEqual(s.unaskedDay?.byMember?["coder"], 9)
        XCTAssertTrue(s.hasCritical)
    }

    func testNullAndMissingSafety() throws {
        XCTAssertNil(try state(#"{"v": 1, "safety": null}"#).safety)
        XCTAssertNil(try state(#"{"v": 1}"#).safety)
    }

    func testOddSafetyNeverBreaksAppState() throws {
        let s = try state(#"{"v": 1, "name": "Turtle", "safety": "broken"}"#)
        XCTAssertEqual(s.name, "Turtle")
        XCTAssertNil(s.safety?.checks)
        XCTAssertEqual(s.safety?.alerts, [])
        let t = try state(#"{"v": 1, "safety": {"checks": 3, "alerts": "x", "changes": [1, {"path": "a"}]}}"#)
        XCTAssertNil(t.safety?.checks)
        XCTAssertEqual(t.safety?.alerts, [])
        XCTAssertEqual(t.safety?.changes.map { $0.path }, ["a"])
    }

    func testMissingOptionalsAndAlertWithoutId() throws {
        let s = try XCTUnwrap(try state("""
        {"safety": {"checks": {"last_at": null, "late": true},
          "alerts": [{"text": "no id"}, {"id": "x1", "sensor": "kit"}, {"id": "x2", "action": {"kind": 5}}]}}
        """).safety)
        XCTAssertEqual(s.checks?.late, true)
        XCTAssertNil(s.checks?.lastAt)
        XCTAssertNil(s.checks?.tookS)
        XCTAssertEqual(s.alerts.map { $0.id }, ["x1", "x2"])
        XCTAssertNil(s.alerts[0].action)
        XCTAssertNil(s.alerts[1].action?.kind)
        XCTAssertEqual(s.changes, [])
        XCTAssertNil(s.unaskedDay)
        XCTAssertFalse(s.hasCritical)
    }

    // MARK: buttons

    func alert(_ sensor: String?, _ kind: String?, member: String? = nil, link: String? = nil,
               putBack: Bool? = false) -> Safety.Alert {
        Safety.Alert(id: "i", sensor: sensor, text: "t", action: kind.map { Safety.Action(kind: $0, member: member, link: link) },
                     canPutBack: putBack)
    }

    func testButtonsPerKindAndSensor() {
        XCTAssertEqual(SafetyRules.buttons(alert("dna", "put_back", putBack: true)), [.putBack, .thatWasMe, .dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert("dna", "put_back", putBack: false)), [.thatWasMe, .dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert("dna", "put_back", putBack: nil)), [.thatWasMe, .dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert("kit", "none")), [.thatWasMe, .dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert("unasked", "pause_member", member: "coder")),
                       [.pauseMember("coder"), .thatWasMe, .dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert("unasked", "pause_member")), [.thatWasMe, .dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert("received", "pause_link", link: "L1")), [.pauseLink("L1"), .dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert("received", "pause_link", link: "--all")), [.dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert("browser", "stop_browser")), [.stopBrowser, .dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert("network", "none")), [.dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert("grant", nil)), [.dismiss])
        // unknown kind or sensor: Dismiss only
        XCTAssertEqual(SafetyRules.buttons(alert("browser", "clear_taint")), [.dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert("weather", "stop_browser")), [.dismiss])
        XCTAssertEqual(SafetyRules.buttons(alert(nil, "put_back", putBack: true)), [.dismiss])
    }

    func testLabels() {
        XCTAssertEqual(SafetyRules.label(.putBack), "Put back the earlier version")
        XCTAssertEqual(SafetyRules.label(.pauseMember("coder")), "Pause coder")
        XCTAssertEqual(SafetyRules.label(.pauseMember("root"), turtle: "Shelly"), "Pause Shelly")
        XCTAssertEqual(SafetyRules.label(.pauseLink("L1")), "Pause this connection")
        XCTAssertEqual(SafetyRules.label(.stopBrowser), "Stop using your browser")
        XCTAssertEqual(SafetyRules.label(.thatWasMe), "That was me")
        XCTAssertEqual(SafetyRules.label(.dismiss), "Dismiss")
    }

    // MARK: commands

    func testArguments() {
        XCTAssertEqual(SafetyRules.ackArgs("a1", expected: true), ["turtle", "immune", "ack", "a1", "--as", "expected", "--json"])
        XCTAssertEqual(SafetyRules.ackArgs("a1", expected: false), ["turtle", "immune", "ack", "a1", "--as", "handled", "--json"])
        XCTAssertNil(SafetyRules.ackArgs("all", expected: true))      // "all" only through ackAllArgs
        XCTAssertNil(SafetyRules.ackArgs("--as", expected: false))
        XCTAssertNil(SafetyRules.ackArgs("  ", expected: false))
        XCTAssertEqual(SafetyRules.ackAllArgs, ["turtle", "immune", "ack", "all", "--as", "handled", "--json"])
        XCTAssertEqual(SafetyRules.ackShownArgs(["a1", "a2"]), ["turtle", "immune", "ack", "a1,a2", "--as", "handled", "--json"])
        XCTAssertNil(SafetyRules.ackShownArgs([]))
        XCTAssertNil(SafetyRules.ackShownArgs(["a1", "-x"]))
        XCTAssertEqual(SafetyRules.putBackArgs("a2"), ["turtle", "immune", "put-back", "a2", "--json"])
        XCTAssertNil(SafetyRules.putBackArgs("-x"))
        XCTAssertEqual(SafetyRules.checkArgs, ["turtle", "immune", "check", "--json"])
        XCTAssertEqual(SafetyRules.pauseMemberArgs("coder"), ["turtle", "hold", "coder"])
        XCTAssertEqual(SafetyRules.releaseMemberArgs("coder"), ["turtle", "release", "coder"])
        XCTAssertNil(SafetyRules.pauseMemberArgs(""))
        XCTAssertEqual(SafetyRules.pauseLinkArgs("L1"), ["turtle", "received", "pause-link", "L1", "--json"])
        XCTAssertNil(SafetyRules.pauseLinkArgs("a\nb"))
        XCTAssertEqual(SafetyRules.stopBrowserArgs, OwnBrowser.stopArgs)
    }

    func testReplies() throws {
        let a = try JSONDecoder().decode(SafetyReply.self, from: Data(#"{"acked": ["a1", "a2"]}"#.utf8))
        XCTAssertEqual(a.acked, ["a1", "a2"])
        let p = try JSONDecoder().decode(SafetyReply.self, from: Data(#"{"put_back": ["CLAUDE.md"]}"#.utf8))
        XCTAssertEqual(p.putBack, ["CLAUDE.md"])
        let q = try JSONDecoder().decode(SafetyReply.self, from: Data(
            #"{"put_back": [], "changed_again": ["AGENTS.md"], "not_kept": ["big.md"]}"#.utf8))
        XCTAssertEqual(SafetyRules.putBackDone(q.putBack ?? [], changedAgain: q.changedAgain ?? [], notKept: q.notKept ?? []),
                       "Left as they are (changed again since): AGENTS.md. No earlier version was kept of: big.md.")
        let t = try JSONDecoder().decode(Safety.self, from: Data(#"{"alerts": [], "changes": [], "open_total": 61}"#.utf8))
        XCTAssertEqual(t.totalOpen, 61)
        XCTAssertFalse(t.allShown)
        let c = try JSONDecoder().decode(SafetyReply.self, from: Data(#"{"ok": true, "took_s": 1.5, "dna": []}"#.utf8))
        XCTAssertEqual(c.ok, true)
        XCTAssertEqual(c.tookS, 1.5)
    }

    func testPutBackWords() {
        XCTAssertEqual(SafetyRules.putBackQuestion(files: 1),
                       "Put back the earlier version of 1 file? What changed is replaced; the change is kept so you can "
                       + "see it in Recent changes.")
        XCTAssertTrue(SafetyRules.putBackQuestion(files: 3).hasPrefix("Put back the earlier version of 3 files?"))
        XCTAssertTrue(SafetyRules.putBackQuestion().hasPrefix("Put back the earlier version of the changed files?"))
        XCTAssertEqual(SafetyRules.putBackDone(["a", "b"]), "Put back: a, b.")
        XCTAssertEqual(SafetyRules.putBackDone(["a", "b", "c", "d", "e"]), "Put back: a, b, c and 2 more.")
        XCTAssertTrue(SafetyRules.putBackDone([]).hasPrefix("Nothing was put back"))
    }

    // MARK: badge, panel line, health

    func testBadge() throws {
        XCTAssertNil(SafetyRules.badge(nil))
        XCTAssertNil(SafetyRules.badge(Safety()))
        let s = try XCTUnwrap(try state(Self.sample).safety)
        XCTAssertEqual(SafetyRules.badge(s)?.count, 3)
        XCTAssertEqual(SafetyRules.badge(s)?.critical, true)
        let calm = Safety(alerts: [Safety.Alert(id: "1", sensor: "kit", severity: "elevated", text: "t")])
        XCTAssertEqual(SafetyRules.badge(calm)?.critical, false)
        XCTAssertEqual(SafetyRules.tone("critical"), .critical)
        XCTAssertEqual(SafetyRules.tone("info"), .info)
        XCTAssertEqual(SafetyRules.tone(nil), .elevated)
    }

    func testPanelLine() {
        let one = Safety(alerts: [Safety.Alert(id: "1", sensor: "kit", text: "t")])
        let two = Safety(alerts: [Safety.Alert(id: "1", sensor: "kit", text: "t"), Safety.Alert(id: "2", sensor: "dna", text: "t")])
        XCTAssertNil(SafetyRules.panelLine(Safety(), health: .fine))
        XCTAssertNil(SafetyRules.panelLine(nil, health: .notYet))
        XCTAssertEqual(SafetyRules.panelLine(one, health: .fine), "1 safety alert")
        XCTAssertEqual(SafetyRules.panelLine(two, health: .fine), "2 safety alerts")
        XCTAssertEqual(SafetyRules.panelLine(Safety(), health: .late), "Safety checks stopped")
        XCTAssertEqual(SafetyRules.panelLine(two, health: .late), "Safety checks stopped · 2 safety alerts")
        XCTAssertEqual(SafetyRules.panelLine(nil, health: .unreadable), "Safety checks cannot be read")
    }

    func testGraceAndHealth() {
        let start = Date(timeIntervalSince1970: 1_000_000)
        let early = start.addingTimeInterval(14 * 60), later = start.addingTimeInterval(16 * 60)
        XCTAssertEqual(SafetyRules.health(nil, stateRead: true, appStarted: start, now: early), .notYet)
        XCTAssertEqual(SafetyRules.health(nil, stateRead: true, appStarted: start, now: later), .unreadable)
        XCTAssertEqual(SafetyRules.health(nil, stateRead: false, appStarted: start, now: later), .fine)
        XCTAssertEqual(SafetyRules.health(Safety(checks: nil), stateRead: true, appStarted: start, now: later), .unreadable)
        let late = Safety(checks: Safety.Checks(late: true))
        XCTAssertEqual(SafetyRules.health(late, stateRead: true, appStarted: start, now: early), .late)
        XCTAssertEqual(SafetyRules.health(Safety(), stateRead: true, appStarted: start, now: early), .fine)
    }

    func testStatusLine() {
        let now = Presenter.date("2026-12-24T10:03:00Z")!
        let s = Safety(checks: Safety.Checks(lastAt: "2026-12-24T10:00:00Z"))
        XCTAssertEqual(SafetyRules.statusLine(s, health: .fine, now: now), "Safety checks ran 3 min ago.")
        XCTAssertEqual(SafetyRules.statusLine(Safety(), health: .fine, now: now), "Safety checks have not run yet.")
        XCTAssertEqual(SafetyRules.statusLine(s, health: .late, now: now), "Turtle's safety checks stopped running.")
        XCTAssertEqual(SafetyRules.statusLine(nil, health: .unreadable, now: now), "Safety checks cannot be read.")
    }

    // MARK: the stopped-checks notice

    func testLateNoticeOnlyOnTurningLate() {
        var w = SafetyLateWatch()
        let t0 = Date(timeIntervalSince1970: 2_000_000)
        XCTAssertFalse(w.update(.late, now: t0))                 // first read only records (already late at start)
        XCTAssertFalse(w.update(.late, now: t0.addingTimeInterval(5)))
        XCTAssertFalse(w.update(.fine, now: t0.addingTimeInterval(10)))
        XCTAssertTrue(w.update(.late, now: t0.addingTimeInterval(15)))     // fine -> late: one notice
        XCTAssertFalse(w.update(.late, now: t0.addingTimeInterval(20)))    // still late: no repeat
        XCTAssertFalse(w.update(nil, now: t0.addingTimeInterval(25)))      // app-state not read: no change
        XCTAssertFalse(w.update(.fine, now: t0.addingTimeInterval(30)))
        XCTAssertFalse(w.update(.late, now: t0.addingTimeInterval(60)))    // again within the hour: not repeated
        XCTAssertFalse(w.update(.fine, now: t0.addingTimeInterval(4000)))
        XCTAssertTrue(w.update(.late, now: t0.addingTimeInterval(4000)))   // over an hour later: posted again
    }

    func testLateNoticeIgnoresGraceAndUnreadable() {
        var w = SafetyLateWatch()
        XCTAssertFalse(w.update(.notYet))
        XCTAssertNil(w.wasLate)
        XCTAssertFalse(w.update(.fine))
        XCTAssertFalse(w.update(.unreadable))
        XCTAssertEqual(w.wasLate, false)      // an unreadable read keeps the last known state
        XCTAssertTrue(w.update(.late))
    }

    // MARK: words

    func testByWordsAndChangeLines() throws {
        XCTAssertEqual(SafetyRules.byWords("coder"), "a task by coder")
        XCTAssertEqual(SafetyRules.byWords("root", turtle: "Shelly"), "a task by Shelly")
        XCTAssertEqual(SafetyRules.byWords("not a task"), "not a task")
        XCTAssertEqual(SafetyRules.byWords("you"), "you")
        XCTAssertNil(SafetyRules.byWords(nil))
        XCTAssertNil(SafetyRules.byWords(" "))
        let now = Presenter.date("2026-12-24T10:00:00Z")!
        let s = try XCTUnwrap(try state(Self.sample).safety)
        XCTAssertEqual(SafetyRules.changeLine(s.changes[1], now: now), "members/coder/CLAUDE.md · added · a task by coder · 20 min ago")
        XCTAssertEqual(SafetyRules.changeLine(Safety.Change(at: nil, by: nil, path: "x", how: nil)), "x")
    }

    func testUnaskedLine() throws {
        let s = try XCTUnwrap(try state(Self.sample).safety)
        let u = try XCTUnwrap(SafetyRules.unasked(s))
        XCTAssertEqual(u.line, "Work nobody asked for today: 14")
        XCTAssertEqual(u.helpers, ["coder: 9", "writer: 5"])
        XCTAssertNil(SafetyRules.unasked(Safety(unaskedDay: Safety.UnaskedDay(total: 0))))
        XCTAssertNil(SafetyRules.unasked(nil))
    }

    func testNoInternalWordsInUIText() {
        let shown = [SafetyWords.stopped, SafetyWords.unreadable, SafetyWords.help, SafetyWords.runNow,
                     SafetyWords.notifyTitle, SafetyWords.changesTitle, SafetyWords.changesHelp,
                     SafetyRules.putBackQuestion(), SafetyRules.putBackDone([])]
            + [SafetyButton.putBack, .pauseMember("m"), .pauseLink("l"), .stopBrowser, .thatWasMe, .dismiss]
            .map { SafetyRules.label($0) }
        for t in shown {
            for w in ["DNA", "immune", "sensor", "taint", "proxy", "kit"] {
                XCTAssertFalse(t.range(of: "\\b" + w + "\\b", options: [.regularExpression, .caseInsensitive]) != nil,
                               "\(w) in: \(t)")
            }
        }
    }
}
