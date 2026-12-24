import XCTest
@testable import TurtleCore

/// Abandon Task (0.1.8-test.7, owner 2026-12-23): the feed row, its words, the command and the plain-words match.
final class AbandonTests: XCTestCase {
    func testAbandonedRowDecodesAndSaysItStays() throws {
        let j = #"{"requests": [{"id": "r1", "asked": "Build the snake game", "state": "abandoned", "outcome": "abandoned", "reason": "not needed"}]}"#
        let s = try AppState.decode(Data(j.utf8))
        let r = try XCTUnwrap(s.requests?.first)
        XCTAssertEqual(r.state, "abandoned")
        XCTAssertEqual(r.reason, "not needed")
        XCTAssertTrue(Presenter.requestMeta(r, waitingOn: nil, name: "Shelly").hasPrefix("Abandoned: Shelly will not go back to it"))
        XCTAssertFalse(Presenter.canAbandon(r))           // Resume instead
    }

    func testWhichRowsCanBeAbandoned() {
        for st in ["working", "waiting", "failed", "stopped"] {
            XCTAssertTrue(Presenter.canAbandon(AppState.Request(id: "a", asked: "x", state: st)), st)
        }
        XCTAssertFalse(Presenter.canAbandon(AppState.Request(id: "a", asked: "x", state: "done")))
        XCTAssertFalse(Presenter.canAbandon(AppState.Request(id: "pending", asked: "x", state: "waiting")))   // not read yet
    }

    func testTheQuestionIsNeverShownByTheMenuBarWindow() {
        // owner, test.7: asked in the menu-bar window, the question closed with it and could not be clicked
        XCTAssertFalse(Presenter.showsAbandonQuestion(asked: "panel", here: "panel", menuBarWindow: true))
        XCTAssertTrue(Presenter.showsAbandonQuestion(asked: "panel", here: "panel", menuBarWindow: false))
        XCTAssertTrue(Presenter.showsAbandonQuestion(asked: "watch", here: "watch", menuBarWindow: false))
        XCTAssertFalse(Presenter.showsAbandonQuestion(asked: "watch", here: "panel", menuBarWindow: false))
        XCTAssertFalse(Presenter.showsAbandonQuestion(asked: nil, here: "panel", menuBarWindow: false))
    }

    func testCommandArguments() {
        XCTAssertEqual(Toolkit.abandonArguments(id: "r1", reason: nil), ["turtle", "abandon", "r1"])
        XCTAssertEqual(Toolkit.abandonArguments(id: "r1", reason: "  "), ["turtle", "abandon", "r1"])
        // a reason starting with '-' stays one value (--reason=...)
        XCTAssertEqual(Toolkit.abandonArguments(id: "r1", reason: "-- stop it"), ["turtle", "abandon", "r1", "--reason=-- stop it"])
    }

    func testOnlyStopWordsAskTheToolkit() {
        XCTAssertTrue(Presenter.mayBeStop("Stop working on the snake game"))
        XCTAssertTrue(Presenter.mayBeStop("please don\u{2019}t finish the haiku"))
        XCTAssertTrue(Presenter.mayBeStop("never mind that"))
        XCTAssertFalse(Presenter.mayBeStop("Build a snake game"))
        XCTAssertFalse(Presenter.mayBeStop("Write a haiku about stopping"))
    }

    func testMatchDecodes() throws {
        let hit = #"{"phrase": true, "match": {"id": "r1", "asked": "Build the snake game", "state": "working"}, "candidates": []}"#
        let m = try JSONDecoder().decode(Toolkit.AbandonMatch.self, from: Data(hit.utf8))
        XCTAssertEqual(m.match?.id, "r1")
        let none = #"{"phrase": false, "match": null, "candidates": []}"#
        XCTAssertNil(try JSONDecoder().decode(Toolkit.AbandonMatch.self, from: Data(none.utf8)).match)
    }
}
