import Foundation

// 0.1.7 M4 (owner directive D): "describe it -> Turtle fills in the plan and breaks it into parts, looks for turtles it
// can connect to and recommends them for the parts; the user just confirms." The plan, the checks and the
// recommendations all live in the toolkit (`organism mesh plan ... --json`, core/mesh/draft.py; `mesh ability ...`,
// core/mesh/ability.py). This file only reads their JSON, says which screen a status means, and writes the edits file
// (what the person changed) that `plan confirm --edits` takes. Nothing here decides who does a part.

// MARK: - commands (the arguments after `organism`; pattern: ModelCommands)

public enum DraftCommands {
    public static let list = ["mesh", "plan", "list", "--json"]
    /// Internet unless a shared folder is given (the same carrier choice as the manual Start a project form).
    public static func new(describe: String, folder: String? = nil) -> [String] {
        ["mesh", "plan", "new", "--describe", describe] + (folder.map { ["--folder", $0] } ?? ["--internet"]) + ["--json"]
    }
    public static func show(_ id: String) -> [String] { ["mesh", "plan", "show", id, "--json"] }
    public static func retry(_ id: String) -> [String] { ["mesh", "plan", "retry", id, "--json"] }
    public static func drop(_ id: String) -> [String] { ["mesh", "plan", "drop", id, "--json"] }
    public static func confirm(_ id: String, editsFile: String? = nil, folder: String? = nil) -> [String] {
        ["mesh", "plan", "confirm", id] + (editsFile.map { ["--edits", $0] } ?? [])
            + (folder.map { ["--folder", $0] } ?? []) + ["--json"]
    }
}

public enum AbilityCommands {
    public static let show = ["mesh", "ability", "show", "--json"]
    public static let refresh = ["mesh", "ability", "refresh", "--json"]
    public static let off = ["mesh", "ability", "off", "--json"]
    /// Turning it on agrees to exactly the text version that was shown.
    public static func on(agree version: String, presence: Bool = false) -> [String] {
        ["mesh", "ability", "on", "--agree", version] + (presence ? ["--presence"] : []) + ["--json"]
    }
    public static func presence(_ on: Bool) -> [String] { ["mesh", "ability", "presence", on ? "on" : "off", "--json"] }
}

// MARK: - the draft JSON (`plan new|show|retry|drop|confirm --json`)

/// Lenient reads: a missing or null key is the empty value, never a failed decode (a needs_fix draft may be partial).
private extension KeyedDecodingContainer {
    func str(_ k: Key) -> String? { (try? decodeIfPresent(String.self, forKey: k)) ?? nil }
    func strs(_ k: Key) -> [String] { ((try? decodeIfPresent([String].self, forKey: k)) ?? nil) ?? [] }
    func flag(_ k: Key, _ dflt: Bool = false) -> Bool { ((try? decodeIfPresent(Bool.self, forKey: k)) ?? nil) ?? dflt }
    func num(_ k: Key) -> Int? {
        if let v = (try? decodeIfPresent(Int.self, forKey: k)) ?? nil { return v }
        if let v = (try? decodeIfPresent(Double.self, forKey: k)) ?? nil { return Int(v) }
        return nil
    }
}

/// One "Who does it" choice: you, or a linked turtle that shares its ability card.
public struct DraftChoice: Decodable, Equatable, Identifiable {
    public let to: String
    public let name: String
    public let fits: Bool
    public let hasTools: Bool
    public let room: Int?
    public let busy: Bool
    public let markedDown: Bool
    public let why: String
    public var id: String { to }

    enum K: String, CodingKey { case to, name, fits, has_tools, room, busy, marked_down, why }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: K.self)
        to = c.str(.to) ?? "you"
        name = c.str(.name) ?? to
        fits = c.flag(.fits, true)
        hasTools = c.flag(.has_tools, true)
        room = c.num(.room)
        busy = c.flag(.busy)
        markedDown = c.flag(.marked_down)
        why = c.str(.why) ?? ""
    }

    /// A choice that lacks a tool the part needs, was marked down, or does not fit shows its reason under its name.
    public var showsWhy: Bool { (!hasTools || markedDown || !fits) && !why.isEmpty }
    /// Marked-down turtles are shown but can't be picked; everything else can (the person decides).
    public var selectable: Bool { !markedDown }
}

public struct DraftSuggested: Decodable, Equatable {
    public let to: String
    public let name: String
    public let why: String

    enum K: String, CodingKey { case to, name, why }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: K.self)
        to = c.str(.to) ?? "you"
        name = c.str(.name) ?? to
        why = c.str(.why) ?? ""
    }
}

public struct DraftPart: Decodable, Equatable {
    public let name: String
    public let folders: [String]
    public let task: String
    public let check: String
    public let needs: [String]
    public let suggested: DraftSuggested?
    public let choices: [DraftChoice]
    /// who does it now ("you" or a link id) and that one's name
    public let to: String
    public let toName: String?
    /// what leaves this Mac for this part (empty when it stays with you) and the line under it
    public let leaves: [String]
    public let leavesNote: String?

    enum K: String, CodingKey { case name, folders, task, check, needs, suggested, choices, to, to_name, leaves, leaves_note }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: K.self)
        name = c.str(.name) ?? ""
        folders = c.strs(.folders)
        task = c.str(.task) ?? ""
        check = c.str(.check) ?? ""
        needs = c.strs(.needs)
        suggested = (try? c.decodeIfPresent(DraftSuggested.self, forKey: .suggested)) ?? nil
        choices = ((try? c.decodeIfPresent([DraftChoice].self, forKey: .choices)) ?? nil) ?? []
        to = c.str(.to) ?? "you"
        toName = c.str(.to_name)
        leaves = c.strs(.leaves)
        leavesNote = c.str(.leaves_note)
    }
}

public struct DraftBody: Decodable, Equatable {
    public let name: String
    public let purpose: String
    public let core: [String]
    public let parts: [DraftPart]
    /// what leaves this Mac for a part given to ANY other turtle (the toolkit's one list; privacy review C2)
    public let leavesIfSent: [String]
    public let leavesIfSentNote: String?

    enum K: String, CodingKey { case name, purpose, core, parts, leaves_if_sent, leaves_if_sent_note }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: K.self)
        name = c.str(.name) ?? ""
        purpose = c.str(.purpose) ?? ""
        core = c.strs(.core)
        parts = ((try? c.decodeIfPresent([DraftPart].self, forKey: .parts)) ?? nil) ?? []
        leavesIfSent = c.strs(.leaves_if_sent)
        leavesIfSentNote = c.str(.leaves_if_sent_note)
    }
}

/// After Confirm: one per part given to another turtle.
public struct DraftInvite: Decodable, Equatable, Identifiable {
    public let part: String
    public let to: String
    public let name: String
    public let sent: Bool
    public let expiresInMinutes: Int?
    /// folder projects: the code to send yourself, with a ready sentence
    public let code: String?
    public let say: String?
    public let error: String?
    public var id: String { part }

    enum K: String, CodingKey { case part, to, name, sent, expires_in_minutes, code, say, error }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: K.self)
        part = c.str(.part) ?? ""
        to = c.str(.to) ?? ""
        name = c.str(.name) ?? to
        sent = c.flag(.sent)
        expiresInMinutes = c.num(.expires_in_minutes)
        code = c.str(.code)
        say = c.str(.say)
        error = c.str(.error)
    }
}

public struct ProjectDraft: Decodable, Equatable, Identifiable {
    public let id: String
    public let status: String
    public let describe: String
    public let carrier: String?
    public let folder: String?
    public let errors: [String]
    public let tries: Int
    public let createdAt: String?
    /// the project made by Confirm (open that project's screen)
    public let project: String?
    public let invites: [DraftInvite]
    /// a ready-made one-line status sentence
    public let say: String?
    public let draft: DraftBody?

    enum K: String, CodingKey { case id, status, describe, carrier, folder, errors, tries, created_at, project, invites, say, draft }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: K.self)
        id = try c.decode(String.self, forKey: .id)
        status = c.str(.status) ?? ""
        describe = c.str(.describe) ?? ""
        carrier = c.str(.carrier)
        folder = c.str(.folder)
        errors = c.strs(.errors)
        tries = c.num(.tries) ?? 0
        createdAt = c.str(.created_at)
        project = c.str(.project)
        invites = ((try? c.decodeIfPresent([DraftInvite].self, forKey: .invites)) ?? nil) ?? []
        say = c.str(.say)
        draft = (try? c.decodeIfPresent(DraftBody.self, forKey: .draft)) ?? nil
    }

    public var screen: DraftScreen { DraftFlow.screen(status) }
}

/// `plan list --json`
public struct DraftList: Decodable, Equatable {
    public struct Row: Decodable, Equatable {
        public let id: String
        public let status: String
        public let describe: String?
        public let name: String?
    }
    public let drafts: [Row]
}

// MARK: - the ability card (`mesh ability show|on|off|presence|refresh --json`, and a link's "card" in `mesh status`)

/// What one turtle shares about itself: a claim, not a trust mark.
public struct AbilityFacts: Decodable, Equatable {
    public let model: String?
    public let ctx: Int?
    public let tools: [String]
    public let avail: String?

    enum K: String, CodingKey { case model, ctx, tools, avail }

    public init(model: String?, ctx: Int?, tools: [String], avail: String?) {
        self.model = model; self.ctx = ctx; self.tools = tools; self.avail = avail
    }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: K.self)
        model = c.str(.model)
        ctx = c.num(.ctx)
        tools = c.strs(.tools)
        avail = c.str(.avail)
    }

    /// The one-line caption under a connected turtle, in the order of the toolkit's own words (ability.card_words),
    /// said without "tokens" or "context": "small model, reads about 8K at once, can use a browser".
    public var contactWords: String {
        let sizes = ["small": "small model", "medium": "medium model", "large": "large model"]
        var bits = [sizes[model ?? ""] ?? "model size unknown"]
        if let n = ctx, n > 0 { bits.append("reads about \(n / 1024)K at once") } else { bits.append("how much it reads at once is not known") }
        let names = ["browser": "a browser", "image": "pictures", "video": "video"]
        let t = tools.compactMap { names[$0] }
        bits.append(t.isEmpty ? "no browser or pictures" : "can use " + t.joined(separator: " and "))
        if let a = avail, !a.isEmpty { bits.append(a) }
        return bits.joined(separator: ", ")
    }
}

public struct AbilityCard: Decodable, Equatable {
    public let on: Bool
    public let presence: Bool
    public let version: String
    public let lines: [String]
    public let presenceLine: String
    public let wouldSend: AbilityFacts?
    public let words: String
    public let sharedWith: [String]
    public let meshOff: Bool

    enum K: String, CodingKey { case on, presence, version, lines, presence_line, would_send, words, shared_with, mesh_off }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: K.self)
        on = c.flag(.on)
        presence = c.flag(.presence)
        version = c.str(.version) ?? ""
        lines = c.strs(.lines)
        presenceLine = c.str(.presence_line) ?? ""
        wouldSend = (try? c.decodeIfPresent(AbilityFacts.self, forKey: .would_send)) ?? nil
        words = c.str(.words) ?? ""
        sharedWith = c.strs(.shared_with)
        meshOff = c.flag(.mesh_off)
    }
}

// MARK: - the screens and the edits

public enum DraftScreen: Equatable {
    case describe, planning, ready, needsFix, confirmed, dropped
}

/// One part as the person sees and changes it before Confirm.
public struct DraftEditable: Equatable, Identifiable {
    public let id: String
    /// the part's name in Turtle's plan (nil: a part the person added)
    public let was: String?
    public var name: String
    /// as typed: "web/, docs/web/"
    public var folders: String
    public var task: String
    public var check: String
    public var needs: [String]
    public var to: String

    public init(id: String, was: String?, name: String, folders: String, task: String, check: String,
                needs: [String], to: String) {
        self.id = id; self.was = was; self.name = name; self.folders = folders; self.task = task; self.check = check
        self.needs = needs; self.to = to
    }

    public init(_ p: DraftPart, index: Int) {
        self.init(id: "\(index)-\(p.name)", was: p.name, name: p.name, folders: p.folders.joined(separator: ", "),
                  task: p.task, check: p.check, needs: p.needs, to: p.to)
    }
}

/// The edits file of `plan confirm --edits` (draft.apply_edits): only what changed. When "parts" is given it is the
/// full list, each part complete (the toolkit rebuilds every part from it; a left-out part is removed).
public struct DraftEdits: Encodable, Equatable {
    public struct Part: Encodable, Equatable {
        public let name: String
        public let was: String?
        public let folders: [String]
        public let task: String
        public let check: String
        public let needs: [String]
        public let to: String
    }
    public var name: String?
    public var purpose: String?
    public var parts: [Part]?

    public var isEmpty: Bool { name == nil && purpose == nil && parts == nil }

    public func json() -> Data? {
        let e = JSONEncoder()
        e.outputFormatting = [.sortedKeys]
        return try? e.encode(self)
    }
}

public enum DraftFlow {
    public static let describeMax = 2000            // draft.DESCRIBE_MAX
    public static let describeMin = 10              // cmd_new refuses less ("say in a sentence or two")

    public static func screen(_ status: String?) -> DraftScreen {
        switch status ?? "" {
        case "planning": return .planning
        case "ready": return .ready
        case "confirming": return .ready          // stopped half-way: the same screen, Confirm again finishes it
        case "needs_fix": return .needsFix
        case "confirmed": return .confirmed
        case "dropped": return .dropped
        default: return .describe
        }
    }

    /// A draft worth reopening when Start a project is opened again (still planning, or waiting for the person).
    public static func unfinished(_ status: String) -> Bool {
        ["planning", "ready", "needs_fix", "confirming"].contains(status)
    }

    /// "plan: the plan is not ready yet" -> "The plan is not ready yet"
    public static func plain(_ e: String?) -> String {
        var s = (e ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        for p in ["plan: ", "mesh: ", "project: "] where s.hasPrefix(p) { s = String(s.dropFirst(p.count)) }
        if s.isEmpty { return "Turtle didn't answer. Try again in a moment." }
        return s.prefix(1).uppercased() + String(s.dropFirst())
    }

    public static func editable(_ d: DraftBody?) -> [DraftEditable] {
        (d?.parts ?? []).enumerated().map { DraftEditable($0.element, index: $0.offset) }
    }

    /// "a/, b/ c/" -> ["a/", "b/", "c/"] (the toolkit splits a folders string the same way: commas and spaces)
    public static func folderList(_ s: String) -> [String] {
        s.split(whereSeparator: { $0 == "," || $0.isWhitespace }).map(String.init)
    }

    /// What the person changed, against Turtle's draft. Name and purpose are compared trimmed; parts are sent (all of
    /// them) when any part was changed, removed, added, reordered or given to someone else.
    public static func edits(original: DraftBody?, name: String, purpose: String, parts: [DraftEditable]) -> DraftEdits {
        var out = DraftEdits()
        let n = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let p = purpose.trimmingCharacters(in: .whitespacesAndNewlines)
        if n != (original?.name ?? "") { out.name = n }
        if p != (original?.purpose ?? "") { out.purpose = p }
        let before = original?.parts ?? []
        var changed = before.count != parts.count
        for (i, e) in parts.enumerated() where !changed {
            let o = before[i]
            changed = e.was != o.name || e.name.trimmingCharacters(in: .whitespaces) != o.name
                || folderList(e.folders) != o.folders || e.task.trimmingCharacters(in: .whitespacesAndNewlines) != o.task
                || e.check.trimmingCharacters(in: .whitespacesAndNewlines) != o.check || e.needs != o.needs || e.to != o.to
        }
        if changed {
            out.parts = parts.map { e in
                let nm = e.name.trimmingCharacters(in: .whitespaces)
                return DraftEdits.Part(name: nm, was: (e.was != nil && e.was != nm) ? e.was : nil,
                                       folders: folderList(e.folders),
                                       task: e.task.trimmingCharacters(in: .whitespacesAndNewlines),
                                       check: e.check.trimmingCharacters(in: .whitespacesAndNewlines),
                                       needs: e.needs, to: e.to)
            }
        }
        return out
    }

    /// The "Leaves this Mac" box shows (always, not behind a disclosure) whenever a part goes to another turtle.
    public static func showsLeaves(to: String) -> Bool { to != "you" }

    /// What leaves this Mac for a part given to `to`. The toolkit lists it per part for the turtle it chose; when the
    /// person picks another turtle in the app, the same list is used (it is the same for every turtle: the toolkit's
    /// LEAVES), taken from this part or another part of the draft; the fallback is the toolkit's text, word for word.
    public static func leaves(_ part: DraftPart?, to: String, in body: DraftBody?) -> (lines: [String], note: String) {
        guard showsLeaves(to: to) else { return ([], "") }
        if let b = body, !b.leavesIfSent.isEmpty { return (b.leavesIfSent, b.leavesIfSentNote ?? fallbackNote) }
        let given = [part].compactMap { $0 } + (body?.parts ?? [])
        let src = given.first { !$0.leaves.isEmpty && $0.to != "you" }
        return (src?.leaves ?? fallbackLeaves, src?.leavesNote ?? fallbackNote)
    }

    public static let fallbackLeaves = ["the project's name, purpose and plan, and the descriptions of its parts",
                                        "a one-time invitation code for this part"]
    public static let fallbackNote = "No files. Shared files go only when you add them yourself."

    /// "browser" -> "needs a browser" (a badge)
    public static func needWords(_ n: String) -> String {
        switch n {
        case "browser": return "needs a browser"
        case "image": return "needs pictures"
        case "video": return "needs video"
        default: return "needs " + n
        }
    }
}
