import XCTest
@testable import TurtleCore

/// The running session's context use against its budget, in the Watch window (owner 2026-12-14).
final class ContextBudgetTests: XCTestCase {
    func testContextLineDecodesAndFormats() {
        let l = try! JSONDecoder().decode(LiveState.self, from: Data("""
        {"running": true, "minutes": 3, "steps": 4, "events": [],
         "context": {"used": 12300, "budget": 54000, "window": 60000, "source": "engine"}}
        """.utf8))
        XCTAssertEqual(l.context?.budget, 54000)
        XCTAssertEqual(Presenter.contextLine(l), "Context: 12,300 of 54,000 tokens (22%)")
    }

    func testNoLineBeforeFirstStepOrWithoutBudget() {
        var l = LiveState()
        XCTAssertNil(Presenter.contextLine(l))
        l.context = LiveState.ContextUse(used: 0, budget: 54000)
        XCTAssertNil(Presenter.contextLine(l))
        l.context = LiveState.ContextUse(used: 100, budget: nil)
        XCTAssertNil(Presenter.contextLine(l))
    }

    func testContinueKindText() {
        let s = try! JSONDecoder().decode(AppState.self, from: Data("""
        {"requests": [{"id": "a", "asked": "build the site", "state": "waiting", "waiting_on": "continue",
                       "continue_kind": "context", "reason": "The session used its context budget"},
                      {"id": "b", "asked": "snake", "state": "waiting", "waiting_on": "continue"}]}
        """.utf8))
        XCTAssertEqual(s.requests?[0].continueKind, "context")
        XCTAssertTrue(Presenter.requestMeta(s.requests![0], waitingOn: nil).contains("used its context budget"),
                      Presenter.requestMeta(s.requests![0], waitingOn: nil))
        XCTAssertTrue(Presenter.requestMeta(s.requests![1], waitingOn: nil).contains("length limit"))
    }

    func testPlanGateKindsText() {        // 0.1.7 A2: a job split into parts, or a plan sent back, is not "cut off"
        let s = try! JSONDecoder().decode(AppState.self, from: Data("""
        {"requests": [{"id": "a", "asked": "snake", "state": "waiting", "waiting_on": "continue", "continue_kind": "parts"},
                      {"id": "b", "asked": "snake", "state": "waiting", "waiting_on": "continue", "continue_kind": "plan"}]}
        """.utf8))
        let a = Presenter.requestMeta(s.requests![0], waitingOn: nil)
        let b = Presenter.requestMeta(s.requests![1], waitingOn: nil)
        XCTAssertTrue(a.contains("in parts") && !a.contains("length limit"), a)
        XCTAssertTrue(b.contains("clearer plan") && !b.contains("length limit"), b)
    }
}
