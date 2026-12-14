import Foundation

/// `organism turtle folders --json` (and what `folders add|remove|check` print): the folders the person let Turtle
/// use, and Turtle's own folder (always usable). DESIGN_P2_6 frozen contract.
public struct FolderList: Decodable, Equatable {
    public var folders: [Folder]
    public var own: String?

    public struct Folder: Decodable, Equatable, Identifiable {
        public var path: String
        public var label: String?
        public var addedAt: String?
        public var access: String?        // ok | denied | missing | unknown
        public var id: String { path }
        enum CodingKeys: String, CodingKey { case path, label, access; case addedAt = "added_at" }
        public init(path: String, label: String? = nil, addedAt: String? = nil, access: String? = "ok") {
            self.path = path; self.label = label; self.addedAt = addedAt; self.access = access
        }
        /// "Taxes": the label the toolkit gave it, else the folder's own name.
        public var name: String { Presenter.folderName(label.flatMap { $0.isEmpty ? nil : $0 } ?? path) }
    }

    enum CodingKeys: String, CodingKey { case folders, own }
    public init(folders: [Folder], own: String? = nil) { self.folders = folders; self.own = own }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        folders = try c.decodeIfPresent([Folder].self, forKey: .folders) ?? []
        own = try c.decodeIfPresent(String.self, forKey: .own)
    }
}

/// `organism turtle capabilities --json` (and `capabilities on|off <id>`): what Turtle can do on this Mac.
public struct CapabilityList: Decodable, Equatable {
    public var capabilities: [Capability]

    public struct Capability: Decodable, Equatable, Identifiable {
        public var id: String
        public var name: String?
        public var on: Bool?
        public var canSwitch: Bool?
        public var status: String?        // works | needs_setup | needs_key | not_on_this_mac | off
        public var detail: String?
        enum CodingKeys: String, CodingKey { case id, name, on, status, detail; case canSwitch = "can_switch" }
        public init(id: String, name: String?, on: Bool? = true, canSwitch: Bool? = true, status: String? = "works",
                    detail: String? = nil) {
            self.id = id; self.name = name; self.on = on; self.canSwitch = canSwitch; self.status = status
            self.detail = detail
        }
    }

    enum CodingKeys: String, CodingKey { case capabilities }
    public init(capabilities: [Capability]) { self.capabilities = capabilities }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        capabilities = try c.decodeIfPresent([Capability].self, forKey: .capabilities) ?? []
    }
}

/// How a capability's status looks: a word and a tone for its dot.
public enum StatusTone: Equatable { case good, attention, unavailable, off }

extension Presenter {
    /// "Taxes" from "/Users/you/Documents/Taxes" (a trailing slash is ignored).
    public static func folderName(_ path: String) -> String {
        let trimmed = path.count > 1 && path.hasSuffix("/") ? String(path.dropLast()) : path
        let n = (trimmed as NSString).lastPathComponent
        return n.isEmpty ? path : n
    }

    /// "~/Documents/Taxes" for a path inside the home folder.
    public static func tilde(_ path: String, home: String = NSHomeDirectory()) -> String {
        guard !home.isEmpty, home != "/" else { return path }
        if path == home { return "~" }
        return path.hasPrefix(home + "/") ? "~" + path.dropFirst(home.count) : path
    }

    /// The line under a granted folder (nil when all is well), and whether it needs the person.
    public static func folderAccess(_ f: FolderList.Folder, name: String = defaultName) -> (text: String?, warn: Bool) {
        switch f.access ?? "unknown" {
        case "ok": return (nil, false)
        case "denied": return ("macOS hasn't let \(name) open this folder yet. Click Check Access; if macOS asks, "
                               + "click Allow.", true)
        case "missing": return ("This folder is no longer there. Remove it, or put it back.", true)
        default: return ("Not checked yet.", false)
        }
    }

    /// A capability's status in plain words.
    public static func capabilityStatus(_ c: CapabilityList.Capability) -> (text: String, tone: StatusTone) {
        switch c.status ?? "" {
        case "works": return ("Works", .good)
        case "needs_setup": return ("Needs setup", .attention)
        case "needs_key": return ("Needs a key", .attention)
        case "not_on_this_mac": return ("Not on this Mac", .unavailable)
        case "off": return ("Off", .off)
        default: return (c.on == false ? "Off" : "Unknown", .off)
        }
    }

    /// Whether a task ended because it needed a folder Turtle may not use (the Allow button's folder).
    public static func neededFolder(reasonKind: String?, needsFolder: String?) -> String? {
        guard reasonKind == "folder_not_granted", let p = needsFolder, !p.isEmpty else { return nil }
        return p
    }

    /// "Shelly wanted to use Taxes, which it may not use." (the reason a folder-refused task shows).
    public static func folderRefused(_ path: String, name: String = defaultName) -> String {
        "\(name) wanted to use \(folderName(path)), which it may not use."
    }

    /// "Allow Taxes": the button that grants the folder and asks again.
    public static func allowLabel(_ path: String) -> String { "Allow \(folderName(path))" }
}
