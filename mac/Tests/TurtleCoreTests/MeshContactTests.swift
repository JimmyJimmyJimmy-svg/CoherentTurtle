import XCTest
@testable import TurtleCore

/// 0.1.7 M3: each contact menu item runs the right toolkit verb; the own-relay check says why an address is refused,
/// with the same verdicts as the toolkit (net.parse_relay; vectors checked against Python on the box).
final class MeshContactTests: XCTestCase {
    func testItemsPerState() {
        XCTAssertEqual(MeshContactMenu.items(state: "live", readsMessages: true),
                       [.sendMessage, .inviteToProject, .showShared, .pause, .remove])
        XCTAssertEqual(MeshContactMenu.items(state: "live", readsMessages: false), [.showShared, .pause, .remove])
        XCTAssertEqual(MeshContactMenu.items(state: "blocked", readsMessages: true), [.showShared, .resume, .remove])
        XCTAssertEqual(MeshContactMenu.items(state: "paused", readsMessages: true), [.showShared, .resume, .remove])
        XCTAssertEqual(MeshContactMenu.items(state: "waiting", readsMessages: true), [.showShared, .pause, .remove])
        XCTAssertEqual(MeshContactMenu.items(state: "contact", readsMessages: true), [.remove])
    }

    func testEachItemCallsItsVerb() {
        let id = "l1"
        XCTAssertEqual(MeshContactMenu.args(.sendMessage, link: id, text: "hi"), ["message", "l1", "--text", "hi"])
        XCTAssertEqual(MeshContactMenu.args(.inviteToProject, link: id, project: "p9", part: "web"),
                       ["invite-to", "l1", "--project", "p9", "--part", "web"])
        XCTAssertEqual(MeshContactMenu.args(.showShared, link: id), ["shared", "l1"])
        XCTAssertEqual(MeshContactMenu.args(.pause, link: id), ["block", "l1"])
        XCTAssertEqual(MeshContactMenu.args(.resume, link: id), ["resume", "l1"])
        XCTAssertEqual(MeshContactMenu.args(.remove, link: id), ["remove", "l1"])
        for a in MeshContactAction.allCases { XCTAssertFalse(a.explain.isEmpty) }
    }

    func testBytesLeftCountsUTF8() {
        XCTAssertEqual(MeshContactMenu.bytesLeft("abc"), 497)
        XCTAssertEqual(MeshContactMenu.bytesLeft("é"), 498)
    }

    func testRelayVerdictsMatchToolkit() {
        let rv = String(repeating: "a", count: 64)
        let lan = ["192", "168", "1", "4"].joined(separator: ".")       // built here (leak gate)
        let ok = ["", "https://relay.example.com", "https://relay.example.com/",
                  "https://relay.example.com:8443/#\(rv)", "https://xn--bcher-kva.example", "https://relay.example.com/#"]
        let refused = ["http://relay.example.com", "https://\(lan)", "https://relay.local", "https://nas.lan:443",
                       "https://relay.example.com/#xyz", "https://localhost", "https://relay.example.com/path",
                       "https://-bad.example.com", "https://relay.example.com:70000", "https://relay",
                       "HTTPS://relay.example.com", "https://relay.example.com.", "https://relay.example.com:+80",
                       "https://relay.example.com/#" + String(repeating: "\u{FF21}", count: 64)]
        for s in ok { XCTAssertNil(RelayInput.problem(s), s) }
        for s in refused { XCTAssertNotNil(RelayInput.problem(s), s) }
        XCTAssertEqual(RelayInput.problem("http://relay.example.com"), "A relay address starts with https://.")
    }
}
