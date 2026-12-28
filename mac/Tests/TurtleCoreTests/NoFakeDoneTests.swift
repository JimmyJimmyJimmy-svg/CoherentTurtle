import XCTest
@testable import TurtleCore

/// 0.2.4-test.2 (owner 2026-12-28): a request whose session ended on a card waits for the person's yes, a no ends it as
/// stopped, and asked-for changes that never happened are not shown as done (core/turtle/turtle.py feed).
final class NoFakeDoneTests: XCTestCase {
    func testWaitingForYesNoAndNothingChanged() throws {
        let j = #"""
        {"requests":[
         {"id":"r1","asked":"Add Ann to my CRM","state":"waiting","waiting_on":"approval",
          "reason":"Waiting for your yes: do a batch job: add the people to the CRM."},
         {"id":"r2","asked":"Add Dee to my CRM","state":"stopped","outcome":"declined",
          "reason":"You said no to: do a batch job: add Dee."},
         {"id":"r3","asked":"Add Eve to my CRM","state":"failed","outcome":"no_change",
          "reason":"It ended without making the change you asked for (nothing was changed)."}]}
        """#
        let s = try AppState.decode(Data(j.utf8))
        let r = s.requests!
        XCTAssertEqual(Presenter.requestMeta(r[0], waitingOn: nil), "Waiting for your yes")
        XCTAssertEqual(r[0].reason, "Waiting for your yes: do a batch job: add the people to the CRM.")
        XCTAssertTrue(Presenter.requestMeta(r[1], waitingOn: nil).hasPrefix("Stopped"))
        XCTAssertTrue(Presenter.requestMeta(r[2], waitingOn: nil).hasPrefix("Did not finish"))
        XCTAssertTrue(Presenter.canAbandon(r[0]))
        // Results and notifications: a turn that ended on a card or changed nothing is not "finished"
        XCTAssertEqual(Presenter.outcomeText("waiting_for_yes"), "Waiting for your yes")
        XCTAssertEqual(Presenter.outcomeText("no_change"), "Nothing was changed")
        XCTAssertFalse(Presenter.isGood("waiting_for_yes"))
        XCTAssertFalse(Presenter.isGood("no_change"))
    }
}
