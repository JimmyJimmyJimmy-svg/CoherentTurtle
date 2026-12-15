import Foundation

/// Apps Turtle built that may use Turtle's own text model, pictures and browser (`organism app list --json` and what
/// `app set|revoke|remove|open` print). DESIGN_APP_RUNTIME_0_1_2 §A frozen contract. Every field is optional except the
/// id: an unknown or missing field never stops the list from showing.
public struct AppRow: Decodable, Equatable, Identifiable {
    public var id: String
    public var name: String?
    public var dir: String?
    public var url: String?
    /// what the app asked for: text | images | web
    public var uses: [String]?
    /// what it may use now (the owner's switch per use)
    public var granted: [String: Bool]?
    public var paid: Bool?
    public var revoked: Bool?
    public var createdAt: String?
    public var lastUsedAt: String?
    public var calls: [String: Int]?
    public var running: Bool?

    enum CodingKeys: String, CodingKey {
        case id, name, dir, url, uses, granted, paid, revoked, calls, running
        case createdAt = "created_at", lastUsedAt = "last_used_at"
    }

    public init(id: String, name: String? = nil, dir: String? = nil, url: String? = nil, uses: [String]? = nil,
                granted: [String: Bool]? = nil, paid: Bool? = false, revoked: Bool? = false, createdAt: String? = nil,
                lastUsedAt: String? = nil, calls: [String: Int]? = nil, running: Bool? = nil) {
        self.id = id; self.name = name; self.dir = dir; self.url = url; self.uses = uses; self.granted = granted
        self.paid = paid; self.revoked = revoked; self.createdAt = createdAt; self.lastUsedAt = lastUsedAt
        self.calls = calls; self.running = running
    }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try? c.decodeIfPresent(String.self, forKey: .name)
        dir = try? c.decodeIfPresent(String.self, forKey: .dir)
        url = try? c.decodeIfPresent(String.self, forKey: .url)
        uses = try? c.decodeIfPresent([String].self, forKey: .uses)
        granted = try? c.decodeIfPresent([String: Bool].self, forKey: .granted)
        paid = try? c.decodeIfPresent(Bool.self, forKey: .paid)
        revoked = try? c.decodeIfPresent(Bool.self, forKey: .revoked)
        createdAt = try? c.decodeIfPresent(String.self, forKey: .createdAt)
        lastUsedAt = try? c.decodeIfPresent(String.self, forKey: .lastUsedAt)
        calls = try? c.decodeIfPresent([String: Int].self, forKey: .calls)
        running = try? c.decodeIfPresent(Bool.self, forKey: .running)
    }

    /// The name shown: the app's name, else its folder's name, else its id.
    public var shownName: String {
        if let n = name?.trimmingCharacters(in: .whitespacesAndNewlines), !n.isEmpty { return n }
        if let d = dir, !d.isEmpty { return Presenter.folderName(d) }
        return id
    }

    /// The uses the app asked for, in the order Settings shows them (text, images, web), unknown ones dropped.
    public var askedUses: [String] {
        let asked = Set(uses ?? [])
        return AppRow.useOrder.filter { asked.contains($0) }
    }
    public static let useOrder = ["text", "images", "web"]

    public func isOn(_ use: String) -> Bool { granted?[use] == true }
}

/// `organism app list --json`.
public struct AppList: Decodable, Equatable {
    public var apps: [AppRow]
    public var runtime: Runtime?

    public struct Runtime: Decodable, Equatable {
        public var running: Bool?
        public var pid: Int?
        public init(running: Bool? = nil, pid: Int? = nil) { self.running = running; self.pid = pid }
    }

    enum CodingKeys: String, CodingKey { case apps, runtime }
    public init(apps: [AppRow], runtime: Runtime? = nil) { self.apps = apps; self.runtime = runtime }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        apps = try c.decodeIfPresent([AppRow].self, forKey: .apps) ?? []
        runtime = try? c.decodeIfPresent(Runtime.self, forKey: .runtime)
    }
}

/// What `app set|revoke` print (`{"app": {...}}`) and what `app remove` prints (`{"removed": id}`).
public struct AppReply: Decodable, Equatable {
    public var app: AppRow?
    public var removed: String?
    public init(app: AppRow? = nil, removed: String? = nil) { self.app = app; self.removed = removed }
}

/// What `app open <id|url> --json` prints: the address to open, once Turtle's app server is running.
public struct AppOpenReply: Decodable, Equatable {
    public var url: String?
    public var running: Bool?
    public init(url: String? = nil, running: Bool? = nil) { self.url = url; self.running = running }
}

extension Toolkit {
    public static func appArguments(_ verb: String? = nil, _ rest: [String] = []) -> [String] {
        guard let v = verb else { return ["app", "list", "--json"] }
        return ["app", v] + rest
    }
    public static func appUseArguments(id: String, use: String, on: Bool) -> [String] {
        ["app", "set", id, use, on ? "on" : "off"]
    }

    public func apps() async -> (AppList?, String?) {
        await json(Toolkit.appArguments(), as: AppList.self)
    }
    public func setAppUse(id: String, use: String, on: Bool) async -> (AppReply?, String?) {
        await json(Toolkit.appUseArguments(id: id, use: use, on: on), as: AppReply.self)
    }
    public func revokeApp(_ id: String) async -> (AppReply?, String?) {
        await json(Toolkit.appArguments("revoke", [id]), as: AppReply.self)
    }
    public func removeApp(_ id: String) async -> (AppReply?, String?) {
        await json(Toolkit.appArguments("remove", [id]), as: AppReply.self)
    }
    /// Makes sure Turtle's app server runs, then gives the address to open (an app id or its address).
    public func openApp(_ idOrURL: String) async -> (AppOpenReply?, String?) {
        await json(Toolkit.appArguments("open", [idOrURL, "--json"]), as: AppOpenReply.self, timeout: 60)
    }
}

extension Presenter {
    /// An address of an app Turtle runs on this Mac: http on 127.0.0.1 or localhost only (never another host, never
    /// https, never a file path).
    public static func isAppURL(_ s: String?) -> Bool {
        guard let s = s?.trimmingCharacters(in: .whitespaces), s.lowercased().hasPrefix("http://"),
              let c = URLComponents(string: s), c.scheme?.lowercased() == "http",
              let h = c.host?.lowercased(), c.user == nil, c.password == nil else { return false }
        return h == "127.0.0.1" || h == "localhost"
    }

    /// Two app addresses point at the same app (same host and port: every app has its own port).
    public static func sameApp(_ a: String?, _ b: String?) -> Bool {
        guard isAppURL(a), isAppURL(b), let x = URLComponents(string: a!), let y = URLComponents(string: b!) else {
            return false
        }
        return x.port != nil && x.port == y.port
    }

    /// A dot-file (".DS_Store") or a file inside a dot-folder (".git/..."): never offered to open.
    public static func isHiddenPath(_ path: String) -> Bool {
        path.split(separator: "/").contains { $0.hasPrefix(".") && $0 != "." && $0 != ".." }
    }

    /// File types that run something when opened (a script in Terminal, an installer, a web shortcut): Open shows
    /// them in the Finder instead (review M1: a task may name its own file as the main result).
    public static let launcherExtensions: Set<String> = ["command", "tool", "terminal", "app", "webloc", "inetloc",
        "fileloc", "workflow", "scpt", "scptd", "applescript", "pkg", "mpkg", "dmg", "sh", "bash", "zsh", "csh", "jar",
        "url", "desktop", "action", "prefpane", "saver", "kext", "shortcut", "exe", "bat", "ps1", "py", "pyw", "pl", "rb"]

    public static func isLauncher(_ path: String) -> Bool {
        launcherExtensions.contains((path as NSString).pathExtension.lowercased())
    }

    /// The files a result's "Show all files" menu lists: its files, hidden ones dropped, each once.
    public static func shownFiles(_ r: AppState.TurnResult) -> [String] {
        var seen = Set<String>()
        return (r.files ?? []).filter { !$0.isEmpty && !isHiddenPath($0) && !isAppURL($0) && seen.insert($0).inserted }
    }

    /// "Text", "Pictures", "Web pages": the words Settings uses for an app's uses.
    public static func appUseName(_ use: String) -> String {
        switch use {
        case "text": return "Text"
        case "images": return "Pictures"
        case "web": return "Web pages"
        default: return use.prefix(1).uppercased() + use.dropFirst()
        }
    }

    /// "Used 3 h ago" / "Not used yet".
    public static func appLastUsed(_ a: AppRow, now: Date = Date()) -> String {
        let t = ago(a.lastUsedAt, now: now)
        return t.isEmpty ? "Not used yet" : "Used \(t)"
    }
}
