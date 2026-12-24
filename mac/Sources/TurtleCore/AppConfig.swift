import Foundation

/// The app's own small record (app.json in its Application Support folder). The organism keeps everything else.
public struct AppConfig: Codable, Equatable {
    public var organismPath: String?
    /// true when the app created the organism (only then may "Remove" offer to delete it)
    public var createdByApp = false
    /// how the turtle runs in the background: "login-item" (SMAppService) or "launch-agent" (the toolkit's own plist)
    public var serviceMode: String?
    public var serviceNote: String?
    /// what was tried when setting up the background run (reports and the smoke check; never shown in the app)
    public var serviceDetail: String?
    public var startAtLogin = true
    public var firstRunDone = false
    /// the earlier install this organism came from (kept, never moved)
    public var migratedFrom: String?
    public var seen = Seen()
    /// artifacts_total when the Artifacts tab was last opened (what is new since is counted from it); optional so an
    /// older app.json still loads. A new key (0.1.8 kept filesSeen, a count of files): an upgrade seeds it from the
    /// first artifacts_total it reads instead of comparing two different counts.
    public var artifactsSeen: Int?
    /// the app's build number when it last opened (CFBundleVersion): a different one means the app was updated, and
    /// the loop and engine are restarted from the new copy once (optional so an older app.json still loads)
    public var lastAppBuild: String?
    /// 0.2 M3: incoming shared items already told about (optional so an older app.json still loads)
    public var sharesSeen: ShareSeen?

    public init() {}

    public static func load(from url: URL) -> AppConfig {
        guard let d = try? Data(contentsOf: url), let c = try? JSONDecoder().decode(AppConfig.self, from: d) else {
            return AppConfig()
        }
        return c
    }

    public func save(to url: URL) throws {
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        let tmp = url.appendingPathExtension("tmp")
        try enc.encode(self).write(to: tmp, options: .atomic)
        _ = try? FileManager.default.removeItem(at: url)
        try FileManager.default.moveItem(at: tmp, to: url)
    }
}

/// Where things are. One place, so tests can point it elsewhere.
public struct Places {
    public var home: URL
    public var support: URL

    public init(home: URL = URL(fileURLWithPath: NSHomeDirectory()), appName: String = "Coherent Turtle") {
        self.home = home
        self.support = home.appendingPathComponent("Library/Application Support/\(appName)")
    }

    public var config: URL { support.appendingPathComponent("app.json") }
    public var logs: URL { support.appendingPathComponent("logs") }

    /// A new organism lives in the home folder (macOS keeps background services out of Desktop, Documents and
    /// Downloads; a path without spaces suits every tool the turtle runs): ~/Turtle, or ~/Turtle-2 ... when taken.
    public func freshOrganism(fm: FileManager = .default) -> URL {
        for i in 1...50 {
            let u = home.appendingPathComponent(i == 1 ? "Turtle" : "Turtle-\(i)")
            var dir: ObjCBool = false
            if !fm.fileExists(atPath: u.path, isDirectory: &dir) { return u }
            if dir.boolValue, ((try? fm.contentsOfDirectory(atPath: u.path)) ?? ["x"]).isEmpty { return u }
        }
        return home.appendingPathComponent("Turtle-\(Int(Date().timeIntervalSince1970))")
    }
}

public enum Migration {
    /// The name of the app that runs an earlier install's model ("unsloth" -> "Unsloth").
    public static func appName(_ raw: String) -> String {
        let k = raw.lowercased().replacingOccurrences(of: "-", with: "").replacingOccurrences(of: "_", with: "")
        return known[k] ?? "your model server"
    }

    /// "Keep Using Unsloth" for an app we can name, a neutral label otherwise.
    public static func keepLabel(_ raw: String) -> String {
        let k = raw.lowercased().replacingOccurrences(of: "-", with: "").replacingOccurrences(of: "_", with: "")
        return known[k].map { "Keep Using \($0)" } ?? "Keep It This Way"
    }

    static let known = ["lmstudio": "LM Studio", "ollama": "Ollama", "unsloth": "Unsloth", "jan": "Jan",
                        "gpt4all": "GPT4All", "llamafile": "llamafile"]

    /// Organisms an earlier install runs on this Mac (`organism_common.py known` prints one folder per line).
    public static func parseKnown(_ out: String, fm: FileManager = .default) -> [URL] {
        var seen = Set<String>()
        return out.split(separator: "\n").compactMap { line in
            let p = line.trimmingCharacters(in: .whitespaces)
            guard p.hasPrefix("/"), !seen.contains(p) else { return nil }
            seen.insert(p)
            let u = URL(fileURLWithPath: p)
            return fm.fileExists(atPath: u.appendingPathComponent(".organism/organism.json").path) ? u : nil
        }
    }

    /// The path a person reads (~/my-org instead of /Users/name/my-org).
    public static func tilde(_ u: URL, home: URL = URL(fileURLWithPath: NSHomeDirectory())) -> String {
        let h = home.standardizedFileURL.path
        let p = u.standardizedFileURL.path
        if p == h { return "~" }
        return p.hasPrefix(h + "/") ? "~" + p.dropFirst(h.count) : p
    }

    /// The organism's own model server, when it uses one other than the turtle's engine (Unsloth on :8888 ...):
    /// endpoint name and URL from .organism/open_endpoints.json.
    public static func ownServer(organism: URL) -> (name: String, url: String)? {
        let f = organism.appendingPathComponent(".organism/open_endpoints.json")
        guard let d = try? Data(contentsOf: f),
              let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return nil }
        let eps = (j["endpoints"] as? [String: Any]) ?? j
        let def = (j["default"] as? String) ?? ""
        guard !def.isEmpty, def != "engine", let e = eps[def] as? [String: Any] else { return nil }
        let url = (e["base_url"] as? String) ?? (e["url"] as? String) ?? ""
        return url.isEmpty ? nil : (def, url)
    }
}

/// Where the app runs from. From the disk image or a copy macOS runs from a temporary place (App Translocation of an
/// app not yet moved out of Downloads), setting up would point the folder and background agents at a vanishing path.
public enum AppLocation {
    public static func isTemporary(_ bundlePath: String, readOnlyVolume: Bool) -> Bool {
        bundlePath.contains("/AppTranslocation/") || (bundlePath.hasPrefix("/Volumes/") && readOnlyVolume)
    }
}
