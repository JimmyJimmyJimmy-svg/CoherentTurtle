import Foundation

/// What the app has already told the person about (kept in app.json, so a restart does not repeat notices).
public struct Seen: Codable, Equatable {
    public var turns: [String] = []
    public var decisions: [String] = []
    public var notices: [String] = []
    public var problems: [String: Double] = [:]     // cause -> when last shown (seconds since 1970)
    public var primed = false
    public init() {}
}

public enum Post: Equatable {
    case finished(AppState.TurnResult)
    case decision(AppState.Decision)
    /// turn: the task it is about (What happened opens for it)
    case problem(cause: String, text: String, turn: String? = nil)
    /// 0.2 M3: another turtle shares an item (SharePlanner decides which)
    case shared(SharePost)
}

/// Decides which notifications to raise from one state read to the next. The first read only records what exists
/// (no flood of old results when the app starts); each result and decision is shown once; each problem cause at
/// most once an hour.
public enum NotificationPlanner {
    public static let problemKinds: Set<String> = ["breaker", "held", "provider", "alert"]
    static let keep = 300

    public static func plan(_ s: AppState, seen: inout Seen, appProblems: [(cause: String, text: String)] = [],
                            now: Date = Date()) -> [Post] {
        let results = s.results ?? []
        let decisions = Presenter.openDecisions(s)
        let notices = s.notices ?? []
        func noticeKey(_ n: AppState.Notice) -> String { (n.ts ?? "") + "|" + (n.text ?? "") }
        if !seen.primed {
            seen.turns = results.map { $0.turnId }
            seen.decisions = decisions.compactMap { $0.path }
            seen.notices = notices.map(noticeKey)
            seen.primed = true
            return []
        }
        var out: [Post] = []
        for r in results.reversed() where !seen.turns.contains(r.turnId) {     // oldest first
            seen.turns.append(r.turnId)
            if r.quiet == true { continue }      // One shows its own run's progress (B5)
            out.append(.finished(r))
        }
        for d in decisions {
            guard let p = d.path, !seen.decisions.contains(p) else { continue }
            seen.decisions.append(p)
            out.append(.decision(d))
        }
        var problems: [(cause: String, text: String, turn: String?)] = appProblems.map { ($0.cause, $0.text, nil) }
        for n in notices where !seen.notices.contains(noticeKey(n)) {
            seen.notices.append(noticeKey(n))
            // the cause from the organism's line (stable across versions); the words the person reads (owner bug test.5)
            if let k = n.kind, problemKinds.contains(k), let t = n.text, !t.isEmpty {
                problems.append((cause: k + ":" + causeWords(t), text: n.shown ?? t, turn: n.turn))
            }
        }
        for p in problems {
            let last = seen.problems[p.cause] ?? 0
            if now.timeIntervalSince1970 - last >= 3600 {
                seen.problems[p.cause] = now.timeIntervalSince1970
                out.append(.problem(cause: p.cause, text: p.text, turn: p.turn))
            }
        }
        seen.turns = Array(seen.turns.suffix(keep))
        seen.decisions = Array(seen.decisions.suffix(keep))
        seen.notices = Array(seen.notices.suffix(keep))
        return out
    }

    /// A finished task whose notification opens What happened (it did not finish, or ended without its result).
    public static func opensStory(_ r: AppState.TurnResult) -> Bool {
        r.kind != "image" && (r.failed || !Presenter.isGood(r.outcome))
    }

    /// The same problem with other numbers in it (pids, counts, minutes) is the same cause.
    public static func causeWords(_ text: String) -> String {
        let letters = text.lowercased().map { $0.isLetter || $0 == " " ? $0 : " " }
        return String(letters).split(separator: " ").prefix(6).joined(separator: " ")
    }

    /// Title and body of a notification, in plain words.
    public static func words(_ p: Post, name: String = Presenter.defaultName) -> (title: String, body: String) {
        switch p {
        case .finished(let r):
            if r.kind == "image" {
                let head = Presenter.isGood(r.outcome) ? "\(name) made a picture"
                    : r.outcome == "stopped" ? "Picture stopped" : "\(name) couldn't make a picture"
                return (head, r.title ?? r.asked ?? "")
            }
            let head = Presenter.isGood(r.outcome) ? "\(name) finished" : "\(name): " + Presenter.outcomeText(r.outcome)
            return (head, r.title ?? r.asked ?? "")
        case .decision(let d):
            return ("\(name) needs your decision", d.question ?? "")
        case .problem(_, let text, _):
            return ("\(name) has a problem", text)
        case .shared(let s):
            return s.words
        }
    }
}
