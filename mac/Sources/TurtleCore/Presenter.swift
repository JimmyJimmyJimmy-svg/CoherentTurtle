import Foundation

/// The menu-bar turtle's looks. Waiting (a task cannot start yet, e.g. the model app is closed) is not a problem.
public enum Mood: String, Equatable {
    case resting, working, waiting, needsYou, problem
}

/// Plain words for what the turtle is doing. Pure functions (tested on Linux): the views only lay them out.
public enum Presenter {
    /// The turtle's name when the person has not given it one.
    public static let defaultName = "Turtle"
    public static let nameMaxLength = 24

    /// A name the person typed, made showable, or nil when it cannot be one (the toolkit checks the same and has the
    /// last word): surrounding space trimmed, inner runs of space made one; control characters (newlines, tabs,
    /// escapes) and direction overrides refused; 1-24 characters as a person counts them.
    public static func cleanName(_ raw: String?) -> String? {
        guard let raw = raw else { return nil }
        for u in raw.unicodeScalars {
            switch u.properties.generalCategory {
            case .control, .surrogate, .lineSeparator, .paragraphSeparator: return nil
            case .format where u.value != 0x200D: return nil
            default: continue
            }
        }
        let s = raw.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        return (1...nameMaxLength).contains(s.count) ? s : nil
    }

    /// What the person calls their turtle ("Turtle" until they name it).
    public static func turtleName(_ s: AppState?) -> String { cleanName(s?.turtleName) ?? defaultName }

    /// What a name may be, said to the person when a name they typed can't be used.
    public static let nameRule = "A name has 1 to \(nameMaxLength) characters, on one line."

    /// The task box's placeholder.
    public static func taskPrompt(_ name: String) -> String { "What should \(name) do?" }

    public static func mood(_ s: AppState?, error: String?) -> Mood {
        // a failed send or button is said under the task box; the look shows the turtle's own state (UX round 3 M5)
        guard let s = s else { return error == nil ? .resting : .problem }
        if s.mode == "turtle" && s.loopRunning == false && s.paused != true { return .problem }
        if !openDecisions(s).isEmpty { return .needsYou }
        if s.now == nil && s.paused != true && s.waitingOn != nil { return .waiting }
        if s.now != nil { return .working }
        return .resting
    }

    public static func openDecisions(_ s: AppState) -> [AppState.Decision] {
        (s.decisions ?? []).filter { $0.error == nil && $0.path != nil }
    }

    /// What else the running step is doing, by what it is (the panel lists these under the headline).
    public static func activityItems(_ s: AppState?) -> [String] {
        guard let s = s, s.now != nil else { return [] }
        var out = (s.now?.activity?.items ?? []).compactMap { nonEmpty($0) }
        if let d = openDecisions(s).first {          // a question waits while another step runs: say so here too
            out.insert("Waiting for your answer" + (nonEmpty(d.question).map { ": " + oneLine($0, max: 120) } ?? ""),
                       at: 0)
        }
        return out
    }

    /// One line: newlines and runs of space folded, cut at `max` characters with an ellipsis.
    public static func oneLine(_ s: String, max: Int) -> String {
        let t = s.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        return t.count <= max ? t : String(t.prefix(max - 1)) + "…"
    }

    /// One line under the task box.
    public static func headline(_ s: AppState?, error: String?) -> String {
        if let e = error { return e }
        guard let s = s else { return "Starting..." }
        let name = turtleName(s)
        if s.mode == "turtle" && s.loopRunning == false && s.paused != true {
            if let why = nonEmpty(s.loopWhy) {       // who stopped it and why, or that it crashed (never a bare 'stopped')
                return "\(name) isn't running, so new tasks will wait. Why: \(sentence(why))"
            }
            return "\(name) isn't running, so new tasks will wait."
        }
        if let n = s.now {
            if let line = nonEmpty(n.activity?.line) { return line }     // "Step 2 of 3: ..." (activity.py)
            let what = n.asked.flatMap { $0.isEmpty ? nil : $0 } ?? "the next step"
            return "Working on: \(what)"
        }
        if s.paused == true { return "Paused. \(name) starts nothing new until you resume." }
        if let d = openDecisions(s).first {
            let q = nonEmpty(d.question).map { ": " + oneLine($0, max: 120) } ?? ""
            return "Waiting for your answer" + q
        }
        if let w = s.waitingOn { return waitingText(w, name: name) }
        if let i = engineIssue(s) { return engineHeadline(i, name: name) }    // the engine is broken, nothing waits on it
        if let r = s.parkedReason, !r.isEmpty { return "Resting: \(r)" }
        let w = s.waiting ?? 0
        return w > 0 ? "Getting ready for the next step." : "Resting. Tell \(name) what to do."
    }

    /// Why a task you sent has not started, in plain words.
    public static func waitingText(_ w: AppState.WaitingOn, name: String = defaultName) -> String {
        let n = w.requests ?? 1
        let head = n > 1 ? "Your \(n) tasks are waiting: " : "Your task is waiting: "
        var again = ""
        if let sec = w.retryInSec, sec > 0 { again = " \(name) checks again in \(max(1, (sec + 59) / 60)) min." }
        if waitsOnEngine(w) {       // the model engine could not run the model (C3): its own line, said plainly
            let lead = n > 1 ? "Your \(n) tasks are waiting" : "Your task is waiting"
            let line = nonEmpty(w.line) ?? engineLine(fromReason: w.reason)
            return lead + " because \(name)'s AI model could not run." + (line.map { " The model engine said: \($0)" } ?? "")
        }
        switch w.kind ?? "" {
        case "model_down":
            if let srv = w.server, srv != "engine" {
                let app = Migration.appName(srv)
                if app == "your model server" {
                    return head + "the app \(name) uses to think isn't open. Open it, or switch \(name) to a model on "
                        + "this Mac." + again
                }
                let lead = n > 1 ? "Your \(n) tasks are waiting for \(app)" : "Your task is waiting for \(app)"
                return lead + ", which \(name) uses to think. Open \(app), or switch \(name) to a model on this Mac." + again
            }
            if let t = nonEmpty(w.engineText) {        // why, in plain words (organism model why)
                return head + "\(name)'s AI model isn't answering: " + sentence(t) + again
            }
            return head + "\(name)'s AI model isn't answering. Choose a model in Settings." + again
        case "not_installed":
            return head + "the AI \(name) is set to use isn't on this Mac. Choose a model in Settings." + again
        case "rate_limit", "overloaded":
            return head + "the online AI is busy or at its limit." + again
        case "credit", "no_credential":
            return head + "the online AI needs you to sign in or add credit." + again
        case "parked":
            return head + "\(name) paused itself after repeated problems. Open Advanced to see why, then resume."
        default:
            return head + "\(name) can't start it yet." + again
        }
    }

    /// Whether this window shows the Abandon question: only the window it was asked for ("panel" = the Turtle window,
    /// "watch"), and never the menu-bar window, which closes when the question takes the keyboard (owner, test.7: the
    /// question could not be clicked and the window went away).
    public static func showsAbandonQuestion(asked: String?, here: String, menuBarWindow: Bool) -> Bool {
        asked == here && !menuBarWindow
    }

    /// Could these words be "stop working on X"? A cheap check before the toolkit's own match (core/turtle/abandon.py
    /// STOP_RX decides); ordinary tasks are sent without the extra call.
    public static func mayBeStop(_ text: String) -> Bool {
        var t = text.lowercased().trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: "\u{2019}", with: "'")
        for p in ["please ", "ok, ", "okay, ", "ok ", "okay ", "hey, ", "hey "] where t.hasPrefix(p) {
            t = String(t.dropFirst(p.count)); break
        }
        return ["stop ", "quit ", "don't ", "dont ", "do not ", "never ", "no need to ", "you don't need to ",
                "abandon ", "give up on ", "forget about ", "never mind", "nevermind"].contains { t.hasPrefix($0) }
    }

    /// Rows you can abandon: a task not finished and not already abandoned (never the row shown before the first read).
    public static func canAbandon(_ r: AppState.Request) -> Bool {
        r.id != "pending" && ["working", "waiting", "failed", "stopped"].contains(r.state ?? "")
    }

    /// The line under a request in the feed: its state in plain words, why it waits, and when.
    public static func requestMeta(_ r: AppState.Request, waitingOn: AppState.WaitingOn?, now: Date = Date(),
                                   name: String = defaultName) -> String {
        var parts: [String] = []
        switch r.state ?? "" {
        case "working":
            if r.detail == "making the picture" { parts.append("Making the picture") }
            else if let d = r.detail, !d.isEmpty { parts.append(d) }   // e.g. "Design check, round 2 of 4: ..."
            else { parts.append("Working on it") }
        case "done":
            if r.image != nil { parts.append("Picture ready") }     // done is the tick; only extras are said
            if let d = r.detail, !d.isEmpty { parts.append(d) }     // e.g. "Design checked in 3 rounds: improved ..."
        case "stopped": parts.append("Stopped")                // only when you stopped it
        case "abandoned": parts.append("Abandoned: \(name) will not go back to it")   // Resume brings it back
        case "failed": parts.append("Did not finish")           // the reason is shown on its own line
        default:
            if r.waitingOn == "approval" {        // its session asked you on a card; it goes on after your yes
                parts.append("Waiting for your yes")
                break
            }
            if r.waitingOn == "continue" {        // it goes on in the next session (Snake; context budget)
                if r.continueKind == "parts", let d = nonEmpty(r.detail) {   // "Split into 3 steps: 1 done; next: ..."
                    parts.append(d)
                    break
                }
                switch r.continueKind {
                case "context": parts.append("Continuing: the session used its context budget")
                case "parts": parts.append("Working in parts: each part runs in its own session")   // 0.1.7 plan gate
                case "plan": parts.append("Continuing: making a clearer plan first")
                default: parts.append("Continuing: the answer reached the model's length limit")
                }
                break
            }
            let onEngine = r.waitingOn == "model" || (r.reasonKind ?? waitingOn?.kind) == "model"
            switch onEngine ? "model" : r.reasonKind ?? waitingOn?.kind ?? "" {
            case "model": parts.append("Waiting: the AI model could not run")
            case "model_down": parts.append("Waiting: the AI model isn't answering")
            case "not_installed": parts.append("Waiting: no AI model set up")
            case "rate_limit", "overloaded": parts.append("Waiting: the online AI is busy")
            case "credit", "no_credential": parts.append("Waiting: the online AI needs sign-in or credit")
            case "parked": parts.append("Waiting: \(name) paused itself")
            case "": parts.append("Waiting to start")
            default: parts.append("Waiting: \(name) can't start it yet")
            }
        }
        let ended = ["done", "stopped", "failed"].contains(r.state ?? "")
        let when = ago(ended ? (r.endedAt ?? r.at) : r.at, now: now)
        if !when.isEmpty { parts.append(when) }
        return parts.isEmpty && r.state == "done" ? "Done" : parts.joined(separator: " · ")
    }

    /// The live window's title: your words when the step is for something you asked, else what the step is.
    public static func liveTitle(_ l: LiveState) -> String {
        // a step that is not your own task by name (a step of a plan, checking results): say what it is
        if let a = l.activity, let line = nonEmpty(a.line), !["task", "continue", "scheduled"].contains(a.kind ?? "") {
            return line
        }
        let t = (l.request ?? nonEmpty(l.activity?.what) ?? l.asked ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard let f = t.first else { return "Working" }
        return f.uppercased() + t.dropFirst()
    }

    /// "Working for 12 min · 9 steps so far · active 3 s ago" (one caption line; UX round 3 m10).
    public static func liveMeta(_ l: LiveState) -> String {
        var parts: [String] = []
        if let s = since(l.minutes) { parts.append("Working " + s) }
        if let n = l.steps, n > 0 { parts.append(n == 1 ? "1 step so far" : "\(n) steps so far") }
        if let a = l.lastActivitySec, a < max(120, (l.stallAfterSec ?? 300) / 2) {
            parts.append("active " + (a < 60 ? "\(a) s ago" : duration(seconds: Double(a)) + " ago"))
        }
        return parts.joined(separator: " · ")
    }

    /// "Context: 12,300 of 54,000 tokens (23%)" for the running session; nil before its first step or with no budget.
    public static func contextLine(_ l: LiveState) -> String? {
        guard let c = l.context, let b = c.budget, b > 0, let u = c.used, u > 0 else { return nil }
        let f = NumberFormatter()
        f.numberStyle = .decimal
        f.locale = Locale(identifier: "en_US")
        let n = { (x: Int) in f.string(from: NSNumber(value: x)) ?? String(x) }
        return "Context: \(n(u)) of \(n(b)) tokens (\(min(100, u * 100 / b))%)"
    }

    /// A name a person can tell apart: "Qwen3 8B" from "unsloth/Qwen3-8B-GGUF · Qwen3-8B-Q4_K_M",
    /// "Llama 3.2 3B" from "mlx-community/Llama-3.2-3B-Instruct-4bit", "Qwen-Image 2.1 Turbo" from
    /// "Qwen-Image 2.1 Turbo (Q4_K_M)". The raw name stays available as a tooltip.
    public static func friendlyName(_ raw: String) -> String {
        var s = raw.components(separatedBy: " · ").first ?? raw
        if let r = s.range(of: #"\s*\([^)]*\)\s*$"#, options: .regularExpression) { s.removeSubrange(r) }
        if s.contains("/") { s = (s as NSString).lastPathComponent }
        for ext in [".gguf", ".safetensors"] where s.lowercased().hasSuffix(ext) { s = String(s.dropLast(ext.count)) }
        if s.hasSuffix(":latest") { s = String(s.dropLast(7)) }
        let junk = #"^(gguf|mlx|instruct|chat|it|ud|hf|bf16|f16|fp16|f32|\d+bit|i?q\d(_[a-z0-9]+)*|q\d_\d)$"#
        let spaced = s.contains(" ")
        let pieces = spaced ? s.split(separator: " ").map(String.init)
                            : s.replacingOccurrences(of: ":", with: "-").split(whereSeparator: { $0 == "-" || $0 == "_" }).map(String.init)
        var words: [String] = []
        var i = 0
        while i < pieces.count {
            let p = pieces[i]
            // quant tags come split: Q4 K M, UD Q4 K XL
            if !spaced, p.range(of: #"^(i?q\d|ud)$"#, options: [.regularExpression, .caseInsensitive]) != nil {
                i += 1
                while i < pieces.count, pieces[i].count <= 2, pieces[i].range(of: #"^[a-z0-9]{1,2}$"#,
                                                                              options: [.regularExpression, .caseInsensitive]) != nil,
                      pieces[i].range(of: #"^\d+[bB]$"#, options: .regularExpression) == nil { i += 1 }
                continue
            }
            i += 1
            if p.range(of: junk, options: [.regularExpression, .caseInsensitive]) != nil { continue }
            var w = p
            if w.range(of: #"^[a-z]?\d+(\.\d+)?[bm]$"#, options: .regularExpression) != nil { w = w.uppercased() }
            if let f = w.first, f.isLowercase { w = f.uppercased() + w.dropFirst() }
            if words.last?.lowercased() != w.lowercased() { words.append(w) }
        }
        // a repeated name ("Qwen3 8B Qwen3 8B") once
        let half = words.count / 2
        if words.count >= 2, words.count % 2 == 0, Array(words[..<half]) == Array(words[half...]) { words = Array(words[..<half]) }
        let out = words.joined(separator: " ")
        return out.isEmpty ? raw : out
    }

    /// "Last activity 4 s ago", and whether that is long enough to look stuck (the loop's own stall limit, or 5 min).
    /// "0:41", "12:05", "1:02:10": elapsed time on a running clock.
    public static func clock(_ seconds: Int?) -> String {
        let s = max(0, seconds ?? 0)
        if s >= 3600 { return String(format: "%d:%02d:%02d", s / 3600, (s / 60) % 60, s % 60) }
        return String(format: "%d:%02d", s / 60, s % 60)
    }

    /// What the local model is doing, in one line, and a 0...1 progress when there is a real one (owner 2026-12-14:
    /// "make sure that we show what's happening"). nil when there is nothing to say (the agent is using a tool).
    public static func modelLine(_ a: LiveState.ModelActivity, name fallback: String = "the model")
        -> (text: String, progress: Double?)? {
        let model = friendlyName((a.name ?? "").isEmpty ? fallback : a.name!)
        let t = clock(a.sinceSec)
        let rate: String? = a.tokensPerSec.map { String(format: $0 < 10 ? "%.1f" : "%.0f", $0) + " tokens a second" }
        switch a.phase ?? "" {
        case "checking":
            return ("Checking the model is ready...", nil)
        case "loading":
            if let p = a.pct { return ("Loading \(model) into memory · \(p)% · \(t)", Double(p) / 100) }
            return ("Loading \(model) into memory · \(t)", nil)
        case "testing":
            return ("\(model) is loaded; checking it answers...", nil)
        case "reading":
            if let p = a.promptPct { return ("Reading your request and its files · \(p)% · \(t)", Double(p) / 100) }
            return ("Waiting for the model to read your request · \(t)", nil)
        case "thinking":
            return ("Thinking" + (rate.map { " · " + $0 } ?? "") + " · \(t)", nil)
        case "writing":
            return ("Writing" + (rate.map { " · " + $0 } ?? "") + " · \(t)", nil)
        default:
            return nil
        }
    }

    /// Setup's model row while `organism model start` runs: "Loading Qwen3.5 9B into memory · 43% · 0:41".
    public static func setupLoadLine(_ l: LoadingState.Load, seconds: Int) -> (text: String, progress: Double?) {
        let model = friendlyName((l.model ?? "").isEmpty ? "the model" : l.model!)
        switch l.phase ?? "" {
        case "ready": return ("\(model) loaded · \(clock(seconds))", nil)
        case "loading":
            if let p = l.pct { return ("Loading \(model) into memory · \(p)% · \(clock(seconds))", Double(p) / 100) }
            return ("Loading \(model) into memory · \(clock(seconds))", nil)
        default: return ("Starting \(model) · \(clock(seconds))", nil)
        }
    }

    public static func activity(_ l: LiveState, name: String = defaultName) -> (text: String, stalled: Bool) {
        if l.preparing == true { return ("Getting the model ready before the task starts", false) }
        guard let s = l.lastActivitySec else { return ("Starting up...", false) }
        let limit = l.stallAfterSec ?? 300
        let ago = s < 60 ? "\(s) s ago" : duration(seconds: Double(s)) + " ago"
        if s >= max(120, limit / 2) {
            return ("No activity for \(duration(seconds: Double(s))). \(name) may be stuck; it stops a stuck task by itself "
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

    /// Waiting because Turtle's own model engine isn't answering (not another app's server): the panel offers Restart
    /// the Model, Choose Another Model, Try Now and Show Details (`organism model why`).
    public static func ownEngineDown(_ w: AppState.WaitingOn?) -> Bool {
        guard let w = w, w.kind == "model_down" else { return false }
        return w.engineState != nil || w.server == nil || w.server == "engine"
    }

    /// "the port is used by another program" -> "The port is used by another program." (first letter up, one stop)
    public static func sentence(_ s: String) -> String {
        var t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        if let f = t.first, f.isLowercase { t = f.uppercased() + t.dropFirst() }
        if let l = t.last, !".!?".contains(l) { t += "." }
        return t
    }

    /// Whether choosing a model is the way out.
    public static func needsModel(_ w: AppState.WaitingOn?) -> Bool {
        ["model_down", "not_installed", "model"].contains(w?.kind ?? "") || w?.waitingOn == "model"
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
        case "waiting_for_yes": return "Asked for your yes"     // that session ended on a card (0.2.4-test.2)
        case "no_change": return "Nothing was changed"
        case "continues_after_yes": return "Goes on after your yes"
        default: return outcome.map { $0.replacingOccurrences(of: "_", with: " ").capitalized } ?? "Finished"
        }
    }

    public static func isGood(_ outcome: String?) -> Bool { outcome == "ok" }

    /// "1.2 of 5.3 GB · About 4 minutes left" (the time part only once it can be estimated).
    public static func downloadText(_ p: DownloadProgress) -> String {
        let gb = { (b: Int64) in String(format: "%.1f", Double(b) / 1_073_741_824) }
        var s = p.total.map { "\(gb(p.progress)) of \(gb($0)) GB" } ?? "\(gb(p.progress)) GB"
        if let left = p.secondsLeft.map(timeLeft) { s += " · " + left }
        return s
    }

    public static func timeLeft(_ seconds: Double) -> String {
        if seconds < 60 { return "Less than a minute left" }
        let min = Int((seconds / 60).rounded(.up))
        if min < 60 { return min == 1 ? "About a minute left" : "About \(min) minutes left" }
        let h = min / 60, m = min % 60
        let hours = h == 1 ? "1 hour" : "\(h) hours"
        return m == 0 ? "About \(hours) left" : "About \(hours) \(m) min left"
    }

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
    /// From `open_kind` (0.1.2): app -> "Open app", file -> "Open <name>", folder -> "Open folder". A dot-file's name
    /// (".DS_Store") is never shown: "Open file". An older toolkit (no open_kind) keeps its old rule.
    public static func openLabel(_ r: AppState.TurnResult) -> String {
        guard let o = r.open, !o.isEmpty else { return "Open" }
        let kind = r.openKind ?? (isAppURL(o) ? "app" : nil)
        let name = (o as NSString).lastPathComponent
        let fileLabel = name.isEmpty || name.hasPrefix(".") ? "Open file" : "Open \(name)"
        switch kind {
        case "app": return "Open app"
        case "folder": return "Open folder"
        case "file": return fileLabel
        default: return r.changed?.isEmpty == false ? fileLabel : "Open folder"
        }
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
        case .waiting: return "Waiting"
        case .needsYou: return "Needs you"
        case .problem: return "Problem"
        }
    }

    /// A failure during setup, in plain words; the raw message goes behind "Show Details".
    public static func setupProblem(_ raw: String, folder: String = "~/Turtle") -> String {
        let l = raw.lowercased()
        if l.contains("permission denied") || l.contains("operation not permitted") || l.contains("read-only") {
            return "macOS didn't let Turtle write to its folder (\(folder)). Check that your home folder isn't locked, "
                + "then click Try Again."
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
