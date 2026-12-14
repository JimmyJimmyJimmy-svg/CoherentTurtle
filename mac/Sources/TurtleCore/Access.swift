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
        /// who opened it last: "turtle" (the background process that runs tasks: the answer that counts, macOS
        /// privacy permission is per process) or "here" (no background turtle was running; the app's own command)
        public var checkedBy: String?
        public var checkedAt: String?
        /// the background turtle has been asked to open it and has not answered yet (macOS may be asking the person)
        public var checking: Bool?
        public var id: String { path }
        enum CodingKeys: String, CodingKey {
            case path, label, access, checking
            case addedAt = "added_at", checkedBy = "checked_by", checkedAt = "checked_at"
        }
        public init(path: String, label: String? = nil, addedAt: String? = nil, access: String? = "ok",
                    checkedBy: String? = "turtle", checkedAt: String? = nil, checking: Bool? = false) {
            self.path = path; self.label = label; self.addedAt = addedAt; self.access = access
            self.checkedBy = checkedBy; self.checkedAt = checkedAt; self.checking = checking
        }
        public var isChecking: Bool { checking == true }
        /// "Taxes": the label the toolkit gave it, else the folder's own name.
        public var name: String { Presenter.folderName(label.flatMap { $0.isEmpty ? nil : $0 } ?? path) }
    }

    enum CodingKeys: String, CodingKey { case folders, own }
    public init(folders: [Folder], own: String? = nil) { self.folders = folders; self.own = own }
    /// Some folder is still being checked by the background turtle: list again in a few seconds.
    public var checking: Bool { folders.contains { $0.isChecking } }
    /// The row for a folder path (symlinks resolved on both sides: the toolkit stores the resolved path).
    public func folder(_ path: String) -> Folder? {
        let want = Presenter.resolved(path)
        return folders.first { $0.path == path || Presenter.resolved($0.path) == want }
    }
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

    /// The line under a granted folder (nil when all is well), and whether it needs the person. Whether it can be
    /// opened is decided by the background turtle (the part that does the tasks): macOS asks once per app, and after
    /// a "Don't Allow" it never asks again, so a refused folder is sent to Privacy Settings
    /// (`folderNeedsPrivacySettings`).
    public static func folderAccess(_ f: FolderList.Folder, name: String = defaultName,
                                    app: String = "Coherent Turtle") -> (text: String?, warn: Bool) {
        if f.isChecking { return ("Checking whether \(name) can open it...", false) }
        switch f.access ?? "unknown" {
        case "ok":
            if f.checkedBy == "here" {
                return ("This app could open it. \(name) checks again once it is running in the background.", false)
            }
            return (nil, false)
        case "denied":
            let who = f.checkedBy == "turtle"
                ? "macOS doesn't let \(name) open this folder while it works in the background, and won't ask again."
                : "macOS didn't let \(name) open this folder, and won't ask again."
            return (who + " Click Open Privacy Settings, switch on \(app) under Files and Folders, then click "
                    + "Check Access.", true)
        case "missing": return ("This folder is no longer there. Remove it, or put it back.", true)
        default: return ("Not checked yet.", false)
        }
    }

    /// A refused folder: only the person can let it in now, in System Settings > Privacy & Security > Files and Folders.
    public static func folderNeedsPrivacySettings(_ f: FolderList.Folder) -> Bool {
        !f.isChecking && f.access == "denied"
    }

    /// System Settings > Privacy & Security > Files and Folders.
    public static let privacySettingsURL = "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders"

    /// The path with symlinks resolved (how the toolkit records a folder).
    public static func resolved(_ path: String) -> String {
        URL(fileURLWithPath: path).resolvingSymlinksInPath().standardizedFileURL.path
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

    /// The folder a task wanted, whether or not it finished (a task can work around a refused folder; it still
    /// offers "Allow <folder>").
    public static func wantedFolder(_ needsFolder: String?) -> String? {
        guard let p = needsFolder, !p.isEmpty else { return nil }
        return p
    }

    /// "It finished, but it wanted to use Taxes, which Shelly may not use yet." (a done task that was refused a folder).
    public static func folderWorkedAround(_ path: String, name: String = defaultName) -> String {
        "It finished, but it wanted to use \(folderName(path)), which \(name) may not use yet."
    }

    /// "Shelly wanted to use Taxes, which it may not use." (the reason a folder-refused task shows).
    public static func folderRefused(_ path: String, name: String = defaultName) -> String {
        "\(name) wanted to use \(folderName(path)), which it may not use."
    }

    /// "Allow Taxes": the button that grants the folder and asks again.
    public static func allowLabel(_ path: String) -> String { "Allow \(folderName(path))" }
}
