import XCTest
@testable import TurtleCore

/// U2 (owner's Mac 2026-12-14): "it says model isn't answering ... Is it not loaded? Is the server not up?" The panel
/// says WHY (the toolkit's engine_state / engine_text on the model_down hold), offers Restart the Model / Choose
/// Another Model / Try Now / Show Details, and a stopped loop says why it stopped.
final class ModelNotAnsweringTests: XCTestCase {
    static let held = "port 8481, where Turtle runs this model, is used by another program (pid 8190: python3); "
        + "Restart the Model stops it if it is Turtle's own, else choose another model"

    static let stateJSON = """
    {"v": 1, "turtle_name": "Jimmy", "mode": "turtle", "loop_running": true, "paused": false,
     "waiting_on": {"kind": "model_down", "why": "port 8481 of this organism's model engine is held by another program",
                    "requests": 1, "retry_in_sec": 540, "server": "engine", "engine_state": "port_held",
                    "engine_text": "\(ModelNotAnsweringTests.held)"}}
    """

    func testTheWhyReachesThePanel() throws {
        let s = try AppState.decode(Data(Self.stateJSON.utf8))
        XCTAssertEqual(s.waitingOn?.engineState, "port_held")
        XCTAssertTrue(Presenter.ownEngineDown(s.waitingOn))
        let h = Presenter.headline(s, error: nil)
        XCTAssertTrue(h.hasPrefix("Your task is waiting: Jimmy's AI model isn't answering: Port 8481, where Turtle"), h)
        XCTAssertTrue(h.contains("(pid 8190: python3)"), h)
        XCTAssertTrue(h.hasSuffix("Jimmy checks again in 9 min."), h)
        XCTAssertEqual(Presenter.mood(s, error: nil), .waiting)
    }

    func testEveryReasonReadsAsASentence() throws {
        for (state, text) in [("not_running", "the model engine is not running (Turtle starts it before the next task)"),
                              ("starting", "the model is loading into memory (42%)"),
                              ("key_refused", "the model engine is running but refuses Turtle's key (Restart the Model fixes it)"),
                              ("crashed", "the model engine stopped; its last line: error loading model"),
                              ("out_of_memory", "the model engine ran out of memory: failed to allocate buffer"),
                              ("waiting_on_memory", "Turtle stopped the model to give memory back (macOS memory pressure warn); it starts again when memory is free")] {
            var w = AppState.WaitingOn(kind: "model_down", requests: 1, server: "engine")
            w.engineState = state
            w.engineText = text
            let t = Presenter.waitingText(w, name: "Jimmy")
            XCTAssertTrue(t.contains("isn't answering: " + Presenter.sentence(text)), t)
            XCTAssertTrue(Presenter.ownEngineDown(w))
        }
    }

    func testOlderToolkitAndOtherServersKeepTheirText() throws {
        let old = AppState.WaitingOn(kind: "model_down", requests: 1, server: "engine")
        XCTAssertEqual(Presenter.waitingText(old, name: "Jimmy"),
                       "Your task is waiting: Jimmy's AI model isn't answering. Choose a model in Settings.")
        XCTAssertTrue(Presenter.ownEngineDown(old))
        let lm = AppState.WaitingOn(kind: "model_down", requests: 1, server: "lmstudio")
        XCTAssertFalse(Presenter.ownEngineDown(lm))
        XCTAssertFalse(Presenter.ownEngineDown(AppState.WaitingOn(kind: "rate_limit")))
        XCTAssertFalse(Presenter.ownEngineDown(nil))
    }

    func testAStoppedLoopSaysWhy() throws {
        let s = try AppState.decode(Data(#"""
        {"v": 1, "turtle_name": "Jimmy", "mode": "turtle", "loop_running": false, "paused": false,
         "loop_why": "stopped by Start Fresh: this Turtle folder was moved to the backup"}
        """#.utf8))
        XCTAssertEqual(Presenter.headline(s, error: nil), "Jimmy isn't running, so new tasks will wait. Why: Stopped "
                       + "by Start Fresh: this Turtle folder was moved to the backup.")
        XCTAssertEqual(Presenter.mood(s, error: nil), .problem)
        let bare = try AppState.decode(Data(#"{"v": 1, "turtle_name": "Jimmy", "mode": "turtle", "loop_running": false}"#.utf8))
        XCTAssertEqual(Presenter.headline(bare, error: nil), "Jimmy isn't running, so new tasks will wait.")
    }

    func testSentence() {
        XCTAssertEqual(Presenter.sentence("the model is loaded"), "The model is loaded.")
        XCTAssertEqual(Presenter.sentence("Done!"), "Done!")
        XCTAssertEqual(Presenter.sentence("  ok. "), "Ok.")
    }
}
