import AppKit
import SwiftUI
import TurtleCore

// 0.2 M4: Turtle's safety checks. The toolkit runs them (every 5 minutes in the background service and around every
// task) and keeps one list of alerts in plain words, each with one suggested action; the app shows them, runs the
// action the person picks, and says when the checks stopped. The Safety place lives in the ordinary Turtle window
// only: the menu-bar panel shows one line that hands over to that window (the panel closes when it loses the
// keyboard, so it never hosts a question). The rules are TurtleCore Safety.swift (tested on Linux).

extension AppModel {
    /// How the checks are doing (nothing is said while app-state itself cannot be read: other lines say that).
    var safetyHealth: SafetyHealth {
        SafetyRules.health(state?.safety, stateRead: state != nil && stateError == nil, appStarted: appStarted)
    }

    /// Settings, where Safety lives (0.2.2 owner 2026-12-27: Snapshots and Safety moved from the window's header into
    /// Settings; the Turtle window only shows a line when something needs the person).
    func showSafety() {
        safetyShown = false
        windows.showSettings()
    }

    private func safetyDone(_ note: String?, error: Bool = false) {
        safetyNote = note
        safetyNoteIsError = error
    }

    /// Read app-state again after an action (the list and the last check come from there).
    func refreshSafety() async {
        guard !preview else { return }
        let (s, _) = await toolkit.appState()
        if let s = s { state = s }
    }

    /// Run one command for an alert; nil = it worked, else the toolkit's own words.
    private func safetyRun(_ args: [String]?, busy: String, timeout: TimeInterval = 60) async -> (SafetyReply?, String?) {
        guard let a = args else { return (nil, "That alert can't be acted on from here.") }
        safetyBusy = busy
        defer { safetyBusy = nil }
        let r = await toolkit.run(a, timeout: timeout)
        if a.last == "--json" { return Toolkit.decodeReply(r, as: SafetyReply.self) }
        if r.ok { return (nil, nil) }
        let msg = r.message
        return (nil, msg.isEmpty ? "Turtle didn't respond. Try again in a moment." : msg)
    }

    /// A button on an alert card (Put back asks first: SafetyAlertCard calls safetyPutBack after the yes).
    func safetyAct(_ b: SafetyButton, _ a: Safety.Alert) async {
        guard !preview else { return }
        switch b {
        case .putBack:
            await safetyPutBack(a)
            return
        case .pauseMember(let member):
            let (_, e) = await safetyRun(SafetyRules.pauseMemberArgs(member), busy: a.id)
            if let e = e { safetyDone("That didn't work: \(e)", error: true); return }
            let who = SafetyRules.memberWords(member, turtle: turtleName)
            safetyActed[a.id] = "\(who) is paused."
            safetyPaused = member
            safetyDone("\(who) is paused: it does no work until you let it work again.")
        case .pauseLink(let link):
            let (_, e) = await safetyRun(SafetyRules.pauseLinkArgs(link), busy: a.id)
            if let e = e { safetyDone("That didn't work: \(e)", error: true); return }
            safetyActed[a.id] = "This connection is paused."
            safetyDone("Nothing more is accepted over this connection until you accept again.")
        case .stopBrowser:
            let (_, e) = await safetyRun(SafetyRules.stopBrowserArgs, busy: a.id, timeout: 30)
            if let e = e { safetyDone("Stop didn't reach \(turtleName): \(e)", error: true); return }
            safetyActed[a.id] = "\(turtleName) stopped using your browser."
            safetyDone("\(turtleName) stopped using your browser and stays off until you resume.")
            await readOwnBrowser()
        case .thatWasMe, .dismiss:
            let (_, e) = await safetyRun(SafetyRules.ackArgs(a.id, expected: b == .thatWasMe), busy: a.id)
            if let e = e { safetyDone("That didn't work: \(e)", error: true); return }
            safetyActed[a.id] = nil
            safetyDone(nil)
        }
        await refreshSafety()
    }

    func safetyPutBack(_ a: Safety.Alert) async {
        guard !preview else { return }
        let (r, e) = await safetyRun(SafetyRules.putBackArgs(a.id), busy: a.id)
        if let e = e { safetyDone("That didn't work: \(e)", error: true); return }
        safetyDone(SafetyRules.putBackDone(r?.putBack ?? [], changedAgain: r?.changedAgain ?? [], notKept: r?.notKept ?? []))
        await refreshSafety()
    }

    func safetyDismissAll() async {
        guard !preview else { return }
        guard let args = SafetyRules.ackShownArgs((state?.safety?.alerts ?? []).map { $0.id }) else { return }
        let (_, e) = await safetyRun(args, busy: "all")
        if let e = e { safetyDone("That didn't work: \(e)", error: true); return }
        safetyActed = [:]
        safetyDone(nil)
        await refreshSafety()
    }

    func runSafetyChecks() async {
        guard !preview else { return }
        let (_, e) = await safetyRun(SafetyRules.checkArgs, busy: "check", timeout: 180)
        if let e = e { safetyDone("The checks didn't run: \(e)", error: true); return }
        safetyDone("The safety checks ran just now.")
        await refreshSafety()
    }

    /// Undo of a pause from an alert.
    func safetyReleasePaused() async {
        guard !preview, let member = safetyPaused else { return }
        let (_, e) = await safetyRun(SafetyRules.releaseMemberArgs(member), busy: "release")
        if let e = e { safetyDone("That didn't work: \(e)", error: true); return }
        safetyPaused = nil
        safetyDone("\(SafetyRules.memberWords(member, turtle: turtleName)) can work again.")
        await refreshSafety()
    }
}

extension SafetyRules.Tone {
    var color: Color {
        switch self {
        case .critical: return .red
        case .elevated: return .orange
        case .info: return .secondary
        }
    }
}

/// The shield in the Turtle window's header: opens the Safety place; a count of open alerts (red with a critical one).
struct SafetyShield: View {
    @EnvironmentObject var m: AppModel

    var badge: (count: Int, critical: Bool)? { SafetyRules.badge(m.state?.safety) }
    var stopped: Bool { m.safetyHealth == .late || m.safetyHealth == .unreadable }

    var body: some View {
        Button { toggle() } label: {
            HStack(spacing: 3) {
                Image(systemName: badge != nil || stopped ? "exclamationmark.shield" : "checkmark.shield")
                    .foregroundColor(tint)
                Text("Safety")
                if let b = badge {
                    Text("\(b.count)")
                        .font(.caption2.weight(.bold))
                        .foregroundColor(.white)
                        .padding(.horizontal, 5).padding(.vertical, 1)
                        .background(Capsule().fill(b.critical ? Color.red : Color.orange))
                }
            }
        }
        .buttonStyle(.bordered)
        .help(m.safetyShown ? "Back to \(m.turtleName)" : "Safety")
        .uiProbe("safety") { toggle() }
        .accessibilityLabel(spoken)
    }

    func toggle() {
        m.safetyShown.toggle()
        if m.safetyShown { m.snapshotsShown = false }     // one place at a time (0.2 M5)
    }

    var tint: Color {
        if badge?.critical == true || stopped { return .red }
        return badge != nil ? .orange : .secondary
    }

    var spoken: String {
        guard let b = badge else { return "Safety" }
        return b.count == 1 ? "Safety, 1 alert" : "Safety, \(b.count) alerts"
    }
}

/// The Turtle window's only safety line (0.2.2): shown when the checks stopped (with Run Checks Now) or found something
/// (one sentence + Open, which shows Settings > Safety); nothing at all when all is fine.
struct SafetyAlertLine: View {
    @EnvironmentObject var m: AppModel

    var body: some View {
        let h = m.safetyHealth
        if h == .late || h == .unreadable {
            SafetyStoppedBanner(compact: true)
        } else if let b = SafetyRules.badge(m.state?.safety) {
            HStack(spacing: 8) {
                Image(systemName: "exclamationmark.shield").foregroundColor(b.critical ? .red : .orange)
                Text(verbatim: line(b.count)).font(.callout).lineLimit(2).fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 4)
                Button("Open") { m.showSafety() }
                    .controlSize(.small)
                    .uiProbe("safety-alert-open") { m.showSafety() }
            }
            .help("Settings > Safety: every alert and what you can do about it")
        }
    }

    func line(_ n: Int) -> String {
        let first = (m.state?.safety?.alerts.first?.text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let head = n == 1 ? "Safety alert" : "\(n) safety alerts"
        return first.isEmpty ? head + "." : head + ": " + first
    }
}

/// The stopped-checks banner: the Safety section's top, and one line in the Turtle window.
struct SafetyStoppedBanner: View {
    @EnvironmentObject var m: AppModel
    var compact = false

    var body: some View {
        let h = m.safetyHealth
        if h == .late || h == .unreadable {
            let text = h == .late ? SafetyWords.stopped : SafetyWords.unreadable
            if compact {
                HStack(spacing: 8) {
                    Image(systemName: "exclamationmark.shield").foregroundColor(.red)
                    Text(text).font(.callout).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    runButton
                }
                .help(SafetyWords.help)
            } else {
                Card(tint: .red) {
                    Text(text).font(.subheadline.weight(.semibold))
                    Text(SafetyWords.help).font(.caption).foregroundColor(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    runButton
                }
            }
        }
    }

    var runButton: some View {
        Button(SafetyWords.runNow) { Task { await m.runSafetyChecks() } }
            .controlSize(.small)
            .disabled(m.safetyBusy != nil)
    }
}

/// The Safety place in the Turtle window: status, open alerts, recent changes to who Turtle is, work nobody asked for.
struct SafetyView: View {
    @EnvironmentObject var m: AppModel
    /// shown inside Settings > Safety (no title or Done of its own)
    var embedded = false
    /// the alert whose Put back waits for the yes (asked here, in the ordinary window)
    @State private var putBackAsk: Safety.Alert?

    var safety: Safety? { m.state?.safety }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            top
            SafetyStoppedBanner()
            note
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    alertList
                    SafeModeSection()
                    changes
                    unasked
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(minHeight: min(scrollHeight, 460), maxHeight: 460)
        }
        .alert(SafetyRules.putBackTitle(), isPresented: Binding(get: { putBackAsk != nil },
                                                                     set: { if !$0 { putBackAsk = nil } }),
               presenting: putBackAsk) { a in
            Button("Put Back") { Task { await m.safetyPutBack(a) } }
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text(SafetyRules.putBackMessage)
        }
    }

    /// Roughly what the list needs, so the window is not drawn with an empty scroll area.
    var scrollHeight: CGFloat {
        let alerts = CGFloat(max(1, safety?.alerts.count ?? 0)) * 120
        let changes = CGFloat(safety?.changes.count ?? 0) * 22
        let unasked: CGFloat = (safety?.unaskedDay?.total ?? 0) > 0 ? 70 : 0
        return alerts + changes + unasked + 70
    }

    var top: some View {
        VStack(alignment: .leading, spacing: 2) {
            if !embedded {
                HStack {
                    Text("Safety").font(.headline)
                    Spacer()
                    Button("Done") { m.safetyShown = false }.controlSize(.small)
                }
            }
            Text(SafetyRules.statusLine(safety, health: m.safetyHealth))
                .font(.caption).foregroundColor(.secondary)
        }
    }

    @ViewBuilder var note: some View {
        if let n = m.safetyNote {
            HStack(alignment: .top, spacing: 8) {
                Text(verbatim: n).font(.caption).foregroundColor(m.safetyNoteIsError ? .red : .secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer()
                if !m.safetyNoteIsError, let p = m.safetyPaused {
                    Button("Let \(SafetyRules.memberWords(p, turtle: m.turtleName)) work again") {
                        Task { await m.safetyReleasePaused() }
                    }
                    .controlSize(.small)
                    .disabled(m.safetyBusy != nil)
                }
            }
        }
    }

    @ViewBuilder var alertList: some View {
        let alerts = safety?.alerts ?? []
        if alerts.isEmpty {
            Text("No safety alerts.").font(.callout).foregroundColor(.secondary)
        } else {
            HStack {
                Text(verbatim: (safety?.allShown ?? true) ? (alerts.count == 1 ? "1 alert" : "\(alerts.count) alerts")
                                : "\(alerts.count) of \(safety?.totalOpen ?? alerts.count) alerts, most serious first")
                    .font(.caption).foregroundColor(.secondary).textCase(.uppercase)
                Spacer()
                if alerts.count > 1 && (safety?.allShown ?? true) {
                    Button("Dismiss all") { Task { await m.safetyDismissAll() } }
                        .controlSize(.small)
                        .disabled(m.safetyBusy != nil)
                }
            }
            ForEach(alerts) { a in
                SafetyAlertCard(a: a) { putBackAsk = a }
            }
        }
    }

    @ViewBuilder var changes: some View {
        let rows = safety?.changes ?? []
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                Text(SafetyWords.changesTitle).font(.caption).foregroundColor(.secondary).textCase(.uppercase)
                    .help(SafetyWords.changesHelp)
                ForEach(Array(rows.enumerated()), id: \.offset) { _, c in
                    Text(verbatim: SafetyRules.changeLine(c, turtle: m.turtleName))
                        .font(.caption)
                        .lineLimit(2)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    @ViewBuilder var unasked: some View {
        if let u = SafetyRules.unasked(safety, turtle: m.turtleName) {
            VStack(alignment: .leading, spacing: 3) {
                Text(u.line).font(.callout)
                ForEach(u.helpers, id: \.self) { h in
                    Text(verbatim: h).font(.caption).foregroundColor(.secondary)
                }
            }
        }
    }
}

/// 0.2 RC: helpers in safe mode (they read something received, or pages in your browser) and the person's way to
/// clear it here, knowing what that lets go (`organism turtle taint --json` / `clear-taint <member> --json`).
struct SafeModeSection: View {
    @EnvironmentObject var m: AppModel
    struct Row: Hashable { let member: String; let reason: String }
    @State private var rows: [Row] = []
    @State private var ask: String?
    @State private var busy = false
    @State private var problem: String?
    @State private var unreadable = false

    static let explain: String = "These read something they did not make. Until you clear it they have no internet, "
        + "cannot change their own instructions or settings, and what they made opens as a preview only."
    static let unreadableLine: String = "The safe-mode record cannot be read, so every helper works in safe mode."

    var heldCount: Int { (m.artifacts ?? []).filter { $0.isHeld }.count }

    func who(_ member: String) -> String {
        member == "all" ? "Every helper" : SafetyRules.memberWords(member, turtle: m.turtleName)
    }

    func clearMessage(_ member: String) -> String {
        let held: String = heldCount > 0 ? " (\(heldCount) in Artifacts are marked Made in safe mode)" : ""
        let a: String = who(member) + " gets the internet and can change its own settings again, and the files it "
        let b: String = "made in safe mode open like your own files" + held + ". "
        let c: String = "Clear it only if you trust what it read. Instructions hidden in a file or page can still have "
        return a + b + c + "steered what it made."
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if unreadable { unreadableRow }
            if !rows.isEmpty { list }
        }
        .task { await load() }
        .alert("Clear safe mode?", isPresented: Binding(get: { ask != nil }, set: { if !$0 { ask = nil } }),
               presenting: ask) { member in
            Button("Clear Safe Mode", role: .destructive) { Task { await clear(member) } }
            Button("Cancel", role: .cancel) {}
        } message: { member in
            Text(verbatim: clearMessage(member))
        }
    }

    var header: some View {
        Text("In safe mode").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
    }

    var unreadableRow: some View {
        VStack(alignment: .leading, spacing: 4) {
            header
            HStack(alignment: .top) {
                Text(verbatim: Self.unreadableLine).font(.callout).fixedSize(horizontal: false, vertical: true)
                Spacer()
                Button("Clear for All...") { ask = "all" }.controlSize(.small).disabled(busy)
            }
        }
    }

    var list: some View {
        VStack(alignment: .leading, spacing: 4) {
            header
            Text(verbatim: Self.explain).font(.caption).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            ForEach(rows, id: \.self) { r in row(r) }
            if let p = problem { Text(verbatim: p).font(.caption).foregroundColor(.red) }
        }
    }

    func row(_ r: Row) -> some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 1) {
                Text(verbatim: who(r.member)).font(.callout)
                if !r.reason.isEmpty {
                    Text(verbatim: r.reason).font(.caption).foregroundColor(.secondary).lineLimit(2)
                }
            }
            Spacer()
            Button("Clear Safe Mode...") { ask = r.member }.controlSize(.small).disabled(busy)
        }
    }

    func load() async {
        guard !m.preview else { return }
        let r = await m.toolkit.run(["turtle", "taint", "--json"], timeout: 30)
        unreadable = !r.ok && r.message.contains("cannot be read")
        guard r.ok, let d = r.out.data(using: .utf8),
              let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
              let ms = o["members"] as? [[String: Any]] else { rows = []; return }
        var out: [Row] = []
        for x in ms {
            if let id = x["member"] as? String { out.append(Row(member: id, reason: (x["reason"] as? String) ?? "")) }
        }
        rows = out
    }

    func clear(_ member: String) async {
        busy = true
        defer { busy = false }
        let r = await m.toolkit.run(["turtle", "clear-taint", member, "--json"], timeout: 30)
        problem = r.ok ? nil : "That didn't work: \(r.message)"
        await load()
        await m.refreshSafety()
        if r.ok { await m.loadArtifacts() }     // cards made in safe mode lose the mark (and Share turns on) now
    }
}

/// One alert: its words as the toolkit wrote them, when, and its buttons.
struct SafetyAlertCard: View {
    @EnvironmentObject var m: AppModel
    let a: Safety.Alert
    /// Put back asks first (the question is hosted by SafetyView)
    let askPutBack: () -> Void

    var tone: SafetyRules.Tone { SafetyRules.tone(a.severity) }
    var acted: String? { m.safetyActed[a.id] }
    var buttons: [SafetyButton] {
        let all = SafetyRules.buttons(a)
        // after a pause or a stop the card says what was done; Dismiss closes it when the person is done looking
        return acted == nil ? all : all.filter { $0 == .dismiss }
    }

    var body: some View {
        Card(tint: tone.color) {
            HStack(alignment: .top, spacing: 8) {
                Circle().fill(tone.color).frame(width: 8, height: 8).padding(.top, 5)
                Text(verbatim: a.text ?? "Something needs a look.").font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 6) {
                let ago = Presenter.ago(a.at)
                if !ago.isEmpty { Text(ago).font(.caption).foregroundColor(.secondary) }
                if let d = acted { Text(verbatim: d).font(.caption).foregroundColor(.secondary) }
                if m.safetyBusy == a.id { ProgressView().controlSize(.small) }
            }
            SafetyButtonsRow(buttons: buttons, label: { SafetyRules.label($0, turtle: m.turtleName) },
                           prominent: acted != nil ? SafetyButton.dismiss : buttons.first) { b in
                if b == .putBack { askPutBack() } else { Task { await m.safetyAct(b, a) } }
            }
            .disabled(m.safetyBusy != nil)
            // 0.2 M5: the files that make the turtle itself changed: offer the newest snapshot from before
            if let s = DNARules.restoreOffer(a, dna: m.state?.dna) {
                Button(DNAWords.restoreFromAlert + "...") { m.showSnapshots(highlight: s.id) }
                    .controlSize(.small)
            }
        }
    }
}

/// The card's buttons, wrapped onto a second row when they do not fit (labels can be long: "Pause <helper>").
struct SafetyButtonsRow: View {
    let buttons: [SafetyButton]
    let label: (SafetyButton) -> String
    let prominent: SafetyButton?
    let press: (SafetyButton) -> Void

    var body: some View {
        let rows = buttons.count > 2 ? [Array(buttons.prefix(buttons.count - 2)), Array(buttons.suffix(2))] : [buttons]
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                HStack(spacing: 6) {
                    ForEach(row, id: \.self) { b in button(b) }
                }
            }
        }
    }

    @ViewBuilder func button(_ b: SafetyButton) -> some View {
        if b == prominent {
            Button(label(b)) { press(b) }.buttonStyle(.borderedProminent).controlSize(.small)
        } else {
            Button(label(b)) { press(b) }.controlSize(.small)
        }
    }
}
