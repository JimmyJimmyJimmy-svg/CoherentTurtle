import Foundation

// 0.2 M1: the Artifacts tab (was Files). Finished outputs of Turtle's work (a video, a picture, an app, a document),
// not every file it wrote: work files stay in the Turtle folder. Contract: core/turtle/artifact_ledger.py docstring
// (`organism turtle artifacts --json [--limit N] [--which all|mine|shared]`, `promote <path> --json`,
// `demote <id> --json`). Received items (origin "shared") are never thumbnailed and never opened with their default
// app: Quick Look only, in the window that offers it (no parsing of received bytes by the app).

/// One finished output.
public struct Artifact: Decodable, Equatable, Identifiable {
    public var id: String
    public var kind: String?              // video | image | document | table | app | audio | other
    public var title: String?
    public var path: String?
    public var appId: String?
    public var url: String?               // an app's current address
    public var appName: String?
    public var bytes: Int64?
    public var sha256: String?
    public var madeAt: String?
    public var fromTask: String?
    public var turnId: String?
    public var origin: String?            // own | shared
    public var sharedBy: Sender?
    public var promoted: Bool?
    public var why: String?
    public var exists: Bool?
    public var kindWarning: String?
    // received items only (0.2 M2, core/turtle/quarantine.py): the extension from what the content IS, the sender's
    // note (<= 500 characters, untrusted text), the connection it came over, when Quick Look / the jail showed it
    public var ext: String?
    public var note: String?
    public var link: String?
    public var openedAt: String?
    // RC A-B1: made by a task in safe mode and not yet cleared by the person (core/turtle/artifact_ledger.py
    // safe_hold): treated like a received item (no default app, no Finder, no thumbnail, no share)
    public var safeMode: Bool?
    public var safeModeWhy: String?

    /// Who shared a received item (a turtle in the person's mesh).
    public struct Sender: Decodable, Equatable {
        public var name: String?
        public var fingerprint: String?
        public init(name: String?, fingerprint: String? = nil) { self.name = name; self.fingerprint = fingerprint }
    }

    enum CodingKeys: String, CodingKey {
        case id, kind, title, path, url, bytes, sha256, origin, promoted, why, exists, ext, note, link
        case openedAt = "opened_at"
        case safeMode = "safe_mode", safeModeWhy = "safe_mode_why"
        case appId = "app_id", appName = "app_name", madeAt = "made_at", fromTask = "from_task", turnId = "turn_id",
             sharedBy = "shared_by", kindWarning = "kind_warning"
    }

    public init(id: String, kind: String? = "other", title: String? = nil, path: String? = nil, url: String? = nil,
                bytes: Int64? = nil, madeAt: String? = nil, origin: String? = "own", sharedBy: Sender? = nil,
                exists: Bool? = true, kindWarning: String? = nil, ext: String? = nil, note: String? = nil,
                link: String? = nil, sha256: String? = nil, safeMode: Bool? = nil) {
        self.id = id; self.kind = kind; self.title = title; self.path = path; self.url = url; self.bytes = bytes
        self.madeAt = madeAt; self.origin = origin; self.sharedBy = sharedBy; self.exists = exists
        self.kindWarning = kindWarning
        self.ext = ext; self.note = note; self.link = link; self.sha256 = sha256
        self.safeMode = safeMode
    }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        kind = try? c.decodeIfPresent(String.self, forKey: .kind)
        title = try? c.decodeIfPresent(String.self, forKey: .title)
        path = try? c.decodeIfPresent(String.self, forKey: .path)
        appId = try? c.decodeIfPresent(String.self, forKey: .appId)
        url = try? c.decodeIfPresent(String.self, forKey: .url)
        appName = try? c.decodeIfPresent(String.self, forKey: .appName)
        bytes = try? c.decodeIfPresent(Int64.self, forKey: .bytes)
        sha256 = try? c.decodeIfPresent(String.self, forKey: .sha256)
        madeAt = try? c.decodeIfPresent(String.self, forKey: .madeAt)
        fromTask = try? c.decodeIfPresent(String.self, forKey: .fromTask)
        turnId = try? c.decodeIfPresent(String.self, forKey: .turnId)
        origin = try? c.decodeIfPresent(String.self, forKey: .origin)
        sharedBy = try? c.decodeIfPresent(Sender.self, forKey: .sharedBy)
        promoted = try? c.decodeIfPresent(Bool.self, forKey: .promoted)
        why = try? c.decodeIfPresent(String.self, forKey: .why)
        exists = try? c.decodeIfPresent(Bool.self, forKey: .exists)
        kindWarning = try? c.decodeIfPresent(String.self, forKey: .kindWarning)
        ext = try? c.decodeIfPresent(String.self, forKey: .ext)
        note = try? c.decodeIfPresent(String.self, forKey: .note)
        link = try? c.decodeIfPresent(String.self, forKey: .link)
        openedAt = try? c.decodeIfPresent(String.self, forKey: .openedAt)
        safeMode = try? c.decodeIfPresent(Bool.self, forKey: .safeMode)
        safeModeWhy = try? c.decodeIfPresent(String.self, forKey: .safeModeWhy)
    }

    /// Received from another turtle (shown with who shared it; never thumbnailed, never opened with its default app).
    public var isShared: Bool { origin == "shared" }
    /// Made by a task in safe mode (it read something it did not make), not yet cleared: opened like a received
    /// item (Quick Look or the jail), never with its default app, never shown in the Finder, thumbnailed or shared.
    public var isHeld: Bool { !isShared && safeMode == true }
    /// Kept apart: received, or made in safe mode.
    public var keptApart: Bool { isShared || isHeld }
    /// One of the seven kinds; anything else (a newer toolkit's kind, nothing) is "other".
    public var shownKind: String { Artifact.kinds.contains(kind ?? "") ? kind! : "other" }
    public static let kinds = ["video", "image", "document", "table", "app", "audio", "other"]
    /// An app Turtle runs here, opened at its address (own apps only).
    public var appAddress: String? {
        guard !keptApart, let u = url, Presenter.isAppURL(u) else { return nil }
        return u
    }
    /// exists null = not looked at (Desktop, Documents, Downloads, iCloud Drive, another disk: looking would make
    /// macOS ask): treated as there, never "No longer there".
    public var isThere: Bool { exists != false }
    /// The listing looked and the file is there (only then is a thumbnail read).
    public var seenThere: Bool { exists == true }
}

/// `organism turtle artifacts --json`.
public struct ArtifactList: Decodable, Equatable {
    public var v: Int?
    public var total: Int?
    public var more: Bool?
    public var artifacts: [Artifact]

    enum CodingKeys: String, CodingKey { case v, total, more, artifacts }
    public init(artifacts: [Artifact], total: Int? = nil, more: Bool? = false) {
        self.artifacts = artifacts; self.total = total; self.more = more; self.v = 2
    }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        v = try? c.decodeIfPresent(Int.self, forKey: .v)
        total = try? c.decodeIfPresent(Int.self, forKey: .total)
        more = try? c.decodeIfPresent(Bool.self, forKey: .more)
        // a row the app can't read (no id) is skipped, not the whole list
        let rows = (try? c.decodeIfPresent([Lossy<Artifact>].self, forKey: .artifacts)) ?? nil
        artifacts = (rows ?? []).compactMap { $0.value }
    }

    /// The first n and whether there are more. The tab asks for n + 1 and shows n (20 at a time, more on scroll);
    /// the toolkit's own `more` counts too.
    public static func page(_ list: ArtifactList, _ n: Int) -> (items: [Artifact], more: Bool) {
        let k = max(0, n)
        return (Array(list.artifacts.prefix(k)), list.artifacts.count > k || list.more == true)
    }
}

/// A value decoded when it can be, nil when it can't (one bad row does not lose the list).
struct Lossy<T: Decodable>: Decodable {
    let value: T?
    init(from d: Decoder) throws { value = try? T(from: d) }
}

/// `artifacts promote <path> --json` -> {"ok": true, "artifact": {...}}; `demote <id> --json` -> {"ok": true}.
public struct ArtifactReply: Decodable, Equatable {
    public var ok: Bool?
    public var artifact: Artifact?
}

/// The tab's filter (passed as --which).
public enum ArtifactFilter: String, CaseIterable, Identifiable {
    case all, mine, shared
    public var id: String { rawValue }
    public var title: String {
        switch self {
        case .all: return "All"
        case .mine: return "Mine"
        case .shared: return "Shared with me"
        }
    }
}

/// What a card can do. Open = the item's own app (own files) or the browser (own apps). Received items (0.2 M2):
/// preview (Quick Look) or jail (a single-file app in the app's own cut-off viewer), details, save (a copy),
/// use (in a task, safe mode), delete (gone from this Mac); never open, reveal or remove.
public enum ArtifactAct: Equatable {
    case open, preview, reveal, remove
    case jail, details, save, use, delete
    /// 0.2 M3: share with a linked turtle (own and received items, the Turtle window only: Share.canShare), and
    /// who it was shared with
    case share, shareStatus
}

extension Toolkit {
    public static func artifactsArguments(limit: Int? = nil, which: ArtifactFilter = .all) -> [String] {
        var a = ["turtle", "artifacts", "--json"]
        if let n = limit { a += ["--limit", String(n)] }
        if which != .all { a += ["--which", which.rawValue] }
        return a
    }

    public func artifacts(limit: Int? = nil, which: ArtifactFilter = .all) async -> (ArtifactList?, String?) {
        await json(Toolkit.artifactsArguments(limit: limit, which: which), as: ArtifactList.self, timeout: 60)
    }

    /// The person adds a file to Artifacts (refused, exit 2: the toolkit's sentence comes back to show).
    public func promoteArtifact(_ path: String) async -> (ArtifactReply?, String?) {
        await json(["turtle", "artifacts", "promote", path, "--json"], as: ArtifactReply.self, timeout: 60)
    }

    /// Off the list; the file stays where it is.
    public func demoteArtifact(_ id: String) async -> (ArtifactReply?, String?) {
        await json(["turtle", "artifacts", "demote", id, "--json"], as: ArtifactReply.self)
    }
}

extension Presenter {
    /// Text from another machine made safe to show on one line: control characters, direction overrides and other
    /// invisible format characters removed (a zero-width joiner inside emoji is kept), runs of space made one,
    /// at most `max` characters ("…" when cut). Empty -> nil.
    public static func shownText(_ raw: String?, max: Int = 80) -> String? {
        guard let raw = raw else { return nil }
        var kept = String.UnicodeScalarView()
        for u in raw.unicodeScalars {
            switch u.properties.generalCategory {
            case .control, .lineSeparator, .paragraphSeparator:
                kept.append(Unicode.Scalar(UInt8(32)))
            case .format:
                if u.value == 0x200D { kept.append(u) }      // the joiner inside emoji; every other one is dropped
            case .surrogate, .privateUse, .unassigned:
                continue
            default:
                kept.append(u)
            }
        }
        let s = String(kept).split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        guard !s.isEmpty else { return nil }
        return s.count > max ? String(s.prefix(max - 1)) + "…" : s
    }

    /// The name of the turtle that shared something, as shown on the card ("another turtle" when it has none).
    public static func sharedByName(_ a: Artifact) -> String {
        shownText(a.sharedBy?.name, max: 40) ?? "another turtle"
    }

    /// "Shared by Shelly".
    public static func sharedByLine(_ a: Artifact) -> String { "Shared by " + sharedByName(a) }

    /// The card's title: its own, else the file's name, else the app's name, else the kind.
    public static func artifactTitle(_ a: Artifact) -> String {
        if let t = shownText(a.title, max: 120) { return t }
        if let p = a.path, let n = shownText((p as NSString).lastPathComponent, max: 120) { return n }
        if let n = shownText(a.appName, max: 120) { return n }
        return artifactKindWord(a.shownKind)
    }

    /// "Video", "Picture", "Document", "Table", "App", "Audio", "File".
    public static func artifactKindWord(_ kind: String?) -> String {
        switch kind ?? "" {
        case "video": return "Video"
        case "image": return "Picture"
        case "document": return "Document"
        case "table": return "Table"
        case "app": return "App"
        case "audio": return "Audio"
        default: return "File"
        }
    }

    /// The SF Symbol for an artifact's kind (an unknown kind: the plain document).
    public static func artifactIcon(_ kind: String?) -> String {
        switch kind ?? "" {
        case "video": return "film"
        case "image": return "photo"
        case "document": return "doc.richtext"
        case "table": return "tablecells"
        case "app": return "macwindow"
        case "audio": return "waveform"
        default: return "doc"
        }
    }

    /// "Video · 12.0 MB · 2 h ago", "App · yesterday", "No longer there".
    public static func artifactMeta(_ a: Artifact, now: Date = Date()) -> String {
        guard a.isThere else { return "No longer there" }
        var parts = [artifactKindWord(a.shownKind)]
        if let b = a.bytes, a.shownKind != "app" { parts.append(size(b)) }
        let when = ago(a.madeAt, now: now)
        if !when.isEmpty { parts.append(when) }
        return parts.joined(separator: " · ")
    }

    /// The line under a card made in safe mode (RC A-B1): why it is held and how it is let go.
    public static func artifactHeldLine(_ a: Artifact) -> String? {
        guard a.isHeld else { return nil }
        return "Made in safe mode: a preview only, and not shared, until you clear safe mode"
    }

    /// The small orange line under a card (the file's name says one kind, its content another), cleaned to show.
    public static func artifactWarning(_ a: Artifact) -> String? { shownText(a.kindWarning, max: 140) }

    /// Whether the card draws the picture itself: own pictures only, in Turtle's own folder, that the listing saw
    /// (reading a file in Documents or Desktop just to draw a card would make macOS ask). Received items never: the
    /// app does not parse received bytes. `preview`: the screenshot checks (their sample picture is elsewhere).
    public static func artifactThumbnail(_ a: Artifact, ownFolder: String?, preview: Bool = false) -> Bool {
        guard !a.keptApart, a.shownKind == "image", a.seenThere, let p = a.path, !p.isEmpty else { return false }
        if preview { return true }
        guard let own = ownFolder, !own.isEmpty else { return false }
        return p.hasPrefix(own.hasSuffix("/") ? own : own + "/")
    }

    /// What a card offers, in menu order. `window`: the "Turtle" window (Quick Look, the jail and sheets are offered
    /// there only; in the menu-bar window they would close the window). Own items: a missing one can only be removed;
    /// Remove is always last. Received items (0.2 M2): never Open with their default app and never Show in Finder
    /// (Finder would open the kept-apart file in its default app on a double-click); in the window Quick Look or
    /// the jail (by kind, Received.opener), Details, Save a Copy, Use in a Task, Delete; in the menu-bar window
    /// Details and Delete only; a missing one Details and Delete.
    public static func artifactActs(_ a: Artifact, window: Bool) -> [ArtifactAct] {
        let hasPath = !(a.path ?? "").isEmpty
        if a.isHeld {          // RC A-B1: made in safe mode: Quick Look or the jail (the window only), Remove
            guard window, a.isThere, hasPath else { return [.remove] }
            switch Received.opener(a.shownKind) {
            case .quickLook: return [.preview, .remove]
            case .jail: return [.jail, .remove]
            case .none: return [.remove]
            }
        }
        if a.isShared {
            guard window, a.isThere else { return [.details, .delete] }
            var out: [ArtifactAct] = []
            if hasPath {
                switch Received.opener(a.shownKind) {
                case .quickLook: out.append(.preview)
                case .jail: out.append(.jail)
                case .none: break
                }
            }
            return out + [.details, .save, .use, .delete]
        }
        guard a.isThere else { return [.remove] }
        var out: [ArtifactAct] = []
        if a.appAddress != nil || hasPath { out.append(.open) }
        if window && hasPath && a.appAddress == nil { out.append(.preview) }
        if hasPath || a.appAddress != nil { out.append(.reveal) }
        out.append(.remove)
        return out
    }

    /// What a click (or double-click) on the card does: Open for own items; for received ones Quick Look or the
    /// jail in the window, else Details (the menu-bar window, a missing one, a kind that is not shown); nothing for a
    /// missing own item.
    public static func artifactPrimary(_ a: Artifact, window: Bool) -> ArtifactAct? {
        artifactActs(a, window: window).first { $0 != .remove && $0 != .delete }
    }

    /// The empty tab's words for this filter.
    public static func artifactsEmpty(_ f: ArtifactFilter, name: String = defaultName) -> String {
        switch f {
        case .shared:
            return "Nothing shared with you yet. When a turtle you are connected to shares something, it shows here "
                + "with its name."
        case .all, .mine:
            return "When \(name) finishes a task, what it made shows here: a video, a picture, an app, a document."
        }
    }

    /// New artifacts since the tab was last opened (the toolkit counts every one ever added; the app remembers how
    /// many it had seen). Nil when there is nothing new to say (never opened, or the count went down).
    public static func artifactsNew(total: Int?, seen: Int?) -> Int? {
        guard let t = total else { return nil }
        let n = t - (seen ?? t)
        return n > 0 ? n : nil
    }

    /// artifacts_total last seen: an install that never opened the tab (or is upgrading from 0.1.8, which counted
    /// files) starts from the first count it reads, so only artifacts added from then on are called new.
    public static func seedArtifactsSeen(seen: Int?, total: Int?) -> Int? { seen ?? total }
}
