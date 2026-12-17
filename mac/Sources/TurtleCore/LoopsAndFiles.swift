import Foundation

/// One loop: a task Turtle does again on a schedule (`organism turtle loops --json` rows). DESIGN_P2_6 frozen contract.
public struct TurtleLoop: Decodable, Equatable, Identifiable {
    public var id: String
    public var name: String?
    public var task: String?
    public var schedule: String?          // the toolkit's own words: "Every 30 minutes"
    public var everyMin: Int?
    public var daily: String?             // "HH:MM"
    public var days: String?              // all | weekdays
    public var on: Bool?
    public var notify: Bool?
    public var nextRunAt: String?
    public var nextInMin: Int?
    public var lastRunAt: String?
    public var lastResult: String?        // queued | working | done | failed | stopped | skipped_busy
    public var lastResultAt: String?
    public var lastSkippedAt: String?     // the last time a due run was skipped (the previous run still going)
    // why the last run did not finish (CONTRACT ADDENDUM): its reason, the last log lines, and the folder it wanted
    public var lastReason: String?
    public var lastReasonKind: String?    // folder_not_granted | nil
    public var lastNeedsFolder: String?   // also set when the run finished but was refused a folder
    public var lastDetails: [String]?
    public var lastTurnId: String?
    /// `loops run-now` reply only: nothing new was queued (its previous run still waits or runs)
    public var skipped: Bool?
    enum CodingKeys: String, CodingKey {
        case id, name, task, schedule, daily, days, on, notify, skipped
        case everyMin = "every_min", nextRunAt = "next_run_at", nextInMin = "next_in_min", lastRunAt = "last_run_at",
             lastResult = "last_result", lastResultAt = "last_result_at", lastSkippedAt = "last_skipped_at",
             lastReason = "last_reason", lastReasonKind = "last_reason_kind", lastNeedsFolder = "last_needs_folder",
             lastDetails = "last_details", lastTurnId = "last_turn_id"
    }
    public init(id: String, name: String?, task: String?, schedule: String? = nil, everyMin: Int? = nil,
                daily: String? = nil, days: String? = nil, on: Bool? = true, notify: Bool? = true,
                nextRunAt: String? = nil, nextInMin: Int? = nil, lastRunAt: String? = nil, lastResult: String? = nil,
                lastResultAt: String? = nil) {
        self.id = id; self.name = name; self.task = task; self.schedule = schedule; self.everyMin = everyMin
        self.daily = daily; self.days = days; self.on = on; self.notify = notify; self.nextRunAt = nextRunAt
        self.nextInMin = nextInMin; self.lastRunAt = lastRunAt; self.lastResult = lastResult
        self.lastResultAt = lastResultAt
    }

    public var isOn: Bool { on != false }
    /// The last run did not finish (show why, under the row).
    public var lastFailed: Bool { lastResult == "failed" }
    /// The folder the last run wanted and was refused (finished or not): "Allow <folder>".
    public var lastWantedFolder: String? { Presenter.wantedFolder(lastNeedsFolder) }
    /// The row's title: its name, else the start of its task.
    public var title: String {
        if let n = name?.trimmingCharacters(in: .whitespacesAndNewlines), !n.isEmpty { return n }
        let t = (task ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty ? "Loop" : String(t.prefix(60))
    }
    /// The schedule in plain words (the toolkit's, else said from the fields).
    public var scheduleWords: String {
        if let s = schedule, !s.isEmpty { return s }
        return LoopSchedule(self)?.words ?? "No schedule"
    }
}

/// `loops --json`.
public struct LoopList: Decodable, Equatable {
    public var loops: [TurtleLoop]
    enum CodingKeys: String, CodingKey { case loops }
    public init(loops: [TurtleLoop]) { self.loops = loops }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        loops = try c.decodeIfPresent([TurtleLoop].self, forKey: .loops) ?? []
    }
}

/// `loops add|edit|run-now` print `{"loop": {...}}`; `loops remove` prints `{"removed": "<id>"}`.
public struct LoopReply: Decodable, Equatable {
    public var loop: TurtleLoop?
    public var removed: String?
}

/// A schedule as the New Loop form offers it, and the `--every` words the toolkit takes.
public enum LoopSchedule: Equatable {
    case minutes(Int)                 // every N minutes (60 = every hour)
    case daily(String)                // every day at HH:MM
    case weekdays(String)             // Monday to Friday at HH:MM

    /// What the form's menu offers, in this order.
    public enum Choice: String, CaseIterable, Identifiable {
        case every15, every30, hourly, daily, weekdays
        public var id: String { rawValue }
        public var title: String {
            switch self {
            case .every15: return "Every 15 minutes"
            case .every30: return "Every 30 minutes"
            case .hourly: return "Every hour"
            case .daily: return "Every day at..."
            case .weekdays: return "Weekdays at..."
            }
        }
        public var needsTime: Bool { self == .daily || self == .weekdays }
        public func schedule(time: String = "09:00") -> LoopSchedule {
            switch self {
            case .every15: return .minutes(15)
            case .every30: return .minutes(30)
            case .hourly: return .minutes(60)
            case .daily: return .daily(time)
            case .weekdays: return .weekdays(time)
            }
        }
    }

    /// The schedule a loop has now (nil when it has none the app can say).
    public init?(_ l: TurtleLoop) {
        if let t = l.daily, Presenter.parseClock(t) != nil {
            self = l.days == "weekdays" ? .weekdays(t) : .daily(t)
        } else if let m = l.everyMin, m > 0 {
            self = .minutes(m)
        } else {
            return nil
        }
    }

    /// `--every` as the toolkit takes it: 30m, 2h, hourly, daily@08:00, weekdays@08:00.
    public var every: String {
        switch self {
        case .minutes(let m):
            if m == 60 { return "hourly" }
            return m % 60 == 0 ? "\(m / 60)h" : "\(m)m"
        case .daily(let t): return "daily@" + t
        case .weekdays(let t): return "weekdays@" + t
        }
    }

    /// "Every 30 minutes", "Every hour", "Every 2 hours", "Every day at 08:00", "Weekdays at 08:00".
    public var words: String {
        switch self {
        case .minutes(let m):
            if m == 60 { return "Every hour" }
            if m % 60 == 0 { return "Every \(m / 60) hours" }
            return m == 1 ? "Every minute" : "Every \(m) minutes"
        case .daily(let t): return "Every day at " + t
        case .weekdays(let t): return "Weekdays at " + t
        }
    }

    /// The menu choice this schedule is (nil: one the form does not offer, e.g. every 45 minutes; kept as it is).
    public var choice: Choice? {
        switch self {
        case .minutes(15): return .every15
        case .minutes(30): return .every30
        case .minutes(60): return .hourly
        case .minutes: return nil
        case .daily: return .daily
        case .weekdays: return .weekdays
        }
    }

    public var time: String? {
        switch self {
        case .daily(let t), .weekdays(let t): return t
        case .minutes: return nil
        }
    }
}

/// `organism turtle artifacts --json`: what Turtle created or edited, newest first, grouped by task.
public struct ArtifactList: Decodable, Equatable {
    public var groups: [Group]

    public struct Group: Decodable, Equatable, Identifiable {
        public var title: String?
        public var turnId: String?
        public var request: String?
        public var t: String?
        public var files: [File]
        public var id: String { (turnId ?? "") + "|" + (request ?? "") + "|" + (t ?? "") + "|" + (title ?? "") }
        enum CodingKeys: String, CodingKey { case title, request, t, files; case turnId = "turn_id" }
        public init(title: String?, turnId: String? = nil, request: String? = nil, t: String? = nil, files: [File]) {
            self.title = title; self.turnId = turnId; self.request = request; self.t = t; self.files = files
        }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            title = try c.decodeIfPresent(String.self, forKey: .title)
            turnId = try c.decodeIfPresent(String.self, forKey: .turnId)
            request = try c.decodeIfPresent(String.self, forKey: .request)
            t = try c.decodeIfPresent(String.self, forKey: .t)
            files = try c.decodeIfPresent([File].self, forKey: .files) ?? []
        }
    }

    public struct File: Decodable, Equatable, Identifiable {
        public var path: String
        public var name: String?
        public var action: String?        // created | edited
        public var kind: String?          // text | image | pdf | other
        public var bytes: Int64?
        public var exists: Bool?
        public var t: String?
        public var id: String { path + "|" + (t ?? "") }
        public init(path: String, name: String? = nil, action: String? = "created", kind: String? = "text",
                    bytes: Int64? = nil, exists: Bool? = true, t: String? = nil) {
            self.path = path; self.name = name; self.action = action; self.kind = kind; self.bytes = bytes
            self.exists = exists; self.t = t
        }
        public var displayName: String { name.flatMap { $0.isEmpty ? nil : $0 } ?? (path as NSString).lastPathComponent }
        /// exists null = not looked at (a file in Documents, Desktop, Downloads, iCloud Drive or another disk: looking
        /// would make macOS ask): treated as there, buttons shown, never "No longer there".
        public var isThere: Bool { exists != false }
        /// The listing looked and the file is there (only then is a thumbnail read).
        public var seenThere: Bool { exists == true }
    }

    enum CodingKeys: String, CodingKey { case groups }
    public init(groups: [Group]) { self.groups = groups }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        groups = try c.decodeIfPresent([Group].self, forKey: .groups) ?? []
    }

    /// Newest task first (the toolkit already sends them so; kept stable for equal times).
    public var newestFirst: [Group] {
        groups.enumerated().sorted { a, b in
            let ta = Presenter.date(a.element.t), tb = Presenter.date(b.element.t)
            if let x = ta, let y = tb, x != y { return x > y }
            return a.offset < b.offset
        }.map { $0.element }
    }

    public var fileCount: Int { groups.reduce(0) { $0 + $1.files.count } }

    /// The first n files (groups kept in order, a group cut where the page ends) and whether there are more.
    /// The Files tab asks for n + 1 and shows n (owner 2026-12-17: 20 at a time, more on scroll).
    public static func page(_ groups: [Group], _ n: Int) -> (groups: [Group], more: Bool) {
        var left = max(0, n), out: [Group] = [], more = false
        for g in groups where !g.files.isEmpty {
            if left == 0 { more = true; break }
            var h = g
            if g.files.count > left { h.files = Array(g.files.prefix(left)); more = true }
            left -= h.files.count
            out.append(h)
        }
        return (out, more)
    }
}

extension Presenter {
    /// "08:05" from an hour and minute (the toolkit's form: daily@08:00).
    public static func clock(hour: Int, minute: Int) -> String { String(format: "%02d:%02d", hour, minute) }

    /// Whether times show as 12-hour for this calendar's locale (on a Mac it follows Language & Region and the
    /// 24-hour time switch in Date & Time).
    public static func twelveHour(_ calendar: Calendar = .current) -> Bool {
        (DateFormatter.dateFormat(fromTemplate: "j", options: 0, locale: calendar.locale ?? .current) ?? "")
            .contains("a")
    }

    /// A time as this Mac shows times: "8:05 AM" (12-hour) or "08:05".
    public static func shownClock(hour: Int, minute: Int, calendar: Calendar = .current) -> String {
        guard twelveHour(calendar) else { return clock(hour: hour, minute: minute) }
        let h = hour % 12 == 0 ? 12 : hour % 12
        return "\(h):" + String(format: "%02d", minute) + (hour < 12 ? " AM" : " PM")
    }

    /// Schedule words with their times as this Mac shows times ("Every day at 18:30" -> "Every day at 6:30 PM").
    public static func shownSchedule(_ words: String, calendar: Calendar = .current) -> String {
        guard twelveHour(calendar),
              let rx = try? NSRegularExpression(pattern: "\\b([01]?[0-9]|2[0-3]):([0-5][0-9])\\b") else { return words }
        var out = words
        for m in rx.matches(in: words, range: NSRange(words.startIndex..., in: words)).reversed() {
            guard let r = Range(m.range, in: words), let (h, mi) = parseClock(String(words[r])),
                  let ro = Range(m.range, in: out) else { continue }
            out.replaceSubrange(ro, with: shownClock(hour: h, minute: mi, calendar: calendar))
        }
        return out
    }

    /// (8, 5) from "08:05"; nil when it is not a time of day.
    public static func parseClock(_ s: String) -> (hour: Int, minute: Int)? {
        let p = s.split(separator: ":")
        guard p.count == 2, p[0].count <= 2, p[1].count == 2, let h = Int(p[0]), let m = Int(p[1]),
              (0...23).contains(h), (0...59).contains(m) else { return nil }
        return (h, m)
    }

    /// "Next run in 12 min", "Next run in 2 h 5 min", "Next run Monday at 08:00", "Off", "Running now".
    public static func loopNext(_ l: TurtleLoop, now: Date = Date(), calendar: Calendar = .current) -> String {
        guard l.isOn else { return "Off" }
        if l.lastResult == "working" { return "Running now" }
        var minutes = l.nextInMin
        let at = date(l.nextRunAt)
        if minutes == nil, let d = at { minutes = Int((d.timeIntervalSince(now) / 60).rounded(.up)) }
        guard let m = minutes else { return "Not scheduled yet" }
        if m <= 0 { return "Next run any moment" }
        if m < 60 { return "Next run in \(m) min" }
        if m < 12 * 60 {
            let h = m / 60, r = m % 60
            return r == 0 ? "Next run in \(h) h" : "Next run in \(h) h \(r) min"
        }
        let d = at ?? now.addingTimeInterval(Double(m) * 60)
        return "Next run " + dayAndTime(d, now: now, calendar: calendar)
    }

    /// "Last: done 10:42", "Last: did not finish yesterday", "Waiting to start", "Not run yet".
    public static func loopLast(_ l: TurtleLoop, now: Date = Date(), calendar: Calendar = .current) -> String {
        guard let r = l.lastResult else { return "Not run yet" }
        switch r {
        case "queued": return "Waiting to start"
        case "working": return "Working on it now"
        default: break
        }
        let word: String
        switch r {
        case "done": word = "done"
        case "failed": word = "did not finish"
        case "stopped": word = "stopped"
        case "skipped_busy": word = "skipped, the last run was still going"
        default: word = r.replacingOccurrences(of: "_", with: " ")
        }
        guard let d = date(l.lastResultAt ?? l.lastRunAt) else { return "Last: " + word }
        return "Last: " + word + " " + shortWhen(d, now: now, calendar: calendar)
    }

    /// Whether the last run needs a look (an orange mark on the row).
    public static func loopLastBad(_ l: TurtleLoop) -> Bool { l.lastResult == "failed" }

    /// "10:42" today, "yesterday 10:42", "Mon 10:42" this week, "12 Dec" before.
    public static func shortWhen(_ d: Date, now: Date = Date(), calendar: Calendar = .current) -> String {
        let hm = calendar.dateComponents([.hour, .minute], from: d)
        let time = shownClock(hour: hm.hour ?? 0, minute: hm.minute ?? 0, calendar: calendar)
        if calendar.isDate(d, inSameDayAs: now) { return time }
        if let y = calendar.date(byAdding: .day, value: -1, to: now), calendar.isDate(d, inSameDayAs: y) {
            return "yesterday " + time
        }
        let f = DateFormatter()
        f.calendar = calendar
        f.timeZone = calendar.timeZone
        f.locale = Locale(identifier: "en_US_POSIX")
        if abs(now.timeIntervalSince(d)) < 6 * 86400 {
            f.dateFormat = "EEE"
            return f.string(from: d) + " " + time
        }
        f.dateFormat = "d MMM"
        return f.string(from: d)
    }

    /// "today at 08:00", "tomorrow at 08:00", "Monday at 08:00" (a run more than 12 hours away).
    public static func dayAndTime(_ d: Date, now: Date = Date(), calendar: Calendar = .current) -> String {
        let hm = calendar.dateComponents([.hour, .minute], from: d)
        let time = shownClock(hour: hm.hour ?? 0, minute: hm.minute ?? 0, calendar: calendar)
        if calendar.isDate(d, inSameDayAs: now) { return "today at " + time }
        if let t = calendar.date(byAdding: .day, value: 1, to: now), calendar.isDate(d, inSameDayAs: t) {
            return "tomorrow at " + time
        }
        let f = DateFormatter()
        f.calendar = calendar
        f.timeZone = calendar.timeZone
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "EEEE"
        return f.string(from: d) + " at " + time
    }

    /// The SF Symbol for a file Turtle made, by kind.
    public static func fileIcon(_ kind: String?) -> String {
        switch kind ?? "" {
        case "text": return "doc.text"
        case "image": return "photo"
        case "pdf": return "doc.richtext"
        default: return "doc"
        }
    }

    /// "Created · 2.4 KB", "Edited · 1.1 MB", "No longer there".
    public static func fileMeta(_ f: ArtifactList.File) -> String {
        guard f.isThere else { return "No longer there" }
        let what = f.action == "edited" ? "Edited" : "Created"
        guard let b = f.bytes else { return what }
        return what + " · " + size(b)
    }

    /// "812 bytes", "2.4 KB", "1.1 MB", "3.0 GB" (1 KB = 1000 bytes, as the Finder counts).
    public static func size(_ bytes: Int64) -> String {
        if bytes < 1000 { return bytes == 1 ? "1 byte" : "\(bytes) bytes" }
        let units = ["KB", "MB", "GB", "TB"]
        var v = Double(bytes) / 1000, i = 0
        while v >= 999.95 && i < units.count - 1 { v /= 1000; i += 1 }
        return String(format: "%.1f", v) + " " + units[i]
    }

    /// A group's heading: the task's title, else "A task".
    public static func groupTitle(_ g: ArtifactList.Group) -> String {
        let t = (g.title ?? g.request ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty ? "A task" : t
    }

    /// New files since the Files tab was last opened (the toolkit counts all of them; the app remembers how many it
    /// had seen). Nil when there is nothing new to say.
    public static func filesNew(total: Int?, seen: Int?) -> Int? {
        guard let t = total else { return nil }
        let n = t - (seen ?? t)
        return n > 0 ? n : nil
    }

    /// files_total last seen by the Files tab: an install that never opened it starts from the first count it reads,
    /// so files made from then on are called new (nil stays nil until a count is known).
    public static func seedFilesSeen(seen: Int?, total: Int?) -> Int? { seen ?? total }

    /// Run Now answered that nothing new was queued (its previous run still waits or runs).
    public static func runNowSkipped(_ reply: LoopReply?) -> Bool {
        guard let l = reply?.loop else { return false }
        return l.skipped == true || l.lastResult == "skipped_busy"
    }

    /// The flash after Run Now.
    public static func runNowText(_ reply: LoopReply?, name: String = defaultName) -> String {
        runNowSkipped(reply) ? "Already waiting to run; not added again." : "Started. \(name) does it next."
    }

    /// The flash after "Repeat..." made a loop.
    public static func loopMade(_ words: String, name: String = defaultName) -> String {
        "Loop made: \(name) will do this \(words.prefix(1).lowercased() + words.dropFirst()). See Loops."
    }
}
