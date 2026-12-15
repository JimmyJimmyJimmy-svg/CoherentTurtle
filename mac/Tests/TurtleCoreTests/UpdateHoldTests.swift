import XCTest
@testable import TurtleCore

final class UpdateHoldTests: XCTestCase {
    func testRelease() {
        let after = UpdateHold.parse(#"{"ok": true, "released": true, "was": {"at": 1, "kit": "/x", "engine_was_running": true}}"#)
        XCTAssertEqual(after, UpdateHold(released: true, engineWasRunning: true, ok: true))
        let none = UpdateHold.parse(#"{"ok": true, "released": false, "was": null}"#)
        XCTAssertEqual(none, UpdateHold(released: false, engineWasRunning: false, ok: true))
    }

    func testHold() {
        let h = UpdateHold.parse("note before\n" + #"{"hold": "/h", "ok": false, "engine_was_running": true, "still_running": [{"pid": 3}]}"#)
        XCTAssertEqual(h, UpdateHold(released: false, engineWasRunning: true, ok: false))
        XCTAssertEqual(UpdateHold.parse("app-update: error"), UpdateHold(ok: false))
    }

    func testOldConfigLoads() throws {
        // an app.json written by 0.1.0 (no lastAppBuild) still loads, and the new field round-trips
        let old = #"{"createdByApp": true, "firstRunDone": true, "organismPath": "/Users/a/Turtle", "serviceMode": "login-item", "#
            + #""seen": {"decisions": [], "notices": [], "primed": true, "problems": {}, "turns": []}, "startAtLogin": true}"#
        let u = FileManager.default.temporaryDirectory.appendingPathComponent("app-\(UUID().uuidString).json")
        try Data(old.utf8).write(to: u)
        var c = AppConfig.load(from: u)
        XCTAssertTrue(c.firstRunDone)
        XCTAssertNil(c.lastAppBuild)
        c.lastAppBuild = "57"
        try c.save(to: u)
        XCTAssertEqual(AppConfig.load(from: u).lastAppBuild, "57")
    }
}
