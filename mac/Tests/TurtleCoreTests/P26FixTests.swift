import XCTest
@testable import TurtleCore

/// The P2.6 fix wave (CHECK_p26_swift + DESIGN_P2_6 "CONTRACT ADDENDUM"): refusal sentences, JSON from Python's
/// indented output, folder checks by the background turtle, files not looked at, loops' last-run reasons, Run Now
/// skipped, the Files badge's first count.
final class P26FixTests: XCTestCase {
    static func ok(_ out: String) -> CommandResult { CommandResult(code: 0, out: out, err: "", timedOut: false) }

    // M1: the real refusal format (lib/organism_common.py die: "[organism] error: <msg>", exit 2)
    func testRefusalLosesTheToolkitPrefix() {
        let r = CommandResult(code: 2, out: "", err: "[organism] error: a loop name is 1-60 characters\n", timedOut: false)
        XCTAssertEqual(r.message, "A loop name is 1-60 characters")
        XCTAssertEqual(Toolkit.decodeReply(r, as: LoopReply.self).1, "A loop name is 1-60 characters")
        let p = CommandResult(code: 2, out: "", err: "[organism] error: /Users/x is inside Library (app data); pick another\n",
                              timedOut: false)
        XCTAssertEqual(Toolkit.decodeReply(p, as: FolderList.self).1, "/Users/x is inside Library (app data); pick another")
        XCTAssertEqual(CommandResult.plain("model: no such model"), "Model: no such model")
        XCTAssertEqual(CommandResult.plain(""), "")
        XCTAssertEqual(CommandResult.plain("[organism] error: "), "")
    }

    // m1: Python prints json.dumps(indent=1): nested lines are indented; a stray line before it is not the answer
    func testDecodesIndentedJSONAfterAStrayLine() {
        let indented = "{\n \"folders\": [\n  {\n   \"path\": \"/Users/you/Taxes\",\n   \"access\": \"ok\"\n  }\n ],\n \"own\": \"/Users/you/Turtle\"\n}\n"
        XCTAssertEqual(Toolkit.decodeReply(Self.ok(indented), as: FolderList.self).0?.folders.count, 1)
        let (v, e) = Toolkit.decodeReply(Self.ok("warning: something minor\n" + indented), as: FolderList.self)
        XCTAssertNil(e)
        XCTAssertEqual(v?.own, "/Users/you/Turtle")
        // a line printed after the object still reads
        XCTAssertEqual(Toolkit.decodeReply(Self.ok(indented + "done\n"), as: FolderList.self).0?.folders.count, 1)
        // nothing readable: (nil, nil), the caller says so (not "Reading..." for ever)
        let (n, ne) = Toolkit.decodeReply(Self.ok("Traceback...\n  {broken\n"), as: LoopList.self)
        XCTAssertNil(n); XCTAssertNil(ne)
    }

    // M3/M4: who checked, checking, denied -> Privacy Settings
    func testFolderCheckedByTheBackgroundTurtle() throws {
        let j = """
        {"folders": [
          {"path": "/Users/you/Documents/Taxes", "label": "Taxes", "access": "ok", "checked_by": "turtle",
           "checked_at": "2026-12-14T10:00:00Z", "checking": false},
          {"path": "/Users/you/Desktop/Shots", "label": null, "access": "denied", "checked_by": "turtle",
           "checked_at": "2026-12-14T10:00:00Z", "checking": false},
          {"path": "/Users/you/Downloads/In", "label": "In", "access": "unknown", "checked_by": null, "checked_at": null,
           "checking": true},
          {"path": "/Users/you/Projects", "label": "Projects", "access": "ok", "checked_by": "here",
           "checked_at": "2026-12-14T10:00:00Z", "checking": false},
          {"path": "/Users/you/Old", "label": "Old", "access": "denied", "checked_by": "here", "checking": false}],
         "own": "/Users/you/Turtle"}
        """
        let f = try JSONDecoder().decode(FolderList.self, from: Data(j.utf8))
        XCTAssertTrue(f.checking)
        XCTAssertEqual(f.folders[0].checkedBy, "turtle")
        XCTAssertEqual(f.folders[0].checkedAt, "2026-12-14T10:00:00Z")
        XCTAssertNil(Presenter.folderAccess(f.folders[0]).text)
        let denied = Presenter.folderAccess(f.folders[1], name: "Shelly")
        XCTAssertTrue(denied.warn)
        XCTAssertEqual(denied.text, "macOS doesn't let Shelly open this folder while it works in the background, and "
                       + "won't ask again. Click Open Privacy Settings, switch on Coherent Turtle under Files and Folders, "
                       + "then click Check Access.")
        XCTAssertTrue(Presenter.folderNeedsPrivacySettings(f.folders[1]))
        XCTAssertEqual(Presenter.folderAccess(f.folders[2], name: "Shelly").text, "Checking whether Shelly can open it...")
        XCTAssertFalse(Presenter.folderAccess(f.folders[2]).warn)
        XCTAssertFalse(Presenter.folderNeedsPrivacySettings(f.folders[2]))
        XCTAssertEqual(Presenter.folderAccess(f.folders[3]).text,
                       "This app could open it. Turtle checks again once it is running in the background.")
        XCTAssertTrue(Presenter.folderAccess(f.folders[4]).text!.hasPrefix("macOS didn't let Turtle open this folder"))
        XCTAssertTrue(Presenter.folderNeedsPrivacySettings(f.folders[4]))
        XCTAssertEqual(f.folder("/Users/you/Desktop/Shots")?.access, "denied")
        XCTAssertNil(f.folder("/Users/you/Nowhere"))
        XCTAssertTrue(Presenter.privacySettingsURL.hasSuffix("Privacy_FilesAndFolders"))
        // an older toolkit without the new fields: not checking
        let old = try JSONDecoder().decode(FolderList.self, from: Data("{\"folders\": [{\"path\": \"/a\", \"access\": \"ok\"}]}".utf8))
        XCTAssertFalse(old.checking)
        XCTAssertNil(Presenter.folderAccess(old.folders[0]).text)
    }

    func testFolderCheckTimeoutIsLongEnough() {
        XCTAssertGreaterThanOrEqual(Toolkit.folderCheckTimeout, 60)
    }

    // M2: exists null = not looked at (0.2 M1: the same rule on artifacts)
    func testFileNotLookedAtIsThere() throws {
        let j = """
        {"v": 2, "artifacts": [
          {"id": "a", "path": "/Users/you/Documents/a.png", "kind": "image", "bytes": 10, "exists": null},
          {"id": "b", "path": "/Users/you/Turtle/b.png", "kind": "image", "exists": true},
          {"id": "c", "path": "/Users/you/Turtle/c.md", "kind": "document", "exists": false}]}
        """
        let f = try JSONDecoder().decode(ArtifactList.self, from: Data(j.utf8)).artifacts
        XCTAssertNil(f[0].exists)
        XCTAssertTrue(f[0].isThere)
        XCTAssertFalse(f[0].seenThere)                                  // no thumbnail read for it
        XCTAssertFalse(Presenter.artifactThumbnail(f[0], ownFolder: "/Users/you/Turtle"))
        XCTAssertEqual(Presenter.artifactMeta(f[0]), "Picture · 10 bytes")  // never "No longer there"
        XCTAssertTrue(f[1].seenThere)
        XCTAssertEqual(Presenter.artifactMeta(f[2]), "No longer there")
    }

    // M7: a done task that was refused a folder still offers Allow
    func testDoneTaskThatWantedAFolder() throws {
        let j = """
        {"v": 1, "requests": [{"id": "r1", "asked": "Sum my receipts", "state": "done", "reason_kind": "folder_not_granted",
           "needs_folder": "/Users/you/Documents/Taxes", "reason": "It wanted to use /Users/you/Documents/Taxes, which Turtle may not use."}],
         "results": [{"turn_id": "t1", "outcome": "ok", "reason": null, "reason_kind": "folder_not_granted",
           "needs_folder": "/Users/you/Documents/Taxes"}]}
        """
        let s = try AppState.decode(Data(j.utf8))
        XCTAssertEqual(Presenter.wantedFolder(s.requests?[0].needsFolder), "/Users/you/Documents/Taxes")
        XCTAssertFalse(s.results![0].failed)
        XCTAssertEqual(Presenter.wantedFolder(s.results?[0].needsFolder), "/Users/you/Documents/Taxes")
        XCTAssertNil(Presenter.wantedFolder(""))
        XCTAssertNil(Presenter.wantedFolder(nil))
        XCTAssertEqual(Presenter.folderWorkedAround("/Users/you/Documents/Taxes", name: "Shelly"),
                       "It finished, but it wanted to use Taxes, which Shelly may not use yet.")
    }

    // M8: why the last loop run did not finish
    func testLoopRowCarriesTheLastRunsReason() throws {
        let j = """
        {"loops": [
          {"id": "l-1", "name": "Receipts", "task": "Sum receipts", "every_min": 60, "on": true, "notify": false,
           "last_result": "failed", "last_reason": "Turtle may not use Taxes.", "last_reason_kind": "folder_not_granted",
           "last_needs_folder": "/Users/you/Documents/Taxes", "last_details": ["Operation not permitted"], "last_turn_id": "t9"},
          {"id": "l-2", "name": "Ok one", "task": "x", "every_min": 30, "last_result": "done", "last_reason": null,
           "last_reason_kind": "folder_not_granted", "last_needs_folder": "/Users/you/Desktop", "last_details": null},
          {"id": "l-3", "name": "Plain", "task": "y", "every_min": 30, "last_result": "done"}]}
        """
        let l = try JSONDecoder().decode(LoopList.self, from: Data(j.utf8)).loops
        XCTAssertTrue(l[0].lastFailed)
        XCTAssertEqual(l[0].lastReason, "Turtle may not use Taxes.")
        XCTAssertEqual(l[0].lastReasonKind, "folder_not_granted")
        XCTAssertEqual(l[0].lastDetails, ["Operation not permitted"])
        XCTAssertEqual(l[0].lastTurnId, "t9")
        XCTAssertEqual(l[0].lastWantedFolder, "/Users/you/Documents/Taxes")
        XCTAssertFalse(l[1].lastFailed)
        XCTAssertEqual(l[1].lastWantedFolder, "/Users/you/Desktop")      // finished, still offers Allow
        XCTAssertNil(l[2].lastWantedFolder)
        XCTAssertFalse(l[2].lastFailed)
    }

    // m4: Run Now while the previous run still waits
    func testRunNowSkipped() throws {
        let skipped = try JSONDecoder().decode(LoopReply.self, from: Data("""
        {"loop": {"id": "l-1", "last_result": "skipped_busy", "skipped": true}}
        """.utf8))
        XCTAssertTrue(Presenter.runNowSkipped(skipped))
        XCTAssertEqual(Presenter.runNowText(skipped), "Already waiting to run; not added again.")
        let started = try JSONDecoder().decode(LoopReply.self, from: Data("{\"loop\": {\"id\": \"l-1\", \"last_result\": \"queued\"}}".utf8))
        XCTAssertFalse(Presenter.runNowSkipped(started))
        XCTAssertEqual(Presenter.runNowText(started, name: "Shelly"), "Started. Shelly does it next.")
        XCTAssertFalse(Presenter.runNowSkipped(nil))
    }

    // m9: an install that never opened Artifacts starts counting from the first total it reads
    func testArtifactsSeenSeededFromTheFirstCount() {
        XCTAssertEqual(Presenter.seedArtifactsSeen(seen: nil, total: 7), 7)
        XCTAssertEqual(Presenter.seedArtifactsSeen(seen: 3, total: 7), 3)
        XCTAssertNil(Presenter.seedArtifactsSeen(seen: nil, total: nil))
        XCTAssertEqual(Presenter.artifactsNew(total: 9, seen: Presenter.seedArtifactsSeen(seen: nil, total: 7)), 2)
    }
}
