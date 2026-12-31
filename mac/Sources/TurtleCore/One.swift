import Foundation

/// Turtle x One (plans/ONE_MAC_TURTLE_INTEGRATION.md T2): what the window shows about the connection to One for Mac and
/// the commands it runs. The gates live in the toolkit's broker (core/one/one.py); One's keys are this app's own
/// Keychain items (KeyStore.oneService) and reach a command only on stdin, never in its arguments.
public struct OneState: Codable, Equatable {
    public struct Batch: Codable, Equatable {
        public var what: String?
        public var tools: [String]?
        public var count: Int?
        public var used: Int?
        public var state: String?       // done | started | approved | replaced (toolkit 0.2.4-test.3; nil = older)
    }
    public struct Row: Codable, Equatable {
        public var ts: String?
        public var tool: String?
        public var kind: String?
        public var result: String?
        public var member: String?
    }
    public var ok: Bool?
    public var paired: Bool?
    public var on: Bool?
    public var workspace: String?
    public var oneRunning: Bool?
    public var turtleRunning: Bool?
    public var turtleHasKey: Bool?
    public var turtleHasAppKey: Bool?
    public var batches: [Batch]?
    public var activity: [Row]?

    enum CodingKeys: String, CodingKey {
        case ok, paired, on, workspace, batches, activity
        case oneRunning = "one_running", turtleRunning = "turtle_running", turtleHasKey = "turtle_has_key"
        case turtleHasAppKey = "turtle_has_app_key"
    }

    public static func decode(_ d: Data) -> OneState? { try? JSONDecoder().decode(OneState.self, from: d) }
}

/// `organism one new-code` and `organism one pair` answers.
public struct OneCode: Codable, Equatable {
    public var code: String
    public var show: String
}

public struct OnePairAnswer: Codable, Equatable {
    public struct Keys: Codable, Equatable {
        public var oneAgent: String
        public var oneApp: String
        enum CodingKeys: String, CodingKey { case oneAgent = "one_agent", oneApp = "one_app" }
    }
    public var ok: Bool?
    public var waiting: Bool?
    public var paired: Bool?
    public var workspace: String?
    public var error: String?
    public var code: String?
    public var keys: Keys?

    public static func decode(_ d: Data) -> OnePairAnswer? {
        let line = String(decoding: d, as: UTF8.self).split(separator: "\n").last.map(String.init) ?? ""
        return try? JSONDecoder().decode(OnePairAnswer.self, from: Data(line.utf8))
    }
}

public enum OneLink {
    public static let stateArgs = ["one", "app-state"]
    public static let newCodeArgs = ["one", "new-code"]
    public static let pairArgs = ["one", "pair"]
    public static let keysArgs = ["one", "keys"]
    public static let unpairArgs = ["one", "unpair"]
    public static func switchArgs(on: Bool) -> [String] { ["one", on ? "on" : "off"] }
    /// Keychain accounts (service KeyStore.oneService)
    public static let agentAccount = "one_agent"
    public static let appAccount = "one_app"
    /// A pairing waits this long for the person to type the code in One (One's own pairing lasts 5 minutes).
    public static let pairSeconds: TimeInterval = 300
    public static let pollSeconds: TimeInterval = 2

    static func line(_ obj: [String: String]) -> Data {
        ((try? JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys])) ?? Data("{}".utf8)) + Data("\n".utf8)
    }
    public static func pairInput(code: String) -> Data { line(["code": code]) }
    /// The teammate key, and the approval key when the app has it: with it the running Turtle registers in One what
    /// the person's own request already approved, so a request is never asked about twice (owner 2026-12-28).
    public static func keysInput(agent: String, app: String? = nil) -> Data {
        guard let a = app, !a.isEmpty else { return line(["agent_token": agent]) }
        return line(["agent_token": agent, "app_token": a])
    }
    public static func unpairInput(app: String?) -> Data { line(["app_token": app ?? ""]) }
    /// What an answer to a card or a One change carries: the approval key, so the toolkit can register the person's
    /// yes in One. nil = no key held (answers that do not reach One work without it).
    public static func answerInput(app: String?) -> Data? {
        guard let a = app, !a.isEmpty else { return nil }
        let d = (try? JSONSerialization.data(withJSONObject: ["keys": ["one_app": a]], options: [.sortedKeys])) ?? Data("{}".utf8)
        return d + Data("\n".utf8)          // the same line as KeyStore.inputLine (a Linux build has no KeyStore)
    }
    public static func answerArgs(_ id: String, _ choice: String, withKey: Bool) -> [String] {
        OwnBrowser.answerArgs(id, choice) + (withKey ? ["--keys-stdin"] : [])
    }

    /// One plain line for the Settings section.
    public static func status(_ s: OneState?, turtle: String) -> String {
        guard let s = s, s.paired == true else { return "Not connected." }
        if s.on != true { return "Connected, switched off: \(turtle) does not use One." }
        if s.oneRunning != true { return "Connected. One is not open on this Mac." }
        if s.turtleRunning != true { return "Connected. \(turtle) is not running." }
        if s.turtleHasKey != true { return "Connected. \(turtle) is getting One's key from this window..." }
        return "Connected to One (\(s.workspace ?? "your workspace")). \(turtle) works there as the teammate \"Turtle\"."
    }

    /// Whether the window should hand the running Turtle One's key now (connected, Turtle runs without the key).
    public static func needsKey(_ s: OneState?) -> Bool {
        s?.paired == true && s?.turtleRunning == true && s?.turtleHasKey != true
    }

    /// The pairing error in plain words (nil = keep waiting).
    public static func pairProblem(_ a: OnePairAnswer?) -> String? {
        guard let a = a else { return "Turtle could not read One's answer. Try again." }
        if a.waiting == true || a.paired == true { return nil }
        if a.code == "code_mismatch" { return "The code typed in One did not match. Get a new code and type it again." }
        return a.error ?? "Pairing did not work. Try again."
    }

    /// Approved One jobs still open (owner 0.2.4-test.2: bare "(0 of 206 changes)" lines above the tabs read as
    /// queued tasks; an approval replaced by a later yes for the same job is never shown; finished jobs drop off,
    /// Settings > One keeps them: historyLines).
    public static func batchLines(_ s: OneState?) -> [String] {
        (s?.batches ?? []).filter { jobState($0) == "started" || jobState($0) == "approved" }.map(jobLine)
    }

    /// Every approved One job of the last 24 hours with where it stands (Settings > One).
    public static func historyLines(_ s: OneState?) -> [String] {
        (s?.batches ?? []).filter { jobState($0) != "replaced" }.map(jobLine)
    }

    static func jobState(_ b: OneState.Batch) -> String {
        let used = b.used ?? 0, n = b.count ?? 0
        return b.state ?? (used >= n && n > 0 ? "done" : used > 0 ? "started" : "approved")
    }

    static func jobLine(_ b: OneState.Batch) -> String {
        let what = b.what ?? "a batch job", used = b.used ?? 0, n = b.count ?? 0
        switch jobState(b) {
        case "done": return "Finished in One: \(what) (\(used) of \(n) changes made)"
        case "started": return "Under way in One: \(what) (\(used) of \(n) changes made so far)"
        default: return used > 0 ? "Under way in One: \(what) (\(used) of \(n) changes made so far)"
                                  : "Approved, not started yet: \(what) (0 of \(n) changes made)"
        }
    }
}
