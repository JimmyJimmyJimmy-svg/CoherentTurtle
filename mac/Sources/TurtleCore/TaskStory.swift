import Foundation

/// What happened in one task (`organism turtle story <id> --json`; owner bug 2026-12-29 on 0.2.4-test.5: a
/// notification pointed at a "wall handoff" the person could not see anywhere). Everything here is plain words the
/// toolkit already cleaned (core/turtle/plain.py): what it was asked, its steps, how and where it ended, why, the
/// result, what to do next, and a text for Copy details.
public struct TaskStory: Decodable, Equatable, Identifiable {
    public var ok: Bool?
    public var error: String?
    public var turnId: String?
    public var asked: String?
    public var detail: String?
    public var startedAt: String?
    public var endedAt: String?
    public var minutes: Double?
    public var ended: String?
    public var good: Bool?
    public var why: String?
    public var `where`: String?
    public var steps: [String]?
    public var moreSteps: Int?
    public var result: String?
    public var said: String?
    public var notes: String?
    public var next: [Action]?
    public var text: String?

    public var id: String { turnId ?? error ?? "?" }

    public struct Action: Decodable, Equatable, Identifiable {
        public var id: String
        public var label: String?
        public var again: String?
        public var folder: String?
        public init(id: String, label: String?, again: String? = nil, folder: String? = nil) {
            self.id = id; self.label = label; self.again = again; self.folder = folder
        }
    }

    enum CodingKeys: String, CodingKey {
        case ok, error, asked, detail, minutes, ended, good, why, `where`, steps, result, said, notes, next, text
        case turnId = "turn_id", startedAt = "started_at", endedAt = "ended_at", moreSteps = "more_steps"
    }

    public init(turnId: String?, asked: String?, ended: String?, good: Bool?, why: String? = nil,
                steps: [String]? = nil, next: [Action]? = nil, text: String? = nil) {
        self.ok = true; self.turnId = turnId; self.asked = asked; self.ended = ended; self.good = good
        self.why = why; self.steps = steps; self.next = next; self.text = text
    }

    /// A story the toolkit could not make (an old record, a toolkit error): shown as such, never an empty sheet.
    public static func failed(_ turnId: String, _ why: String) -> TaskStory {
        var s = TaskStory(turnId: turnId, asked: nil, ended: nil, good: nil, why: why,
                          next: [Action(id: "copy", label: StoryWords.copy),
                                 Action(id: "save_logs", label: StoryWords.saveLogs)])
        s.ok = false
        s.error = why
        return s
    }

    public static func parse(_ out: String, turnId: String) -> TaskStory {
        guard let d = out.data(using: .utf8), let s = try? JSONDecoder().decode(TaskStory.self, from: d) else {
            return failed(turnId, StoryWords.unreadable)
        }
        if s.ok == false { return failed(turnId, s.error ?? StoryWords.unreadable) }
        return s
    }

    /// The text Copy details puts on the clipboard (the toolkit's, else one made here).
    public var copyText: String {
        if let t = text, !t.isEmpty { return t }
        var l: [String] = []
        if let a = asked { l.append("Task: " + a) }
        if let e = ended { l.append("How it ended: " + e) }
        if let w = why { l.append("Why: " + w) }
        for (i, s) in (steps ?? []).enumerated() { l.append("  \(i + 1). " + s) }
        if let t = turnId { l.append("Task id: " + t) }
        return l.joined(separator: "\n")
    }

    /// The actions shown as buttons, in order (Copy details and Save logs always there).
    public var actions: [Action] {
        var a = next ?? []
        if !a.contains(where: { $0.id == "copy" }) { a.append(Action(id: "copy", label: StoryWords.copy)) }
        if !a.contains(where: { $0.id == "save_logs" }) { a.append(Action(id: "save_logs", label: StoryWords.saveLogs)) }
        return a
    }
}

public enum StoryWords {
    public static let title = "What happened"
    public static let copy = "Copy details"
    public static let copied = "Copied. Paste it into a message to whoever helps you."
    public static let saveLogs = "Save logs for support"
    public static let saving = "Saving the logs..."
    public static let unreadable = "Turtle could not read what happened in this task."
    public static let logsHelp = "Saves a zip in your Downloads folder and shows it in Finder. Nothing is sent: you "
        + "choose whether to send it. It holds your recent tasks and the pages they read, never your keys."
    public static func saved(_ path: String) -> String {
        "Saved " + (path as NSString).lastPathComponent + " in Downloads. Send it to whoever helps you."
    }
    public static func notSaved(_ why: String) -> String { "The logs could not be saved: " + why }
}

/// The command lines the app runs for the story and the support bundle.
public enum StoryCommands {
    public static func story(_ turnId: String) -> [String] { ["turtle", "story", turnId, "--json"] }
    /// the app sends its Keychain keys on stdin (KeyStore.input) so they are redacted in the zip too
    public static func supportBundle(appVersion: String) -> [String] {
        ["turtle", "support-bundle", "--json", "--keys-stdin", "--app-version", appVersion]
    }
    /// {ok, path} or {ok: false, error} from support-bundle
    public static func bundleResult(_ out: String) -> (path: String?, error: String?) {
        guard let d = out.data(using: .utf8),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else {
            return (nil, "Turtle did not answer")
        }
        if o["ok"] as? Bool == true, let p = o["path"] as? String { return (p, nil) }
        return (nil, (o["error"] as? String) ?? "Turtle did not answer")
    }
}
