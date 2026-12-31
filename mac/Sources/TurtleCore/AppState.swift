import Foundation

/// What `organism turtle app-state` prints (core/turtle/turtle.py app_state). Every field is optional: an older or
/// newer toolkit still decodes, and the app shows what it has.
public struct AppState: Decodable, Equatable {
    public var v: Int?
    public var at: String?
    public var organism: String?
    public var name: String?
    /// What the person calls their turtle (`organism turtle set name`); show it with Presenter.turtleName(_:).
    public var turtleName: String?
    public var mode: String?
    public var loopRunning: Bool?
    /// Why the loop is not running, in plain words (who stopped it and why, or that it crashed); nil while it runs.
    public var loopWhy: String?
    public var paused: Bool?
    public var parkedReason: String?
    public var now: Now?
    public var waiting: Int?
    public var defaultPipe: String?
    public var spend: Spend?
    public var results: [TurnResult]?
    public var decisions: [Decision]?
    public var notices: [Notice]?
    public var model: Model?
    public var waitingOn: WaitingOn?
    public var requests: [Request]?
    public var roster: [RosterEntry]?
    public var imagesWaiting: Int?
    /// How many loops are switched on (`organism turtle loops`).
    public var loopsOn: Int?
    /// How many artifacts were ever added (only goes up; the Artifacts tab's badge: "new" is counted by the app).
    /// files_total (the old Files tab's count) is still printed by the toolkit and no longer read.
    public var artifactsTotal: Int?
    /// The model engine could not run the chosen model (C1 engine_problem.json; null when the engine is fine).
    public var engineProblem: EngineProblem?
    /// 0.2 M4: Turtle's safety checks (core/turtle/immune.py app_state; null when they cannot be read). Safety.swift.
    public var safety: Safety?
    /// 0.2 M5: snapshots, password, moved to another Mac (core/turtle/dna.py app_state; null when unreadable). DNA.swift.
    public var dna: DNA?

    enum CodingKeys: String, CodingKey {
        case v, at, organism, name, mode, now, waiting, spend, results, decisions, notices, model, paused, roster
        case loopRunning = "loop_running", loopWhy = "loop_why", parkedReason = "parked_reason"
        case defaultPipe = "default_pipe"
        case waitingOn = "waiting_on", requests, imagesWaiting = "images_waiting", turtleName = "turtle_name"
        case loopsOn = "loops_on", artifactsTotal = "artifacts_total", engineProblem = "engine_problem"
        case safety, dna
    }

    /// A model Turtle may use (organism model roster), as app-state lists it.
    public struct RosterEntry: Decodable, Equatable, Identifiable {
        public var id: String
        public var role: String?          // general | coding | image
        public var loaded: Bool?
        public init(id: String, role: String? = "general", loaded: Bool? = false) {
            self.id = id; self.role = role; self.loaded = loaded
        }
    }

    /// Something you asked for, from the turtle's own request record (core/turtle/turtle.py feed).
    public struct Request: Decodable, Equatable, Identifiable {
        public var id: String
        public var asked: String?
        public var at: String?
        public var state: String?          // waiting | working | done | failed (with reason) | stopped (by you) | abandoned
        public var reasonKind: String?
        public var reason: String?         // why it did not finish, in plain words
        public var outcome: String?
        public var turnId: String?
        public var endedAt: String?
        public var image: String?          // a picture made for this request
        public var detail: String?         // e.g. "making the picture"
        public var needsFolder: String?    // reason_kind folder_not_granted: the folder it wanted (Allow <folder>)
        public var loopId: String?         // asked by a loop (not typed by the person)
        public var loopName: String?
        public var waitingOn: String?      // "model": waiting because the model engine could not run (reason = its line)
        public var continueKind: String?   // waitingOn "continue": "length" (answer cut), "context" (budget full), "parts" / "plan" (0.1.7 plan gate)
        public var fix: String?            // choose_model | use_unsloth | free_memory
        enum CodingKeys: String, CodingKey {
            case id, asked, at, state, outcome, image, detail, reason, fix
            case reasonKind = "reason_kind", turnId = "turn_id", endedAt = "ended_at", needsFolder = "needs_folder"
            case loopId = "loop_id", loopName = "loop_name", waitingOn = "waiting_on", continueKind = "continue_kind"
        }
        public init(id: String, asked: String?, at: String? = nil, state: String?, reasonKind: String? = nil,
                    outcome: String? = nil, turnId: String? = nil, endedAt: String? = nil, image: String? = nil,
                    detail: String? = nil) {
            self.id = id; self.asked = asked; self.at = at; self.state = state; self.reasonKind = reasonKind
            self.outcome = outcome; self.turnId = turnId; self.endedAt = endedAt; self.image = image
            self.detail = detail
        }
    }

    public init() {}

    /// Why your requests are not running (core/turtle/turtle.py waiting_on).
    public struct WaitingOn: Decodable, Equatable {
        public var kind: String?
        public var why: String?
        public var requests: Int?
        public var retryInSec: Int?
        public var server: String?
        /// "model" when the model engine could not run (kind "model"): line = the engine's own line, fix = what helps
        public var waitingOn: String?
        public var line: String?
        public var reason: String?
        public var fix: String?
        /// kind "model_down" on Turtle's own engine: why it isn't answering (not_running | starting | port_held |
        /// key_refused | crashed | out_of_memory | waiting_on_memory | unsupported_model | not_answering) and the
        /// sentence for it (`organism model why`)
        public var engineState: String?
        public var engineText: String?
        enum CodingKeys: String, CodingKey {
            case kind, why, requests, server, line, reason, fix
            case retryInSec = "retry_in_sec", waitingOn = "waiting_on"
            case engineState = "engine_state", engineText = "engine_text"
        }
        public init(kind: String?, why: String? = nil, requests: Int? = 1, retryInSec: Int? = nil, server: String? = nil) {
            self.kind = kind; self.why = why; self.requests = requests; self.retryInSec = retryInSec; self.server = server
        }
    }

    public struct Now: Decodable, Equatable {
        public var member: String?
        public var asked: String?
        public var startedAt: String?
        public var minutes: Double?
        public var kind: String?           // turn | image
        public var activity: TurnActivity? // what this step is, in plain words (core/turtle/activity.py)
        enum CodingKeys: String, CodingKey { case member, asked, minutes, kind, activity; case startedAt = "started_at" }
        public init(member: String? = nil, asked: String? = nil, startedAt: String? = nil, minutes: Double? = nil) {
            self.member = member; self.asked = asked; self.startedAt = startedAt; self.minutes = minutes
        }
    }

    public struct Spend: Decodable, Equatable {
        public var spentUsd: Double?
        public var capUsd: Double?
        public var period: String?
        enum CodingKeys: String, CodingKey { case period; case spentUsd = "spent_usd", capUsd = "cap_usd" }
        public init(spentUsd: Double? = nil, capUsd: Double? = nil, period: String? = nil) {
            self.spentUsd = spentUsd; self.capUsd = capUsd; self.period = period
        }
    }

    public struct TurnResult: Decodable, Equatable, Identifiable {
        public var turnId: String
        public var member: String?
        public var outcome: String?
        public var endedAt: String?
        public var seconds: Double?
        public var costUsd: Double?
        public var asked: String?
        public var summary: String?
        public var title: String?
        public var changed: [String]?
        /// the turn's main result: a file or folder path, or an app's address (http://127.0.0.1:<port>/)
        public var open: String?
        /// what `open` is: app | file | folder (nil from a toolkit before 0.1.2)
        public var openKind: String?
        /// every file the turn made or changed, best first (no dot-files, no build leftovers)
        public var files: [String]?
        public var kind: String?           // nil (a turn) | image
        public var image: String?          // the picture's path, for a picture step
        public var prompt: String?         // a picture's description (shown as its tooltip)
        public var reason: String?         // why it did not finish (nil when it did)
        public var stoppedByYou: Bool?
        public var details: [String]?      // the last log lines, for Show Details
        public var log: String?            // the session's log file
        public var reasonKind: String?     // e.g. folder_not_granted
        public var needsFolder: String?    // the folder it wanted, for reason_kind folder_not_granted
        public var loopId: String?         // the loop that asked for it
        public var loopName: String?
        public var engineProblem: Bool?    // it failed because the model engine could not run (reason = its line)
        public var waitingOn: String?
        public var again: String?          // what Try Again sends: your own task's words; nil for a step or a check
        /// One's background work (Research all): listed, never a notification each (ONE_JOBS v0.4 B5)
        public var quiet: Bool?
        public var id: String { turnId }
        enum CodingKeys: String, CodingKey {
            case member, outcome, seconds, asked, summary, title, changed, open, kind, image, prompt, reason, details, log
            case again, quiet
            case turnId = "turn_id", endedAt = "ended_at", costUsd = "cost_usd", stoppedByYou = "stopped_by_you"
            case reasonKind = "reason_kind", needsFolder = "needs_folder", loopId = "loop_id", loopName = "loop_name"
            case engineProblem = "engine_problem", waitingOn = "waiting_on"
            case openKind = "open_kind", files
        }
        /// Did not finish (and the owner did not stop it): show why, the details and Try Again.
        public var failed: Bool { reason != nil && stoppedByYou != true }
        public init(turnId: String, member: String? = "root", outcome: String? = "ok", endedAt: String? = nil,
                    seconds: Double? = nil, asked: String? = nil, summary: String? = nil, title: String? = nil,
                    changed: [String]? = nil, open: String? = nil, kind: String? = nil, image: String? = nil,
                    openKind: String? = nil, files: [String]? = nil) {
            self.turnId = turnId; self.member = member; self.outcome = outcome; self.endedAt = endedAt
            self.seconds = seconds; self.asked = asked; self.summary = summary; self.title = title
            self.changed = changed; self.open = open; self.kind = kind; self.image = image
            self.openKind = openKind; self.files = files
        }
    }

    public struct Decision: Decodable, Equatable, Identifiable {
        public var path: String?
        public var urgency: String?
        public var inputType: String?
        public var from: String?
        public var createdAt: String?
        public var question: String?
        public var options: [Option]?
        public var error: String?
        public var id: String { path ?? error ?? "?" }
        enum CodingKeys: String, CodingKey {
            case path, urgency, from, question, options, error
            case inputType = "input_type", createdAt = "created_at"
        }
        public init(path: String?, question: String?, inputType: String? = "single-select", options: [Option]? = nil,
                    urgency: String? = "routine") {
            self.path = path; self.question = question; self.inputType = inputType; self.options = options
            self.urgency = urgency
        }
        public struct Option: Decodable, Equatable, Identifiable {
            public var id: String
            public var label: String?
            public var recommended: Bool?
            public init(id: String, label: String?, recommended: Bool? = nil) {
                self.id = id; self.label = label; self.recommended = recommended
            }
        }
    }

    public struct Notice: Decodable, Equatable {
        public var ts: String?
        public var kind: String?
        public var text: String?
        /// what the person reads (core/turtle/plain.py; nil from a toolkit before 0.2.4-test.6): never a file or word
        /// they cannot open in the app (owner bug test.5: "look at its HANDOFF.md and walls")
        public var person: String?
        /// the task it is about: its notification opens What happened
        public var turn: String?
        public var shown: String? { person ?? text }
        public init(ts: String?, kind: String?, text: String?, person: String? = nil, turn: String? = nil) {
            self.ts = ts; self.kind = kind; self.text = text; self.person = person; self.turn = turn
        }
    }

    public struct Model: Decodable, Equatable {
        public var model: String?
        public var engine: String?
        public var port: Int?
        public var context: Int?
        public var path: String?
        public init(model: String?, engine: String? = "llama.cpp") { self.model = model; self.engine = engine }
    }

    public static func decode(_ data: Data) throws -> AppState {
        try JSONDecoder().decode(AppState.self, from: data)
    }
}

/// `organism model list --json` rows and `organism model recommend --json`.
public struct ModelRow: Decodable, Equatable, Identifiable {
    public var id: String
    public var name: String?
    public var format: String?
    public var sizeGb: Double?
    public var here: Bool?
    public var recommended: Bool?
    public var imported: Bool?
    public var inUse: Bool?
    public var path: String?
    public var forWhat: String?
    /// chat | draft | embedding | ... (only chat models can be Main or Coding); nil from an older toolkit = chat
    public var kind: String?
    public var runsHere: Bool?
    public var why: String?
    /// LookAtMyQuant builds (format lamq): a plain note when it reads part of the model from the disk, the memory it
    /// needs, the free disk, and that it is a test model (never recommended until measured on small Macs)
    public var note: String?
    public var memoryGb: Double?
    public var diskFreeGb: Double?
    public var experimental: Bool?
    enum CodingKeys: String, CodingKey {
        case id, name, format, here, recommended, imported, path, kind, why, note, experimental
        case sizeGb = "size_gb", inUse = "in_use", forWhat = "for", runsHere = "runs_here"
        case memoryGb = "memory_gb", diskFreeGb = "disk_free_gb"
    }
    public init(id: String, name: String?, format: String? = "gguf", sizeGb: Double? = nil, here: Bool? = false,
                recommended: Bool? = false) {
        self.id = id; self.name = name; self.format = format; self.sizeGb = sizeGb; self.here = here
        self.recommended = recommended
    }

    public var isChat: Bool { kind == nil || kind == "chat" }
    /// A model on this Mac that can be added for Main or Coding (a chat model that runs here).
    public var offerable: Bool { here == true && isChat && runsHere != false }

    /// Settings > Models: LookAtMyQuant builds that fit this Mac's memory and are not downloaded yet (memory tiers).
    public static func memoryTierOffers(_ rows: [ModelRow]) -> [ModelRow] {
        rows.filter { $0.format == "lamq" && $0.runsHere == true && $0.here != true }
    }

    /// Whether the download fits the free disk (2 GB kept spare, as the toolkit checks before it starts).
    public var diskEnough: Bool {
        guard let free = diskFreeGb, let size = sizeGb else { return true }
        return free >= size + 2
    }

    /// One line: memory, download size, and the disk note when it streams; free disk when it is short.
    public var tierLine: String {
        var parts: [String] = []
        if let mem = memoryGb { parts.append(String(format: "about %.1f GB of memory", mem)) }
        if let size = sizeGb { parts.append(String(format: "%.1f GB download", size)) }
        var s = parts.joined(separator: ", ")
        if let n = note, !n.isEmpty { s += (s.isEmpty ? "" : "; ") + n }
        if !diskEnough, let free = diskFreeGb { s += String(format: ". Not enough free disk (%.0f GB free)", free) }
        return s
    }
}

public struct Recommendation: Decodable, Equatable {
    public var model: Entry
    public var why: String?
    /// false when nothing fits this Mac's memory budget: the model is then the smallest one, not a recommendation
    /// (0.1.6.1, F10). nil from older toolkits = fits.
    public var fits: Bool?
    public struct Entry: Decodable, Equatable {
        public var id: String
        public var name: String?
        public var size: Int64?
        public var forWhat: String?
        enum CodingKeys: String, CodingKey { case id, name, size; case forWhat = "for" }
    }
}

/// One line of download progress (SEEDLING_PROGRESS=json in core/model/model.py).
public struct DownloadProgress: Decodable, Equatable {
    public var progress: Int64
    public var total: Int64?
    public var file: String?
    /// Estimated from the speed so far (DownloadClock); nil until it can be said honestly.
    public var secondsLeft: Double?
    enum CodingKeys: String, CodingKey { case progress, total, file }
    public init(progress: Int64, total: Int64?, file: String? = nil, secondsLeft: Double? = nil) {
        self.progress = progress; self.total = total; self.file = file; self.secondsLeft = secondsLeft
    }
    public var fraction: Double? {
        guard let t = total, t > 0 else { return nil }
        return min(1, Double(progress) / Double(t))
    }
    public static func parse(line: String) -> DownloadProgress? {
        let s = line.trimmingCharacters(in: .whitespaces)
        guard s.hasPrefix("{\"progress\"") else { return nil }
        return try? JSONDecoder().decode(DownloadProgress.self, from: Data(s.utf8))
    }
}

/// Time left for a download from its speed since it started (or resumed): no guess in the first 3 seconds or
/// before any bytes arrive.
public struct DownloadClock {
    private var start: Date?
    private var startBytes: Int64 = 0
    private var file: String?
    private var total: Int64?
    public init() {}
    public mutating func secondsLeft(_ p: DownloadProgress, now: Date = Date()) -> Double? {
        guard let t = p.total, t > p.progress else { return nil }
        // a new file of a several-part download starts its own clock (review m3)
        guard let s = start, p.progress >= startBytes, p.file == file, p.total == total else {
            file = p.file
            total = p.total
            start = now
            startBytes = p.progress
            return nil
        }
        let elapsed = now.timeIntervalSince(s), got = p.progress - startBytes
        guard elapsed >= 3, got > 0 else { return nil }
        return Double(t - p.progress) / (Double(got) / elapsed)
    }
}

/// A model another app keeps on this Mac (`organism model found --json`, core/model/found.py).
public struct FoundModel: Decodable, Equatable, Identifiable {
    public var path: String
    public var format: String?
    public var source: String
    public var name: String?
    public var sizeGb: Double?
    public var runsHere: Bool?
    public var why: String?
    public var importedAs: String?
    /// "" when Turtle's own engine runs it; "Unsloth's engine <version>" when only Unsloth's engine on this Mac does.
    public var engine: String?
    /// chat | draft | embedding | projector | image | ... (C4); nil from an older toolkit = chat
    public var kind: String?
    /// fits | moe | too_big | unknown, and a note for a fit that works with a cost ("slower, parts are read from disk")
    public var fit: String?
    public var note: String?
    /// the path of a copy of the same model that runs here, for a copy that cannot
    public var alternative: String?
    /// set on a model server already running (Unsloth Studio's): `organism model use <useId>` instead of importing
    public var useId: String?
    public var id: String { path }
    enum CodingKeys: String, CodingKey {
        case path, format, source, name, why, engine, kind, fit, note, alternative
        case sizeGb = "size_gb", runsHere = "runs_here", importedAs = "imported_as", useId = "use_id"
    }
    public init(path: String, format: String? = "gguf", source: String, name: String?, sizeGb: Double? = nil,
                runsHere: Bool? = true, why: String? = nil, importedAs: String? = nil, engine: String? = nil) {
        self.path = path; self.format = format; self.source = source; self.name = name; self.sizeGb = sizeGb
        self.runsHere = runsHere; self.why = why; self.importedAs = importedAs; self.engine = engine
    }

    /// The model's own name as the other app lists it (shown as a tooltip).
    public var rawName: String { name ?? (path as NSString).lastPathComponent }
    /// "Qwen3 8B" from "unsloth/Qwen3-8B-GGUF · Qwen3-8B-Q4_K_M" (UX round 3 M1).
    public var displayName: String { Presenter.friendlyName(rawName) }

    public var isChat: Bool { kind == nil || kind == "chat" }
    public var isServer: Bool { format == "server" || useId != nil }

    /// "4.7 GB · from Ollama" or, when this Mac cannot run it, why (which names a copy that can, when there is one).
    public var detail: String {
        if runsHere == false, let w = why, !w.isEmpty { return w }
        if isServer { return "running now in " + source.replacingOccurrences(of: " (running)", with: "") }
        let eng: String? = (engine ?? "").isEmpty ? nil : "runs on " + (engine ?? "")
        let n: String? = (note ?? "").isEmpty ? nil : note
        return ([sizeGb.map { String(format: "%.1f GB", $0) }, "from " + source, eng, n] as [String?])
            .compactMap { $0 }.joined(separator: " · ")
    }

    /// Only chat models are offered for Main and Coding (draft, embedding and other helper files are left out; C4).
    public static func chatOnly(_ all: [FoundModel]) -> [FoundModel] { all.filter { $0.isChat } }

    /// The copy that can run, for a row that cannot (nil when there is none, or it is not in the list).
    public func runnableAlternative(in all: [FoundModel]) -> FoundModel? {
        guard runsHere == false, let a = alternative, !a.isEmpty else { return nil }
        return all.first { $0.path == a && $0.runsHere != false }
    }

    public func inUse(_ modelId: String?) -> Bool { importedAs != nil && importedAs == modelId }

    /// Grouped by where they came from, in the order the toolkit listed the places.
    public static func grouped(_ all: [FoundModel]) -> [(source: String, models: [FoundModel])] {
        var order: [String] = []
        var by: [String: [FoundModel]] = [:]
        for f in all {
            if by[f.source] == nil { order.append(f.source) }
            by[f.source, default: []].append(f)
        }
        return order.map { ($0, by[$0] ?? []) }
    }
}

/// What the running step is, in the person's words (core/turtle/activity.py, 0.1.8-test.5): "Step 2 of 3: write the
/// spending table", never an internal name. `items` are the other things it is doing, by what they are.
public struct TurnActivity: Decodable, Equatable {
    public var kind: String?      // task | continue | plan_step | plan_join | plan_result | message | answer | ...
    public var line: String?
    public var what: String?
    public var task: String?      // your words of the task it serves
    public var step: Int?
    public var steps: Int?
    public var items: [String]?
    public init(kind: String? = nil, line: String? = nil, what: String? = nil, task: String? = nil, step: Int? = nil,
                steps: Int? = nil, items: [String]? = nil) {
        self.kind = kind; self.line = line; self.what = what; self.task = task; self.step = step; self.steps = steps
        self.items = items
    }
}

/// The running task as it happens (`organism turtle live`, core/turtle/turtle.py live).
public struct LiveState: Decodable, Equatable {
    public var activity: TurnActivity?
    public var running: Bool?
    public var asked: String?
    public var startedAt: String?
    public var minutes: Double?
    public var steps: Int?
    public var lastActivitySec: Int?
    public var stallAfterSec: Int?
    public var kind: String?          // nil (a turn) | image
    public var request: String?       // your words, when the step is for something you asked
    public var progress: Progress?    // a picture: step n of m
    public var preparing: Bool?       // the model is being made ready before the task (no session yet)
    public var model: ModelActivity?  // what the local model is doing (model_live.py); nil on a cloud model
    public var context: ContextUse?   // the session's context use against its budget (run_session.py; any model)
    public var events: [Event]?
    /// How much of its context budget the running session holds (owner 2026-12-14: the model's loaded context minus
    /// a buffer is the hard ceiling of one session).
    public struct ContextUse: Decodable, Equatable {
        public var used: Int?
        public var budget: Int?
        public var window: Int?
        public var source: String?        // engine | launch settings | endpoint setting | pipe default | set by hand
        public init(used: Int?, budget: Int?, window: Int? = nil, source: String? = nil) {
            self.used = used; self.budget = budget; self.window = window; self.source = source
        }
    }
    /// What the local model is doing right now (core/turtle/model_live.py; owner 2026-12-14: never a silent wait).
    public struct ModelActivity: Decodable, Equatable {
        public var phase: String?         // checking | loading | testing | reading | thinking | writing | idle
        public var name: String?
        public var pct: Int?              // loading: share of the model read into memory
        public var detail: String?        // loading: "3.1 of 5.6 GB read into memory"
        public var sinceSec: Int?
        public var promptPct: Int?        // reading: the engine's own progress through the request
        public var tokens: Int?
        public var tokensPerSec: Double?
        public var text: String?          // the words as they are written (last few hundred characters)
        public var thinking: Bool?
        public var slowWhy: String?
        public var lastTokenSec: Int?
        enum CodingKeys: String, CodingKey {
            case phase, name, pct, detail, tokens, text, thinking
            case sinceSec = "since_sec", promptPct = "prompt_pct", tokensPerSec = "tokens_per_sec"
            case slowWhy = "slow_why", lastTokenSec = "last_token_sec"
        }
        public init(phase: String?) { self.phase = phase }
    }
    public struct Event: Decodable, Equatable {
        public var kind: String?      // action | said | command (a shell run: behind "Show Technical Steps")
        public var text: String?
        public var at: Double?
        public init(kind: String?, text: String?) { self.kind = kind; self.text = text }
    }
    public struct Progress: Decodable, Equatable {
        public var step: Int
        public var steps: Int
        public init(step: Int, steps: Int) { self.step = step; self.steps = steps }
    }
    enum CodingKeys: String, CodingKey {
        case running, asked, minutes, steps, events, kind, request, progress, preparing, model, context, activity
        case startedAt = "started_at", lastActivitySec = "last_activity_sec", stallAfterSec = "stall_after_sec"
    }
    public init() {}
}

/// `organism turtle loading --json`: the turtle's own engine starting (setup's last step shows it).
public struct LoadingState: Decodable, Equatable {
    public var load: Load?
    public struct Load: Decodable, Equatable {
        public var model: String?
        public var phase: String?         // stopped | loading | ready
        public var pct: Int?
        public var detail: String?
        public var sinceSec: Int?
        enum CodingKeys: String, CodingKey { case model, phase, pct, detail, sinceSec = "since_sec" }
    }
    public static func parse(_ out: String) -> LoadingState? {
        for text in Toolkit.jsonCandidates(out) {
            if let v = try? JSONDecoder().decode(LoadingState.self, from: Data(text.utf8)) { return v }
        }
        return nil
    }
}

/// `organism model roster --json`: the models Turtle may use, which one is loaded, measured switch times.
public struct Roster: Decodable, Equatable {
    public var models: [Row]
    public var maxLoaded: Int?
    public var loaded: String?
    public var swaps: Swaps?
    public struct Row: Decodable, Equatable, Identifiable {
        public var id: String
        public var role: String?
        public var present: Bool?
        public var memMb: Int?
        public var loaded: Bool?
        public var members: [String]?
        /// "" on Turtle's own engine; "Unsloth's engine <version>" when only Unsloth's engine on this Mac runs it.
        public var engine: String?
        enum CodingKeys: String, CodingKey { case id, role, present, loaded, members, engine; case memMb = "mem_mb" }
        public init(id: String, role: String? = "general", memMb: Int? = nil, loaded: Bool? = false) {
            self.id = id; self.role = role; self.memMb = memMb; self.loaded = loaded; self.present = true
        }
    }
    public struct Swaps: Decodable, Equatable {
        public var n: Int?
        public var medianSec: Double?
        enum CodingKeys: String, CodingKey { case n; case medianSec = "median_sec" }
    }
    enum CodingKeys: String, CodingKey { case models, loaded, swaps; case maxLoaded = "max_loaded" }
    public init(models: [Row], maxLoaded: Int? = 1) { self.models = models; self.maxLoaded = maxLoaded }
    public var textModels: [Row] { models.filter { $0.role != "image" } }
    public func has(_ id: String) -> Bool { models.contains { $0.id == id } }
}

/// `organism image models --json`: picture models found on this Mac (the owner's own files, by header), the parts
/// each would use (text encoder, VAE: from this Mac when compatible) and what is missing; a pinned download only for a
/// model with nothing found here.
public struct ImageModels: Decodable, Equatable {
    public var models: [Row]
    public var cannotRun: String?
    enum CodingKeys: String, CodingKey { case models; case cannotRun = "cannot_run" }
    public init(models: [Row], cannotRun: String? = nil) { self.models = models; self.cannotRun = cannotRun }

    public struct Part: Decodable, Equatable {
        public var path: String
        public var where_: String?
        public var source: String?
        public var sizeGb: Double?
        enum CodingKeys: String, CodingKey { case path, source; case where_ = "where"; case sizeGb = "size_gb" }
        public init(path: String, where_: String? = nil, sizeGb: Double? = nil) {
            self.path = path; self.where_ = where_; self.sizeGb = sizeGb
        }
        public var fileName: String { (path as NSString).lastPathComponent }
    }

    public struct Row: Decodable, Equatable, Identifiable {
        public var id: String
        public var name: String?
        public var label: String?
        public var local: Bool?
        public var quant: String?
        public var sizeGb: Double?
        public var where_: String?
        public var path: String?
        public var licence: String?
        public var memMb: Int?
        public var parts: [String: Part?]?
        public var missing: [String]?
        public var missingWords: [String: String]?
        public var canGet: [String]?
        public var missingMb: Int?
        public var ready: Bool?
        public var blocked: String?
        public var cannotRun: String?
        public var offer: Bool?           // a pinned download: offered only when no usable copy is on this Mac
        enum CodingKeys: String, CodingKey {
            case id, name, label, local, quant, path, licence, parts, missing, ready, blocked, offer
            case sizeGb = "size_gb", where_ = "where", memMb = "mem_mb", missingWords = "missing_words",
                 canGet = "can_get", missingMb = "missing_mb", cannotRun = "cannot_run"
        }
        public init(id: String, name: String?, ready: Bool?, missingMb: Int? = 0, cannotRun: String? = nil,
                    local: Bool? = false, label: String? = nil, missing: [String]? = nil, canGet: [String]? = nil) {
            self.id = id; self.name = name; self.ready = ready; self.missingMb = missingMb; self.cannotRun = cannotRun
            self.local = local; self.label = label; self.missing = missing; self.canGet = canGet
        }

        /// What tells this copy apart: name · quant · size (· where, when two look the same).
        public var title: String { label ?? name ?? id }
        public var isLocal: Bool { local == true }
        /// Missing parts this version can download (the pinned set, in a compatible version).
        public var gettable: Bool { !(canGet ?? []).isEmpty && blocked == nil }

        /// One plain line per shared part: "Text encoder: Qwen3-VL-8B-Instruct-UD-Q4_K_XL.gguf, Hugging Face (...)",
        /// or "Text encoder: missing (...)".
        public var partLines: [String] {
            let words = [("llm", "Text encoder"), ("vae", "VAE")]
            return words.map { key, title in
                if let p = parts?[key] ?? nil {
                    return "\(title): \(p.fileName)" + (p.where_.map { ", " + $0 } ?? "")
                }
                return "\(title): missing" + (missingWords?[key].map { " — needs " + $0 } ?? "")
            }
        }
    }

    public var local: [Row] { models.filter { $0.isLocal } }
    public var downloads: [Row] { models.filter { !$0.isLocal && $0.offer != false } }
}
