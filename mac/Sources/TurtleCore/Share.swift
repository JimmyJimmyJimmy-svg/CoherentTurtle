import Foundation

// 0.2 M3: share one artifact with a linked turtle. Contract: core/mesh/share.py docstring (`organism mesh share
// prepare|send|list|accept|decline|withdraw|ask-first ... --json`; refusal = exit 2 + "mesh: <why>" on stderr). The
// app only draws and runs one verb per button; the rules that need no AppKit live here and are tested on Linux:
// decoding (every optional field may be missing), who can receive, the note's bytes, which incoming rows are cards
// or short lines, which rows are new enough to notify, and how often to sync while something travels.

/// `mesh share prepare <artifact> [--keep-details]`: what would leave, and to whom it could go.
public struct SharePrepare: Decodable, Equatable {
    public var artifact: Item
    public var details: Details
    public var bytesAfter: Int64?
    public var canSend: Bool
    public var whyNot: String?
    /// What the person was shown (a hash of the cleaned copy): send passes it back and the toolkit refuses when the
    /// file changed in between.
    public var seen: String?
    public var recipients: [Recipient]
    public var caps: Caps?
    public var leaves: [String]
    public var theyCan: [String]
    public var theyCannot: [String]

    public struct Item: Decodable, Equatable {
        public var id: String?
        public var title: String?
        public var kind: String?
        public var ext: String?
        public var bytes: Int64?
        public var file: String?
        public var realPath: String?
        public var origin: String?
        enum CodingKeys: String, CodingKey {
            case id, title, kind, ext, bytes, file, origin
            case realPath = "real_path"
        }
        public init() {}
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            id = try? c.decodeIfPresent(String.self, forKey: .id)
            title = try? c.decodeIfPresent(String.self, forKey: .title)
            kind = try? c.decodeIfPresent(String.self, forKey: .kind)
            ext = try? c.decodeIfPresent(String.self, forKey: .ext)
            bytes = try? c.decodeIfPresent(Int64.self, forKey: .bytes)
            file = try? c.decodeIfPresent(String.self, forKey: .file)
            realPath = try? c.decodeIfPresent(String.self, forKey: .realPath)
            origin = try? c.decodeIfPresent(String.self, forKey: .origin)
        }
    }

    /// Hidden details (location, author, ...) in plain words: found in the file, removed from the copy, and those
    /// this kind of file cannot lose.
    public struct Details: Decodable, Equatable {
        public var found: [String] = []
        public var removed: [String] = []
        public var kept: [String] = []
        enum CodingKeys: String, CodingKey { case found, removed, kept }
        public init() {}
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            found = ((try? c.decodeIfPresent([String].self, forKey: .found)) ?? nil) ?? []
            removed = ((try? c.decodeIfPresent([String].self, forKey: .removed)) ?? nil) ?? []
            kept = ((try? c.decodeIfPresent([String].self, forKey: .kept)) ?? nil) ?? []
        }
    }

    /// A linked turtle and whether it can take this item now (why not, in the toolkit's words).
    public struct Recipient: Decodable, Equatable, Identifiable {
        public var id: String
        public var name: String?
        public var can: Bool
        public var whyNot: String?
        public var todayLeft: Int64?
        public var queued: Int?
        enum CodingKeys: String, CodingKey {
            case id, name, can, queued
            case whyNot = "why_not", todayLeft = "today_left"
        }
        public init(id: String, name: String?, can: Bool, whyNot: String? = nil) {
            self.id = id; self.name = name; self.can = can; self.whyNot = whyNot
        }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            id = try c.decode(String.self, forKey: .id)
            name = try? c.decodeIfPresent(String.self, forKey: .name)
            can = ((try? c.decodeIfPresent(Bool.self, forKey: .can)) ?? nil) ?? false
            whyNot = try? c.decodeIfPresent(String.self, forKey: .whyNot)
            todayLeft = try? c.decodeIfPresent(Int64.self, forKey: .todayLeft)
            queued = try? c.decodeIfPresent(Int.self, forKey: .queued)
        }
    }

    public struct Caps: Decodable, Equatable {
        public var artifact: Int64?
        public var linkDay: Int64?
        enum CodingKeys: String, CodingKey {
            case artifact
            case linkDay = "link_day"
        }
    }

    enum CodingKeys: String, CodingKey {
        case artifact, details, recipients, caps, leaves
        case seen
        case bytesAfter = "bytes_after", canSend = "can_send", whyNot = "why_not", theyCan = "they_can",
             theyCannot = "they_cannot"
    }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        artifact = ((try? c.decodeIfPresent(Item.self, forKey: .artifact)) ?? nil) ?? Item()
        details = ((try? c.decodeIfPresent(Details.self, forKey: .details)) ?? nil) ?? Details()
        bytesAfter = try? c.decodeIfPresent(Int64.self, forKey: .bytesAfter)
        canSend = ((try? c.decodeIfPresent(Bool.self, forKey: .canSend)) ?? nil) ?? false
        whyNot = try? c.decodeIfPresent(String.self, forKey: .whyNot)
        seen = try? c.decodeIfPresent(String.self, forKey: .seen)
        let rows = (try? c.decodeIfPresent([Lossy<Recipient>].self, forKey: .recipients)) ?? nil
        recipients = (rows ?? []).compactMap { $0.value }
        caps = try? c.decodeIfPresent(Caps.self, forKey: .caps)
        leaves = ((try? c.decodeIfPresent([String].self, forKey: .leaves)) ?? nil) ?? []
        theyCan = ((try? c.decodeIfPresent([String].self, forKey: .theyCan)) ?? nil) ?? []
        theyCannot = ((try? c.decodeIfPresent([String].self, forKey: .theyCannot)) ?? nil) ?? []
    }
}

/// `mesh share send ...` -> {"offers": [{offer, to, name, state}]}.
public struct ShareSendReply: Decodable, Equatable {
    public var offers: [Sent]
    public struct Sent: Decodable, Equatable {
        public var offer: String?
        public var to: String?
        public var name: String?
        public var state: String?
    }
    enum CodingKeys: String, CodingKey { case offers }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        let rows = (try? c.decodeIfPresent([Lossy<Sent>].self, forKey: .offers)) ?? nil
        offers = (rows ?? []).compactMap { $0.value }
    }
}

/// accept / decline / withdraw / ask-first -> {"ok": true, ...}.
public struct ShareOK: Decodable, Equatable {
    public var ok: Bool?
    public var askFirst: Bool?
    public var asked: Bool?
    enum CodingKeys: String, CodingKey {
        case ok, asked
        case askFirst = "ask_first"
    }
}

/// `mesh share list`: what you shared (out), what others share with you (in), per linked turtle whether you are
/// asked first, whether items arrive on their own here, and whether something travels now.
public struct ShareList: Decodable, Equatable {
    public var v: Int?
    public var out: [Out]
    public var incoming: [In]
    public var links: [String: LinkInfo]
    public var autoReceive: Bool?
    public var active: Bool?

    /// One item you shared with one turtle.
    public struct Out: Decodable, Equatable, Identifiable {
        public var offer: String
        public var artifact: String?
        public var title: String?
        public var kind: String?
        public var bytes: Int64?
        public var to: String?
        public var name: String?
        public var state: String?
        public var stateWords: String?
        public var at: String?
        public var why: String?
        public var note: String?
        public var deleteAsked: String?
        public var id: String { offer }
        enum CodingKeys: String, CodingKey {
            case offer, artifact, title, kind, bytes, to, name, state, at, why, note
            case stateWords = "state_words", deleteAsked = "delete_asked"
        }
        public init(offer: String, artifact: String?, name: String?, state: String?, stateWords: String? = nil) {
            self.offer = offer; self.artifact = artifact; self.name = name; self.state = state
            self.stateWords = stateWords
        }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            offer = try c.decode(String.self, forKey: .offer)
            artifact = try? c.decodeIfPresent(String.self, forKey: .artifact)
            title = try? c.decodeIfPresent(String.self, forKey: .title)
            kind = try? c.decodeIfPresent(String.self, forKey: .kind)
            bytes = try? c.decodeIfPresent(Int64.self, forKey: .bytes)
            to = try? c.decodeIfPresent(String.self, forKey: .to)
            name = try? c.decodeIfPresent(String.self, forKey: .name)
            state = try? c.decodeIfPresent(String.self, forKey: .state)
            stateWords = try? c.decodeIfPresent(String.self, forKey: .stateWords)
            at = try? c.decodeIfPresent(String.self, forKey: .at)
            why = try? c.decodeIfPresent(String.self, forKey: .why)
            note = try? c.decodeIfPresent(String.self, forKey: .note)
            deleteAsked = try? c.decodeIfPresent(String.self, forKey: .deleteAsked)
        }
    }

    /// One item another turtle shares with you (`offer` carries the link: "<link id>:<id>", as accept needs it).
    public struct In: Decodable, Equatable, Identifiable {
        public var offer: String
        public var from: String?
        public var name: String?
        public var fingerprint: String?
        public var title: String?
        public var note: String?
        public var kind: String?
        public var bytes: Int64?
        public var state: String?
        public var stateWords: String?
        public var progress: Double?
        public var at: String?
        public var why: String?
        public var item: String?
        public var via: String?
        public var id: String { offer }
        enum CodingKeys: String, CodingKey {
            case offer, from, name, fingerprint, title, note, kind, bytes, state, progress, at, why, item, via
            case stateWords = "state_words"
        }
        public init(offer: String, name: String?, title: String?, state: String?, bytes: Int64? = nil,
                    progress: Double? = nil, at: String? = nil) {
            self.offer = offer; self.name = name; self.title = title; self.state = state; self.bytes = bytes
            self.progress = progress; self.at = at
        }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            offer = try c.decode(String.self, forKey: .offer)
            from = try? c.decodeIfPresent(String.self, forKey: .from)
            name = try? c.decodeIfPresent(String.self, forKey: .name)
            fingerprint = try? c.decodeIfPresent(String.self, forKey: .fingerprint)
            title = try? c.decodeIfPresent(String.self, forKey: .title)
            note = try? c.decodeIfPresent(String.self, forKey: .note)
            kind = try? c.decodeIfPresent(String.self, forKey: .kind)
            bytes = try? c.decodeIfPresent(Int64.self, forKey: .bytes)
            state = try? c.decodeIfPresent(String.self, forKey: .state)
            stateWords = try? c.decodeIfPresent(String.self, forKey: .stateWords)
            progress = try? c.decodeIfPresent(Double.self, forKey: .progress)
            at = try? c.decodeIfPresent(String.self, forKey: .at)
            why = try? c.decodeIfPresent(String.self, forKey: .why)
            item = try? c.decodeIfPresent(String.self, forKey: .item)
            via = try? c.decodeIfPresent(String.self, forKey: .via)
        }
    }

    public struct LinkInfo: Decodable, Equatable {
        public var name: String?
        public var askFirst: Bool?
        public var readsShares: Bool?
        enum CodingKeys: String, CodingKey {
            case name
            case askFirst = "ask_first", readsShares = "reads_shares"
        }
        public init(name: String?, askFirst: Bool?, readsShares: Bool? = true) {
            self.name = name; self.askFirst = askFirst; self.readsShares = readsShares
        }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            name = try? c.decodeIfPresent(String.self, forKey: .name)
            askFirst = try? c.decodeIfPresent(Bool.self, forKey: .askFirst)
            readsShares = try? c.decodeIfPresent(Bool.self, forKey: .readsShares)
        }
    }

    enum CodingKeys: String, CodingKey {
        case v, out, links, active
        case incoming = "in", autoReceive = "auto_receive"
    }

    public init(out: [Out] = [], incoming: [In] = [], links: [String: LinkInfo] = [:], autoReceive: Bool? = true,
                active: Bool? = false) {
        self.v = 1; self.out = out; self.incoming = incoming; self.links = links; self.autoReceive = autoReceive
        self.active = active
    }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        v = try? c.decodeIfPresent(Int.self, forKey: .v)
        let o = (try? c.decodeIfPresent([Lossy<Out>].self, forKey: .out)) ?? nil
        out = (o ?? []).compactMap { $0.value }
        let i = (try? c.decodeIfPresent([Lossy<In>].self, forKey: .incoming)) ?? nil
        incoming = (i ?? []).compactMap { $0.value }
        links = ((try? c.decodeIfPresent([String: LinkInfo].self, forKey: .links)) ?? nil) ?? [:]
        autoReceive = try? c.decodeIfPresent(Bool.self, forKey: .autoReceive)
        active = try? c.decodeIfPresent(Bool.self, forKey: .active)
    }
}

/// Sharing: the rules.
public enum Share {
    // MARK: the toolkit arguments (after `mesh`, before `--json`: Mesh.call adds both)

    public static func prepareArgs(_ artifact: String, keepDetails: Bool) -> [String] {
        ["share", "prepare", artifact] + (keepDetails ? ["--keep-details"] : [])
    }

    /// The note goes only when it has words in it (the toolkit takes the text as typed).
    public static func sendArgs(_ artifact: String, to link: String, note: String, keepDetails: Bool,
                                seen: String = "") -> [String] {
        var a = ["share", "send", artifact, "--to", link, "--seen", seen]
        if !note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { a += ["--note", note] }
        if keepDetails { a.append("--keep-details") }
        return a
    }

    public static let listArgs = ["share", "list"]

    public static func answerArgs(_ offer: String, accept: Bool) -> [String] {
        ["share", accept ? "accept" : "decline", offer]
    }

    public static func withdrawArgs(_ offer: String, delete: Bool) -> [String] {
        ["share", "withdraw", offer] + (delete ? ["--delete"] : [])
    }

    public static func askFirstArgs(_ link: String, on: Bool) -> [String] {
        ["share", "ask-first", link, on ? "on" : "off"]
    }

    // MARK: the Share sheet

    /// Bytes allowed in the note (share.py NOTE_MAX, UTF-8 bytes, as MeshContactMenu.bytesLeft counts them).
    public static let noteMax = 500

    public static func bytesLeft(_ note: String) -> Int { noteMax - note.utf8.count }

    /// Whether "Share..." is offered for this card: only in the Turtle window (the sheet needs an ordinary window),
    /// for own items and received ones (reshare) that are still there.
    public static func canShare(_ a: Artifact, window: Bool) -> Bool { window && a.isThere }

    /// 0.2.0-test.9 (owner 2026-12-25: right-click only could not be found): what the VISIBLE Share control on a card
    /// (and in an opened item's details) shows. It is never hidden: on, or off with the reason as its help text.
    /// Nothing is sent from here: the sheet is where the person chooses and presses Send, and it explains how to
    /// link when no turtle can receive (noRecipientHint).
    public enum CardShare: Equatable {
        case on
        case off(String)
    }

    public static let heldShareWhy = "Made in safe mode: it can't be shared until you clear it in Safety > In safe mode."
    public static let goneShareWhy = "It is no longer there, so it can't be shared."

    public static func cardShare(_ a: Artifact) -> CardShare {
        if a.isHeld { return .off(heldShareWhy) }          // never what a safe-mode task made (RC A-B1)
        if !a.isThere { return .off(goneShareWhy) }
        return .on
    }

    /// The visible control's help text.
    public static func cardShareHelp(_ a: Artifact) -> String {
        switch cardShare(a) {
        case .off(let why): return why
        case .on: return "Share it with a turtle you are linked with"
        }
    }

    /// The turtle chosen first: the one already chosen while it can still receive, else the first that can.
    public static func defaultRecipient(_ p: SharePrepare, current: String?) -> String? {
        if let c = current, p.recipients.contains(where: { $0.id == c && $0.can }) { return c }
        return p.recipients.first { $0.can }?.id
    }

    /// Why Send is not possible now (nil = it is): the file itself, then the chosen turtle, then the note.
    public static func sendProblem(_ p: SharePrepare, recipient: String?, note: String) -> String? {
        if !p.canSend { return Presenter.shownText(p.whyNot, max: 300) ?? "This item can't be shared." }
        guard let id = recipient, let r = p.recipients.first(where: { $0.id == id }) else {
            return noRecipientHint(p) ?? "Choose a turtle to share with."
        }
        if !r.can { return Presenter.shownText(r.whyNot, max: 300) ?? "\(name(r)) can't receive this now." }
        let left = bytesLeft(note)
        if left < 0 { return "The note is too long by \(-left)." }
        return nil
    }

    /// When no linked turtle can receive: what to do (nil when one can).
    public static func noRecipientHint(_ p: SharePrepare) -> String? {
        if p.recipients.contains(where: { $0.can }) { return nil }
        if p.recipients.isEmpty {
            return "No linked turtle yet. Link with a turtle in Settings > Turtle mesh, then share with it."
        }
        if p.recipients.count == 1, let r = p.recipients.first {
            return Presenter.shownText(r.whyNot, max: 300) ?? "\(name(r)) can't receive shared items now."
        }
        return "None of your linked turtles can receive this now. Each one says why in the list."
    }

    /// A turtle's name as shown ("a turtle" when it has none).
    public static func name(_ r: SharePrepare.Recipient) -> String { Presenter.shownText(r.name, max: 40) ?? "a turtle" }

    /// The picker's line for a turtle: its name, and why not when it can't receive.
    public static func recipientLine(_ r: SharePrepare.Recipient) -> String {
        if r.can { return name(r) }
        return name(r) + " (can't receive now)"
    }

    /// "Menu.pdf · 81.2 KB" (the size of the copy that leaves).
    public static func fileLine(_ p: SharePrepare) -> String {
        let file = Presenter.shownText(p.artifact.file, max: 80) ?? Presenter.shownText(p.artifact.title, max: 80)
            ?? "This item"
        guard let b = p.bytesAfter ?? p.artifact.bytes, b > 0 else { return file }
        return file + " · " + Presenter.size(b)
    }

    /// "Hidden details removed: location, author" (nil when none were removed).
    public static func removedLine(_ p: SharePrepare) -> String? {
        let r = p.details.removed.compactMap { Presenter.shownText($0, max: 60) }
        return r.isEmpty ? nil : "Hidden details removed: " + r.joined(separator: ", ")
    }

    /// "Kept (can't be removed from this kind of file): author" (nil when none).
    public static func keptLine(_ p: SharePrepare) -> String? {
        let k = p.details.kept.compactMap { Presenter.shownText($0, max: 60) }
        return k.isEmpty ? nil : "Kept (can't be removed from this kind of file): " + k.joined(separator: ", ")
    }

    /// The file the share reads, when it is not where the card says (a link to it, a moved file): shown so the
    /// person knows which file leaves. Nil when the same.
    public static func realPathNote(_ p: SharePrepare, cardPath: String?) -> String? {
        guard let real = p.artifact.realPath, !real.isEmpty else { return nil }
        let shown = (cardPath ?? "").isEmpty ? nil : cardPath
        if let s = shown, URL(fileURLWithPath: s).standardizedFileURL.path == URL(fileURLWithPath: real).standardizedFileURL.path {
            return nil
        }
        return "The file that leaves is " + real
    }

    /// "Sharing with Bob" after Send.
    public static func sentLine(_ r: ShareSendReply, fallback: String) -> String {
        let n = r.offers.compactMap { Presenter.shownText($0.name, max: 40) }.first ?? fallback
        return "Sharing with \(n)"
    }

    // MARK: what you shared (out)

    public static let outActive: Set<String> = ["queued", "sending"]

    /// The rows for one artifact, newest first as listed.
    public static func outgoing(_ l: ShareList?, artifact: String) -> [ShareList.Out] {
        (l?.out ?? []).filter { $0.artifact == artifact }
    }

    /// Withdraw is offered while the item has not reached them.
    public static func canWithdraw(_ o: ShareList.Out) -> Bool { outActive.contains(o.state ?? "") }

    /// "Ask <name> to delete their copy": once it reached them, and not asked yet.
    public static func canAskDelete(_ o: ShareList.Out) -> Bool { o.state == "delivered" && (o.deleteAsked ?? "").isEmpty }

    public static let deleteConfirm = "Their turtle deletes it if it is an honest Turtle; a copy they already saved "
        + "elsewhere stays."

    /// "Bob · Delivered" / "Bob · Refused: too big" / "Bob · Delivered · you asked them to delete it".
    public static func outLine(_ o: ShareList.Out) -> String {
        var s = (Presenter.shownText(o.name, max: 40) ?? "a turtle") + " · " + (Presenter.shownText(o.stateWords, max: 60)
            ?? Presenter.shownText(o.state, max: 30) ?? "")
        if let w = Presenter.shownText(o.why, max: 200) { s += ": " + w }
        if !(o.deleteAsked ?? "").isEmpty { s += " · you asked them to delete it" }
        return s
    }

    // MARK: what others share with you (in)

    public static let inProgress: Set<String> = ["fetching", "checking"]
    public static let inEnded: Set<String> = ["refused", "declined", "withdrawn", "deleted"]

    /// Cards in Shared with me: waiting for your Accept, or on the way (received ones are artifacts already).
    public static func incomingCards(_ l: ShareList?) -> [ShareList.In] {
        (l?.incoming ?? []).filter { $0.state == "ask" || inProgress.contains($0.state ?? "") }
    }

    /// Short lines for items that did not arrive (refused, declined, withdrawn, deleted), the last `days` days.
    public static func incomingEnded(_ l: ShareList?, now: Date = Date(), days: Double = 7) -> [ShareList.In] {
        (l?.incoming ?? []).filter { r in
            guard inEnded.contains(r.state ?? ""), let d = Presenter.date(r.at) else { return false }
            let age = now.timeIntervalSince(d)
            return age >= -300 && age <= days * 86400
        }
    }

    public static func inName(_ r: ShareList.In) -> String { Presenter.shownText(r.name, max: 40) ?? "another turtle" }
    public static func inTitle(_ r: ShareList.In) -> String { Presenter.shownText(r.title, max: 80) ?? "an item" }

    /// "Bob wants to share Menu.pdf (81.2 KB)" / "Bob is sharing Menu.pdf (81.2 KB)".
    public static func cardLine(_ r: ShareList.In) -> String {
        let size = r.bytes.map { " (" + Presenter.size($0) + ")" } ?? ""
        let verb = r.state == "ask" ? "wants to share" : "is sharing"
        return "\(inName(r)) \(verb) \(inTitle(r))\(size)"
    }

    /// The bar's value, 0...1.
    public static func progress(_ r: ShareList.In) -> Double { min(1, max(0, r.progress ?? 0)) }

    /// "Holiday.dmg from Bob · Refused: disk images are not accepted".
    public static func endedLine(_ r: ShareList.In, now: Date = Date()) -> String {
        var parts: [String] = []
        let when = Presenter.ago(r.at, now: now)
        if !when.isEmpty { parts.append(when) }
        parts.append(inTitle(r) + " from " + inName(r))
        var s = parts.joined(separator: " · ") + " · " + (Presenter.shownText(r.stateWords, max: 60) ?? r.state ?? "")
        if let w = Presenter.shownText(r.why, max: 200) { s += ": " + w }
        return s
    }

    /// The per-turtle line when items do not arrive on their own on this Mac.
    public static let waitsForAccept = "Shared items wait for your Accept on this Mac."
}

// MARK: - notifications

/// What the app remembers about incoming rows it already told the person about (app.json; offer -> phase told:
/// "ask", "arriving" or "received").
public struct ShareSeen: Codable, Equatable {
    public var primed = false
    public var told: [String: String] = [:]
    public init() {}
}

/// One notice about a shared item.
public struct SharePost: Equatable {
    public enum Phase: String { case ask, arriving, received }
    public var phase: Phase
    public var offer: String
    public var name: String
    public var title: String

    /// Title and body, in plain words.
    public var words: (title: String, body: String) {
        switch phase {
        case .ask: return ("\(name) wants to share \(title) with you", "Open Shared with me to accept or decline it.")
        case .arriving: return ("\(name) is sharing \(title) with you", "It is arriving now and is kept apart from your files.")
        case .received: return ("\(name) shared \(title) with you", "It is in Shared with me, kept apart from your files.")
        }
    }
}

public enum SharePlanner {
    static let keep = 300

    /// The notices for one list read. The first read only records what exists (no flood after an update). A new row
    /// waiting for Accept: "wants to share"; a new row on its way: "is sharing"; a row that turned received (or is
    /// first seen received): "shared". Each phase of each row is told once.
    public static func plan(_ l: ShareList, seen: inout ShareSeen) -> [SharePost] {
        func phase(_ state: String?) -> SharePost.Phase? {
            switch state ?? "" {
            case "ask": return .ask
            case "fetching", "checking": return .arriving
            case "received": return .received
            default: return nil
            }
        }
        if !seen.primed {
            for r in l.incoming { seen.told[r.offer] = phase(r.state)?.rawValue ?? (r.state ?? "") }
            seen.primed = true
            prune(&seen, l)
            return []
        }
        var out: [SharePost] = []
        for r in l.incoming.reversed() {           // oldest first
            guard let p = phase(r.state) else {
                if seen.told[r.offer] == nil { seen.told[r.offer] = r.state ?? "" }
                continue
            }
            let before = seen.told[r.offer]
            if before == p.rawValue { continue }
            // an Accept moves "ask" to arriving: the person did that, no notice
            let tell = !(p == .arriving && before == SharePost.Phase.ask.rawValue)
            seen.told[r.offer] = p.rawValue
            if tell {
                out.append(SharePost(phase: p, offer: r.offer, name: Share.inName(r), title: Share.inTitle(r)))
            }
        }
        prune(&seen, l)
        return out
    }

    /// Only rows the toolkit still lists are remembered (it keeps 200 finished ones), at most `keep`.
    static func prune(_ seen: inout ShareSeen, _ l: ShareList) {
        let listed = Set(l.incoming.map { $0.offer })
        seen.told = seen.told.filter { listed.contains($0.key) }
        if seen.told.count > keep {
            let order = l.incoming.map { $0.offer }.prefix(keep)
            let keepSet = Set(order)
            seen.told = seen.told.filter { keepSet.contains($0.key) }
        }
    }
}

// MARK: - how often to look

/// The poll's mesh cadence (5 s ticks): `mesh sync` every 12th tick, every 2nd while something is being sent or is
/// arriving; never two syncs at once. `share list` after each sync while something travels or the person looks at
/// Shared with me or a Share sheet; otherwise at most once a minute (for notices).
public enum SharePoll {
    public static let quietEvery = 12
    public static let activeEvery = 2
    public static let listEvery: TimeInterval = 60

    public static func syncDue(tick: Int, active: Bool, syncing: Bool) -> Bool {
        guard !syncing else { return false }
        return active ? tick % activeEvery == 1 : tick % quietEvery == 1
    }

    public static func listAfterSync(active: Bool, watching: Bool) -> Bool { active || watching }

    public static func listDue(last: Date?, now: Date = Date()) -> Bool {
        guard let l = last else { return true }
        return now.timeIntervalSince(l) >= listEvery
    }
}
