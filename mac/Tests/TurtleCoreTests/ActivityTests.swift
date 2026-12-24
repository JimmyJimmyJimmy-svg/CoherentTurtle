import XCTest
@testable import TurtleCore

/// 0.1.8-test.5 (owner 2026-12-23): the panel, the Watch window and the feed name the work ("Step 2 of 3: ..."), never
/// "a message from root (+1 more)". The words come from core/turtle/activity.py; these tests check the app shows them.
final class ActivityTests: XCTestCase {
    func testHeadlineAndDetailsUseTheActivity() throws {
        let j = #"""
        {"mode":"turtle","loop_running":true,"paused":false,
         "now":{"member":"spending-table","asked":"a message from root (+1 more)","started_at":"2026-12-23T05:00:00Z",
                "activity":{"kind":"plan_step","line":"Step 2 of 3: write the spending table","what":"Step 2 of 3: write the spending table",
                            "task":"Make a budget app","step":2,"steps":3,
                            "items":["For your task: Make a budget app","Reading a note: totals per month"]}}}
        """#
        let s = try AppState.decode(Data(j.utf8))
        XCTAssertEqual(Presenter.headline(s, error: nil), "Step 2 of 3: write the spending table")
        XCTAssertEqual(Presenter.activityItems(s), ["For your task: Make a budget app", "Reading a note: totals per month"])
        XCTAssertFalse(Presenter.headline(s, error: nil).contains("root"))
    }

    func testOlderStateWithoutActivityKeepsTheOldLine() throws {
        let j = #"{"mode":"turtle","loop_running":true,"paused":false,"now":{"member":"root","asked":"Write a summary"}}"#
        let s = try AppState.decode(Data(j.utf8))
        XCTAssertEqual(Presenter.headline(s, error: nil), "Working on: Write a summary")
        XCTAssertEqual(Presenter.activityItems(s), [])
    }

    func testWaitingForYourAnswer() throws {
        let j = #"""
        {"mode":"turtle","loop_running":true,"paused":false,
         "decisions":[{"path":"walls/x/q.json","question":"Which date range should the table cover?"}]}
        """#
        let s = try AppState.decode(Data(j.utf8))
        XCTAssertEqual(Presenter.headline(s, error: nil), "Waiting for your answer: Which date range should the table cover?")
    }

    func testWatchTitleNamesTheStep() throws {
        var l = try JSONDecoder().decode(LiveState.self, from: Data(#"""
        {"running":true,"asked":"a message from root","activity":{"kind":"plan_join",
         "line":"Checking the 3 steps' results and putting them together","items":["For your task: Make a budget app"]}}
        """#.utf8))
        XCTAssertEqual(Presenter.liveTitle(l), "Checking the 3 steps' results and putting them together")
        l.activity = TurnActivity(kind: "task", line: "Working on your task: Make a budget app")
        l.request = "make a budget app"
        XCTAssertEqual(Presenter.liveTitle(l), "Make a budget app")          // your own task: your words, as before
    }

    func testTaskInStepsShowsItsProgress() throws {
        let j = #"""
        {"requests":[{"id":"r1","asked":"Make a budget app","state":"waiting","waiting_on":"continue",
                      "continue_kind":"parts","detail":"Split into 3 steps: 1 done; next: step 2 (write the spending table)"},
                     {"id":"r2","asked":"Make a game","state":"waiting","waiting_on":"continue","continue_kind":"parts"}]}
        """#
        let r = try AppState.decode(Data(j.utf8)).requests!
        XCTAssertTrue(Presenter.requestMeta(r[0], waitingOn: nil).hasPrefix("Split into 3 steps: 1 done; next: step 2"))
        XCTAssertTrue(Presenter.requestMeta(r[1], waitingOn: nil).hasPrefix("Working in parts"))
    }

    func testQuestionWhileAStepRunsAndTryAgainWords() throws {
        let j = #"""
        {"mode":"turtle","loop_running":true,"paused":false,
         "now":{"member":"x","activity":{"kind":"plan_step","line":"Step 1 of 2: draw the chart","items":["For your task: Chart"]}},
         "decisions":[{"path":"walls/x/q.json","question":"Monthly or weekly?"}],
         "results":[{"turn_id":"t1","outcome":"failed","reason":"check failed","asked":"Step 1 of 2: draw the chart"},
                    {"turn_id":"t2","outcome":"failed","reason":"x","asked":"Chart","again":"Chart with every month"}]}
        """#
        let s = try AppState.decode(Data(j.utf8))
        XCTAssertEqual(Presenter.activityItems(s), ["Waiting for your answer: Monthly or weekly?", "For your task: Chart"])
        XCTAssertNil(s.results![0].again)                       // a failed step offers no Try Again with its label
        XCTAssertEqual(s.results![1].again, "Chart with every month")
    }

    func testPlanningLine() throws {
        let l = try JSONDecoder().decode(LiveState.self, from: Data(#"""
        {"running":true,"request":"make a recipe site","activity":{"kind":"planning",
         "line":"Planning: splitting your task into 2 steps","items":["Step 1: the recipe pages","Step 2: the look"]}}
        """#.utf8))
        XCTAssertEqual(Presenter.liveTitle(l), "Planning: splitting your task into 2 steps")
    }
}
