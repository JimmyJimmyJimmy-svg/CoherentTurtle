import XCTest
@testable import TurtleCore

final class OwnBrowserTests: XCTestCase {
    let sample = #"""
    {"ok": true, "enabled": true, "connected": true, "driving": 2,
     "asks": [{"id": "a1", "kind": "site", "site": "news.example", "url": "https://news.example/", "what": "", "why": "", "member": "root"},
              {"id": "a2", "kind": "risky", "site": "shop.example", "url": "https://shop.example/cart",
               "what": "the button \"Pay now\"", "why": "it may pay or buy", "member": "root"}],
     "sites": {"shop.example": "always"},
     "activity": [{"ts": "2026-12-24T05:00:00Z", "member": "root", "site": "shop.example", "action": "read", "result": "ok"}],
     "extension_id": "ndbadmjffokcaeijjfgaaeleapmehbka", "extension_folder": "/x/Chrome extension"}
    """#

    func testDecodeAndPlainWords() throws {
        let s = try XCTUnwrap(OwnBrowserState.decode(Data(sample.utf8)))
        XCTAssertEqual(s.asks?.count, 2)
        XCTAssertEqual(OwnBrowser.question(s.asks![0], turtle: "Turtle"), "Turtle wants to open news.example in your Chrome.")
        XCTAssertEqual(OwnBrowser.question(s.asks![1], turtle: "Turtle"), "Turtle wants to use the button \"Pay now\" on shop.example.")
        XCTAssertEqual(OwnBrowser.drivingLine(s, turtle: "Turtle"), "Turtle is using your Chrome now (Chrome shows a bar while it does)")
        XCTAssertEqual(s.extensionFolder, "/x/Chrome extension")
    }

    func testNothingShownWhenIdle() {
        XCTAssertNil(OwnBrowser.drivingLine(OwnBrowserState(driving: 0), turtle: "Turtle"))
        XCTAssertNil(OwnBrowser.drivingLine(nil, turtle: "Turtle"))
    }

    func testCommands() {
        XCTAssertEqual(OwnBrowser.answerArgs("a1", "always"), ["browser", "own", "answer", "a1", "always"])
        XCTAssertEqual(OwnBrowser.stopArgs, ["browser", "own", "stop"])
        XCTAssertEqual(OwnBrowser.stateArgs, ["browser", "own", "app-state"])
    }
}
