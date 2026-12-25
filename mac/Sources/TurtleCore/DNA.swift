import Foundation

// 0.2 M5: Turtle's snapshots (core/turtle/dna.py app_state() + cli() are the contract). The toolkit keeps signed,
// encrypted snapshots of the files that make the turtle itself, restores them, exports an always-encrypted copy for
// another Mac and keeps an optional password. The app holds the turtle's snapshot keys in its own Keychain item
// (DNAKeyStore) and hands them to a command on stdin; passwords and transfer codes go on stdin too, never in
// arguments or the environment. Everything that can be decided without SwiftUI lives here and is tested on Linux.

/// `app-state`'s "dna" object (null when it cannot be read). Every field decodes leniently.
public struct DNA: Decodable, Equatable {
    public var orgId: String?
    public var snapshots: [Snapshot]
    public var password: Bool
    public var moved: Moved?
    public var seq: Int?
    public var lastAt: Double?
    /// "app" (the keys are this app's Keychain item) | "file"
    public var keys: String?
    /// The toolkit's own words: shown exactly as given.
    public var sentence: String?
    public var warning: String?
    public var undoSentence: String?
    public var keep: Int?
    /// after an import: what was held back until the person puts it back ("tree/.mcp.json", ...)
    public var held: [String] = []
    /// the web addresses held model settings would send work to (shown before Put Back)
    public var heldUrls: [String] = []
    /// plain sentences about held settings that would run commands or turn the sandbox off (shown before Put Back)
    public var heldNotes: [String] = []

    public struct Snapshot: Decodable, Equatable, Identifiable {
        public var id: String
        public var seq: Int?
        public var createdAt: String?
        /// manual | auto | before restore (a newer toolkit may add more)
        public var reason: String?
        public var files: Int?
        public var bytes: Int?
        public var skipped: Int?
        /// keychain | password
        public var lock: String?
        public var size: Int?
        public var damaged: Bool
        enum CodingKeys: String, CodingKey {
            case id, seq, reason, files, bytes, skipped, lock, size, damaged; case createdAt = "created_at"
        }
        public init(id: String, seq: Int? = nil, createdAt: String? = nil, reason: String? = "auto", files: Int? = nil,
                    lock: String? = "keychain", damaged: Bool = false) {
            self.id = id; self.seq = seq; self.createdAt = createdAt; self.reason = reason; self.files = files
            self.bytes = nil; self.skipped = nil; self.lock = lock; self.size = nil; self.damaged = damaged
        }
        /// A row without an id cannot be restored: it is left out (Lossy).
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            id = try c.decode(String.self, forKey: .id)
            seq = try? c.decodeIfPresent(Int.self, forKey: .seq)
            createdAt = try? c.decodeIfPresent(String.self, forKey: .createdAt)
            reason = try? c.decodeIfPresent(String.self, forKey: .reason)
            files = try? c.decodeIfPresent(Int.self, forKey: .files)
            bytes = try? c.decodeIfPresent(Int.self, forKey: .bytes)
            skipped = try? c.decodeIfPresent(Int.self, forKey: .skipped)
            lock = try? c.decodeIfPresent(String.self, forKey: .lock)
            size = try? c.decodeIfPresent(Int.self, forKey: .size)
            damaged = ((try? c.decodeIfPresent(Bool.self, forKey: .damaged)) ?? nil) ?? false
        }
        public var needsPassword: Bool { lock == "password" }
    }

    /// Set when this turtle was exported for a move to another Mac.
    public struct Moved: Decodable, Equatable {
        public var at: String?
        public var seq: Int?
        enum CodingKeys: String, CodingKey { case at, seq }
        public init(at: String?, seq: Int? = nil) { self.at = at; self.seq = seq }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            at = try? c.decodeIfPresent(String.self, forKey: .at)
            seq = try? c.decodeIfPresent(Int.self, forKey: .seq)
        }
    }

    enum CodingKeys: String, CodingKey {
        case snapshots, password, moved, seq, keys, sentence, warning, keep, held
        case orgId = "org_id", lastAt = "last_at", undoSentence = "undo_sentence", heldUrls = "held_urls"
        case heldNotes = "held_notes"
    }

    public init(orgId: String? = "org", snapshots: [Snapshot] = [], password: Bool = false, moved: Moved? = nil) {
        self.orgId = orgId; self.snapshots = snapshots; self.password = password; self.moved = moved
        seq = nil; lastAt = nil; keys = "app"; sentence = nil; warning = nil; undoSentence = nil; keep = 10
    }

    /// A "dna" that is not an object decodes as an empty one (no turtle id: nothing can be run for it).
    public init(from d: Decoder) throws {
        guard let c = try? d.container(keyedBy: CodingKeys.self) else {
            orgId = nil; snapshots = []; password = false; moved = nil; seq = nil; lastAt = nil; keys = nil
            sentence = nil; warning = nil; undoSentence = nil; keep = nil
            return
        }
        orgId = try? c.decodeIfPresent(String.self, forKey: .orgId)
        let s = (try? c.decodeIfPresent([Lossy<Snapshot>].self, forKey: .snapshots)) ?? nil
        snapshots = (s ?? []).compactMap { $0.value }
        password = ((try? c.decodeIfPresent(Bool.self, forKey: .password)) ?? nil) ?? false
        moved = try? c.decodeIfPresent(Moved.self, forKey: .moved)
        seq = try? c.decodeIfPresent(Int.self, forKey: .seq)
        lastAt = try? c.decodeIfPresent(Double.self, forKey: .lastAt)
        keys = try? c.decodeIfPresent(String.self, forKey: .keys)
        sentence = try? c.decodeIfPresent(String.self, forKey: .sentence)
        warning = try? c.decodeIfPresent(String.self, forKey: .warning)
        undoSentence = try? c.decodeIfPresent(String.self, forKey: .undoSentence)
        keep = try? c.decodeIfPresent(Int.self, forKey: .keep)
        held = ((try? c.decodeIfPresent([String].self, forKey: .held)) ?? nil) ?? []
        heldUrls = ((try? c.decodeIfPresent([String].self, forKey: .heldUrls)) ?? nil) ?? []
        heldNotes = ((try? c.decodeIfPresent([String].self, forKey: .heldNotes)) ?? nil) ?? []
    }
}

/// The turtle's snapshot keys: the app's Keychain item value, JSON {"box": 64 hex, "sign": 64 hex, "seq": int}.
public struct DNAKeys: Equatable {
    public var box: String
    public var sign: String
    public var seq: Int

    public init?(box: String, sign: String, seq: Int = 0) {
        guard DNAKeys.hex64(box), DNAKeys.hex64(sign) else { return nil }
        self.box = box; self.sign = sign; self.seq = max(0, seq)
    }

    /// 64 lower-case hex digits (what the toolkit accepts).
    public static func hex64(_ s: String) -> Bool {
        s.utf8.count == 64 && s.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }

    public static func hex(_ bytes: [UInt8]) -> String {
        bytes.map { String(format: "%02x", $0) }.joined()
    }

    /// New keys from 64 random bytes (32 each); nil when the bytes are not there.
    public static func fresh(_ random: [UInt8]?, seq: Int = 0) -> DNAKeys? {
        guard let r = random, r.count == 64 else { return nil }
        return DNAKeys(box: hex(Array(r[0..<32])), sign: hex(Array(r[32..<64])), seq: seq)
    }

    public var object: [String: Any] { ["box": box, "sign": sign, "seq": seq] }

    /// The Keychain item's value.
    public var value: Data {
        (try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])) ?? Data()
    }

    /// From a Keychain item's value (or an import's "keys"); nil when it is not whole.
    public static func decode(_ data: Data?) -> DNAKeys? {
        guard let d = data, let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return nil }
        return from(o)
    }

    public static func from(_ o: [String: Any]?) -> DNAKeys? {
        guard let o = o, let b = o["box"] as? String, let s = o["sign"] as? String else { return nil }
        let seq = (o["seq"] as? NSNumber)?.intValue ?? 0
        return DNAKeys(box: b, sign: s, seq: seq)
    }

    /// The same keys with the highest sequence number seen (never lower).
    public func with(seq answer: Int?) -> DNAKeys {
        var k = self
        if let a = answer, a > k.seq { k.seq = a }
        return k
    }
}

/// What to do about the turtle's snapshot keys before a command.
public enum DNAKeysPlan: Equatable {
    case use(DNAKeys)
    /// no item yet: make new keys and keep them
    case make
    /// macOS did not answer (locked Keychain, the person declined) or the item cannot be read: never overwrite it
    case unreachable
}

/// One toolkit answer, as the app acts on it.
public enum DNAOutcome: Equatable {
    case ok(DNAAnswer)
    /// exit 1: the toolkit's plain words (shown as they are)
    case refused(String)
    /// exit 4: the password or code did not open it (ask again, the sheet stays open)
    case wrongSecret(String)
    /// restore of an older snapshot: ask "Go back to this older snapshot?", then again with --older-ok
    case older(String)

    public var answer: DNAAnswer? { if case .ok(let a) = self { return a } else { return nil } }
    public var message: String? {
        switch self {
        case .ok: return nil
        case .refused(let m), .wrongSecret(let m), .older(let m): return m
        }
    }
}

/// Any `turtle dna ...` answer: every field optional (each command fills its own).
public struct DNAAnswer: Decodable, Equatable {
    // snapshot / auto
    public var taken: Bool?
    public var why: String?
    public var id: String?
    public var seq: Int?
    public var createdAt: String?
    public var files: Int?
    // restore
    public var restored: String?
    public var written: [String]?
    public var movedAside: [String]?
    public var movedAsideTo: String?
    public var undo: String?
    // password
    public var password: Bool?
    // export
    public var exported: String?
    public var code: String?
    public var fingerprint: String?
    public var sha256: String?
    public var lock: String?
    // peek / import
    public var kind: String?
    public var name: String?
    public var signatureOk: Bool?
    public var root: String?
    public var orgId: String?
    /// an import's snapshot keys (for the Keychain)
    public var keys: DNAKeys?
    public var next: String?
    /// peek: the toolkit's own warning for the import screen (show as is); export: who can use the file
    public var warning: String?
    public var note: String?
    /// import: what was left out until the person looks (hooks, shared folders)
    public var leftOut: [String]?
    // moved --undo
    public var mesh: String?

    enum CodingKeys: String, CodingKey {
        case taken, why, id, seq, files, restored, written, undo, password, exported, code, fingerprint, sha256, lock
        case kind, name, root, keys, next, mesh, warning, note
        case leftOut = "left_out"
        case createdAt = "created_at", movedAside = "moved_aside", movedAsideTo = "moved_aside_to"
        case signatureOk = "signature_ok", orgId = "org_id"
    }
    struct KeysObject: Decodable {
        var box: String?
        var sign: String?
        var seq: Int?
    }

    public init() {}

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        taken = try? c.decodeIfPresent(Bool.self, forKey: .taken)
        why = try? c.decodeIfPresent(String.self, forKey: .why)
        id = try? c.decodeIfPresent(String.self, forKey: .id)
        seq = try? c.decodeIfPresent(Int.self, forKey: .seq)
        createdAt = try? c.decodeIfPresent(String.self, forKey: .createdAt)
        files = try? c.decodeIfPresent(Int.self, forKey: .files)
        restored = try? c.decodeIfPresent(String.self, forKey: .restored)
        written = try? c.decodeIfPresent([String].self, forKey: .written)
        movedAside = try? c.decodeIfPresent([String].self, forKey: .movedAside)
        movedAsideTo = try? c.decodeIfPresent(String.self, forKey: .movedAsideTo)
        undo = try? c.decodeIfPresent(String.self, forKey: .undo)
        password = try? c.decodeIfPresent(Bool.self, forKey: .password)
        exported = try? c.decodeIfPresent(String.self, forKey: .exported)
        code = try? c.decodeIfPresent(String.self, forKey: .code)
        fingerprint = try? c.decodeIfPresent(String.self, forKey: .fingerprint)
        sha256 = try? c.decodeIfPresent(String.self, forKey: .sha256)
        lock = try? c.decodeIfPresent(String.self, forKey: .lock)
        kind = try? c.decodeIfPresent(String.self, forKey: .kind)
        name = try? c.decodeIfPresent(String.self, forKey: .name)
        signatureOk = try? c.decodeIfPresent(Bool.self, forKey: .signatureOk)
        root = try? c.decodeIfPresent(String.self, forKey: .root)
        orgId = try? c.decodeIfPresent(String.self, forKey: .orgId)
        if let k = (try? c.decodeIfPresent(KeysObject.self, forKey: .keys)) ?? nil, let b = k.box, let s = k.sign {
            keys = DNAKeys(box: b, sign: s, seq: k.seq ?? 0)
        }
        next = try? c.decodeIfPresent(String.self, forKey: .next)
        warning = try? c.decodeIfPresent(String.self, forKey: .warning)
        note = try? c.decodeIfPresent(String.self, forKey: .note)
        leftOut = try? c.decodeIfPresent([String].self, forKey: .leftOut)
        mesh = try? c.decodeIfPresent(String.self, forKey: .mesh)
    }

    /// The sequence number this answer carries (an import's keys.seq included); nil when none.
    public var carriedSeq: Int? {
        [seq, keys?.seq].compactMap { $0 }.max()
    }
}

/// The words the app says (the toolkit's own sentence, warning and undo sentence come from app-state).
public enum DNAWords {
    public static let title = "Snapshots"
    public static let about = "Snapshots keep the files that make your turtle who it is: its instructions, helpers, "
        + "settings and connections to other turtles. Never your work files, models or keys for online AI."
    public static let takeNow = "Take a snapshot now"
    public static let none = "No snapshots yet. Turtle takes one by itself every hour when something changed."
    public static let keysUnreachable = "Turtle cannot reach its snapshot keys in your Keychain"
    public static let keysHelp = "Unlock your Mac's Keychain, or allow Coherent Turtle when macOS asks, then try again."
    public static let passwordTitle = "Protect snapshots with a password"
    public static let passwordNote = "The password is not kept anywhere. Turtle on this Mac keeps working without it."
    public static let olderTitle = "Go back to this older snapshot?"
    public static let saveCopy = "Save a copy for another Mac..."
    public static let move = "Move this turtle to another Mac..."
    public static let moveQuestion = "After this, this turtle stops talking to other turtles here (they will talk to "
        + "the one on your other Mac). Your files stay."
    public static let movedBanner = "This turtle moved to another Mac. Its connections are off here."
    public static let didNotMove = "It did not move..."
    public static let codeTitle = "Your transfer code"
    public static let codeNote = "Write this code down. You need it on the other Mac. Turtle cannot show it again."
    public static let bringTitle = "Bring a turtle from another Mac..."
    public static let bringAfterFresh = "To bring a turtle from another Mac, Start Fresh first (nothing is deleted), "
        + "then choose Bring a Turtle from Another Mac in setup."
    public static let signatureBad = "This file is damaged or was changed after it was saved. Turtle will not open it."
    public static let notAnExport = "This is a snapshot from Turtle's own folder, not a copy for another Mac. "
        + "Save a copy with Save a copy for another Mac on the other Mac."
    public static let restoreFromAlert = "Restore a snapshot from before this"
}

public enum DNARules {
    public static let keychainService = "Coherent Turtle snapshot keys"
    /// `dna auto` runs at launch and then hourly while the app runs (the toolkit takes one only when something changed).
    public static let autoEvery: TimeInterval = 3600
    public static let fileSuffix = "turtledna"

    // MARK: keys

    /// has: DNAKeyStore.has (nil = macOS did not answer); stored: the item's value decoded (when has == true).
    public static func keysPlan(has: Bool?, stored: DNAKeys?) -> DNAKeysPlan {
        switch has {
        case .some(true): return stored.map { .use($0) } ?? .unreachable
        case .some(false): return .make
        case .none: return .unreachable
        }
    }

    /// The seq to keep after an answer: the highest seen (nil = nothing to write).
    public static func seqToStore(stored: Int, answer: DNAAnswer?) -> Int? {
        guard let a = answer?.carriedSeq, a > stored else { return nil }
        return a
    }

    // MARK: stdin (line 1 = keys for --keys-stdin, then one JSON object for --secret-stdin)

    public static func keysLine(_ k: DNAKeys) -> Data {
        line(["dna": k.object])
    }

    /// One JSON object, one line ({} when there is no secret).
    public static func secretLine(_ secret: [String: String]) -> Data {
        line(secret)
    }

    public static func input(keys: DNAKeys?, secret: [String: String]?) -> Data? {
        guard keys != nil || secret != nil else { return nil }
        var d = Data()
        if let k = keys { d += keysLine(k) }
        if let s = secret { d += secretLine(s) }
        return d
    }

    static func line(_ o: [String: Any]) -> Data {
        let d = (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data("{}".utf8)
        return d + Data("\n".utf8)
    }

    // MARK: commands (`organism` is added by Toolkit.run; secrets never appear here)

    public static let autoArgs = ["turtle", "dna", "auto", "--keys-stdin"]
    public static let snapshotArgs = ["turtle", "dna", "snapshot", "--keys-stdin"]
    public static let unmoveArgs = ["turtle", "dna", "moved", "--undo", "--secret-stdin"]

    /// A snapshot id as the toolkit writes them ("000012-20261224T104200Z"): anything else is never sent.
    public static func validId(_ id: String) -> Bool {
        let parts = id.split(separator: "-", omittingEmptySubsequences: false)
        guard parts.count == 2, parts[0].count == 6, parts[0].allSatisfy({ c in c.isASCII && c.isNumber }),
              !parts[1].isEmpty else { return false }
        return parts[1].allSatisfy { ($0.isASCII && $0.isNumber) || $0 == "T" || $0 == "Z" }
    }

    public static func restoreArgs(_ id: String, olderOk: Bool = false) -> [String]? {
        guard validId(id) else { return nil }
        return ["turtle", "dna", "restore", id] + (olderOk ? ["--older-ok"] : []) + ["--keys-stdin", "--secret-stdin"]
    }

    public enum PasswordAction: String { case set, change, remove }

    public static func passwordArgs(_ a: PasswordAction) -> [String] {
        ["turtle", "dna", "password", a.rawValue, "--keys-stdin", "--secret-stdin"]
    }

    /// A file path as one argument: absolute, one line.
    static func path(_ p: String) -> String? {
        guard p.hasPrefix("/"), !p.contains("\n"), !p.contains("\0") else { return nil }
        return p
    }

    public static func exportArgs(out: String, forMove: Bool) -> [String]? {
        guard let o = path(out) else { return nil }
        return ["turtle", "dna", "export", "--out", o] + (forMove ? ["--for-move"] : []) + ["--keys-stdin", "--secret-stdin"]
    }

    /// after an import, the person checked: put back what was held (hooks, tool servers, folders, abilities, loops)
    public static let putBackHeldArgs = ["turtle", "dna", "held", "--put-back"]

    /// "tree/.claude/settings.json" -> ".claude/settings.json"; "private/turtle/folders.json" -> "shared folders"
    public static func heldWords(_ rows: [String]) -> String {
        let named: [String: String] = ["private/turtle/folders.json": "shared folders",
                                       "private/turtle/capabilities.json": "what Turtle may do",
                                       "private/turtle/loops.json": "loops",
                                       "private/turtle/own_browser.json": "your browser settings"]
        return rows.map { named[$0] ?? ($0.hasPrefix("tree/") ? String($0.dropFirst("tree/".count)) : $0) }.joined(separator: ", ")
    }

    public static func peekArgs(_ file: String) -> [String]? {
        path(file).map { ["turtle", "dna", "peek", $0] }
    }

    public static func importArgs(_ file: String, into: String) -> [String]? {
        guard let f = path(file), let i = path(into) else { return nil }
        return ["turtle", "dna", "import", f, "--into", i, "--secret-stdin"]
    }

    // MARK: secrets (the stdin objects)

    public static func setSecret(password: String, confirm: String, sentence: String) -> [String: String] {
        ["password": password, "confirm": confirm, "sentence": sentence]
    }

    public static func changeSecret(old: String, password: String, confirm: String, sentence: String) -> [String: String] {
        ["old": old, "password": password, "confirm": confirm, "sentence": sentence]
    }

    public static func removeSecret(old: String) -> [String: String] { ["old": old] }

    /// An export: the password and the typed sentence when a password is set, else nothing (a transfer code is made).
    public static func exportSecret(password: String?, sentence: String) -> [String: String] {
        guard let p = password else { return [:] }
        return ["password": p, "sentence": sentence]
    }

    /// Restoring or importing: the password, or the transfer code, by the file's lock.
    public static func openSecret(lock: String?, typed: String?) -> [String: String] {
        guard let t = typed else { return [:] }
        return lock == "code" ? ["code": t] : ["password": t]
    }

    // MARK: answers

    /// exit 0 = the answer; exit 1 = {"error"} (said as it is); exit 4 = {"error", "wrong_secret": true}.
    public static func outcome(_ r: CommandResult) -> DNAOutcome {
        if r.timedOut { return .refused("Turtle took too long to answer. Try again in a moment.") }
        if r.code == 0 {
            for text in Toolkit.jsonCandidates(r.out) {
                if let a = try? JSONDecoder().decode(DNAAnswer.self, from: Data(text.utf8)) { return .ok(a) }
            }
            return .ok(DNAAnswer())
        }
        var said: String?
        var wrong = false
        for text in Toolkit.jsonCandidates(r.out) {
            if let o = (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any],
               let e = o["error"] as? String {
                said = e
                wrong = (o["wrong_secret"] as? Bool) == true
                break
            }
        }
        let m = said.map { CommandResult.plain($0) } ?? r.message
        let text = m.isEmpty ? "Turtle didn't respond. Try again in a moment." : m
        if r.code == 4 || wrong { return .wrongSecret(text) }
        if let s = said, isOlder(s) { return .older(text) }
        return .refused(text)
    }

    /// The toolkit's "this is an older snapshot (...): confirm to go back to it".
    public static func isOlder(_ error: String) -> Bool {
        error.lowercased().hasPrefix("this is an older snapshot")
    }

    // MARK: what to show

    /// The typed sentence matches exactly (case and spacing as given).
    public static func sentenceMatches(_ typed: String, _ sentence: String?) -> Bool {
        guard let s = sentence, !s.isEmpty else { return false }
        return typed == s
    }

    /// The transfer code for reading aloud and writing down: groups of 3, upper case ("ABC DEF GHJ ...").
    public static func codeGroups(_ code: String, size: Int = 3) -> String {
        let raw = code.uppercased().filter { $0 != "-" && !$0.isWhitespace }
        var out: [String] = []
        var cur = ""
        for ch in raw {
            cur.append(ch)
            if cur.count == size { out.append(cur); cur = "" }
        }
        if !cur.isEmpty { out.append(cur) }
        return out.joined(separator: " ")
    }

    public static func reasonWords(_ reason: String?) -> String? {
        switch reason ?? "" {
        case "auto": return "taken automatically"
        case "manual": return "you took it"
        case "before restore": return "before a restore"
        default: return nil
        }
    }

    public static func filesWords(_ n: Int?) -> String? {
        guard let n = n else { return nil }
        return n == 1 ? "1 file" : "\(n) files"
    }

    /// "24 Dec at 10:42" ("24 Dec 2025 at 10:42" in another year); "" when the date cannot be read.
    public static func when(_ iso: String?, now: Date = Date(), calendar: Calendar = .current) -> String {
        guard let d = Presenter.date(iso) else { return "" }
        return when(d, now: now, calendar: calendar)
    }

    public static func when(_ d: Date, now: Date = Date(), calendar: Calendar = .current) -> String {
        let f = DateFormatter()
        f.calendar = calendar
        f.timeZone = calendar.timeZone
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = calendar.component(.year, from: d) == calendar.component(.year, from: now) ? "d MMM" : "d MMM yyyy"
        let hm = calendar.dateComponents([.hour, .minute], from: d)
        return f.string(from: d) + " at " + Presenter.shownClock(hour: hm.hour ?? 0, minute: hm.minute ?? 0, calendar: calendar)
    }

    /// A snapshot id's time ("000012-20261224T104200Z" -> 2026-12-24 10:42:00 UTC).
    public static func idDate(_ id: String?) -> Date? {
        guard let id = id, validId(id), let t = id.split(separator: "-").last else { return nil }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "yyyyMMdd'T'HHmmss'Z'"
        return f.date(from: String(t))
    }

    /// One row: "taken automatically · 48 files" (the date is shown on its own).
    public static func rowDetail(_ s: DNA.Snapshot) -> String {
        if s.damaged { return "This snapshot is damaged and cannot be restored." }
        return [reasonWords(s.reason), filesWords(s.files)].compactMap { $0 }.joined(separator: " · ")
    }

    public static func rowTitle(_ s: DNA.Snapshot, now: Date = Date(), calendar: Calendar = .current) -> String {
        let w = when(s.createdAt, now: now, calendar: calendar)
        if !w.isEmpty { return w }
        if let d = idDate(s.id) { return when(d, now: now, calendar: calendar) }
        return "Snapshot"
    }

    public static func restoreTitle(_ s: DNA.Snapshot, now: Date = Date(), calendar: Calendar = .current) -> String {
        "Put your turtle back as it was on \(rowTitle(s, now: now, calendar: calendar))?"
    }

    public static let restoreMessage = "Its charters, helper settings, rules, folders, loops and AI tool settings go back "
        + "to that moment; files added since are moved aside, not deleted. Your connections to other turtles, safe mode "
        + "and what you closed since (a browser Stop, a site set to never, abilities you switched off, holds) stay as "
        + "they are now. Turtle takes a snapshot of now first, so you can undo this."

    public static func restoreQuestion(_ s: DNA.Snapshot, now: Date = Date(), calendar: Calendar = .current) -> String {
        restoreTitle(s, now: now, calendar: calendar) + " " + restoreMessage
    }

    /// "Restored. Undo: restore the snapshot from 24 Dec at 10:42"
    public static func restored(undo: String?, now: Date = Date(), calendar: Calendar = .current) -> String {
        guard let d = idDate(undo) else { return "Restored." }
        return "Restored. Undo: restore the snapshot from \(when(d, now: now, calendar: calendar))"
    }

    public static func fingerprintLine(_ fp: String?) -> String? {
        guard let f = fp?.trimmingCharacters(in: .whitespaces), !f.isEmpty else { return nil }
        return "Check this matches the other Mac: " + f
    }

    /// The newest snapshot taken before an alert ("at"), to undo what the alert is about. Damaged ones are skipped.
    public static func snapshotBefore(_ at: String?, in snaps: [DNA.Snapshot]) -> DNA.Snapshot? {
        guard let t = Presenter.date(at) else { return nil }
        var best: (DNA.Snapshot, Date)?
        for s in snaps where !s.damaged {
            guard let d = Presenter.date(s.createdAt) ?? idDate(s.id), d < t else { continue }
            if best == nil || d > best!.1 { best = (s, d) }
        }
        return best?.0
    }

    /// Whether a safety alert offers "Restore a snapshot from before this".
    public static func restoreOffer(_ a: Safety.Alert, dna: DNA?) -> DNA.Snapshot? {
        guard a.sensor == "dna" else { return nil }
        return snapshotBefore(a.at, in: dna?.snapshots ?? [])
    }

    /// Whether `dna auto` is due: at launch (never tried) and then hourly; only for a set-up turtle the app can read.
    public static func autoDue(lastTried: Date?, now: Date = Date(), setUp: Bool, dna: DNA?) -> Bool {
        guard setUp, let d = dna, let o = d.orgId, !o.isEmpty else { return false }
        guard let last = lastTried else { return true }
        return now.timeIntervalSince(last) >= autoEvery
    }

    /// A file name for an export: "<turtle name>.turtledna" (no folder separators).
    public static func exportName(_ turtle: String) -> String {
        var n = turtle.components(separatedBy: CharacterSet(charactersIn: "/:\\\n\r\t")).joined(separator: " ")
            .trimmingCharacters(in: .whitespaces)
        while n.hasPrefix(".") { n.removeFirst() }
        return (n.isEmpty ? Presenter.defaultName : n) + "." + fileSuffix
    }

    /// The folder an import goes into by default: ~/Turtle-<name> (~/Turtle-<name>-2 ... when that is taken).
    public static func importFolder(home: String, name: String?, exists: (String) -> Bool) -> String {
        let clean = (name ?? "").components(separatedBy: CharacterSet.alphanumerics.inverted)
            .filter { !$0.isEmpty }.joined(separator: "-")
        let base = home + "/Turtle" + (clean.isEmpty ? "" : "-" + String(clean.prefix(40)))
        if !exists(base) { return base }
        for i in 2...99 where !exists(base + "-\(i)") { return base + "-\(i)" }
        return base + "-\(Int(Date().timeIntervalSince1970))"
    }

    /// Whether a path is inside the turtle's folder (an export must be saved elsewhere).
    public static func inside(_ path: String, folder: String?) -> Bool {
        guard let f = folder, !f.isEmpty else { return false }
        let a = URL(fileURLWithPath: path).standardizedFileURL.path
        let b = URL(fileURLWithPath: f).standardizedFileURL.path
        return a == b || a.hasPrefix(b.hasSuffix("/") ? b : b + "/")
    }
}
