import XCTest
@testable import TurtleCore

/// 0.2 M5: snapshots, password and the move to another Mac in the app (DNA.swift, DNAKeyStore.swift; contract
/// core/turtle/dna.py app_state() and cli()).
final class DNATests: XCTestCase {
    static let sentence = "I understand that if I lose this password my turtle cannot be recovered"
    static let sample = """
    {"v": 1, "dna": {"org_id": "a1b2c3", "snapshots": [
        {"id": "000003-20261224T104200Z", "seq": 3, "created_at": "2026-12-24T10:42:00Z", "reason": "manual",
         "files": 48, "bytes": 90210, "skipped": 0, "lock": "password", "size": 31000},
        {"id": "000002-20261224T090000Z", "damaged": true},
        {"id": "000001-20261223T080000Z", "seq": 1, "created_at": "2026-12-23T08:00:00Z", "reason": "auto",
         "files": 1, "bytes": 100, "skipped": 0, "lock": "keychain", "size": 900},
        {"seq": 9}],
      "password": true, "moved": {"at": "2026-12-24T11:00:00Z", "export_sha256": "ab", "seq": 4}, "seq": 4,
      "last_at": 1766572920.5, "keys": "app", "imported": null,
      "sentence": "\(sentence)", "warning": "If you lose this password, nobody can open it.",
      "undo_sentence": "This turtle did not move to another Mac", "keep": 10}}
    """

    let box = String(repeating: "ab", count: 32)
    let sign = String(repeating: "0f", count: 32)

    func state(_ json: String) throws -> AppState { try AppState.decode(Data(json.utf8)) }

    func result(_ code: Int32, _ out: String, err: String = "", timedOut: Bool = false) -> CommandResult {
        CommandResult(code: code, out: out, err: err, timedOut: timedOut)
    }

    // MARK: decoding

    func testDecodesTheContract() throws {
        let d = try XCTUnwrap(try state(Self.sample).dna)
        XCTAssertEqual(d.orgId, "a1b2c3")
        XCTAssertEqual(d.snapshots.map { s in s.id }, ["000003-20261224T104200Z", "000002-20261224T090000Z",
                                                   "000001-20261223T080000Z"])     // the row without an id is left out
        XCTAssertTrue(d.snapshots[0].needsPassword)
        XCTAssertFalse(d.snapshots[2].needsPassword)
        XCTAssertTrue(d.snapshots[1].damaged)
        XCTAssertFalse(d.snapshots[0].damaged)
        XCTAssertEqual(d.snapshots[0].files, 48)
        XCTAssertTrue(d.password)
        XCTAssertEqual(d.moved?.at, "2026-12-24T11:00:00Z")
        XCTAssertEqual(d.moved?.seq, 4)
        XCTAssertEqual(d.sentence, Self.sentence)
        XCTAssertEqual(d.undoSentence, "This turtle did not move to another Mac")
        XCTAssertEqual(d.keep, 10)
    }

    func testNullMissingAndOddDNA() throws {
        XCTAssertNil(try state(#"{"v": 1, "dna": null}"#).dna)
        XCTAssertNil(try state(#"{"v": 1}"#).dna)
        let odd = try XCTUnwrap(try state(#"{"v": 1, "dna": "broken"}"#).dna)
        XCTAssertNil(odd.orgId)
        XCTAssertTrue(odd.snapshots.isEmpty)
        // a toolkit with no snapshots yet (app_state's first branch: no seq, keep, imported)
        let fresh = try XCTUnwrap(try state(#"{"dna": {"org_id": "x", "snapshots": [], "password": false, "moved": null, "keys": "app", "sentence": "s", "warning": "w", "undo_sentence": "u"}}"#).dna)
        XCTAssertNil(fresh.moved)
        XCTAssertNil(fresh.seq)
        XCTAssertNil(fresh.keep)
        XCTAssertFalse(fresh.password)
        // an odd field never breaks the whole object
        let bad = try XCTUnwrap(try state(#"{"dna": {"org_id": "x", "snapshots": "no", "password": "yes", "moved": 3}}"#).dna)
        XCTAssertEqual(bad.orgId, "x")
        XCTAssertTrue(bad.snapshots.isEmpty)
        XCTAssertFalse(bad.password)
        XCTAssertNil(bad.moved)
    }

    // MARK: keys and stdin

    func testKeysValueRoundTripAndValidation() throws {
        let k = try XCTUnwrap(DNAKeys(box: box, sign: sign, seq: 7))
        let back = try XCTUnwrap(DNAKeys.decode(k.value))
        XCTAssertEqual(back, k)
        let o = try XCTUnwrap(try JSONSerialization.jsonObject(with: k.value) as? [String: Any])
        XCTAssertEqual(Set(o.keys), ["box", "sign", "seq"])
        XCTAssertNil(DNAKeys(box: box.uppercased(), sign: sign))          // lower-case hex only
        XCTAssertNil(DNAKeys(box: String(box.dropLast()), sign: sign))
        XCTAssertNil(DNAKeys.decode(Data("{\"box\": 1}".utf8)))
        XCTAssertNil(DNAKeys.decode(nil))
        XCTAssertEqual(DNAKeys(box: box, sign: sign, seq: -3)?.seq, 0)
        let fresh = try XCTUnwrap(DNAKeys.fresh((0..<64).map { UInt8($0) }, seq: 2))
        XCTAssertEqual(fresh.box, "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f")
        XCTAssertEqual(fresh.sign.prefix(4), "2021")
        XCTAssertEqual(fresh.seq, 2)
        XCTAssertNil(DNAKeys.fresh(nil))
        XCTAssertNil(DNAKeys.fresh([1, 2, 3]))
    }

    func testSeqOnlyGoesUp() throws {
        let k = try XCTUnwrap(DNAKeys(box: box, sign: sign, seq: 5))
        var a = DNAAnswer()
        XCTAssertNil(DNARules.seqToStore(stored: 5, answer: a))        // nothing carried
        a.seq = 4
        XCTAssertNil(DNARules.seqToStore(stored: 5, answer: a))        // never lower
        a.seq = 9
        XCTAssertEqual(DNARules.seqToStore(stored: 5, answer: a), 9)
        XCTAssertEqual(k.with(seq: 3).seq, 5)
        XCTAssertEqual(k.with(seq: 8).seq, 8)
        var kept: [DNAKeys] = []
        let now = DNAKeyStore.noteSeq("o", k, answer: a, put: { _, v in kept.append(v); return true })
        XCTAssertEqual(now.seq, 9)
        XCTAssertEqual(kept.map { $0.seq }, [9])
        let same = DNAKeyStore.noteSeq("o", k, answer: DNAAnswer(), put: { _, v in kept.append(v); return true })
        XCTAssertEqual(same, k)
        XCTAssertEqual(kept.count, 1)
        // an import's keys.seq counts too
        let imp = try JSONDecoder().decode(DNAAnswer.self, from: Data(
            #"{"root": "/Users/me/Turtle-Ada", "keys": {"box": "\#(box)", "sign": "\#(sign)", "seq": 12}}"#.utf8))
        XCTAssertEqual(imp.carriedSeq, 12)
        XCTAssertEqual(imp.keys?.seq, 12)
    }

    func testNeverOverwriteWhenMacOSDidNotAnswer() throws {
        let k = try XCTUnwrap(DNAKeys(box: box, sign: sign))
        XCTAssertEqual(DNARules.keysPlan(has: nil, stored: nil), .unreachable)
        XCTAssertEqual(DNARules.keysPlan(has: nil, stored: k), .unreachable)
        XCTAssertEqual(DNARules.keysPlan(has: true, stored: nil), .unreachable)     // there but unreadable: keep it
        XCTAssertEqual(DNARules.keysPlan(has: true, stored: k), .use(k))
        XCTAssertEqual(DNARules.keysPlan(has: false, stored: nil), .make)
        var puts = 0
        let rnd: () -> [UInt8]? = { [UInt8](repeating: 7, count: 64) }
        XCTAssertNil(DNAKeyStore.keys(for: "o", has: { _ in nil }, get: { _ in nil },
                                      put: { _, _ in puts += 1; return true }, random: rnd))
        XCTAssertNil(DNAKeyStore.keys(for: "o", has: { _ in true }, get: { _ in nil },
                                      put: { _, _ in puts += 1; return true }, random: rnd))
        XCTAssertEqual(puts, 0)
        XCTAssertEqual(DNAKeyStore.keys(for: "o", has: { _ in true }, get: { _ in k },
                                        put: { _, _ in puts += 1; return true }, random: rnd), k)
        XCTAssertEqual(puts, 0)
        let made = DNAKeyStore.keys(for: "o", startSeq: 4, has: { _ in false }, get: { _ in nil },
                                    put: { _, _ in puts += 1; return true }, random: rnd)
        XCTAssertEqual(made?.box, String(repeating: "07", count: 32))
        XCTAssertEqual(made?.seq, 4)
        XCTAssertEqual(puts, 1)
        // not kept (or no random bytes): no keys, nothing run with keys that are not kept
        XCTAssertNil(DNAKeyStore.keys(for: "o", has: { _ in false }, get: { _ in nil }, put: { _, _ in false }, random: rnd))
        XCTAssertNil(DNAKeyStore.keys(for: "o", has: { _ in false }, get: { _ in nil }, put: { _, _ in true },
                                      random: { nil }))
    }

    func testStdinLines() throws {
        let k = try XCTUnwrap(DNAKeys(box: box, sign: sign, seq: 3))
        let keyLine = String(decoding: DNARules.keysLine(k), as: UTF8.self)
        XCTAssertEqual(keyLine, "{\"dna\":{\"box\":\"\(box)\",\"seq\":3,\"sign\":\"\(sign)\"}}\n")
        XCTAssertEqual(String(decoding: DNARules.secretLine([:]), as: UTF8.self), "{}\n")
        let both = String(decoding: try XCTUnwrap(DNARules.input(keys: k, secret: ["password": "p w\"x"])), as: UTF8.self)
        let lines = both.split(separator: "\n", omittingEmptySubsequences: false)
        XCTAssertEqual(lines.count, 3)                       // keys, secret, then the final newline
        XCTAssertEqual(String(lines[0]) + "\n", keyLine)
        let sec = try XCTUnwrap(try JSONSerialization.jsonObject(with: Data(lines[1].utf8)) as? [String: String])
        XCTAssertEqual(sec, ["password": "p w\"x"])
        XCTAssertNil(DNARules.input(keys: nil, secret: nil))
        XCTAssertEqual(DNARules.input(keys: nil, secret: [:]), Data("{}\n".utf8))
        XCTAssertEqual(DNARules.input(keys: k, secret: nil), DNARules.keysLine(k))
    }

    func testSecretShapes() {
        let s = Self.sentence
        XCTAssertEqual(DNARules.setSecret(password: "a", confirm: "b", sentence: s),
                       ["password": "a", "confirm": "b", "sentence": s])
        XCTAssertEqual(DNARules.changeSecret(old: "o", password: "a", confirm: "a", sentence: s),
                       ["old": "o", "password": "a", "confirm": "a", "sentence": s])
        XCTAssertEqual(DNARules.removeSecret(old: "o"), ["old": "o"])
        XCTAssertEqual(DNARules.exportSecret(password: "pw", sentence: s), ["password": "pw", "sentence": s])
        XCTAssertEqual(DNARules.exportSecret(password: nil, sentence: s), [:])
        XCTAssertEqual(DNARules.openSecret(lock: "code", typed: "ABC-DEF"), ["code": "ABC-DEF"])
        XCTAssertEqual(DNARules.openSecret(lock: "password", typed: "pw"), ["password": "pw"])
        XCTAssertEqual(DNARules.openSecret(lock: "keychain", typed: nil), [:])
    }

    // MARK: arguments (secrets never in arguments)

    func testArguments() {
        let id = "000003-20261224T104200Z"
        XCTAssertEqual(DNARules.autoArgs, ["turtle", "dna", "auto", "--keys-stdin"])
        XCTAssertEqual(DNARules.snapshotArgs, ["turtle", "dna", "snapshot", "--keys-stdin"])
        XCTAssertEqual(DNARules.restoreArgs(id), ["turtle", "dna", "restore", id, "--keys-stdin", "--secret-stdin"])
        XCTAssertEqual(DNARules.restoreArgs(id, olderOk: true),
                       ["turtle", "dna", "restore", id, "--older-ok", "--keys-stdin", "--secret-stdin"])
        XCTAssertNil(DNARules.restoreArgs("--older-ok"))
        XCTAssertNil(DNARules.restoreArgs("../x"))
        XCTAssertNil(DNARules.restoreArgs("00003-2026"))
        XCTAssertEqual(DNARules.passwordArgs(.set), ["turtle", "dna", "password", "set", "--keys-stdin", "--secret-stdin"])
        XCTAssertEqual(DNARules.passwordArgs(.remove).prefix(4), ["turtle", "dna", "password", "remove"])
        XCTAssertEqual(DNARules.exportArgs(out: "/Users/me/Desktop/Ada.turtledna", forMove: false),
                       ["turtle", "dna", "export", "--out", "/Users/me/Desktop/Ada.turtledna", "--keys-stdin", "--secret-stdin"])
        XCTAssertEqual(DNARules.exportArgs(out: "/x/Ada.turtledna", forMove: true),
                       ["turtle", "dna", "export", "--out", "/x/Ada.turtledna", "--for-move", "--keys-stdin", "--secret-stdin"])
        XCTAssertNil(DNARules.exportArgs(out: "--for-move", forMove: false))
        XCTAssertNil(DNARules.exportArgs(out: "relative.turtledna", forMove: false))
        XCTAssertEqual(DNARules.peekArgs("/a b/Ada.turtledna"), ["turtle", "dna", "peek", "/a b/Ada.turtledna"])
        XCTAssertEqual(DNARules.importArgs("/a/Ada.turtledna", into: "/Users/me/Turtle-Ada"),
                       ["turtle", "dna", "import", "/a/Ada.turtledna", "--into", "/Users/me/Turtle-Ada", "--secret-stdin"])
        XCTAssertNil(DNARules.importArgs("/a/x", into: "-x"))
        XCTAssertEqual(DNARules.unmoveArgs, ["turtle", "dna", "moved", "--undo", "--secret-stdin"])
        let all = [DNARules.autoArgs, DNARules.snapshotArgs, DNARules.unmoveArgs, DNARules.restoreArgs(id) ?? [],
                   DNARules.passwordArgs(.change), DNARules.exportArgs(out: "/x", forMove: true) ?? []].joined()
        XCTAssertFalse(all.contains { $0.contains("password\":") || $0.contains("sentence") })
    }

    // MARK: answers

    func testOutcomes() {
        let ok = DNARules.outcome(result(0, "warming up\n{\"id\": \"000004-20261224T120000Z\", \"seq\": 4, \"created_at\": \"2026-12-24T12:00:00Z\", \"files\": 50, \"bytes\": 1, \"skipped\": []}\n"))
        XCTAssertEqual(ok.answer?.id, "000004-20261224T120000Z")
        XCTAssertEqual(ok.answer?.seq, 4)
        XCTAssertEqual(ok.answer?.files, 50)
        XCTAssertNil(ok.message)
        XCTAssertEqual(DNARules.outcome(result(1, #"{"error": "a task is running: stop it first, then restore"}"#)),
                       .refused("A task is running: stop it first, then restore"))
        XCTAssertEqual(DNARules.outcome(result(4, #"{"error": "that is not your password", "wrong_secret": true}"#)),
                       .wrongSecret("That is not your password"))
        let older = DNARules.outcome(result(1, #"{"error": "this is an older snapshot (newer snapshots exist): confirm to go back to it"}"#))
        if case .older = older {} else { XCTFail("older: \(older)") }
        // a refusal before the JSON (lib die, exit 3): the toolkit's line on stderr
        XCTAssertEqual(DNARules.outcome(result(3, "", err: "[organism] error: turtle dna: snapshots and moves are the person's")),
                       .refused("Turtle dna: snapshots and moves are the person's"))
        XCTAssertEqual(DNARules.outcome(result(1, "")), .refused("Turtle didn't respond. Try again in a moment."))
        if case .refused(let m) = DNARules.outcome(result(0, "", timedOut: true)) {
            XCTAssertTrue(m.contains("too long"))
        } else { XCTFail() }
        let exp = DNARules.outcome(result(0, #"{"exported": "/x/A.turtledna", "seq": 6, "files": 3, "bytes": 9, "lock": "code", "sha256": "aa", "fingerprint": "9fb0 0ee3 51bd e2a2", "moved": true, "skipped": [], "code": "ABC-DEF-GHJ-KLM-NPQ-RST-UVW"}"#)).answer
        XCTAssertEqual(exp?.code, "ABC-DEF-GHJ-KLM-NPQ-RST-UVW")
        XCTAssertEqual(exp?.fingerprint, "9fb0 0ee3 51bd e2a2")
        let peek = DNARules.outcome(result(0, #"{"kind": "export", "name": "Ada", "created_at": "2026-12-24T12:00:00Z", "lock": "password", "files": 3, "fingerprint": "9fb0 0ee3 51bd e2a2", "signature_ok": false}"#)).answer
        XCTAssertEqual(peek?.signatureOk, false)
        XCTAssertEqual(peek?.lock, "password")
        let res = DNARules.outcome(result(0, #"{"restored": "000001-20261223T080000Z", "seq": 1, "written": ["tree/CLAUDE.md"], "moved_aside": [], "moved_aside_to": null, "undo": "000005-20261224T130500Z", "skipped_then": []}"#)).answer
        XCTAssertEqual(res?.undo, "000005-20261224T130500Z")
        XCTAssertEqual(res?.written ?? [], ["tree/CLAUDE.md"])
    }

    // MARK: what to show

    func testSentenceMatchesExactly() {
        let s = Self.sentence
        XCTAssertTrue(DNARules.sentenceMatches(s, s))
        XCTAssertFalse(DNARules.sentenceMatches(s.lowercased(), s))
        XCTAssertFalse(DNARules.sentenceMatches(s + " ", s))
        XCTAssertFalse(DNARules.sentenceMatches(s.replacingOccurrences(of: " my ", with: "  my "), s))
        XCTAssertFalse(DNARules.sentenceMatches("", ""))
        XCTAssertFalse(DNARules.sentenceMatches("x", nil))
    }

    func testCodeGroups() {
        XCTAssertEqual(DNARules.codeGroups("ABC-DEF-GHJ-KLM-NPQ-RST-UVW"), "ABC DEF GHJ KLM NPQ RST UVW")
        XCTAssertEqual(DNARules.codeGroups("abcdefghjk"), "ABC DEF GHJ K")
        XCTAssertEqual(DNARules.codeGroups(" ab c-d "), "ABC D")
        XCTAssertEqual(DNARules.codeGroups(""), "")
    }

    func utc() -> Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC")!
        c.locale = Locale(identifier: "en_GB")
        return c
    }

    func testWordsForRowsAndRestore() throws {
        let d = try XCTUnwrap(try state(Self.sample).dna)
        let now = try XCTUnwrap(Presenter.date("2026-12-24T15:00:00Z"))
        let cal = utc()
        XCTAssertEqual(DNARules.rowDetail(d.snapshots[0]), "you took it · 48 files")
        XCTAssertEqual(DNARules.rowDetail(d.snapshots[2]), "taken automatically · 1 file")
        XCTAssertTrue(DNARules.rowDetail(d.snapshots[1]).contains("damaged"))
        XCTAssertEqual(DNARules.rowDetail(DNA.Snapshot(id: "000009-20261224T104200Z", reason: "before restore", files: nil)),
                       "before a restore")
        XCTAssertEqual(DNARules.rowTitle(d.snapshots[0], now: now, calendar: cal), "24 Dec at 10:42")
        XCTAssertEqual(DNARules.rowTitle(d.snapshots[1], now: now, calendar: cal), "24 Dec at 09:00")      // from the id
        let ly = try XCTUnwrap(Presenter.date("2027-02-01T00:00:00Z"))
        XCTAssertEqual(DNARules.rowTitle(d.snapshots[0], now: ly, calendar: cal), "24 Dec 2026 at 10:42")
        XCTAssertEqual(DNARules.restoreQuestion(d.snapshots[0], now: now, calendar: cal),
                       "Put your turtle back as it was on 24 Dec at 10:42? Its charters, settings and connections go "
                       + "back to that moment. Files that were added since are moved aside, not deleted. Turtle takes a "
                       + "snapshot of now first, so you can undo this.")
        XCTAssertEqual(DNARules.restored(undo: "000005-20261224T130500Z", now: now, calendar: cal),
                       "Restored. Undo: restore the snapshot from 24 Dec at 13:05")
        XCTAssertEqual(DNARules.restored(undo: nil), "Restored.")
        XCTAssertEqual(DNARules.fingerprintLine("9fb0 0ee3 51bd e2a2"), "Check this matches the other Mac: 9fb0 0ee3 51bd e2a2")
        XCTAssertNil(DNARules.fingerprintLine(nil))
        XCTAssertEqual(DNARules.idDate("000005-20261224T130500Z"), Presenter.date("2026-12-24T13:05:00Z"))
        XCTAssertNil(DNARules.idDate("x"))
    }

    func testSnapshotBeforeAlert() throws {
        let d = try XCTUnwrap(try state(Self.sample).dna)
        // the alert came after the newest: the newest
        XCTAssertEqual(DNARules.snapshotBefore("2026-12-24T12:00:00Z", in: d.snapshots)?.id, "000003-20261224T104200Z")
        // between: the damaged one at 09:00 is skipped, so the one from the day before
        XCTAssertEqual(DNARules.snapshotBefore("2026-12-24T10:00:00Z", in: d.snapshots)?.id, "000001-20261223T080000Z")
        XCTAssertNil(DNARules.snapshotBefore("2026-12-01T00:00:00Z", in: d.snapshots))
        XCTAssertNil(DNARules.snapshotBefore(nil, in: d.snapshots))
        XCTAssertNil(DNARules.snapshotBefore("2026-12-24T10:42:00Z", in: [d.snapshots[0]]))   // strictly before
        // order in the list does not matter
        XCTAssertEqual(DNARules.snapshotBefore("2026-12-25T00:00:00Z", in: d.snapshots.reversed())?.id,
                       "000003-20261224T104200Z")
        let dnaAlert = Safety.Alert(id: "a2", at: "2026-12-24T12:00:00Z", sensor: "dna", text: "changed")
        let other = Safety.Alert(id: "a3", at: "2026-12-24T12:00:00Z", sensor: "browser", text: "page")
        XCTAssertEqual(DNARules.restoreOffer(dnaAlert, dna: d)?.id, "000003-20261224T104200Z")
        XCTAssertNil(DNARules.restoreOffer(other, dna: d))
        XCTAssertNil(DNARules.restoreOffer(dnaAlert, dna: nil))
    }

    func testAutoTiming() throws {
        let d = try XCTUnwrap(try state(Self.sample).dna)
        let now = Date(timeIntervalSince1970: 2_000_000_000)
        XCTAssertTrue(DNARules.autoDue(lastTried: nil, now: now, setUp: true, dna: d))            // at launch
        XCTAssertFalse(DNARules.autoDue(lastTried: now.addingTimeInterval(-3599), now: now, setUp: true, dna: d))
        XCTAssertTrue(DNARules.autoDue(lastTried: now.addingTimeInterval(-3600), now: now, setUp: true, dna: d))
        XCTAssertFalse(DNARules.autoDue(lastTried: nil, now: now, setUp: false, dna: d))           // not set up yet
        XCTAssertFalse(DNARules.autoDue(lastTried: nil, now: now, setUp: true, dna: nil))          // not read yet
        XCTAssertFalse(DNARules.autoDue(lastTried: nil, now: now, setUp: true, dna: DNA(orgId: nil)))
        XCTAssertFalse(DNARules.autoDue(lastTried: nil, now: now, setUp: true, dna: DNA(orgId: "")))
    }

    func testNamesAndFolders() {
        XCTAssertEqual(DNARules.exportName("Ada"), "Ada.turtledna")
        XCTAssertEqual(DNARules.exportName("a/b:c"), "a b c.turtledna")
        XCTAssertEqual(DNARules.exportName("..."), "Turtle.turtledna")
        XCTAssertEqual(DNARules.exportName(""), "Turtle.turtledna")
        XCTAssertEqual(DNARules.importFolder(home: "/Users/me", name: "Ada", exists: { _ in false }), "/Users/me/Turtle-Ada")
        XCTAssertEqual(DNARules.importFolder(home: "/Users/me", name: "My turtle/../x", exists: { _ in false }),
                       "/Users/me/Turtle-My-turtle-x")
        XCTAssertEqual(DNARules.importFolder(home: "/Users/me", name: nil, exists: { _ in false }), "/Users/me/Turtle")
        XCTAssertEqual(DNARules.importFolder(home: "/Users/me", name: "Ada",
                                             exists: { p in p == "/Users/me/Turtle-Ada" }), "/Users/me/Turtle-Ada-2")
        XCTAssertTrue(DNARules.inside("/Users/me/Turtle/x.turtledna", folder: "/Users/me/Turtle"))
        XCTAssertTrue(DNARules.inside("/Users/me/Turtle", folder: "/Users/me/Turtle/"))
        XCTAssertFalse(DNARules.inside("/Users/me/Turtle-Ada/x", folder: "/Users/me/Turtle"))
        XCTAssertFalse(DNARules.inside("/Users/me/Desktop/x", folder: nil))
    }

    /// The person's words: no internal vocabulary (snapshot, password, transfer code, connections to other turtles).
    func testNoInternalWords() throws {
        let d = try XCTUnwrap(try state(Self.sample).dna)
        var texts = [DNAWords.title, DNAWords.about, DNAWords.takeNow, DNAWords.none, DNAWords.keysUnreachable,
                     DNAWords.keysHelp, DNAWords.passwordTitle, DNAWords.passwordNote, DNAWords.olderTitle,
                     DNAWords.saveCopy, DNAWords.move, DNAWords.moveQuestion, DNAWords.movedBanner, DNAWords.didNotMove,
                     DNAWords.codeTitle, DNAWords.codeNote, DNAWords.bringTitle, DNAWords.bringAfterFresh,
                     DNAWords.signatureBad, DNAWords.notAnExport, DNAWords.restoreFromAlert, DNARules.restoreMessage]
        texts += d.snapshots.map { DNARules.rowDetail($0) }
        for t in texts {
            for bad in ["DNA", "dna", "seq", "wrap", "Keychain item", "immune", "mesh", "org_id", "box key"] {
                XCTAssertFalse(t.contains(bad), "\(bad) in: \(t)")
            }
        }
    }

    func testAnswerCarriesWarningNoteAndLeftOut() throws {
        let j = #"{"kind":"export","warning":"Only open a file you saved yourself.","note":"Keep it like a key.","left_out":["tree/.claude/settings.json"],"name":"Ann"}"#
        let a = try JSONDecoder().decode(DNAAnswer.self, from: Data(j.utf8))
        XCTAssertEqual(a.warning, "Only open a file you saved yourself.")
        XCTAssertEqual(a.note, "Keep it like a key.")
        XCTAssertEqual(a.leftOut, ["tree/.claude/settings.json"])
        let b = try JSONDecoder().decode(DNAAnswer.self, from: Data(#"{"left_out":7,"warning":3}"#.utf8))
        XCTAssertNil(b.leftOut)
        XCTAssertNil(b.warning)
    }

    func testHeldDecodeAndWords() throws {
        let j = #"{"org_id":"o","snapshots":[],"password":false,"held":["tree/.mcp.json","private/turtle/folders.json"]}"#
        let d = try JSONDecoder().decode(DNA.self, from: Data(j.utf8))
        XCTAssertEqual(d.held.count, 2)
        XCTAssertEqual(DNARules.heldWords(d.held), ".mcp.json, shared folders")
        let none = try JSONDecoder().decode(DNA.self, from: Data(#"{"org_id":"o","snapshots":[],"held":5}"#.utf8))
        XCTAssertEqual(none.held, [])
        XCTAssertEqual(DNARules.putBackHeldArgs, ["turtle", "dna", "held", "--put-back"])
        let u = try JSONDecoder().decode(DNA.self, from: Data(#"{"org_id":"o","snapshots":[],"held_urls":["https://x.example/v1"]}"#.utf8))
        XCTAssertEqual(u.heldUrls, ["https://x.example/v1"])
        let n = try JSONDecoder().decode(DNA.self, from: Data(#"{"org_id":"o","snapshots":[],"held_notes":["tasks would run without the Mac's sandbox"]}"#.utf8))
        XCTAssertEqual(n.heldNotes.count, 1)
    }
}
