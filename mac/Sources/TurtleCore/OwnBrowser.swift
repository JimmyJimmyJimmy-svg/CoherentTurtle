import Foundation

/// "Use your own browser" (0.2 milestone B): what the app shows and the commands it runs. The gates live in the
/// toolkit's broker (core/browser_own/own.py); the app only shows its state and carries the person's answers.
public struct OwnBrowserState: Codable, Equatable {
    public struct Ask: Codable, Equatable, Identifiable {
        public var id: String
        public var kind: String?          // "site" | "risky" | "batch" (0.2.2: one yes for a whole batch job)
        public var site: String?
        public var url: String?
        public var why: String?
        public var member: String?
        public var what: String?          // the element on the page, in its own words (the broker writes it)
        public var typed: String?         // what a fill/select will put in the page, bounded; secrets as dots + length
    }
    public struct Batch: Codable, Equatable {
        public var what: String?
        public var sites: [String]?
        public var count: Int?
        public var used: Int?
    }
    public struct Row: Codable, Equatable {
        public var ts: String?
        public var site: String?
        public var action: String?
        public var result: String?
        public var member: String?
    }
    public var ok: Bool?
    public var enabled: Bool?
    public var stopped: Bool?
    public var connected: Bool?
    public var driving: Int?
    public var asks: [Ask]?
    public var sites: [String: String]?
    public var activity: [Row]?
    public var batches: [Batch]?
    public var extensionId: String?
    public var extensionFolder: String?

    enum CodingKeys: String, CodingKey {
        case ok, enabled, stopped, connected, driving, asks, sites, activity, batches
        case extensionId = "extension_id", extensionFolder = "extension_folder"
    }

    public static func decode(_ d: Data) -> OwnBrowserState? { try? JSONDecoder().decode(OwnBrowserState.self, from: d) }
}

public enum OwnBrowser {
    public static let base = ["browser", "own"]
    public static var stateArgs: [String] { base + ["app-state"] }
    public static func answerArgs(_ id: String, _ choice: String) -> [String] { base + ["answer", id, choice] }
    public static var stopArgs: [String] { base + ["stop"] }
    public static var resumeArgs: [String] { base + ["resume"] }
    public static func forgetArgs(_ site: String) -> [String] { base + ["forget-site", site] }
    public static var installArgs: [String] { base + ["install-host"] }

    /// One plain sentence for an ask (no jargon). Every part is plain text written by the broker.
    public static func question(_ a: OwnBrowserState.Ask, turtle: String) -> String {
        let site = a.site ?? "a site"
        if a.kind == "site" { return "\(turtle) wants to open \(site) in your Chrome." }
        if a.kind == "batch" {
            let w = (a.what ?? "").replacingOccurrences(of: "do a batch job: ", with: "")
            return "\(turtle) asks to do a batch job in your Chrome: \(w.isEmpty ? "(no description)" : w)"
        }
        let what = (a.what ?? "").isEmpty ? "do something" : "use \(a.what!)"
        return "\(turtle) wants to \(what) on \(site)."
    }

    /// What will be typed or chosen, as the broker wrote it (nil = nothing is typed). Shown before the yes.
    public static func typedLine(_ a: OwnBrowserState.Ask) -> String? {
        guard a.kind == "risky" || a.kind == "batch",
              let t = a.typed?.trimmingCharacters(in: .whitespacesAndNewlines), !t.isEmpty else {
            return nil
        }
        return t
    }

    /// Approved batch jobs running now, one plain line each ("Batch: send the emails in leads.csv (3 of 24 done)").
    public static func batchLines(_ s: OwnBrowserState?) -> [String] {
        (s?.batches ?? []).map { b in
            let w = (b.sites ?? []) == ["any"] ? "any site" : (b.sites ?? []).joined(separator: ", ")
            return "Batch: \(b.what ?? "a batch job") on \(w.isEmpty ? "-" : w) (\(b.used ?? 0) of \(b.count ?? 0) done)"
        }
    }

    /// The line for the indicator while Turtle drives (nil = nothing to show).
    public static func drivingLine(_ s: OwnBrowserState?, turtle: String) -> String? {
        guard let n = s?.driving, n > 0 else { return nil }
        return "\(turtle) is using your Chrome now (Chrome shows a bar while it does)"
    }
}
