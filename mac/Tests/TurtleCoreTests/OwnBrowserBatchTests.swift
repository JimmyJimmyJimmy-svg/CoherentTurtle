import XCTest
@testable import TurtleCore
final class OwnBrowserBatchTests: XCTestCase {
    func testBatchAskAndLines() throws {
        let j = #"{"asks":[{"id":"a","kind":"batch","site":"mail.google.com","what":"do a batch job: send the 3 emails in leads.csv","typed":"Where: mail.google.com. Up to 3 actions."}],"batches":[{"what":"cancel all my subscriptions","sites":["any"],"count":5,"used":2}]}"#
        let s = try XCTUnwrap(OwnBrowserState.decode(Data(j.utf8)))
        XCTAssertEqual(OwnBrowser.question(s.asks![0], turtle: "Jimmy"),
                       "Jimmy asks to do a batch job in your Chrome: send the 3 emails in leads.csv")
        XCTAssertEqual(OwnBrowser.typedLine(s.asks![0]), "Where: mail.google.com. Up to 3 actions.")
        XCTAssertEqual(OwnBrowser.batchLines(s), ["Batch: cancel all my subscriptions on any site (2 of 5 done)"])
        XCTAssertEqual(OwnBrowser.batchLines(nil), [])
    }
}
