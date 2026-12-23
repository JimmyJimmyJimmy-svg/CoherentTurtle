import Foundation

/// The model engine could not run the chosen model (DESIGN_ENGINE_FIT_2 C1: engine_problem.json, as app-state and
/// `organism model problem --json` print it). Removed by the toolkit when the engine next becomes ready.
public struct EngineProblem: Decodable, Equatable {
    public var at: String?
    public var model: String?
    public var engine: String?      // llama.cpp | mlx-lm | unsloth | lmstudio
    public var line: String?        // the engine's own error line (<= 300 characters)
    public var kind: String?        // unsupported_model | load_failed | out_of_memory | not_ready
    public var fix: String?         // choose_model | use_unsloth | free_memory
    public init(model: String? = nil, engine: String? = nil, line: String?, kind: String? = nil, fix: String? = nil) {
        self.model = model; self.engine = engine; self.line = line; self.kind = kind; self.fix = fix
    }
}

/// Unsloth Studio's model server running on this Mac (`organism model unsloth --json`, C5).
public struct UnslothServer: Decodable, Equatable, Identifiable {
    public var id: String
    public var name: String?
    public var baseUrl: String?
    public var port: Int?
    public var modelPath: String?
    public var runsHere: Bool?
    enum CodingKeys: String, CodingKey {
        case id, name, port
        case baseUrl = "base_url", modelPath = "model_path", runsHere = "runs_here"
    }
    public init(id: String = "unsloth", name: String?, port: Int? = nil) { self.id = id; self.name = name; self.port = port }

    public static func parse(_ out: String) -> [UnslothServer] {
        let t = out.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let start = t.firstIndex(of: "[") else { return [] }
        return (try? JSONDecoder().decode([UnslothServer].self, from: Data(t[start...].utf8))) ?? []
    }
}

/// What the person can do about an engine problem (C1 fix): buttons, and one hint.
public enum EngineFix: String, Equatable {
    case chooseModel = "choose_model", useUnsloth = "use_unsloth", freeMemory = "free_memory"
    /// Unsloth is installed on this Mac but its server isn't running (F5): the button says so; clicking it checks again
    case startUnsloth = "start_unsloth"
}

/// The engine problem the panel shows, from whichever part of app-state carries it (the waiting tasks' reason, or
/// the C1 record itself).
public struct EngineIssue: Equatable {
    public var line: String
    public var fix: String?
    public var kind: String?
    public init(line: String, fix: String? = nil, kind: String? = nil) { self.line = line; self.fix = fix; self.kind = kind }
}

extension Presenter {
    /// T's reason prefix ("The AI model could not run: <engine line>", core/turtle/turtle.py engine_reason).
    public static let engineReasonPrefix = "The AI model could not run: "

    /// The engine's own line from a reason T wrote, or the reason itself when it has no prefix.
    public static func engineLine(fromReason r: String?) -> String? {
        guard let r = r?.trimmingCharacters(in: .whitespacesAndNewlines), !r.isEmpty else { return nil }
        return r.hasPrefix(engineReasonPrefix) ? String(r.dropFirst(engineReasonPrefix.count)) : r
    }

    /// Waiting on the model engine (T's hold kind "model", or waiting_on "model").
    public static func waitsOnEngine(_ w: AppState.WaitingOn?) -> Bool {
        guard let w = w else { return false }
        return w.waitingOn == "model" || w.kind == "model"
    }

    /// The engine problem to show now: the waiting tasks' (with their fix), else the C1 record; nil when none.
    public static func engineIssue(_ s: AppState?) -> EngineIssue? {
        guard let s = s else { return nil }
        let c1 = s.engineProblem
        if let w = s.waitingOn, waitsOnEngine(w) {
            let line = nonEmpty(w.line) ?? engineLine(fromReason: w.reason) ?? nonEmpty(c1?.line)
                ?? "the model engine stopped without saying why"
            return EngineIssue(line: line, fix: w.fix ?? c1?.fix, kind: c1?.kind)
        }
        if let c = c1, let line = nonEmpty(c.line) { return EngineIssue(line: line, fix: c.fix, kind: c.kind) }
        return nil
    }

    static func nonEmpty(_ s: String?) -> String? {
        guard let t = s?.trimmingCharacters(in: .whitespacesAndNewlines), !t.isEmpty else { return nil }
        return t
    }

    /// The buttons and hint for an engine problem, the one its fix names first. Choose Another Model is always there;
    /// Use My Unsloth Server only when Unsloth Studio's server answers here and Turtle is not already using it; when
    /// Unsloth is installed but its server isn't running, Start Unsloth Studio First in its place (F5); the
    /// free-memory hint when the engine ran out of memory.
    public static func engineFixes(fix: String?, kind: String? = nil, unslothAvailable: Bool,
                                   usingUnsloth: Bool = false, unslothInstalled: Bool = false) -> [EngineFix] {
        var out: [EngineFix] = [.chooseModel]
        if unslothAvailable && !usingUnsloth { out.append(.useUnsloth) }
        else if unslothInstalled && !usingUnsloth { out.append(.startUnsloth) }
        if fix == EngineFix.freeMemory.rawValue || kind == "out_of_memory" { out.append(.freeMemory) }
        var lead = fix.flatMap(EngineFix.init(rawValue:))
        if lead == .useUnsloth && !out.contains(.useUnsloth) { lead = .startUnsloth }     // the named fix, as it is now
        if let first = lead, let i = out.firstIndex(of: first), i > 0 {
            out.remove(at: i)
            out.insert(first, at: 0)
        }
        return out
    }

    public static func engineFixLabel(_ f: EngineFix) -> String {
        switch f {
        case .chooseModel: return "Choose Another Model..."
        case .useUnsloth: return "Use My Unsloth Server"
        case .startUnsloth: return "Start Unsloth Studio First"
        case .freeMemory: return "Try Again Now"
        }
    }

    public static func freeMemoryHint(name: String = defaultName) -> String {
        "This Mac ran out of memory for the model. Quit other large apps (browsers with many tabs, other AI apps), "
            + "then click Try Again Now, or choose a smaller model."
    }

    /// The status line for an engine problem with nothing waiting on it.
    public static func engineHeadline(_ i: EngineIssue, name: String = defaultName) -> String {
        "\(name)'s AI model could not run. The model engine said: \(i.line)"
    }
}

/// `organism turtle start-fresh --dry-run|--go` (core/turtle/fresh.py): what moves into ~/turtle-reset-<UTC>/ (never
/// deleted), and with --go what moved.
public struct FreshPlan: Decodable, Equatable {
    public var backup: String?
    public var organisms: [Org]?
    public var moves: [Move]?
    public var refused: [Refused]?
    public var enginesToStop: [Engine]?
    public var kept: [String]?
    public var includeModels: Bool?
    // --go only
    public var ok: Bool?
    public var moved: [Move]?
    public var failed: [Move]?
    public var stopped: [String]?

    public struct Org: Decodable, Equatable { public var organism: String; public var id: String? }
    public struct Move: Decodable, Equatable {
        public var what: String
        public var from: String
        public var to: String
        public var error: String?
        public init(what: String, from: String, to: String) { self.what = what; self.from = from; self.to = to }
    }
    public struct Refused: Decodable, Equatable { public var organism: String; public var why: String? }
    public struct Engine: Decodable, Equatable { public var pid: Int?; public var orphan: Bool?; public var other: Bool? }

    enum CodingKeys: String, CodingKey {
        case backup, organisms, moves, refused, kept, ok, moved, failed, stopped
        case enginesToStop = "engines_to_stop", includeModels = "include_models"
    }

    public init(backup: String?, moves: [Move]) { self.backup = backup; self.moves = moves }

    public static func arguments(go: Bool, includeModels: Bool) -> [String] {
        ["turtle", "start-fresh", go ? "--go" : "--dry-run"] + (includeModels ? ["--include-models"] : [])
    }

    /// The JSON the command printed, also when it exits 1 (--go with a move that failed still says what moved).
    public static func parse(_ out: String) -> FreshPlan? {
        for text in Toolkit.jsonCandidates(out) {
            if let v = try? JSONDecoder().decode(FreshPlan.self, from: Data(text.utf8)) { return v }
        }
        return nil
    }

    /// What a move is, in plain words.
    public static func whatWords(_ what: String) -> String {
        switch what {
        case "organism": return "Turtle folder"
        case "turtle private state": return "Turtle's records (requests, results, history)"
        case "service file": return "Background start-up file"
        case "app support folder": return "This app's settings"
        case "downloaded models and engines": return "Downloaded models and engines"
        default: return what.prefix(1).uppercased() + what.dropFirst()
        }
    }

    /// One line per thing that moves: "Turtle folder: ~/Turtle".
    public func lines(home: URL = URL(fileURLWithPath: NSHomeDirectory())) -> [String] {
        (moves ?? []).map { "\(FreshPlan.whatWords($0.what)): \(Migration.tilde(URL(fileURLWithPath: $0.from), home: home))" }
    }

    public var engineCount: Int { (enginesToStop ?? []).count }
    /// Engines of organisms that are not moved (check r3 m12: the sheet says so).
    public var otherEngineCount: Int { (enginesToStop ?? []).filter { $0.other == true }.count }

    /// "• Model engines still running are stopped (3, including 1 for a folder that is not moved)".
    public var enginesLine: String? {
        guard engineCount > 0 else { return nil }
        let o = otherEngineCount
        let extra = o == 0 ? "" : ", including \(o) for \(o == 1 ? "a folder" : "folders") that \(o == 1 ? "is" : "are") not moved; "
            + "\(o == 1 ? "it starts" : "they start") again when needed"
        return "• Model engines still running are stopped (\(engineCount)\(extra))"
    }

    /// An organism the toolkit will not move (the home folder itself, one holding the toolkit), and why.
    public func refusedLines(home: URL = URL(fileURLWithPath: NSHomeDirectory())) -> [String] {
        (refused ?? []).map { x in
            let why = (x.why ?? "").isEmpty ? "" : " (\(x.why ?? ""))"
            return "Stays where it is: " + Migration.tilde(URL(fileURLWithPath: x.organism), home: home) + why
        }
    }

    /// The line under "Also move downloaded models and engines".
    public static func modelsLine(moved: Bool, kept: String?, name: String = Presenter.defaultName) -> String {
        if moved { return "They are downloaded again when \(name) needs them. Models other apps keep are never moved." }
        let place = kept.map { " in " + $0 } ?? ""
        return "Kept" + place + ", so \(name) can use them again without downloading. Models other apps keep are never moved."
    }

    /// The models folder kept in place (shown next to the checkbox), when models are not moved.
    public func keptModels(home: URL = URL(fileURLWithPath: NSHomeDirectory())) -> String? {
        guard includeModels != true, let k = kept?.first, !k.isEmpty else { return nil }
        return Migration.tilde(URL(fileURLWithPath: k), home: home)
    }

    /// The sentence after --go: where everything is now, or what could not be moved.
    public func outcome(home: URL = URL(fileURLWithPath: NSHomeDirectory())) -> String {
        let where_ = backup.map { Migration.tilde(URL(fileURLWithPath: $0), home: home) } ?? "a backup folder"
        let bad = failed ?? []
        if bad.isEmpty { return "Everything was moved to \(where_). Move it back from there if you need it." }
        let names = bad.map { Migration.tilde(URL(fileURLWithPath: $0.from), home: home) }.joined(separator: ", ")
        return "Moved to \(where_), except \(names) (\(bad.first?.error ?? "could not be moved")). Nothing was deleted."
    }

    /// `tccutil reset All <bundle id>`: macOS forgets the privacy permissions it gave this app (asked again next time).
    public static func permissionsResetArguments(bundleId: String) -> [String] { ["reset", "All", bundleId] }
}
