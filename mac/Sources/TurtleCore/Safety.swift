import Foundation

// 0.2 M4: Turtle's safety checks (core/turtle/immune.py app_state() is the contract). The toolkit runs the checks
// (every 5 minutes in the background service, and around every task) and keeps one list of alerts in plain words,
// each with one suggested action. The app shows them, runs the action the person picks, and is the other process that
// says when the checks stopped running. Everything that can be decided without SwiftUI lives here and is tested on
// Linux: decoding, which buttons an alert gets, the command arguments, the badge, the stopped-checks line and notice.

/// `app-state`'s "safety" object (null when the checks cannot be read). Every field decodes leniently: one odd alert
/// or change is left out, never the whole app state.
public struct Safety: Decodable, Equatable {
    public var v: Int?
    public var checks: Checks?
    public var alerts: [Alert]
    public var changes: [Change]
    public var unaskedDay: UnaskedDay?
    /// All open alerts (the toolkit sends the 50 most severe, then newest).
    public var openTotal: Int?

    public struct Checks: Decodable, Equatable {
        public var lastAt: String?
        public var late: Bool?
        public var tookS: Double?
        public var periodS: Int?
        enum CodingKeys: String, CodingKey { case late; case lastAt = "last_at", tookS = "took_s", periodS = "period_s" }
        public init(lastAt: String? = nil, late: Bool? = false, tookS: Double? = nil, periodS: Int? = 300) {
            self.lastAt = lastAt; self.late = late; self.tookS = tookS; self.periodS = periodS
        }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            lastAt = try? c.decodeIfPresent(String.self, forKey: .lastAt)
            late = try? c.decodeIfPresent(Bool.self, forKey: .late)
            tookS = try? c.decodeIfPresent(Double.self, forKey: .tookS)
            periodS = try? c.decodeIfPresent(Int.self, forKey: .periodS)
        }
    }

    /// What the alert suggests: put_back | pause_member | pause_link | stop_browser | none (anything else: none).
    public struct Action: Decodable, Equatable {
        public var kind: String?
        public var member: String?
        public var link: String?
        public init(kind: String?, member: String? = nil, link: String? = nil) {
            self.kind = kind; self.member = member; self.link = link
        }
        enum CodingKeys: String, CodingKey { case kind, member, link }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            kind = try? c.decodeIfPresent(String.self, forKey: .kind)
            member = try? c.decodeIfPresent(String.self, forKey: .member)
            link = try? c.decodeIfPresent(String.self, forKey: .link)
        }
    }

    public struct Alert: Decodable, Equatable, Identifiable {
        public var id: String
        public var at: String?
        /// dna | kit | unasked | network | browser | received | grant (a newer toolkit may add more)
        public var sensor: String?
        /// info | elevated | critical
        public var severity: String?
        /// plain words from the toolkit: shown as is
        public var text: String?
        public var action: Action?
        public var canPutBack: Bool?
        enum CodingKeys: String, CodingKey { case id, at, sensor, severity, text, action; case canPutBack = "can_put_back" }
        public init(id: String, at: String? = nil, sensor: String?, severity: String? = "elevated", text: String?,
                    action: Action? = nil, canPutBack: Bool? = false) {
            self.id = id; self.at = at; self.sensor = sensor; self.severity = severity; self.text = text
            self.action = action; self.canPutBack = canPutBack
        }
        /// An alert without an id cannot be acted on: it is left out (Lossy).
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            id = try c.decode(String.self, forKey: .id)
            at = try? c.decodeIfPresent(String.self, forKey: .at)
            sensor = try? c.decodeIfPresent(String.self, forKey: .sensor)
            severity = try? c.decodeIfPresent(String.self, forKey: .severity)
            text = try? c.decodeIfPresent(String.self, forKey: .text)
            action = try? c.decodeIfPresent(Action.self, forKey: .action)
            canPutBack = try? c.decodeIfPresent(Bool.self, forKey: .canPutBack)
        }
    }

    /// A recent change to the files that make the turtle itself.
    public struct Change: Decodable, Equatable {
        public var at: String?
        /// a member id | "not a task" | "you"
        public var by: String?
        public var path: String?
        /// added | changed | removed | put back
        public var how: String?
        public var where_: String?
        enum CodingKeys: String, CodingKey { case at, by, path, how; case where_ = "where" }
        public init(at: String?, by: String?, path: String?, how: String?, where_: String? = nil) {
            self.at = at; self.by = by; self.path = path; self.how = how; self.where_ = where_
        }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            at = try? c.decodeIfPresent(String.self, forKey: .at)
            by = try? c.decodeIfPresent(String.self, forKey: .by)
            path = try? c.decodeIfPresent(String.self, forKey: .path)
            how = try? c.decodeIfPresent(String.self, forKey: .how)
            where_ = try? c.decodeIfPresent(String.self, forKey: .where_)
        }
    }

    /// Work nobody asked for in the last day: total, per helper, and the count that raises an alert.
    public struct UnaskedDay: Decodable, Equatable {
        public var total: Int?
        public var byMember: [String: Int]?
        public var alertAt: Int?
        enum CodingKeys: String, CodingKey { case total; case byMember = "by_member", alertAt = "alert_at" }
        public init(total: Int?, byMember: [String: Int]? = nil, alertAt: Int? = 12) {
            self.total = total; self.byMember = byMember; self.alertAt = alertAt
        }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            total = try? c.decodeIfPresent(Int.self, forKey: .total)
            byMember = try? c.decodeIfPresent([String: Int].self, forKey: .byMember)
            alertAt = try? c.decodeIfPresent(Int.self, forKey: .alertAt)
        }
    }

    enum CodingKeys: String, CodingKey { case v, checks, alerts, changes; case unaskedDay = "unasked_day", openTotal = "open_total" }

    public init(checks: Checks? = Checks(), alerts: [Alert] = [], changes: [Change] = [], unaskedDay: UnaskedDay? = nil) {
        self.v = 1; self.checks = checks; self.alerts = alerts; self.changes = changes; self.unaskedDay = unaskedDay
    }

    /// A "safety" that is not an object decodes as one with no checks (shown as "cannot be read" after the grace).
    public init(from d: Decoder) throws {
        guard let c = try? d.container(keyedBy: CodingKeys.self) else {
            v = nil; checks = nil; alerts = []; changes = []; unaskedDay = nil; openTotal = nil
            return
        }
        v = try? c.decodeIfPresent(Int.self, forKey: .v)
        checks = try? c.decodeIfPresent(Checks.self, forKey: .checks)
        let a = (try? c.decodeIfPresent([Lossy<Alert>].self, forKey: .alerts)) ?? nil
        alerts = (a ?? []).compactMap { $0.value }
        let ch = (try? c.decodeIfPresent([Lossy<Change>].self, forKey: .changes)) ?? nil
        changes = (ch ?? []).compactMap { $0.value }
        unaskedDay = try? c.decodeIfPresent(UnaskedDay.self, forKey: .unaskedDay)
        openTotal = try? c.decodeIfPresent(Int.self, forKey: .openTotal)
    }

    public var hasCritical: Bool { alerts.contains { $0.severity == "critical" } }
    /// Open alerts in all (at least the ones sent).
    public var totalOpen: Int { max(openTotal ?? 0, alerts.count) }
    /// "Dismiss all" only when every open alert is on the screen: the person never dismisses what they did not see.
    public var allShown: Bool { totalOpen <= alerts.count }
}

/// What the person can press on an alert card, in the order shown.
public enum SafetyButton: Equatable, Hashable {
    case putBack
    case pauseMember(String)
    case pauseLink(String)
    case stopBrowser
    case thatWasMe
    case dismiss
}

/// How the checks are doing, as the app sees them.
public enum SafetyHealth: Equatable {
    /// the checks ran on time (or have not had to run yet)
    case fine
    /// no safety object yet, in the first minutes after the app started (the service may not have run): say nothing
    case notYet
    /// no safety object after the grace: "Safety checks cannot be read."
    case unreadable
    /// the checks' heartbeat is older than two periods: "Turtle's safety checks stopped running."
    case late
}

public enum SafetyWords {
    public static let stopped = "Turtle's safety checks stopped running."
    public static let unreadable = "Safety checks cannot be read."
    public static let help = "They run every 5 minutes in Turtle's background service. If this stays, quit Turtle and "
        + "open it again."
    public static let runNow = "Run them now"
    public static let notifyTitle = "Turtle's safety checks stopped running"
    public static let changesTitle = "Recent changes to who Turtle is"
    public static let changesHelp = "The files that make your turtle who it is: its instructions, its helpers and its rules."
}

public enum SafetyRules {
    /// The checks run every 5 minutes; for this long after the app started a missing "safety" is not shown.
    public static let grace: TimeInterval = 15 * 60
    /// A stopped-checks notice is posted at most this often (the checks may stop and start again).
    public static let notifyEvery: TimeInterval = 3600
    public static let knownSensors: Set<String> = ["dna", "kit", "unasked", "network", "browser", "received", "grant"]
    /// "That was me" (the change or the work was expected) is offered only for these.
    public static let expectedSensors: Set<String> = ["dna", "kit", "unasked"]

    // MARK: what to show

    /// stateRead: whether app-state itself was read (nil state: the app's other lines already say Turtle is not
    /// answering, so nothing is said here).
    public static func health(_ s: Safety?, stateRead: Bool, appStarted: Date, now: Date = Date()) -> SafetyHealth {
        guard stateRead else { return .fine }
        guard let s = s, let c = s.checks else {
            return now.timeIntervalSince(appStarted) < grace ? .notYet : .unreadable
        }
        return c.late == true ? .late : .fine
    }

    /// The Safety place's one-line status.
    public static func statusLine(_ s: Safety?, health: SafetyHealth, now: Date = Date()) -> String {
        switch health {
        case .late: return SafetyWords.stopped
        case .unreadable: return SafetyWords.unreadable
        case .notYet: return "Safety checks have not run yet."
        case .fine:
            guard let at = s?.checks?.lastAt, Presenter.date(at) != nil else { return "Safety checks have not run yet." }
            return "Safety checks ran " + Presenter.ago(at, now: now) + "."
        }
    }

    /// The buttons of one alert card: its action (when the toolkit gave what it needs), "That was me" for changes and
    /// work that may have been the person's, and "Dismiss" always. An unknown kind of alert gets "Dismiss" only.
    public static func buttons(_ a: Safety.Alert) -> [SafetyButton] {
        let sensor = a.sensor ?? ""
        guard knownSensors.contains(sensor) else { return [.dismiss] }
        var out: [SafetyButton] = []
        switch a.action?.kind ?? "none" {
        case "put_back":
            if a.canPutBack == true { out.append(.putBack) }
        case "pause_member":
            if let m = argument(a.action?.member) { out.append(.pauseMember(m)) }
        case "pause_link":
            if let l = argument(a.action?.link) { out.append(.pauseLink(l)) }
        case "stop_browser":
            out.append(.stopBrowser)
        default:
            break
        }
        if expectedSensors.contains(sensor) { out.append(.thatWasMe) }
        out.append(.dismiss)
        return out
    }

    /// A button's words. turtle: what the person calls their turtle (the root helper is the turtle itself).
    public static func label(_ b: SafetyButton, turtle: String = Presenter.defaultName) -> String {
        switch b {
        case .putBack: return "Put back the earlier version"
        case .pauseMember(let m): return "Pause " + memberWords(m, turtle: turtle)
        case .pauseLink: return "Pause this connection"
        case .stopBrowser: return "Stop using your browser"
        case .thatWasMe: return "That was me"
        case .dismiss: return "Dismiss"
        }
    }

    /// A helper's name as shown: the root helper is the turtle itself.
    public static func memberWords(_ id: String, turtle: String = Presenter.defaultName) -> String {
        id == "root" ? turtle : id
    }

    /// Who made a change: "a task by <helper>", "not a task", "you" (nil when the toolkit did not say).
    public static func byWords(_ by: String?, turtle: String = Presenter.defaultName) -> String? {
        guard let b = by?.trimmingCharacters(in: .whitespaces), !b.isEmpty else { return nil }
        switch b {
        case "not a task": return "not a task"
        case "you": return "you"
        default: return "a task by " + memberWords(b, turtle: turtle)
        }
    }

    /// One change as one line: "CLAUDE.md · changed · a task by coder · 3 min ago".
    public static func changeLine(_ c: Safety.Change, turtle: String = Presenter.defaultName, now: Date = Date()) -> String {
        let ago = Presenter.ago(c.at, now: now)
        return ([c.path, c.how, byWords(c.by, turtle: turtle), ago.isEmpty ? nil : ago] as [String?])
            .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// "Work nobody asked for today: N" and per helper, most first (nil when there was none).
    public static func unasked(_ s: Safety?, turtle: String = Presenter.defaultName)
        -> (line: String, helpers: [String])? {
        guard let u = s?.unaskedDay, let n = u.total, n > 0 else { return nil }
        let rows = (u.byMember ?? [:]).filter { $0.value > 0 }
            .sorted { $0.value != $1.value ? $0.value > $1.value : $0.key < $1.key }
            .map { memberWords($0.key, turtle: turtle) + ": \($0.value)" }
        return ("Work nobody asked for today: \(n)", rows)
    }

    public enum Tone: Equatable { case critical, elevated, info }

    public static func tone(_ severity: String?) -> Tone {
        switch severity ?? "" {
        case "critical": return .critical
        case "info": return .info
        default: return .elevated
        }
    }

    /// The shield's badge: how many alerts are open and whether one is critical (nil when there are none).
    public static func badge(_ s: Safety?) -> (count: Int, critical: Bool)? {
        guard let s = s, !s.alerts.isEmpty else { return nil }
        return (s.totalOpen, s.hasCritical)
    }

    /// The menu-bar panel's one line (nil: nothing to say, the line is not shown).
    public static func panelLine(_ s: Safety?, health: SafetyHealth) -> String? {
        let n = s?.totalOpen ?? 0
        let alerts = n == 1 ? "1 safety alert" : "\(n) safety alerts"
        switch health {
        case .late: return n > 0 ? "Safety checks stopped · " + alerts : "Safety checks stopped"
        case .unreadable: return "Safety checks cannot be read"
        case .fine, .notYet: return n > 0 ? alerts : nil
        }
    }

    /// Put back's question (title, then message); files: how many files it would put back when known.
    public static func putBackTitle(files: Int? = nil) -> String {
        let what: String
        if let n = files, n > 0 { what = n == 1 ? "1 file" : "\(n) files" } else { what = "the changed files" }
        return "Put back the earlier version of \(what)?"
    }

    public static let putBackMessage = "What changed is replaced; the change is kept so you can see it in Recent changes."

    public static func putBackQuestion(files: Int? = nil) -> String {
        putBackTitle(files: files) + " " + putBackMessage
    }

    /// What put back did, in one short line.
    public static func putBackDone(_ paths: [String], changedAgain: [String] = [], notKept: [String] = []) -> String {
        func list(_ p: [String]) -> String {
            p.prefix(3).joined(separator: ", ") + (p.count > 3 ? " and \(p.count - 3) more" : "")
        }
        var out = paths.isEmpty ? "" : "Put back: " + list(paths) + "."
        if !changedAgain.isEmpty {
            out += (out.isEmpty ? "" : " ") + "Left as they are (changed again since): " + list(changedAgain) + "."
        }
        if !notKept.isEmpty {
            out += (out.isEmpty ? "" : " ") + "No earlier version was kept of: " + list(notKept) + "."
        }
        return out.isEmpty ? "Nothing was put back: no earlier version was kept." : out
    }

    // MARK: commands (each one an existing toolkit command; `organism` is added by Toolkit.run)

    /// An id, helper or connection as one argument: never empty, never read as an option.
    static func argument(_ raw: String?) -> String? {
        guard let s = raw?.trimmingCharacters(in: .whitespacesAndNewlines), !s.isEmpty, !s.hasPrefix("-"),
              !s.contains("\n") else { return nil }
        return s
    }

    public static func ackArgs(_ id: String, expected: Bool) -> [String]? {
        guard let i = argument(id), i != "all" else { return nil }
        return ["turtle", "immune", "ack", i, "--as", expected ? "expected" : "handled", "--json"]
    }

    public static let ackAllArgs = ["turtle", "immune", "ack", "all", "--as", "handled", "--json"]

    /// Dismiss exactly the alerts on the screen (one argument, ids joined by commas): one that arrived after the
    /// person looked stays open. nil when there is nothing valid to send.
    public static func ackShownArgs(_ ids: [String]) -> [String]? {
        let ok = ids.compactMap { argument($0) }.filter { $0 != "all" && !$0.contains(",") }
        guard !ok.isEmpty, ok.count == ids.count else { return nil }
        return ["turtle", "immune", "ack", ok.joined(separator: ","), "--as", "handled", "--json"]
    }

    public static func putBackArgs(_ id: String) -> [String]? {
        guard let i = argument(id) else { return nil }
        return ["turtle", "immune", "put-back", i, "--json"]
    }

    public static let checkArgs = ["turtle", "immune", "check", "--json"]

    public static func pauseMemberArgs(_ member: String) -> [String]? {
        argument(member).map { ["turtle", "hold", $0] }
    }

    /// Undo of pause_member.
    public static func releaseMemberArgs(_ member: String) -> [String]? {
        argument(member).map { ["turtle", "release", $0] }
    }

    public static func pauseLinkArgs(_ link: String) -> [String]? {
        argument(link).map { Toolkit.receivedArguments(ReceivedLinkAct.pause.rawValue, [$0]) }
    }

    public static var stopBrowserArgs: [String] { OwnBrowser.stopArgs }
}

/// `immune ack|put-back|check --json` replies.
public struct SafetyReply: Decodable, Equatable {
    public var acked: [String]?
    public var putBack: [String]?
    public var changedAgain: [String]?
    public var notKept: [String]?
    public var ok: Bool?
    public var tookS: Double?
    enum CodingKeys: String, CodingKey {
        case acked, ok; case putBack = "put_back", tookS = "took_s", changedAgain = "changed_again", notKept = "not_kept"
    }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        acked = try? c.decodeIfPresent([String].self, forKey: .acked)
        putBack = try? c.decodeIfPresent([String].self, forKey: .putBack)
        changedAgain = try? c.decodeIfPresent([String].self, forKey: .changedAgain)
        notKept = try? c.decodeIfPresent([String].self, forKey: .notKept)
        ok = try? c.decodeIfPresent(Bool.self, forKey: .ok)
        tookS = try? c.decodeIfPresent(Double.self, forKey: .tookS)
    }
}

/// One notice when the checks stop (fine -> late), remembered in memory only: the first read only records, and a
/// notice is posted at most once an hour.
public struct SafetyLateWatch: Equatable {
    public private(set) var wasLate: Bool?
    public private(set) var postedAt: Date?
    public init() {}

    /// health nil (app-state was not read), notYet and unreadable change nothing: only a read that says fine or late
    /// counts. Returns whether to post the notice now.
    public mutating func update(_ health: SafetyHealth?, now: Date = Date()) -> Bool {
        guard let h = health, h == .fine || h == .late else { return false }
        let late = h == .late
        defer { wasLate = late }
        guard late, wasLate == false else { return false }
        if let p = postedAt, now.timeIntervalSince(p) < SafetyRules.notifyEvery { return false }
        postedAt = now
        return true
    }
}
