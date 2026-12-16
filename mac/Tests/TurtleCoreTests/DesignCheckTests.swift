import XCTest
@testable import TurtleCore

/// Turtle 0.1.3: the design check of an app shows in the feed (core/turtle/turtle.py feed, core/runtime/app_review.py).
final class DesignCheckTests: XCTestCase {
    func testRoundsAndResultShowUnderTheRequest() throws {
        let j = #"""
        {"requests":[
         {"id":"r1","asked":"Build me a habit app","state":"working",
          "detail":"Design check, round 2 of 4: fixing 5 things the check found"},
         {"id":"r2","asked":"Build me a storyboard app","state":"done","outcome":"ok",
          "detail":"Design checked in 3 rounds: 9 things fixed, e.g. headline cut off on phones; buttons too small to tap"},
         {"id":"r3","asked":"Draw a boat","state":"working","detail":"making the picture"},
         {"id":"r4","asked":"Summarise","state":"working"}]}
        """#
        let s = try AppState.decode(Data(j.utf8))
        let r = s.requests!
        XCTAssertTrue(Presenter.requestMeta(r[0], waitingOn: nil).hasPrefix("Design check, round 2 of 4: fixing 5 things"))
        let done = Presenter.requestMeta(r[1], waitingOn: nil)
        XCTAssertTrue(done.hasPrefix("Design checked in 3 rounds: 9 things fixed"), done)
        XCTAssertEqual(Presenter.requestMeta(r[2], waitingOn: nil), "Making the picture")
        XCTAssertEqual(Presenter.requestMeta(r[3], waitingOn: nil), "Working on it")
    }
}
