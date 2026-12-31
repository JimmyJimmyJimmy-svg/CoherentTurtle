import XCTest
@testable import TurtleCore

final class OneTests: XCTestCase {
    /// owner 0.2.4-test.2: approved jobs read as grey queued tasks above the tabs. Each line says where it stands; an
    /// approval replaced by a later yes for the same job is not shown.
    func testJobLinesSayWhereEachJobStands() {
        let j = #"{"paired": true, "batches": [{"what": "Import 103 leads", "count": 206, "used": 0, "state": "replaced"}, {"what": "Import 103 leads again", "count": 206, "used": 206, "state": "done"}, {"what": "Tag them", "count": 5, "used": 0, "state": "approved"}, {"what": "Old toolkit", "count": 4, "used": 4}]}"#
        let s = OneState.decode(Data(j.utf8))
        XCTAssertEqual(OneLink.batchLines(s), ["Approved, not started yet: Tag them (0 of 5 changes made)"])  // Now
        XCTAssertEqual(OneLink.historyLines(s), [                                                            // Settings
            "Finished in One: Import 103 leads again (206 of 206 changes made)",
            "Approved, not started yet: Tag them (0 of 5 changes made)",
            "Finished in One: Old toolkit (4 of 4 changes made)"])
        let b = #"{"batches": [{"what": "send", "sites": ["mail.example"], "count": 3, "used": 1}, {"what": "old", "sites": ["x.example"], "count": 2, "used": 2}]}"#
        XCTAssertEqual(OwnBrowser.openBatchLines(try? JSONDecoder().decode(OwnBrowserState.self, from: Data(b.utf8))),
                       ["Batch: send on mail.example (1 of 3 done)"])                                // finished drops off
    }

    func testStateDecodesToolkitAnswer() {
        let j = #"{"ok": true, "paired": true, "on": true, "workspace": "my-business", "one_running": true, "turtle_running": true, "turtle_has_key": true, "batches": [{"what": "add the people", "tools": ["crm.create_contact"], "count": 20, "used": 18}], "activity": [{"ts": "2026-12-27T18:00:00Z", "tool": "crm.create_contact", "kind": "send", "result": "ok", "member": "helper"}]}"#
        let s = OneState.decode(Data(j.utf8))
        XCTAssertEqual(s?.workspace, "my-business")
        XCTAssertEqual(OneLink.status(s, turtle: "Turtle"),
                       "Connected to One (my-business). Turtle works there as the teammate \"Turtle\".")
        XCTAssertEqual(OneLink.batchLines(s), ["Under way in One: add the people (18 of 20 changes made so far)"])
        var off = s; off?.on = false
        XCTAssertTrue(OneLink.status(off, turtle: "Turtle").contains("switched off"))
        var nokey = s; nokey?.turtleHasKey = false; nokey?.turtleRunning = true
        XCTAssertTrue(OneLink.status(nokey, turtle: "Turtle").contains("getting One's key"))
        XCTAssertTrue(OneLink.needsKey(nokey))
        var stopped = nokey; stopped?.turtleRunning = false
        XCTAssertFalse(OneLink.needsKey(stopped))                     // nothing to hand the key to
        XCTAssertTrue(OneLink.status(stopped, turtle: "Turtle").contains("not running"))
        XCTAssertFalse(OneLink.needsKey(s))
        XCTAssertEqual(OneLink.status(nil, turtle: "Turtle"), "Not connected.")
    }

    func testPairAnswers() {
        let ok = OnePairAnswer.decode(Data(#"{"ok": true, "paired": true, "workspace": "w", "keys": {"one_agent": "one_agent_x", "one_app": "one_turtle_y"}}"#.utf8))
        XCTAssertEqual(ok?.keys?.oneApp, "one_turtle_y")
        XCTAssertNil(OneLink.pairProblem(ok))
        XCTAssertNil(OneLink.pairProblem(OnePairAnswer.decode(Data(#"{"ok": true, "waiting": true}"#.utf8))))
        let bad = OnePairAnswer.decode(Data(#"{"ok": false, "error": "One said 403", "code": "code_mismatch"}"#.utf8))
        XCTAssertTrue(OneLink.pairProblem(bad)!.contains("did not match"))
        XCTAssertNotNil(OneLink.pairProblem(nil))
    }

    func testSecretsGoOnStdinNeverInArgs() {
        XCTAssertEqual(OneLink.pairArgs, ["one", "pair"])
        XCTAssertEqual(String(decoding: OneLink.pairInput(code: "ABCD2345EFGH"), as: UTF8.self), "{\"code\":\"ABCD2345EFGH\"}\n")
        XCTAssertEqual(String(decoding: OneLink.keysInput(agent: "one_agent_k"), as: UTF8.self), "{\"agent_token\":\"one_agent_k\"}\n")
        XCTAssertEqual(String(decoding: OneLink.keysInput(agent: "one_agent_k", app: "one_turtle_a"), as: UTF8.self),
                       "{\"agent_token\":\"one_agent_k\",\"app_token\":\"one_turtle_a\"}\n")
        XCTAssertEqual(String(decoding: OneLink.keysInput(agent: "one_agent_k", app: ""), as: UTF8.self), "{\"agent_token\":\"one_agent_k\"}\n")
        XCTAssertNil(OneLink.answerInput(app: nil))
        XCTAssertEqual(String(decoding: OneLink.answerInput(app: "one_turtle_z")!, as: UTF8.self),
                       "{\"keys\":{\"one_app\":\"one_turtle_z\"}}\n")
        XCTAssertEqual(OneLink.answerArgs("a1", "yes", withKey: true), ["browser", "own", "answer", "a1", "yes", "--keys-stdin"])
        for a in [OneLink.pairArgs, OneLink.keysArgs, OneLink.unpairArgs, OneLink.answerArgs("a", "yes", withKey: true)] {
            XCTAssertFalse(a.joined().contains("one_"), "\(a)")
        }
    }

    func testOneAskWording() {
        let ask = OwnBrowserState.Ask(id: "x", kind: "one", site: "One", url: "one:w", why: "w",
                                      member: "helper", what: "crm.create_contact (write)",
                                      typed: "{\n \"email\": \"ada@example.com\"\n}")
        XCTAssertEqual(OwnBrowser.question(ask, turtle: "Turtle"),
                       "Turtle wants to make a change in One: crm.create_contact (write).")
        XCTAssertEqual(OwnBrowser.typedLine(ask), "{\n \"email\": \"ada@example.com\"\n}")
        let card = OwnBrowserState.Ask(id: "y", kind: "batch", site: "One", url: "", why: "", member: "h",
                                       what: "do a batch job: add the people", typed: "In One: up to 20 changes")
        XCTAssertEqual(OwnBrowser.question(card, turtle: "Turtle"), "Turtle asks to do a batch job in One: add the people")
    }

    func testWaitingLineNamesOneAndOneOnlyCardsLeaveTheBrowserLines() {
        let oneAsk = OwnBrowserState.Ask(id: "x", kind: "one", site: "One", url: nil, why: nil, member: nil, what: nil, typed: nil)
        let siteAsk = OwnBrowserState.Ask(id: "y", kind: "site", site: "a.com", url: nil, why: nil, member: nil, what: nil, typed: nil)
        var s = OwnBrowserState()
        s.asks = [oneAsk]
        XCTAssertEqual(OwnBrowser.waitingLine(s, turtle: "T"), "T is waiting for your answer about One")
        s.asks = [oneAsk, siteAsk]
        XCTAssertEqual(OwnBrowser.waitingLine(s, turtle: "T"), "T is waiting for your answer about your Chrome")
        s.batches = [OwnBrowserState.Batch(what: "add", sites: [], count: 0, used: 0),
                     OwnBrowserState.Batch(what: "send", sites: ["mail.google.com"], count: 3, used: 1)]
        XCTAssertEqual(OwnBrowser.batchLines(s), ["Batch: send on mail.google.com (1 of 3 done)"])
    }
}
