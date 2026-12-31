import XCTest
@testable import TurtleCore

/// 0.2.4-test.7 (Research all, ONE_JOBS v0.4 B5): One's background jobs are listed in Results but raise no
/// notification each; the person's own results still do.
final class BackgroundJobsTests: XCTestCase {
    func testQuietResultsRaiseNoNotification() throws {
        var seen = Seen()
        _ = NotificationPlanner.plan(try AppState.decode(Data(#"{"results": []}"#.utf8)), seen: &seen)
        let s = try AppState.decode(Data("""
        {"results": [
          {"turn_id": "t-bg", "outcome": "ok", "title": "Done: From One: Research Acme", "quiet": true},
          {"turn_id": "t-own", "outcome": "ok", "title": "Done: your task"}]}
        """.utf8))
        let posts = NotificationPlanner.plan(s, seen: &seen)
        XCTAssertEqual(posts.count, 1)
        guard case .finished(let r) = posts[0] else { return XCTFail("not a result") }
        XCTAssertEqual(r.turnId, "t-own")
        XCTAssertTrue(seen.turns.contains("t-bg"))          // seen: never posted later either
        XCTAssertEqual(s.results?.first?.quiet, true)
    }

    func testOlderToolkitWithoutQuietStillNotifies() throws {
        var seen = Seen()
        _ = NotificationPlanner.plan(try AppState.decode(Data(#"{"results": []}"#.utf8)), seen: &seen)
        let s = try AppState.decode(Data(#"{"results": [{"turn_id": "t1", "outcome": "ok"}]}"#.utf8))
        XCTAssertEqual(NotificationPlanner.plan(s, seen: &seen).count, 1)
    }
}
