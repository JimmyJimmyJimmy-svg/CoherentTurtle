import Foundation

/// What `organism turtle app-state` prints (core/turtle/turtle.py app_state). Every field is optional: an older or
/// newer toolkit still decodes, and the app shows what it has.
public struct AppState: Decodable, Equatable {
    public var v: Int?
    public var at: String?
    public var organism: String?
    public var name: String?
    public var mode: String?
    public var loopRunning: Bool?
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

    enum CodingKeys: String, CodingKey {
        case v, at, organism, name, mode, now, waiting, spend, results, decisions, notices, model, paused
        case loopRunning = "loop_running", parkedReason = "parked_reason", defaultPipe = "default_pipe"
    }

    public init() {}

    public struct Now: Decodable, Equatable {
        public var member: String?
        public var asked: String?
        public var startedAt: String?
        public var minutes: Double?
        enum CodingKeys: String, CodingKey { case member, asked, minutes; case startedAt = "started_at" }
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
        public var open: String?
        public var id: String { turnId }
        enum CodingKeys: String, CodingKey {
            case member, outcome, seconds, asked, summary, title, changed, open
            case turnId = "turn_id", endedAt = "ended_at", costUsd = "cost_usd"
        }
        public init(turnId: String, member: String? = "root", outcome: String? = "ok", endedAt: String? = nil,
                    seconds: Double? = nil, asked: String? = nil, summary: String? = nil, title: String? = nil,
                    changed: [String]? = nil, open: String? = nil) {
            self.turnId = turnId; self.member = member; self.outcome = outcome; self.endedAt = endedAt
            self.seconds = seconds; self.asked = asked; self.summary = summary; self.title = title
            self.changed = changed; self.open = open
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
        public init(ts: String?, kind: String?, text: String?) { self.ts = ts; self.kind = kind; self.text = text }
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
    enum CodingKeys: String, CodingKey {
        case id, name, format, here, recommended, imported, path
        case sizeGb = "size_gb", inUse = "in_use", forWhat = "for"
    }
    public init(id: String, name: String?, format: String? = "gguf", sizeGb: Double? = nil, here: Bool? = false,
                recommended: Bool? = false) {
        self.id = id; self.name = name; self.format = format; self.sizeGb = sizeGb; self.here = here
        self.recommended = recommended
    }
}

public struct Recommendation: Decodable, Equatable {
    public var model: Entry
    public var why: String?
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
