import XCTest
@testable import TurtleCore

/// 0.1.2: apps Turtle built and "Open opens the main result", against DESIGN_APP_RUNTIME_0_1_2.md (frozen contract).
final class AppsTests: XCTestCase {
    static func ok(_ out: String) -> CommandResult { CommandResult(code: 0, out: out, err: "", timedOut: false) }

    static let listJSON = """
    {"apps": [{"id": "a1", "name": "Storyboard", "dir": "/Users/you/Turtle/apps/storyboard",
               "url": "http://127.0.0.1:47811/", "uses": ["web", "text", "images"],
               "granted": {"text": true, "images": true, "web": false}, "paid": false, "revoked": false,
               "created_at": "2026-12-14T09:00:00Z", "last_used_at": "2026-12-14T07:00:00Z",
               "calls": {"text": 4, "images": 1, "web": 0}, "running": true, "future": {"x": 1}},
              {"id": "a2", "name": "", "dir": "/Users/you/Turtle/apps/notes/", "url": null, "uses": ["text", "sound"],
               "granted": {}, "revoked": true, "last_used_at": null}],
     "runtime": {"running": true, "pid": 4242}}
    """

    func testListDecodes() throws {
        let l = try JSONDecoder().decode(AppList.self, from: Data(Self.listJSON.utf8))
        XCTAssertEqual(l.apps.count, 2)
        XCTAssertEqual(l.runtime, AppList.Runtime(running: true, pid: 4242))
        let a = l.apps[0]
        XCTAssertEqual(a.id, "a1")
        XCTAssertEqual(a.shownName, "Storyboard")
        XCTAssertEqual(a.askedUses, ["text", "images", "web"])          // shown in a fixed order
        XCTAssertTrue(a.isOn("text"))
        XCTAssertFalse(a.isOn("web"))
        XCTAssertEqual(a.calls?["text"], 4)
        XCTAssertEqual(a.lastUsedAt, "2026-12-14T07:00:00Z")
        let b = l.apps[1]
        XCTAssertEqual(b.shownName, "notes")                             // no name: the folder's name
        XCTAssertEqual(b.askedUses, ["text"])                            // an unknown use is not offered
        XCTAssertFalse(b.isOn("text"))
        XCTAssertEqual(b.revoked, true)
        XCTAssertNil(b.url)
    }

    func testListTolerant() throws {
        XCTAssertEqual(try JSONDecoder().decode(AppList.self, from: Data("{}".utf8)).apps, [])
        // a field of an unexpected type does not lose the row
        let l = try JSONDecoder().decode(AppList.self, from: Data("""
        {"apps": [{"id": "x", "uses": "text", "granted": [], "calls": null, "running": "yes"}], "runtime": 3}
        """.utf8))
        XCTAssertEqual(l.apps.map(\.id), ["x"])
        XCTAssertEqual(l.apps[0].askedUses, [])
        XCTAssertEqual(l.apps[0].shownName, "x")
        XCTAssertNil(l.runtime)
    }

    func testRepliesThroughToolkitDecoder() {
        let (s, e) = Toolkit.decodeReply(Self.ok("""
        {"app": {"id": "a1", "uses": ["text"], "granted": {"text": false}}}
        """), as: AppReply.self)
        XCTAssertNil(e)
        XCTAssertEqual(s?.app?.id, "a1")
        XCTAssertEqual(s?.app?.isOn("text"), false)
        let (r, _) = Toolkit.decodeReply(Self.ok("{\"removed\": \"a1\"}\n"), as: AppReply.self)
        XCTAssertEqual(r?.removed, "a1")
        XCTAssertNil(r?.app)
        let (o, _) = Toolkit.decodeReply(Self.ok("starting...\n{\"url\": \"http://127.0.0.1:47811/\", \"running\": true}\n"),
                                         as: AppOpenReply.self)
        XCTAssertEqual(o, AppOpenReply(url: "http://127.0.0.1:47811/", running: true))
        // refused (exit 2, one sentence): the sentence is shown
        let (_, err) = Toolkit.decodeReply(CommandResult(code: 2, out: "", err: "[organism] error: no app a9\n",
                                                         timedOut: false), as: AppReply.self)
        XCTAssertEqual(err, "No app a9")
    }

    func testArguments() {
        XCTAssertEqual(Toolkit.appArguments(), ["app", "list", "--json"])
        XCTAssertEqual(Toolkit.appUseArguments(id: "a1", use: "images", on: false), ["app", "set", "a1", "images", "off"])
        XCTAssertEqual(Toolkit.appUseArguments(id: "a1", use: "web", on: true), ["app", "set", "a1", "web", "on"])
        XCTAssertEqual(Toolkit.appArguments("revoke", ["a1"]), ["app", "revoke", "a1"])
        XCTAssertEqual(Toolkit.appArguments("remove", ["a1"]), ["app", "remove", "a1"])
        XCTAssertEqual(Toolkit.appArguments("open", ["http://127.0.0.1:1/", "--json"]),
                       ["app", "open", "http://127.0.0.1:1/", "--json"])
    }

    func testIsAppURL() {
        XCTAssertTrue(Presenter.isAppURL("http://127.0.0.1:47811/"))
        XCTAssertTrue(Presenter.isAppURL("http://127.0.0.1:47811/index.html"))
        XCTAssertTrue(Presenter.isAppURL("http://localhost:8080"))
        XCTAssertTrue(Presenter.isAppURL("HTTP://LOCALHOST:8080/"))
        XCTAssertFalse(Presenter.isAppURL("https://127.0.0.1:47811/"))
        XCTAssertFalse(Presenter.isAppURL("http://127.0.0.1.evil.com/"))
        XCTAssertFalse(Presenter.isAppURL("http://localhost.evil.com:80/"))
        XCTAssertFalse(Presenter.isAppURL("http://evil.com@127.0.0.1/"))
        XCTAssertFalse(Presenter.isAppURL("http://example.com/"))
        XCTAssertFalse(Presenter.isAppURL("/Users/you/Turtle/index.html"))
        XCTAssertFalse(Presenter.isAppURL("file:///Users/you/x.html"))
        XCTAssertFalse(Presenter.isAppURL(nil))
        XCTAssertTrue(Presenter.sameApp("http://127.0.0.1:47811/", "http://localhost:47811/x"))
        XCTAssertFalse(Presenter.sameApp("http://127.0.0.1:47811/", "http://127.0.0.1:47812/"))
        XCTAssertFalse(Presenter.sameApp("http://127.0.0.1/", "http://127.0.0.1/"))      // no port: not one app
    }

    func r(_ open: String?, kind: String?, changed: [String]? = nil, files: [String]? = nil) -> AppState.TurnResult {
        AppState.TurnResult(turnId: "t", changed: changed, open: open, openKind: kind, files: files)
    }

    func testOpenLabel() {
        XCTAssertEqual(Presenter.openLabel(r("http://127.0.0.1:47811/", kind: "app")), "Open app")
        XCTAssertEqual(Presenter.openLabel(r("/Users/you/Turtle/story/index.html", kind: "file")), "Open index.html")
        XCTAssertEqual(Presenter.openLabel(r("/Users/you/Turtle/story", kind: "folder")), "Open folder")
        XCTAssertEqual(Presenter.openLabel(r("/Users/you/Turtle/story/.DS_Store", kind: "file")), "Open file")
        XCTAssertEqual(Presenter.openLabel(r(nil, kind: nil)), "Open")
        // an older toolkit (no open_kind)
        XCTAssertEqual(Presenter.openLabel(r("http://localhost:9/", kind: nil)), "Open app")
        XCTAssertEqual(Presenter.openLabel(r("/a/b/report.pdf", kind: nil, changed: ["/a/b/report.pdf"])), "Open report.pdf")
        XCTAssertEqual(Presenter.openLabel(r("/a/b/.DS_Store", kind: nil, changed: ["/a/b/.DS_Store"])), "Open file")
        XCTAssertEqual(Presenter.openLabel(r("/a/b", kind: nil)), "Open folder")
    }

    func testResultDecodesNewFields() throws {
        let j = """
        {"turn_id": "t1", "outcome": "ok", "open": "http://127.0.0.1:47811/", "open_kind": "app",
         "files": ["/T/story/index.html", "/T/story/app.js", "/T/story/.DS_Store"]}
        """
        let t = try JSONDecoder().decode(AppState.TurnResult.self, from: Data(j.utf8))
        XCTAssertEqual(t.openKind, "app")
        XCTAssertEqual(t.files?.count, 3)
        XCTAssertEqual(Presenter.shownFiles(t), ["/T/story/index.html", "/T/story/app.js"])
        // without the new fields (older toolkit) it still decodes
        let old = try JSONDecoder().decode(AppState.TurnResult.self,
                                           from: Data("{\"turn_id\": \"t2\", \"open\": \"/T/x.md\"}".utf8))
        XCTAssertNil(old.openKind)
        XCTAssertNil(old.files)
        XCTAssertEqual(Presenter.shownFiles(old), [])
    }

    func testShownFilesDropsHiddenAndRepeats() {
        let t = r(nil, kind: nil, files: ["/T/a.html", "/T/.git/config", "/T/.DS_Store", "/T/a.html", "", "/T/b.png",
                                          "http://127.0.0.1:1/"])
        XCTAssertEqual(Presenter.shownFiles(t), ["/T/a.html", "/T/b.png"])
        XCTAssertTrue(Presenter.isHiddenPath("/Users/you/.config/x"))
        XCTAssertFalse(Presenter.isHiddenPath("/Users/you/./x/../y"))
        XCTAssertFalse(Presenter.isHiddenPath("/Users/you/Turtle/index.html"))
    }

    func testUseNamesAndLastUsed() {
        XCTAssertEqual(AppRow.useOrder.map(Presenter.appUseName), ["Text", "Pictures", "Web pages"])
        let now = Presenter.date("2026-12-14T10:00:00Z")!
        XCTAssertEqual(Presenter.appLastUsed(AppRow(id: "a", lastUsedAt: "2026-12-14T07:00:00Z"), now: now), "Used 3 h ago")
        XCTAssertEqual(Presenter.appLastUsed(AppRow(id: "a"), now: now), "Not used yet")
    }

    func testLaunchersAreNeverOpened() {
        XCTAssertTrue(Presenter.isLauncher("/x/run.command"))
        XCTAssertTrue(Presenter.isLauncher("/x/Install.PKG"))
        XCTAssertTrue(Presenter.isLauncher("/x/go.sh"))
        XCTAssertFalse(Presenter.isLauncher("/x/index.html"))
        XCTAssertFalse(Presenter.isLauncher("/x/report.pdf"))
    }
}
