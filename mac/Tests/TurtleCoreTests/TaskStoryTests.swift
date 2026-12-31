import XCTest
@testable import TurtleCore

/// 0.2.4-test.6 (owner bug test.5): What happened, the person's notice words, notifications that open the story.
final class TaskStoryTests: XCTestCase {
    let storyJSON = """
    {"ok": true, "turn_id": "2026-12-29T20-02-12Z_root_e93f2a", "asked": "From One: Research",
     "detail": "Find public facts", "minutes": 9.9, "ended": "Finished", "good": true,
     "why": "Its answer was handed back to One.", "where": null,
     "steps": ["Searched the web for x", "Read acme.example"], "more_steps": 2,
     "result": "title: Owner (1 source)", "said": "Handed back.", "notes": null,
     "next": [{"id": "copy", "label": "Copy details"}, {"id": "save_logs", "label": "Save logs for support"}],
     "text": "Task: From One: Research\\nHow it ended: Finished"}
    """

    func testDecodesTheToolkitsStory() {
        let s = TaskStory.parse(storyJSON, turnId: "x")
        XCTAssertEqual(s.turnId, "2026-12-29T20-02-12Z_root_e93f2a")
        XCTAssertEqual(s.asked, "From One: Research")
        XCTAssertEqual(s.good, true)
        XCTAssertEqual(s.steps?.count, 2)
        XCTAssertEqual(s.moreSteps, 2)
        XCTAssertEqual(s.result, "title: Owner (1 source)")
        XCTAssertEqual(s.actions.map { $0.id }, ["copy", "save_logs"])
        XCTAssertTrue(s.copyText.hasPrefix("Task: From One: Research"))
    }

    func testUnreadableOrRefusedIsShownNotEmpty() {
        let a = TaskStory.parse("not json", turnId: "t1")
        XCTAssertEqual(a.ok, false)
        XCTAssertEqual(a.why, StoryWords.unreadable)
        XCTAssertEqual(a.actions.last?.id, "save_logs")
        let b = TaskStory.parse(#"{"ok": false, "error": "That task is no longer in Turtle's record."}"#, turnId: "t2")
        XCTAssertEqual(b.why, "That task is no longer in Turtle's record.")
        XCTAssertEqual(b.turnId, "t2")
        XCTAssertTrue(b.copyText.contains("t2"))
    }

    func testCopyAndSaveAlwaysOffered() {
        let s = TaskStory(turnId: "t", asked: "x", ended: "Did not finish", good: false,
                          next: [TaskStory.Action(id: "try_again", label: "Try Again", again: "x")])
        XCTAssertEqual(s.actions.map { $0.id }, ["try_again", "copy", "save_logs"])
    }

    func testBundleResult() {
        XCTAssertEqual(StoryCommands.bundleResult(#"{"ok": true, "path": "/Users/a/Downloads/C.zip"}"#).path,
                       "/Users/a/Downloads/C.zip")
        XCTAssertEqual(StoryCommands.bundleResult(#"{"ok": false, "error": "disk full"}"#).error, "disk full")
        XCTAssertNotNil(StoryCommands.bundleResult("").error)
        XCTAssertEqual(StoryCommands.supportBundle(appVersion: "0.2.4").prefix(2), ["turtle", "support-bundle"])
    }

    /// The owner's notification: the person's words (person), the turn it is about, the cause from the organism's line.
    func testProblemNoticeUsesPersonWordsAndTurn() throws {
        var seen = Seen()
        let empty = try AppState.decode(Data(#"{"notices": []}"#.utf8))
        _ = NotificationPlanner.plan(empty, seen: &seen)
        let s = try AppState.decode(Data("""
        {"notices": [{"ts": "2026-12-29T20:12:11Z", "kind": "held",
          "text": "root made no progress in 6 turns and is held. Look at its HANDOFF.md and walls; give it a clearer task or close the work.",
          "person": "Jimmy paused its own background work: its last 6 sessions changed nothing. Your requests still run.",
          "turn": "2026-12-29T20-02-12Z_root_e93f2a"}]}
        """.utf8))
        let posts = NotificationPlanner.plan(s, seen: &seen)
        XCTAssertEqual(posts.count, 1)
        guard case .problem(let cause, let text, let turn) = posts[0] else { return XCTFail("not a problem") }
        XCTAssertTrue(cause.hasPrefix("held:root made no progress"))
        XCTAssertFalse(text.contains("HANDOFF") || text.lowercased().contains("wall"))
        XCTAssertEqual(turn, "2026-12-29T20-02-12Z_root_e93f2a")
        XCTAssertEqual(NotificationPlanner.words(posts[0], name: "Jimmy").body, text)
    }

    /// A toolkit before test.6 sends no person line: the old text is still shown (never an empty notification).
    func testOldToolkitNoticeFallsBack() throws {
        var seen = Seen()
        _ = NotificationPlanner.plan(try AppState.decode(Data(#"{"notices": []}"#.utf8)), seen: &seen)
        let s = try AppState.decode(Data(#"{"notices": [{"ts": "a", "kind": "held", "text": "x is held"}]}"#.utf8))
        let posts = NotificationPlanner.plan(s, seen: &seen)
        guard case .problem(_, let text, let turn) = posts[0] else { return XCTFail("not a problem") }
        XCTAssertEqual(text, "x is held")
        XCTAssertNil(turn)
    }

    func testFailedResultsOpenTheStory() {
        var bad = AppState.TurnResult(turnId: "t", outcome: "ok", title: "Did not finish: x")
        bad.reason = "It ended without saying why."
        XCTAssertTrue(NotificationPlanner.opensStory(bad))
        XCTAssertFalse(NotificationPlanner.opensStory(AppState.TurnResult(turnId: "t", outcome: "ok")))
        XCTAssertTrue(NotificationPlanner.opensStory(AppState.TurnResult(turnId: "t", outcome: "waiting_for_yes")))
        XCTAssertFalse(NotificationPlanner.opensStory(AppState.TurnResult(turnId: "t", outcome: "error", kind: "image")))
    }
}
