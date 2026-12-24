import XCTest
@testable import TurtleCore

/// 0.2 M2: received items, against core/turtle/quarantine.py's `received ... --json` contract, and the jail's rules.
final class ReceivedTests: XCTestCase {
    static let now = ISO8601DateFormatter().date(from: "2026-12-24T12:00:00Z")!

    static let listJSON = """
    {"v": 1, "items": [
      {"id": "r2", "kind": "document", "ext": "pdf", "title": "Menu for Saturday", "path": "/q/items/ab.pdf",
       "bytes": 81234, "sha256": "ab12", "made_at": "2026-12-24T10:00:00Z", "origin": "shared",
       "shared_by": {"name": "Bob\\u202E", "fingerprint": "7C1E02AB9F3D44E1A0B2C3D4E5F60718"}, "link": "L1",
       "note": "For the [party](https://x.example) \\u2066tonight\\u0007", "promoted": false, "why": "received",
       "exists": true},
      {"id": "r1", "kind": "app", "ext": "html", "title": "Snake", "path": "/q/items/cd.html", "made_at": "2026-12-23T09:00:00Z",
       "origin": "shared", "shared_by": {"name": "Ana"}, "opened_at": "2026-12-23T10:00:00Z", "exists": false},
      {"kind": "app", "title": "no id: skipped"}],
     "links": {"L1": {"name": "Bob", "today_bytes": 81234, "day_cap": 1073741824, "refused_today": 1,
                      "paused": false, "stored_bytes": 81234, "store_cap": 2147483648},
               "L2": {"name": "Zed", "paused": true, "paused_why": "you paused it"}},
     "refused": [{"t": "2026-12-24T09:00:00Z", "link": "L1", "name": "Bob", "title": "Holiday.dmg", "bytes": 900,
                  "reason": "disk images are not accepted"},
                 {"t": "2026-12-20T09:00:00Z", "link": "L2", "name": "Zed", "title": "x.exe", "reason": "programs are not accepted"},
                 {"t": "2026-12-10T09:00:00Z", "link": "L2", "name": "Zed", "title": "old", "reason": "too big"},
                 {"link": "L2", "title": "no time"}],
     "caps": {"artifact": 104857600, "link_day": 1073741824, "link_store": 2147483648, "total": 8589934592},
     "auto_receive": true}
    """

    func decode(_ j: String = ReceivedTests.listJSON) throws -> ReceivedList {
        try JSONDecoder().decode(ReceivedList.self, from: Data(j.utf8))
    }

    func testDecodesTheList() throws {
        let l = try decode()
        XCTAssertEqual(l.v, 1)
        XCTAssertEqual(l.items.map(\.id), ["r2", "r1"])
        let d = l.items[0]
        XCTAssertEqual(d.ext, "pdf")
        XCTAssertEqual(d.link, "L1")
        XCTAssertEqual(d.sha256, "ab12")
        XCTAssertTrue(d.isShared)
        XCTAssertNil(d.openedAt)
        XCTAssertEqual(l.items[1].openedAt, "2026-12-23T10:00:00Z")
        XCTAssertNil(l.items[1].link)
        XCTAssertEqual(l.links["L1"]?.dayCap, 1_073_741_824)
        XCTAssertEqual(l.links["L1"]?.refusedToday, 1)
        XCTAssertNil(l.links["L2"]?.todayBytes)
        XCTAssertEqual(l.links["L2"]?.pausedWhy, "you paused it")
        XCTAssertEqual(l.refused.count, 4)
        XCTAssertEqual(l.caps?.linkStore, 2_147_483_648)
        XCTAssertEqual(l.autoReceive, true)
        XCTAssertTrue(l.isPaused("L2"))
        XCTAssertFalse(l.isPaused("L1"))
        XCTAssertFalse(l.isPaused(nil))
        XCTAssertEqual(l.pausedLinks.map(\.id), ["L2"])
        // missing optionals: an empty object is an empty list, not a failure
        let e = try decode("{}")
        XCTAssertTrue(e.items.isEmpty && e.links.isEmpty && e.refused.isEmpty)
        XCTAssertNil(e.caps)
        XCTAssertNil(e.autoReceive)
        // the same fields come through the artifacts listing
        let a = try JSONDecoder().decode(ArtifactList.self, from: Data("""
        {"v": 2, "artifacts": [{"id": "r2", "kind": "table", "ext": "csv", "note": "hi", "link": "L9",
          "opened_at": "2026-12-24T10:00:00Z", "origin": "shared"}]}
        """.utf8)).artifacts[0]
        XCTAssertEqual([a.ext, a.note, a.link, a.openedAt], ["csv", "hi", "L9", "2026-12-24T10:00:00Z"])
    }

    func testReplies() throws {
        let s = try JSONDecoder().decode(ReceivedReply.self, from: Data(#"{"ok": true, "path": "/Users/you/Desktop/Menu.pdf"}"#.utf8))
        XCTAssertEqual(s.path, "/Users/you/Desktop/Menu.pdf")
        let u = try JSONDecoder().decode(ReceivedReply.self, from: Data(#"{"ok": true, "path": "/p", "safe_mode": true}"#.utf8))
        XCTAssertEqual(u.safeMode, true)
        let p = try JSONDecoder().decode(ReceivedReply.self, from: Data(#"{"ok": true, "removed": 3}"#.utf8))
        XCTAssertEqual(p.removed, 3)
        // a refusal (exit 2) comes back as the toolkit's own sentence
        let r = Toolkit.decodeReply(CommandResult(code: 2, out: "", err: "[organism] error: no received item r9\n", timedOut: false), as: ReceivedReply.self)
        XCTAssertNil(r.0)
        XCTAssertEqual(r.1, "No received item r9")
    }

    func testArguments() {
        XCTAssertEqual(Toolkit.receivedArguments("list"), ["turtle", "received", "list", "--json"])
        XCTAssertEqual(Toolkit.receivedArguments("save", ["r2", "/Users/you/Desktop/Menu.pdf"]),
                       ["turtle", "received", "save", "r2", "/Users/you/Desktop/Menu.pdf", "--json"])
        XCTAssertEqual(Toolkit.receivedUseArguments(id: "r2", message: "Summarise it --off"),
                       ["turtle", "received", "use", "r2", "--json", "--", "Summarise it --off"])
        XCTAssertEqual(Toolkit.receivedArguments(ReceivedLinkAct.purge.rawValue, ["L1"]),
                       ["turtle", "received", "purge-link", "L1", "--json"])
        XCTAssertEqual(ReceivedLinkAct.pause.rawValue, "pause-link")
        XCTAssertEqual(ReceivedLinkAct.resume.rawValue, "resume-link")
    }

    func testFingerprintShortened() {
        XCTAssertEqual(Received.shortFingerprint("7C1E02AB9F3D44E1A0B2C3D4E5F60718"), "7C1E02AB...0718")
        XCTAssertEqual(Received.shortFingerprint("7C1E02AB"), "7C1E02AB")             // short: whole
        XCTAssertEqual(Received.shortFingerprint("7C1E\u{202E}02AB<b>9F3D44E1A0B2"), "7C1E02AB...A0B2")
        XCTAssertNil(Received.shortFingerprint("\u{202E}"))
        XCTAssertNil(Received.shortFingerprint(nil))
        XCTAssertEqual(Received.cleanFingerprint("ab:cd-ef gh"), "ab:cd-efgh")
    }

    func testNoteAndNameSanitized() throws {
        let d = try decode().items[0]
        XCTAssertEqual(Presenter.sharedByName(d), "Bob")
        // plain text: control and direction characters gone; the markdown stays as characters (shown verbatim)
        XCTAssertEqual(Received.shownNote(d.note), "For the [party](https://x.example) tonight")
        XCTAssertEqual(Received.shownNote(String(repeating: "n", count: 900))?.count, 500)
        XCTAssertNil(Received.shownNote("\u{202E}\n"))
    }

    func testOpenerByKind() {
        for k in ["document", "image", "video", "audio", "table"] { XCTAssertEqual(Received.opener(k), .quickLook) }
        XCTAssertEqual(Received.opener("app"), .jail)
        XCTAssertEqual(Received.opener("other"), Received.Opener.none)
        XCTAssertEqual(Received.opener(nil), Received.Opener.none)
        XCTAssertEqual(Received.opener("program"), Received.Opener.none)
        // on a card: an app goes to the jail, never Quick Look; a missing one only Details/Delete
        let app = Artifact(id: "r1", kind: "app", path: "/q/items/cd.html", origin: "shared", exists: true, ext: "html")
        XCTAssertEqual(Presenter.artifactActs(app, window: true), [.jail, .details, .save, .use, .delete])
        XCTAssertEqual(Presenter.artifactPrimary(app, window: true), .jail)
        XCTAssertFalse(Presenter.artifactActs(app, window: true).contains(.preview))
        var gone = app
        gone.exists = false
        XCTAssertEqual(Presenter.artifactActs(gone, window: true), [.details, .delete])
        XCTAssertEqual(Presenter.artifactPrimary(gone, window: true), .details)
        let other = Artifact(id: "r3", kind: "hologram", path: "/q/items/x.bin", origin: "shared")
        XCTAssertEqual(Presenter.artifactActs(other, window: true), [.details, .save, .use, .delete])
        XCTAssertEqual(Presenter.artifactPrimary(other, window: true), .details)
    }

    func testContentPolicy() {
        let p = ReceivedJail.contentSecurityPolicy
        XCTAssertEqual(p, "default-src 'self' 'unsafe-inline' data: blob:; connect-src 'none'; form-action 'none'; "
                       + "frame-src 'none'; object-src 'none'; base-uri 'none'")
        let h = ReceivedJail.headers(mime: "text/html", length: 12)
        XCTAssertEqual(h["Content-Security-Policy"], p)
        XCTAssertEqual(h["Content-Type"], "text/html")
        XCTAssertEqual(h["Content-Length"], "12")
        XCTAssertEqual(h["X-Content-Type-Options"], "nosniff")
        XCTAssertEqual(h["X-DNS-Prefetch-Control"], "off")
        XCTAssertEqual(ReceivedJail.mimeType(ext: "html"), "text/html")
        XCTAssertEqual(ReceivedJail.mimeType(ext: "HTM"), "text/html")
        XCTAssertEqual(ReceivedJail.mimeType(ext: "svg"), "image/svg+xml")
        XCTAssertNil(ReceivedJail.mimeType(ext: "js"))
        XCTAssertNil(ReceivedJail.mimeType(ext: nil))
    }

    func testRuleListJSON() throws {
        let v = try JSONSerialization.jsonObject(with: Data(ReceivedJail.ruleListJSON.utf8))
        let rules = try XCTUnwrap(v as? [[String: [String: String]]])
        XCTAssertEqual(rules.count, 2)
        XCTAssertEqual(rules[0]["trigger"]?["url-filter"], ".*")
        XCTAssertEqual(rules[0]["action"]?["type"], "block")
        XCTAssertEqual(rules[1]["trigger"]?["url-filter"], "^turtle-received:")
        XCTAssertEqual(rules[1]["action"]?["type"], "ignore-previous-rules")
        XCTAssertTrue(ReceivedJail.noPeerConnections.contains("RTCPeerConnection"))
        XCTAssertTrue(ReceivedJail.noPeerConnections.contains("contentWindow"))
    }

    func testNavigationRule() {
        let host = ReceivedJail.newHost()
        XCTAssertNotEqual(host, ReceivedJail.newHost())                 // a fresh origin for every open
        XCTAssertTrue(host.allSatisfy { $0.isLetter || $0.isNumber || $0 == "-" })
        let own = ReceivedJail.url(host: host)
        XCTAssertEqual(own?.absoluteString, "turtle-received://\(host)/")
        XCTAssertTrue(ReceivedJail.navigationAllowed(own, host: host, firstLoadDone: false))
        XCTAssertTrue(ReceivedJail.serves(own, host: host))
        let no = ["http://example.com/", "https://example.com/", "file:///etc/passwd", "data:text/html,hi",
                  "javascript:alert(1)", "blob:turtle-received://\(host)/x", "about:blank",
                  "turtle-received://other/", "turtle-received://\(host)/other", "turtle-received://\(host)/?q=1",
                  "turtle-received://\(host):8080/", "turtle-received://u@\(host)/", "http://127.0.0.1:8123/"]
        for s in no {
            XCTAssertFalse(ReceivedJail.navigationAllowed(URL(string: s), host: host, firstLoadDone: false), s)
            XCTAssertFalse(ReceivedJail.navigationAllowed(URL(string: s), host: host, firstLoadDone: true), s)
        }
        XCTAssertFalse(ReceivedJail.navigationAllowed(nil, host: host, firstLoadDone: false))
        // the first load is exactly the address; after it only a jump inside the page
        let frag = URL(string: "turtle-received://\(host)/#level-2")
        XCTAssertFalse(ReceivedJail.navigationAllowed(frag, host: host, firstLoadDone: false))
        XCTAssertTrue(ReceivedJail.navigationAllowed(frag, host: host, firstLoadDone: true))
    }

    func testRefusedInSevenDays() throws {
        let l = try decode()
        let recent = l.recentRefusals(now: Self.now)
        XCTAssertEqual(recent.map(\.title), ["Holiday.dmg", "x.exe"])        // 14 days old and no time: left out
        XCTAssertEqual(Received.refusedLine(recent.count), "2 items were refused")
        XCTAssertEqual(Received.refusedLine(1), "1 item was refused")
        XCTAssertNil(Received.refusedLine(0))
        XCTAssertEqual(Received.refusalLine(recent[0], now: Self.now),
                       "3 h ago · from Bob · Holiday.dmg: disk images are not accepted")
        let odd = ReceivedList.Refusal(t: "2026-12-24T11:00:00Z", name: "\u{202E}", title: nil, reason: "x\u{0007}y")
        XCTAssertEqual(Received.refusalLine(odd, now: Self.now), "1 h ago · from another turtle · an item: x y")
    }

    func testSuggestedName() {
        XCTAssertEqual(Received.suggestedName(title: "Menu for Saturday", ext: "pdf"), "Menu for Saturday.pdf")
        XCTAssertEqual(Received.suggestedName(title: "menu.PDF", ext: "pdf"), "menu.pdf")
        XCTAssertEqual(Received.suggestedName(title: "a/b:c", ext: "png"), "a-b-c.png")
        XCTAssertEqual(Received.suggestedName(title: "..hidden", ext: "txt"), "hidden.txt")
        XCTAssertEqual(Received.suggestedName(title: "Invoice\u{202E}fdp.exe", ext: "pdf"), "Invoicefdp.exe.pdf")
        XCTAssertEqual(Received.suggestedName(title: nil, ext: "e.x/e"), "Shared item.exe")
        XCTAssertEqual(Received.suggestedName(title: "x", ext: nil), "x")
    }

    func testReadFileRefusesLinksAndFolders() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("rcv-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let f = dir.appendingPathComponent("a.html")
        try Data("<p>hi</p>".utf8).write(to: f)
        let ok = ReceivedJail.readFile(f.path)
        XCTAssertEqual(ok.0, Data("<p>hi</p>".utf8))
        XCTAssertNil(ok.1)
        let link = dir.appendingPathComponent("l.html")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: f)
        XCTAssertNil(ReceivedJail.readFile(link.path).0)
        XCTAssertNotNil(ReceivedJail.readFile(link.path).1)
        XCTAssertNil(ReceivedJail.readFile(dir.path).0)
        XCTAssertNil(ReceivedJail.readFile(dir.appendingPathComponent("none").path).0)
        XCTAssertNil(ReceivedJail.readFile(f.path, max: 3).0)
    }

    func testMayOpenOnlyWithThePeerConnectionSwitch() {
        XCTAssertTrue(ReceivedJail.mayOpen(availableSetters: ["_setPeerConnectionEnabled:"]))
        XCTAssertTrue(ReceivedJail.mayOpen(availableSetters: Set(["_setPeerConnectionEnabled:"] + ReceivedJail.optionalMediaSetters)))
        XCTAssertFalse(ReceivedJail.mayOpen(availableSetters: []))
        XCTAssertFalse(ReceivedJail.mayOpen(availableSetters: Set(ReceivedJail.optionalMediaSetters)))
        XCTAssertFalse(ReceivedJail.mayOpen(availableSetters: ["setPeerConnectionEnabled:"]))
    }

    func testProbeVerdict() {
        let good = #"{"main":"undefined","webkit":"undefined","frame":"undefined","frame0":"undefined","fetch":"blocked"}"#
        XCTAssertTrue(ReceivedJail.probeVerdict(good).ok)
        XCTAssertTrue(ReceivedJail.probeVerdict(#"{"main":"undefined","webkit":"undefined","frame":"threw","frame0":"no-frame","fetch":"blocked"}"#).ok)
        let rtc = ReceivedJail.probeVerdict(#"{"main":"function","webkit":"undefined","frame":"undefined","frame0":"function","fetch":"blocked"}"#)
        XCTAssertFalse(rtc.ok)
        XCTAssertEqual(rtc.why, "main=function, frame0=function")
        XCTAssertFalse(ReceivedJail.probeVerdict(#"{"main":"undefined","webkit":"undefined","frame":"undefined","frame0":"undefined","fetch":"loaded"}"#).ok)
        XCTAssertFalse(ReceivedJail.probeVerdict(#"{"main":"undefined"}"#).ok)       // missing keys fail
        XCTAssertFalse(ReceivedJail.probeVerdict("probe").ok)
        XCTAssertFalse(ReceivedJail.probeVerdict(nil).ok)
        XCTAssertTrue(ReceivedJail.probeHTML.contains("document.title = JSON.stringify(r)"))
    }

    func testPlainWords() {
        XCTAssertFalse(Received.keptApart.lowercased().contains("quarantine"))
        XCTAssertEqual(Received.keptApartLine(Artifact(id: "d", kind: "document", origin: "shared")), Received.keptApart)
        XCTAssertEqual(Received.keptApartLine(Artifact(id: "a", kind: "app", origin: "shared")), Received.keptApartApp)
        XCTAssertTrue(Received.useWarning(name: "Shelly").hasPrefix("Shelly will work on this in safe mode"))
    }
}
