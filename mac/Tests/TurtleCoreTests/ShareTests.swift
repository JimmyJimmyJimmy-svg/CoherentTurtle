import XCTest
@testable import TurtleCore

/// 0.2 M3: sharing, against core/mesh/share.py's `mesh share ... --json` contract.
final class ShareTests: XCTestCase {
    static let now = ISO8601DateFormatter().date(from: "2026-12-24T12:00:00Z")!

    static let prepareJSON = """
    {"artifact": {"id": "a5", "title": "Harbour at dawn", "kind": "image", "ext": "jpg", "bytes": 2412000,
      "file": "harbour.jpg", "real_path": "/Users/you/Turtle/pictures/harbour.jpg", "origin": "own"},
     "details": {"found": ["location", "camera"], "removed": ["location", "camera"], "kept": ["date\\u202E taken"]},
     "bytes_after": 2398110, "can_send": true,
     "recipients": [{"id": "l-ann", "name": "Ann", "can": false,
                     "why_not": "Ann runs an older Turtle that can't receive shared items (it needs 0.2).",
                     "today_left": 1073741824, "queued": 0},
                    {"id": "l-bob", "name": "Bob", "can": true, "today_left": 1000, "queued": 2},
                    {"name": "no id: skipped", "can": true}],
     "caps": {"artifact": 104857600, "link_day": 1073741824},
     "leaves": ["A copy of the file"], "they_can": ["Preview it"], "they_cannot": ["Reach your Mac"]}
    """

    static let listJSON = """
    {"v": 1,
     "out": [{"offer": "o2", "artifact": "a5", "title": "Harbour", "kind": "image", "bytes": 10, "to": "l-bob",
              "name": "Bob", "state": "sending", "state_words": "Sending", "at": "2026-12-24T11:58:00Z"},
             {"offer": "o1", "artifact": "a5", "to": "l-cy", "name": "Cy", "state": "delivered",
              "state_words": "Delivered", "at": "2026-12-24T10:00:00Z", "delete_asked": "2026-12-24T11:00:00Z"},
             {"offer": "o0", "artifact": "a9", "name": "Cy", "state": "delivered", "state_words": "Delivered"},
             {"artifact": "no offer: skipped"}],
     "in": [{"offer": "l-bob:i3", "from": "l-bob", "name": "Bob\\u202E", "fingerprint": "7C1E", "title": "Plan.pdf",
             "note": "see [page 2](https://x.example)", "kind": "document", "bytes": 512000, "state": "ask",
             "state_words": "Waiting for you", "progress": 0, "at": "2026-12-24T11:57:00Z"},
            {"offer": "l-cy:i2", "from": "l-cy", "name": "Cy", "title": "Video.mp4", "bytes": 48000000,
             "state": "fetching", "state_words": "Arriving", "progress": 0.42, "at": "2026-12-24T11:50:00Z"},
            {"offer": "l-cy:i1", "name": "Cy", "title": "Notes.txt", "state": "withdrawn",
             "state_words": "Withdrawn by the sender", "at": "2026-12-23T11:00:00Z"},
            {"offer": "l-cy:i0", "name": "Cy", "title": "Old.txt", "state": "refused", "why": "too big",
             "at": "2026-12-10T11:00:00Z"},
            {"offer": "l-dee:i9", "name": "Dee", "title": "Done.png", "state": "received", "item": "r7",
             "progress": 1, "at": "2026-12-24T09:00:00Z"}],
     "links": {"l-bob": {"name": "Bob", "ask_first": true, "reads_shares": true},
               "l-cy": {"name": "Cy"}},
     "auto_receive": false, "active": true}
    """

    func prepare(_ j: String = ShareTests.prepareJSON) throws -> SharePrepare {
        try JSONDecoder().decode(SharePrepare.self, from: Data(j.utf8))
    }

    func list(_ j: String = ShareTests.listJSON) throws -> ShareList {
        try JSONDecoder().decode(ShareList.self, from: Data(j.utf8))
    }

    // MARK: decoding

    func testDecodesPrepare() throws {
        let p = try prepare()
        XCTAssertEqual(p.artifact.id, "a5")
        XCTAssertEqual(p.artifact.realPath, "/Users/you/Turtle/pictures/harbour.jpg")
        XCTAssertEqual(p.details.removed, ["location", "camera"])
        XCTAssertEqual(p.bytesAfter, 2398110)
        XCTAssertTrue(p.canSend)
        XCTAssertNil(p.whyNot)
        XCTAssertEqual(p.recipients.map(\.id), ["l-ann", "l-bob"])
        XCTAssertEqual(p.recipients[1].queued, 2)
        XCTAssertEqual(p.recipients[1].todayLeft, 1000)
        XCTAssertEqual(p.caps?.linkDay, 1073741824)
        XCTAssertEqual(p.theyCannot, ["Reach your Mac"])
    }

    func testPrepareWithOnlyTheBareMinimum() throws {
        let p = try prepare(#"{"can_send": false, "why_not": "Programs can't be shared."}"#)
        XCTAssertFalse(p.canSend)
        XCTAssertEqual(p.whyNot, "Programs can't be shared.")
        XCTAssertNil(p.artifact.id)
        XCTAssertEqual(p.details, SharePrepare.Details())
        XCTAssertTrue(p.recipients.isEmpty)
        XCTAssertTrue(p.leaves.isEmpty)
        let e = try prepare("{}")
        XCTAssertFalse(e.canSend)
        XCTAssertNil(e.bytesAfter)
    }

    func testDecodesList() throws {
        let l = try list()
        XCTAssertEqual(l.v, 1)
        XCTAssertEqual(l.out.map(\.offer), ["o2", "o1", "o0"])
        XCTAssertEqual(l.out[1].deleteAsked, "2026-12-24T11:00:00Z")
        XCTAssertEqual(l.incoming.count, 5)
        XCTAssertEqual(l.incoming[1].progress, 0.42)
        XCTAssertEqual(l.incoming[4].item, "r7")
        XCTAssertEqual(l.links["l-bob"]?.askFirst, true)
        XCTAssertNil(l.links["l-cy"]?.askFirst)
        XCTAssertEqual(l.autoReceive, false)
        XCTAssertEqual(l.active, true)
        let e = try list("{}")
        XCTAssertTrue(e.out.isEmpty && e.incoming.isEmpty && e.links.isEmpty)
        XCTAssertNil(e.active)
    }

    func testDecodesSendAndOK() throws {
        let r = try JSONDecoder().decode(ShareSendReply.self, from: Data(#"""
        {"offers": [{"offer": "o9", "to": "l-bob", "name": "Bob", "state": "queued"}]}
        """#.utf8))
        XCTAssertEqual(r.offers.first?.state, "queued")
        XCTAssertEqual(Share.sentLine(r, fallback: "x"), "Sharing with Bob")
        let empty = try JSONDecoder().decode(ShareSendReply.self, from: Data("{}".utf8))
        XCTAssertEqual(Share.sentLine(empty, fallback: "Ann"), "Sharing with Ann")
        let ok = try JSONDecoder().decode(ShareOK.self, from: Data(#"{"ok": true, "ask_first": false}"#.utf8))
        XCTAssertEqual(ok.askFirst, false)
    }

    // MARK: arguments

    func testArguments() {
        XCTAssertEqual(Share.prepareArgs("a5", keepDetails: false), ["share", "prepare", "a5"])
        XCTAssertEqual(Share.prepareArgs("a5", keepDetails: true), ["share", "prepare", "a5", "--keep-details"])
        XCTAssertEqual(Share.sendArgs("a5", to: "l-bob", note: "  ", keepDetails: false, seen: "ab12"),
                       ["share", "send", "a5", "--to", "l-bob", "--seen", "ab12"])
        XCTAssertEqual(Share.sendArgs("a5", to: "l-bob", note: "Hi --off", keepDetails: true, seen: "ab12"),
                       ["share", "send", "a5", "--to", "l-bob", "--seen", "ab12", "--note", "Hi --off",
                        "--keep-details"])
        XCTAssertEqual(Share.listArgs, ["share", "list"])
        XCTAssertEqual(Share.answerArgs("l-bob:i3", accept: true), ["share", "accept", "l-bob:i3"])
        XCTAssertEqual(Share.answerArgs("l-bob:i3", accept: false), ["share", "decline", "l-bob:i3"])
        XCTAssertEqual(Share.withdrawArgs("o2", delete: false), ["share", "withdraw", "o2"])
        XCTAssertEqual(Share.withdrawArgs("o1", delete: true), ["share", "withdraw", "o1", "--delete"])
        XCTAssertEqual(Share.askFirstArgs("l-bob", on: true), ["share", "ask-first", "l-bob", "on"])
        XCTAssertEqual(Share.askFirstArgs("l-bob", on: false), ["share", "ask-first", "l-bob", "off"])
    }

    // MARK: the Share sheet

    func testRecipients() throws {
        let p = try prepare()
        XCTAssertEqual(Share.defaultRecipient(p, current: nil), "l-bob")
        XCTAssertEqual(Share.defaultRecipient(p, current: "l-ann"), "l-bob")      // can't receive: not kept
        XCTAssertEqual(Share.defaultRecipient(p, current: "l-bob"), "l-bob")
        XCTAssertNil(Share.noRecipientHint(p))
        XCTAssertEqual(Share.recipientLine(p.recipients[0]), "Ann (can't receive now)")
        XCTAssertEqual(Share.recipientLine(p.recipients[1]), "Bob")
        XCTAssertNil(Share.sendProblem(p, recipient: "l-bob", note: "hi"))
        XCTAssertEqual(Share.sendProblem(p, recipient: "l-ann", note: ""),
                       "Ann runs an older Turtle that can't receive shared items (it needs 0.2).")
        XCTAssertEqual(Share.sendProblem(p, recipient: nil, note: ""), "Choose a turtle to share with.")
    }

    func testNobodyCanReceive() throws {
        let one = try prepare(#"{"can_send": true, "recipients": [{"id": "x", "name": "Ann", "can": false, "why_not": "Ann needs 0.2."}]}"#)
        XCTAssertNil(Share.defaultRecipient(one, current: nil))
        XCTAssertEqual(Share.noRecipientHint(one), "Ann needs 0.2.")
        XCTAssertEqual(Share.sendProblem(one, recipient: nil, note: ""), "Ann needs 0.2.")
        let none = try prepare(#"{"can_send": true, "recipients": []}"#)
        XCTAssertEqual(Share.noRecipientHint(none),
                       "No linked turtle yet. Link with a turtle in Settings > Turtle mesh, then share with it.")
        let two = try prepare(#"{"can_send": true, "recipients": [{"id": "x", "can": false}, {"id": "y", "can": false}]}"#)
        XCTAssertEqual(Share.noRecipientHint(two), "None of your linked turtles can receive this now. Each one says why in the list.")
        let refused = try prepare(#"{"can_send": false, "why_not": "Too big.", "recipients": [{"id": "y", "can": true}]}"#)
        XCTAssertEqual(Share.sendProblem(refused, recipient: "y", note: ""), "Too big.")
    }

    func testNoteBytes() throws {
        XCTAssertEqual(Share.bytesLeft(""), 500)
        XCTAssertEqual(Share.bytesLeft("é"), 498)                       // bytes, not characters
        XCTAssertEqual(Share.bytesLeft(String(repeating: "a", count: 501)), -1)
        let p = try prepare()
        XCTAssertEqual(Share.sendProblem(p, recipient: "l-bob", note: String(repeating: "ü", count: 251)),
                       "The note is too long by 2.")
        XCTAssertNil(Share.sendProblem(p, recipient: "l-bob", note: String(repeating: "ü", count: 250)))
    }

    func testWhatLeavesLines() throws {
        let p = try prepare()
        XCTAssertEqual(Share.fileLine(p), "harbour.jpg · 2.4 MB")
        XCTAssertEqual(Share.removedLine(p), "Hidden details removed: location, camera")
        XCTAssertEqual(Share.keptLine(p), "Kept (can't be removed from this kind of file): date taken")
        XCTAssertNil(Share.realPathNote(p, cardPath: "/Users/you/Turtle/pictures/./harbour.jpg"))
        XCTAssertEqual(Share.realPathNote(p, cardPath: "/Users/you/Desktop/harbour.jpg"),
                       "The file that leaves is /Users/you/Turtle/pictures/harbour.jpg")
        let bare = try prepare(#"{"can_send": true, "artifact": {"title": "Plan"}}"#)
        XCTAssertEqual(Share.fileLine(bare), "Plan")
        XCTAssertNil(Share.removedLine(bare))
        XCTAssertNil(Share.keptLine(bare))
        XCTAssertNil(Share.realPathNote(bare, cardPath: "/x"))
    }

    func testCanShare() {
        let own = Artifact(id: "a", kind: "image", path: "/x.png", origin: "own")
        let got = Artifact(id: "b", kind: "document", path: "/q/b.pdf", origin: "shared")
        let gone = Artifact(id: "c", path: "/y", exists: false)
        XCTAssertTrue(Share.canShare(own, window: true))
        XCTAssertTrue(Share.canShare(got, window: true))                 // reshare
        XCTAssertFalse(Share.canShare(own, window: false))               // never from the menu-bar panel
        XCTAssertFalse(Share.canShare(gone, window: true))
    }

    /// 0.2.0-test.9 (owner 2026-12-25): the visible Share control on every card of All, Mine and Shared with me;
    /// never hidden; off with why for what safe mode made and what is gone.
    func testVisibleShareOnEveryCard() {
        let own = Artifact(id: "a", kind: "image", path: "/x.png", origin: "own")
        let app = Artifact(id: "p", kind: "app", url: "http://127.0.0.1:8123/", origin: "own")
        let got = Artifact(id: "b", kind: "document", path: "/q/b.pdf", origin: "shared")
        let held = Artifact(id: "h", kind: "document", path: "/t/h.md", origin: "own", safeMode: true)
        let gone = Artifact(id: "c", path: "/y", exists: false)
        let heldGone = Artifact(id: "d", path: "/z", exists: false, safeMode: true)
        for a in [own, app, got, held, gone, heldGone] {
            XCTAssertFalse(Share.cardShareHelp(a).isEmpty, "\(a.id): the control always says something")
        }
        XCTAssertEqual(Share.cardShare(own), .on)
        XCTAssertEqual(Share.cardShare(app), .on)                  // the sheet says if this kind can't go
        XCTAssertEqual(Share.cardShare(got), .on)                  // reshare
        XCTAssertEqual(Share.cardShare(held), .off(Share.heldShareWhy))
        XCTAssertEqual(Share.cardShare(gone), .off(Share.goneShareWhy))
        XCTAssertEqual(Share.cardShare(heldGone), .off(Share.heldShareWhy))   // safe mode is the reason that matters
        XCTAssertTrue(Share.heldShareWhy.contains("safe mode"))
        XCTAssertEqual(Share.cardShareHelp(held), Share.heldShareWhy)
        XCTAssertEqual(Share.cardShareHelp(own), "Share it with a turtle you are linked with")
    }

    /// With no linked turtle the sheet still opens and explains how to link (the button is not hidden for it).
    func testNoTurtleLinkedStillExplains() throws {
        let p = try prepare(#"{"can_send": true, "artifact": {"title": "Plan"}, "recipients": []}"#)
        XCTAssertEqual(Share.noRecipientHint(p),
                       "No linked turtle yet. Link with a turtle in Settings > Turtle mesh, then share with it.")
        XCTAssertEqual(Share.cardShare(Artifact(id: "a", path: "/x")), .on)
    }

    // MARK: out and in

    func testOutgoingRows() throws {
        let l = try list()
        let rows = Share.outgoing(l, artifact: "a5")
        XCTAssertEqual(rows.map(\.offer), ["o2", "o1"])
        XCTAssertTrue(Share.canWithdraw(rows[0]))
        XCTAssertFalse(Share.canAskDelete(rows[0]))
        XCTAssertFalse(Share.canWithdraw(rows[1]))
        XCTAssertFalse(Share.canAskDelete(rows[1]))                       // already asked
        XCTAssertTrue(Share.canAskDelete(Share.outgoing(l, artifact: "a9")[0]))
        XCTAssertEqual(Share.outLine(rows[0]), "Bob · Sending")
        XCTAssertEqual(Share.outLine(rows[1]), "Cy · Delivered · you asked them to delete it")
        var r = ShareList.Out(offer: "x", artifact: "a", name: nil, state: "refused", stateWords: "Refused")
        r.why = "too big"
        XCTAssertEqual(Share.outLine(r), "a turtle · Refused: too big")
        XCTAssertTrue(Share.outgoing(nil, artifact: "a5").isEmpty)
    }

    func testIncomingCardsAndLines() throws {
        let l = try list()
        let cards = Share.incomingCards(l)
        XCTAssertEqual(cards.map(\.offer), ["l-bob:i3", "l-cy:i2"])
        XCTAssertEqual(Share.cardLine(cards[0]), "Bob wants to share Plan.pdf (512.0 KB)")
        XCTAssertEqual(Share.cardLine(cards[1]), "Cy is sharing Video.mp4 (48.0 MB)")
        XCTAssertEqual(Share.progress(cards[1]), 0.42)
        XCTAssertEqual(Share.progress(ShareList.In(offer: "z", name: nil, title: nil, state: "fetching", progress: 3)), 1)
        let ended = Share.incomingEnded(l, now: Self.now)
        XCTAssertEqual(ended.map(\.offer), ["l-cy:i1"])                     // the refusal is 14 days old
        XCTAssertEqual(Share.endedLine(ended[0], now: Self.now),
                       "yesterday · Notes.txt from Cy · Withdrawn by the sender")
    }

    // MARK: notices

    func testNotificationPlanner() throws {
        var seen = ShareSeen()
        let l = try list()
        XCTAssertTrue(SharePlanner.plan(l, seen: &seen).isEmpty)            // the first read only records
        XCTAssertTrue(seen.primed)
        XCTAssertTrue(SharePlanner.plan(l, seen: &seen).isEmpty)            // already seen

        // a new row waiting for Accept, a new row on its way
        var l2 = l
        l2.incoming.insert(ShareList.In(offer: "l-bob:i4", name: "Bob", title: "Menu.pdf", state: "ask"), at: 0)
        l2.incoming.insert(ShareList.In(offer: "l-cy:i5", name: "Cy", title: "Clip.mov", state: "fetching"), at: 0)
        let p2 = SharePlanner.plan(l2, seen: &seen)
        XCTAssertEqual(p2.map(\.phase), [.ask, .arriving])                  // oldest first
        XCTAssertEqual(p2[0].words.title, "Bob wants to share Menu.pdf with you")
        XCTAssertEqual(p2[1].words.title, "Cy is sharing Clip.mov with you")
        XCTAssertTrue(SharePlanner.plan(l2, seen: &seen).isEmpty)

        // accepted (ask -> fetching): the person did that, no notice; then both turned received
        var l3 = l2
        l3.incoming[1].state = "fetching"
        XCTAssertTrue(SharePlanner.plan(l3, seen: &seen).isEmpty)
        l3.incoming[0].state = "received"
        l3.incoming[1].state = "received"
        let p3 = SharePlanner.plan(l3, seen: &seen)
        XCTAssertEqual(p3.map(\.offer), ["l-bob:i4", "l-cy:i5"])
        XCTAssertEqual(p3.map(\.phase), [.received, .received])
        XCTAssertEqual(p3[1].words.title, "Cy shared Clip.mov with you")
        XCTAssertTrue(SharePlanner.plan(l3, seen: &seen).isEmpty)

        // a row first seen already received (it arrived between two reads); a refused one is not told
        var l4 = l3
        l4.incoming.insert(ShareList.In(offer: "l-dee:i6", name: "Dee\u{202E}", title: nil, state: "received"), at: 0)
        l4.incoming.insert(ShareList.In(offer: "l-dee:i7", name: "Dee", title: "x.dmg", state: "refused"), at: 0)
        let p4 = SharePlanner.plan(l4, seen: &seen)
        XCTAssertEqual(p4.map(\.offer), ["l-dee:i6"])
        XCTAssertEqual(p4[0].words.title, "Dee shared an item with you")

        // rows the toolkit no longer lists are forgotten
        XCTAssertNotNil(seen.told["l-bob:i3"])
        _ = SharePlanner.plan(ShareList(), seen: &seen)
        XCTAssertTrue(seen.told.isEmpty)
    }

    func testSharesSeenIsOptionalInAppConfig() throws {
        let old = try JSONDecoder().decode(AppConfig.self, from: Data(#"{"createdByApp": false, "startAtLogin": true, "firstRunDone": true, "seen": {"turns": [], "decisions": [], "notices": [], "problems": {}, "primed": true}}"#.utf8))
        XCTAssertNil(old.sharesSeen)
        var c = AppConfig()
        var s = ShareSeen()
        s.primed = true
        s.told = ["l-bob:i3": "ask"]
        c.sharesSeen = s
        let back = try JSONDecoder().decode(AppConfig.self, from: JSONEncoder().encode(c))
        XCTAssertEqual(back.sharesSeen, s)
        XCTAssertEqual(NotificationPlanner.words(.shared(SharePost(phase: .ask, offer: "o", name: "Bob", title: "Plan")))
                       .title, "Bob wants to share Plan with you")
    }

    // MARK: how often to look

    func testPollCadence() {
        let quiet = (1...24).filter { SharePoll.syncDue(tick: $0, active: false, syncing: false) }
        XCTAssertEqual(quiet, [1, 13])                                       // about once a minute
        let busy = (1...8).filter { SharePoll.syncDue(tick: $0, active: true, syncing: false) }
        XCTAssertEqual(busy, [1, 3, 5, 7])                                   // every 2nd tick while active
        XCTAssertFalse(SharePoll.syncDue(tick: 1, active: true, syncing: true))      // never two at once
        XCTAssertTrue(SharePoll.listAfterSync(active: true, watching: false))
        XCTAssertTrue(SharePoll.listAfterSync(active: false, watching: true))
        XCTAssertFalse(SharePoll.listAfterSync(active: false, watching: false))
        XCTAssertTrue(SharePoll.listDue(last: nil, now: Self.now))
        XCTAssertFalse(SharePoll.listDue(last: Self.now.addingTimeInterval(-30), now: Self.now))
        XCTAssertTrue(SharePoll.listDue(last: Self.now.addingTimeInterval(-61), now: Self.now))
    }
}
