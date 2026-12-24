import XCTest
@testable import TurtleCore

/// 0.2 M1: the Artifacts tab (was Files), against core/turtle/artifact_ledger.py's `artifacts --json` contract.
final class ArtifactsTests: XCTestCase {
    static let now = ISO8601DateFormatter().date(from: "2026-12-24T12:00:00Z")!

    static let listJSON = """
    {"v": 2, "total": 5, "more": false, "artifacts": [
      {"id": "a5", "kind": "video", "title": "Highlights", "path": "/Users/you/Turtle/video/out/h.mp4",
       "bytes": 12000000, "sha256": "ab", "made_at": "2026-12-24T10:00:00Z", "from_task": "Make a video",
       "turn_id": "t5", "origin": "own", "promoted": false, "why": "video", "exists": true},
      {"id": "a4", "kind": "image", "title": "Chart", "path": "/Users/you/Turtle/images/chart.png", "bytes": 48200,
       "made_at": "2026-12-24T11:00:00Z", "origin": "own", "promoted": false, "why": "picture", "exists": true},
      {"id": "a3", "kind": "image", "title": "Harbour \\u202Egnp.exe", "path": "/Users/you/Turtle/received/h.png",
       "made_at": "2026-12-23T09:00:00Z", "origin": "shared",
       "shared_by": {"name": "Shelly\\u202E\\u2066\\u0007 the turtle", "fingerprint": "7C1E02AB"},
       "promoted": false, "why": "promoted", "exists": true, "kind_warning": "Named like a program\\n, but a picture"},
      {"id": "a2", "kind": "app", "title": "Habit log", "app_id": "habit-log", "url": "http://127.0.0.1:8123/",
       "app_name": "Habit log", "made_at": "2026-12-22T09:00:00Z", "origin": "own", "promoted": false, "why": "app",
       "exists": true},
      {"id": "a1", "kind": "hologram", "made_at": "2026-12-01T09:00:00Z", "path": "/Users/you/Desktop/x.holo",
       "exists": null},
      {"kind": "video", "title": "a row without an id is skipped"}]}
    """

    func decode(_ j: String = ArtifactsTests.listJSON) throws -> ArtifactList {
        try JSONDecoder().decode(ArtifactList.self, from: Data(j.utf8))
    }

    func testDecodesTheContract() throws {
        let l = try decode()
        XCTAssertEqual(l.v, 2)
        XCTAssertEqual(l.total, 5)
        XCTAssertEqual(l.more, false)
        XCTAssertEqual(l.artifacts.map(\.id), ["a5", "a4", "a3", "a2", "a1"])
        let v = l.artifacts[0]
        XCTAssertEqual(v.bytes, 12_000_000)
        XCTAssertEqual(v.fromTask, "Make a video")
        XCTAssertEqual(v.turnId, "t5")
        XCTAssertEqual(v.why, "video")
        XCTAssertFalse(v.isShared)
        let s = l.artifacts[2]
        XCTAssertTrue(s.isShared)
        XCTAssertEqual(s.sharedBy?.fingerprint, "7C1E02AB")
        let app = l.artifacts[3]
        XCTAssertEqual(app.appId, "habit-log")
        XCTAssertEqual(app.appName, "Habit log")
        XCTAssertEqual(app.appAddress, "http://127.0.0.1:8123/")
        // missing optional fields: nothing breaks; an unknown kind is "other" with the plain document symbol
        let odd = l.artifacts[4]
        XCTAssertNil(odd.title)
        XCTAssertNil(odd.origin)
        XCTAssertNil(odd.exists)
        XCTAssertTrue(odd.isThere)
        XCTAssertEqual(odd.shownKind, "other")
        XCTAssertEqual(Presenter.artifactIcon(odd.shownKind), "doc")
        XCTAssertEqual(Presenter.artifactTitle(odd), "x.holo")
        // a bare {} is an empty list, not an error
        XCTAssertEqual(try decode("{}").artifacts, [])
    }

    func testIconsAndWords() {
        XCTAssertEqual(Artifact.kinds.map { Presenter.artifactIcon($0) },
                       ["film", "photo", "doc.richtext", "tablecells", "macwindow", "waveform", "doc"])
        XCTAssertEqual(Presenter.artifactIcon(nil), "doc")
        XCTAssertEqual(Presenter.artifactKindWord("image"), "Picture")
        XCTAssertEqual(Presenter.artifactKindWord("nope"), "File")
    }

    func testMetaLine() throws {
        let l = try decode().artifacts
        XCTAssertEqual(Presenter.artifactMeta(l[0], now: Self.now), "Video · 12.0 MB · 2 h ago")
        XCTAssertEqual(Presenter.artifactMeta(l[3], now: Self.now), "App · 2 days ago")      // no size for an app
        XCTAssertEqual(Presenter.artifactMeta(l[2], now: Self.now), "Picture · yesterday")
        var gone = l[0]
        gone.exists = false
        XCTAssertEqual(Presenter.artifactMeta(gone, now: Self.now), "No longer there")
        XCTAssertEqual(Presenter.artifactActs(gone, window: true), [.remove])
        XCTAssertNil(Presenter.artifactPrimary(gone, window: true))
    }

    func testDisplayNameSanitizer() throws {
        // direction overrides, isolates and control characters are removed; a newline becomes a space
        XCTAssertEqual(Presenter.shownText("Shelly\u{202E}\u{2066}\u{0007} the turtle"), "Shelly the turtle")
        XCTAssertEqual(Presenter.shownText("a\u{200F}b\u{200E}c\u{061C}d\u{FEFF}e"), "abcde")
        XCTAssertEqual(Presenter.shownText("line one\nline\ttwo"), "line one line two")
        XCTAssertNil(Presenter.shownText("\u{202E}\u{0000} \n"))
        XCTAssertNil(Presenter.shownText(nil))
        XCTAssertEqual(Presenter.shownText("👩‍💻 Ana"), "👩‍💻 Ana")                       // the emoji joiner is kept
        XCTAssertEqual(Presenter.shownText(String(repeating: "x", count: 50), max: 40),
                       String(repeating: "x", count: 39) + "…")
        let s = try decode().artifacts[2]
        XCTAssertEqual(Presenter.sharedByName(s), "Shelly the turtle")
        XCTAssertEqual(Presenter.sharedByLine(s), "Shared by Shelly the turtle")
        XCTAssertEqual(Presenter.artifactTitle(s), "Harbour gnp.exe")
        XCTAssertEqual(Presenter.artifactWarning(s), "Named like a program , but a picture")
        var anon = s
        anon.sharedBy = nil
        XCTAssertEqual(Presenter.sharedByLine(anon), "Shared by another turtle")
        anon.sharedBy = Artifact.Sender(name: "\u{202E}\u{202C}")
        XCTAssertEqual(Presenter.sharedByName(anon), "another turtle")
        let long = Artifact(id: "x", origin: "shared", sharedBy: .init(name: String(repeating: "Ab", count: 40)))
        XCTAssertLessThanOrEqual(Presenter.sharedByName(long).count, 40)
    }

    /// Received items: never a thumbnail, never opened with their default app; Quick Look in the window, Show in
    /// Finder in the menu-bar window.
    func testReceivedItemRules() throws {
        let l = try decode().artifacts
        let own = "/Users/you/Turtle"
        let ownPicture = l[1], received = l[2]
        XCTAssertTrue(Presenter.artifactThumbnail(ownPicture, ownFolder: own))
        XCTAssertFalse(Presenter.artifactThumbnail(ownPicture, ownFolder: "/Users/you/Tur"))   // a prefix is not the folder
        XCTAssertFalse(Presenter.artifactThumbnail(ownPicture, ownFolder: nil))
        XCTAssertFalse(Presenter.artifactThumbnail(received, ownFolder: own))                  // inside Turtle's folder
        XCTAssertFalse(Presenter.artifactThumbnail(received, ownFolder: own, preview: true))   // not even in previews
        XCTAssertFalse(Presenter.artifactThumbnail(l[0], ownFolder: own))                      // a video: its symbol
        // 0.2 M2: Quick Look, Details, Save a Copy, Use in a Task, Delete in the window; Details and Delete in the
        // menu-bar window; never Open, Show in Finder or Remove
        XCTAssertEqual(Presenter.artifactActs(received, window: true), [.preview, .details, .save, .use, .delete])
        XCTAssertEqual(Presenter.artifactActs(received, window: false), [.details, .delete])
        XCTAssertEqual(Presenter.artifactPrimary(received, window: true), .preview)
        XCTAssertEqual(Presenter.artifactPrimary(received, window: false), .details)
        XCTAssertFalse(Presenter.artifactActs(received, window: true).contains(.open))
        XCTAssertFalse(Presenter.artifactActs(received, window: true).contains(.reveal))
        // a received "app" has no address to open
        var receivedApp = l[3]
        receivedApp.origin = "shared"
        XCTAssertNil(receivedApp.appAddress)
        XCTAssertFalse(Presenter.artifactActs(receivedApp, window: true).contains(.open))
        // own items: Open first; Preview in the window only; never Preview for an app
        XCTAssertEqual(Presenter.artifactActs(ownPicture, window: true), [.open, .preview, .reveal, .remove])
        XCTAssertEqual(Presenter.artifactActs(ownPicture, window: false), [.open, .reveal, .remove])
        XCTAssertEqual(Presenter.artifactActs(l[3], window: true), [.open, .reveal, .remove])
        XCTAssertEqual(Presenter.artifactPrimary(l[3], window: false), .open)
        // an app address that is not Turtle's own (another host) is not opened as an app
        var remote = l[3]
        remote.url = "http://example.com/"
        XCTAssertNil(remote.appAddress)
    }

    func testPaging() throws {
        let items = (0..<21).map { Artifact(id: "a\($0)") }
        let p = ArtifactList.page(ArtifactList(artifacts: items), 20)       // asked for 21, show 20
        XCTAssertEqual(p.items.count, 20)
        XCTAssertTrue(p.more)
        let all = ArtifactList.page(ArtifactList(artifacts: Array(items.prefix(20))), 20)
        XCTAssertEqual(all.items.count, 20)
        XCTAssertFalse(all.more)
        XCTAssertTrue(ArtifactList.page(ArtifactList(artifacts: [], more: true), 20).more)   // the toolkit's own word
        XCTAssertFalse(ArtifactList.page(ArtifactList(artifacts: []), 20).more)
    }

    func testArgumentsAndEmptyWords() {
        XCTAssertEqual(Toolkit.artifactsArguments(), ["turtle", "artifacts", "--json"])
        XCTAssertEqual(Toolkit.artifactsArguments(limit: 21, which: .shared),
                       ["turtle", "artifacts", "--json", "--limit", "21", "--which", "shared"])
        XCTAssertEqual(Toolkit.artifactsArguments(limit: 21, which: .mine),
                       ["turtle", "artifacts", "--json", "--limit", "21", "--which", "mine"])
        XCTAssertEqual(ArtifactFilter.allCases.map(\.title), ["All", "Mine", "Shared with me"])
        XCTAssertEqual(Presenter.artifactsEmpty(.mine, name: "Shelly"),
                       "When Shelly finishes a task, what it made shows here: a video, a picture, an app, a document.")
        XCTAssertTrue(Presenter.artifactsEmpty(.shared).hasPrefix("Nothing shared with you yet."))
    }

    func testPromoteAndDemoteReplies() throws {
        let ok = try JSONDecoder().decode(ArtifactReply.self, from: Data("""
        {"ok": true, "artifact": {"id": "p1", "kind": "document", "title": "notes.pdf", "path": "/Users/you/notes.pdf",
                                  "made_at": "2026-12-24T11:00:00Z", "origin": "own", "promoted": true,
                                  "why": "promoted", "exists": true}}
        """.utf8))
        XCTAssertEqual(ok.ok, true)
        XCTAssertEqual(ok.artifact?.promoted, true)
        let d = try JSONDecoder().decode(ArtifactReply.self, from: Data(#"{"ok": true}"#.utf8))
        XCTAssertEqual(d.ok, true)
        XCTAssertNil(d.artifact)
        // a refusal: exit 2 with the toolkit's sentence, shown as it is
        let refused = Toolkit.decodeReply(CommandResult(code: 2, out: "",
                                                        err: "a program or launcher cannot be an artifact",
                                                        timedOut: false), as: ArtifactReply.self)
        XCTAssertNil(refused.0)
        XCTAssertEqual(refused.1, "A program or launcher cannot be an artifact")
    }

    func testStateCarriesArtifactsTotal() throws {
        let s = try AppState.decode(Data(#"{"v": 1, "files_total": 300, "artifacts_total": 4}"#.utf8))
        XCTAssertEqual(s.artifactsTotal, 4)
    }
}
