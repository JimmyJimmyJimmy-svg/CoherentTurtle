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
            return "Turtle is not running. Choose Start Turtle in the menu."
        }
        if let n = s.now {
            let what = n.asked.flatMap { $0.isEmpty ? nil : $0 } ?? "the next step"
            return "Working on: \(what)"
        }
        if s.paused == true { return "Paused. Turtle starts nothing new until you resume." }
        if let r = s.parkedReason, !r.isEmpty { return "Resting: \(r)" }
        let w = s.waiting ?? 0
        return w > 0 ? "Getting ready for the next step." : "Resting. Tell Turtle what to do."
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
    public static func choices(_ d: AppState.Decision) -> [(id: String, label: String)] {
        switch d.inputType ?? "single-select" {
        case "single-select":
            return (d.options ?? []).map { ($0.id, ($0.label ?? $0.id) + ($0.recommended == true ? " (suggested)" : "")) }
        case "yes-no": return [("yes", "Yes"), ("no", "No")]
        case "approve-with-notes": return [("approve", "Approve"), ("reject", "Reject")]
        default: return []
        }
    }

    /// Short file name for a result's "Open" button.
    public static func openLabel(_ r: AppState.TurnResult) -> String {
        guard let o = r.open else { return "Open" }
        let name = (o as NSString).lastPathComponent
        return r.changed?.isEmpty == false ? "Open \(name)" : "Open folder"
    }

    public static func modelLine(_ m: AppState.Model?) -> String {
        guard let m = m, let id = m.model else { return "No model chosen yet" }
        return id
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
