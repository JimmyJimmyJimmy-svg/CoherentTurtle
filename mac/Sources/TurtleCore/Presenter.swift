import Foundation

/// The menu-bar turtle's four looks.
public enum Mood: String, Equatable {
    case resting, working, needsYou, problem
}

/// Plain words for what the turtle is doing. Pure functions (tested on Linux): the views only lay them out.
public enum Presenter {
    public static func mood(_ s: AppState?, error: String?) -> Mood {
        guard let s = s else { return error == nil ? .resting : .problem }
        if error != nil { return .problem }
        if s.mode == "turtle" && s.loopRunning == false && s.paused != true { return .problem }
        if s.now == nil && s.paused != true && s.waitingOn != nil { return .problem }
        if !openDecisions(s).isEmpty { return .needsYou }
        if s.now != nil { return .working }
        return .resting
    }

    public static func openDecisions(_ s: AppState) -> [AppState.Decision] {
        (s.decisions ?? []).filter { $0.error == nil && $0.path != nil }
    }

    /// One line under the task box.
    public static func headline(_ s: AppState?, error: String?) -> String {
        if let e = error { return e }
        guard let s = s else { return "Starting..." }
        if s.mode == "turtle" && s.loopRunning == false && s.paused != true {
            return "Turtle isn't running, so new tasks will wait."
        }
        if let n = s.now {
            let what = n.asked.flatMap { $0.isEmpty ? nil : $0 } ?? "the next step"
            return "Working on: \(what)"
        }
        if s.paused == true { return "Paused. Turtle starts nothing new until you resume." }
        if let w = s.waitingOn { return waitingText(w) }
        if !openDecisions(s).isEmpty { return "Waiting for your answer below." }
        if let r = s.parkedReason, !r.isEmpty { return "Resting: \(r)" }
        let w = s.waiting ?? 0
        return w > 0 ? "Getting ready for the next step." : "Resting. Tell Turtle what to do."
    }

    /// Why a task you sent has not started, in plain words.
    public static func waitingText(_ w: AppState.WaitingOn) -> String {
        let n = w.requests ?? 1
        let head = n > 1 ? "Your \(n) tasks are waiting: " : "Your task is waiting: "
        var again = ""
        if let sec = w.retryInSec, sec > 0 { again = " Turtle tries again in \(max(1, (sec + 59) / 60)) min." }
        switch w.kind ?? "" {
        case "model_down":
            if let srv = w.server, srv != "engine" {
                let app = Migration.appName(srv)
                let named = app == "your model server" ? "Your model server" : "Your model server (\(app))"
                return head + "\(named) isn't running. Open it, or use a model on this Mac instead." + again
            }
            return head + "Turtle's AI model isn't answering. Choose a model in Settings." + again
        case "not_installed":
            return head + "the AI Turtle is set to use isn't on this Mac. Choose a model in Settings." + again
        case "rate_limit", "overloaded":
            return head + "the online AI is busy or at its limit." + again
        case "credit", "no_credential":
            return head + "the online AI needs you to sign in or add credit." + again
        case "parked":
            return head + "Turtle paused itself after repeated problems. Open Advanced to see why, then resume."
        default:
            return head + "Turtle can't start it yet." + again
        }
    }

    /// The line under a request in the feed: its state in plain words, why it waits, and when.
    public static func requestMeta(_ r: AppState.Request, waitingOn: AppState.WaitingOn?, now: Date = Date()) -> String {
        var parts: [String] = []
        switch r.state ?? "" {
        case "working": parts.append(r.detail == "making the picture" ? "Making the picture" : "Working on it")
        case "done": parts.append(r.image != nil ? "Done, with a picture" : "Done")
        case "stopped": parts.append(outcomeText(r.outcome) == "Stopped" ? "Stopped" : outcomeText(r.outcome))
        default:
            switch r.reasonKind ?? waitingOn?.kind ?? "" {
            case "model_down": parts.append("Waiting: the AI model isn't answering")
            case "not_installed": parts.append("Waiting: no AI model set up")
            case "rate_limit", "overloaded": parts.append("Waiting: the online AI is busy")
            case "credit", "no_credential": parts.append("Waiting: the online AI needs sign-in or credit")
            case "parked": parts.append("Waiting: Turtle paused itself")
            case "": parts.append("Waiting to start")
            default: parts.append("Waiting: Turtle can't start it yet")
            }
        }
        let when = ago(r.state == "done" || r.state == "stopped" ? (r.endedAt ?? r.at) : r.at, now: now)
        if !when.isEmpty { parts.append(when) }
        return parts.joined(separator: " · ")
    }

    /// "Last activity 4 s ago", and whether that is long enough to look stuck (the loop's own stall limit, or 5 min).
    public static func activity(_ l: LiveState) -> (text: String, stalled: Bool) {
        guard let s = l.lastActivitySec else { return ("Starting up...", false) }
        let limit = l.stallAfterSec ?? 300
        let ago = s < 60 ? "\(s) s ago" : duration(seconds: Double(s)) + " ago"
        if s >= max(120, limit / 2) {
            return ("No activity for \(duration(seconds: Double(s))). Turtle may be stuck; it stops a stuck task by itself "
                    + "after \(duration(seconds: Double(limit))), or you can stop it now.", true)
        }
        return ("Last activity " + ago, false)
    }

    /// A role in plain words (Settings > Models Turtle can use).
    public static func roleName(_ role: String?) -> String {
        switch role ?? "general" {
        case "coding": return "Coding"
        case "image": return "Pictures"
        default: return "Thinking and writing"
        }
    }

    /// "~6.2 GB" for a model's memory need, nil when unknown.
    public static func memory(_ mb: Int?) -> String? {
        guard let m = mb, m > 0 else { return nil }
        return String(format: "~%.1f GB", Double(m) / 1024)
    }

    /// Whether choosing a model is the way out.
    public static func needsModel(_ w: AppState.WaitingOn?) -> Bool {
        ["model_down", "not_installed"].contains(w?.kind ?? "")
    }

    /// "for 12 min" under the current task.
    public static func since(_ minutes: Double?) -> String? {
        guard let m = minutes else { return nil }
        return "for " + duration(seconds: m * 60)
    }

    public static func duration(seconds: Double?) -> String {
        guard let s = seconds, s >= 0 else { return "" }
        if s < 60 { return "under a minute" }
        let m = Int((s / 60).rounded())
        if m < 60 { return "\(m) min" }
        let h = m / 60, r = m % 60
        return r == 0 ? "\(h) h" : "\(h) h \(r) min"
    }

    public static func outcomeText(_ outcome: String?) -> String {
        switch outcome ?? "" {
        case "ok": return "Done"
        case "stopped": return "Stopped"
        case "limit", "rate_limited", "quota", "usage_limit": return "Stopped at a limit"
        case "auth", "auth_error", "no_credit", "billing": return "Could not reach the AI"
        case "crash", "unknown": return "Did not finish"
        default: return outcome.map { $0.replacingOccurrences(of: "_", with: " ").capitalized } ?? "Finished"
        }
    }

    public static func isGood(_ outcome: String?) -> Bool { outcome == "ok" }

    static let isoFull: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f
    }()

    public static func date(_ iso: String?) -> Date? {
        guard let s = iso else { return nil }
        return isoFull.date(from: s)
    }

    /// "just now", "12 min ago", "3 h ago", "yesterday", "4 days ago".
    public static func ago(_ iso: String?, now: Date = Date()) -> String {
        guard let d = date(iso) else { return "" }
        let s = now.timeIntervalSince(d)
        if s < 90 { return "just now" }
        if s < 3600 { return "\(Int(s / 60)) min ago" }
        if s < 86400 { return "\(Int(s / 3600)) h ago" }
        if s < 2 * 86400 { return "yesterday" }
        return "\(Int(s / 86400)) days ago"
    }

    /// Buttons a decision can be answered with directly (nil id list = it needs the console).
    public static func choices(_ d: AppState.Decision) -> [(id: String, label: String, suggested: Bool)] {
        switch d.inputType ?? "single-select" {
        case "single-select":
            return (d.options ?? []).map { ($0.id, $0.label ?? $0.id, $0.recommended == true) }
        case "yes-no": return [("yes", "Yes", false), ("no", "No", false)]
        case "approve-with-notes": return [("approve", "Approve", false), ("reject", "Reject", false)]
        default: return []
        }
    }

    /// Short file name for a result's "Open" button.
    public static func openLabel(_ r: AppState.TurnResult) -> String {
        guard let o = r.open else { return "Open" }
        let name = (o as NSString).lastPathComponent
        return r.changed?.isEmpty == false ? "Open \(name)" : "Open folder"
    }

    public static func modelLine(_ m: AppState.Model?, names: [String: String] = [:]) -> String {
        guard let m = m, let id = m.model else { return "No model chosen yet" }
        if let n = names[id], !n.isEmpty { return n }
        return id.hasSuffix(".gguf") ? String(id.dropLast(5)) : id
    }

    /// The status pill's word: what the menu-bar look means, with Paused told apart from Resting.
    public static func pill(_ mood: Mood, paused: Bool) -> String {
        switch mood {
        case .resting: return paused ? "Paused" : "Resting"
        case .working: return "Working"
        case .needsYou: return "Needs you"
        case .problem: return "Problem"
        }
    }

    /// A failure during setup, in plain words; the raw message goes behind "Show Details".
    public static func setupProblem(_ raw: String) -> String {
        let l = raw.lowercased()
        if l.contains("permission denied") || l.contains("operation not permitted") || l.contains("read-only") {
            return "macOS didn't let Turtle write to this folder. Check that your home folder isn't locked, then try again."
        }
        if l.contains("no space") || l.contains("disk full") {
            return "Your disk is full. Free up some space, then try again."
        }
        if l.contains("timed out") || l.contains("timeout") {
            return "This took longer than expected. Try again; if it keeps happening, restart your Mac."
        }
        return "Something unexpected happened. Try again. If it keeps happening, the details below show what went wrong."
    }

    /// The spend line, only when a paid AI could be in use.
    public static func spendLine(_ s: AppState) -> String? {
        guard (s.defaultPipe ?? "open") != "open" || (s.spend?.capUsd ?? 0) > 0 else { return nil }
        let spent = String(format: "%.2f", s.spend?.spentUsd ?? 0)
        if let cap = s.spend?.capUsd, cap > 0 {
            return "Spent \(spent) of \(String(format: "%.2f", cap)) USD this \(s.spend?.period ?? "month")"
        }
        return "Spent \(spent) USD this \(s.spend?.period ?? "month")"
    }
}
