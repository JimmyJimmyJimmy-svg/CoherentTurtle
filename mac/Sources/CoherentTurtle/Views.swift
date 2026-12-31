import AppKit
import ImageIO
import SwiftUI
import TurtleCore

// MARK: - pieces

/// Hands the window a view is in to the model (and again when it moves to another one), so the model can ask the
/// window itself whether it is on screen (review M9).
struct WindowReader: NSViewRepresentable {
    let onWindow: @MainActor (NSWindow?) -> Void

    final class Reader: NSView {
        var onWindow: (@MainActor (NSWindow?) -> Void)?
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            onWindow?(window)
        }
    }

    func makeNSView(context: Context) -> Reader {
        let v = Reader()
        v.onWindow = onWindow
        return v
    }

    func updateNSView(_ v: Reader, context: Context) { v.onWindow = onWindow }
}

/// Where the panel is shown. Since 0.2.0-test.9 there is one surface: the Turtle window, shown by a click on the
/// menu-bar turtle (StatusItemController), so this is always true. The key stays for views that still ask; a view
/// rendered for checks is the same window's view.
private struct InPanelWindowKey: EnvironmentKey {
    static let defaultValue = true
}

extension EnvironmentValues {
    var inPanelWindow: Bool {
        get { self[InPanelWindowKey.self] }
        set { self[InPanelWindowKey.self] = newValue }
    }
}

/// The menu-bar turtle: the same turtle in every look (UX round 3 M3), with a badge drawn into the one-colour
/// template images in Resources/MenuBar (a dot: waiting or needs you; "!": problem; bars: paused).
struct MoodIcon: View {
    let mood: Mood
    var paused = false

    static let images: [String: NSImage] = {
        var d: [String: NSImage] = [:]
        for n in ["resting", "working", "needs", "problem", "paused"] {
            if let u = Bundle.main.url(forResource: n, withExtension: "png", subdirectory: "MenuBar"),
               let i = NSImage(contentsOf: u) {
                i.size = NSSize(width: 18, height: 18)
                i.isTemplate = true
                d[n] = i
            }
        }
        return d
    }()

    var key: String {
        if paused && mood == .resting { return "paused" }
        switch mood {
        case .resting: return "resting"
        case .working: return "working"
        case .waiting, .needsYou: return "needs"
        case .problem: return "problem"
        }
    }

    var fallback: String {
        switch mood {
        case .resting: return "tortoise"
        case .working: return "tortoise.fill"
        case .waiting, .needsYou: return "exclamationmark.bubble.fill"
        case .problem: return "exclamationmark.triangle.fill"
        }
    }

    var body: some View {
        if let i = MoodIcon.images[key] {
            Image(nsImage: i)
        } else {
            Image(systemName: fallback)
        }
    }
}

extension Brand {
    /// The brand teal (the app icon, the install page): headers and the turtle in the panel.
    static let teal = Color(red: 0.086, green: 0.463, blue: 0.420)
}

struct MoodPill: View {
    let mood: Mood
    var paused = false
    var text: String { Presenter.pill(mood, paused: paused) }
    var color: Color {
        switch mood {
        case .resting: return .secondary
        case .working: return .green
        case .waiting, .needsYou: return .orange
        case .problem: return .red
        }
    }
    var body: some View {
        HStack(spacing: 5) {
            Circle().fill(color).frame(width: 7, height: 7)
            Text(text).font(.caption).foregroundColor(.secondary)
        }
        .padding(.horizontal, 8).padding(.vertical, 3)
        .background(Capsule().fill(Color.primary.opacity(0.06)))
        .accessibilityElement(children: .combine)
    }
}

struct Card<Content: View>: View {
    var tint: Color = .clear
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 8) { content }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 10).fill(tint == .clear ? Color.primary.opacity(0.045) : tint.opacity(0.12)))
    }
}

// MARK: - the panel (menu bar window and the "Turtle" window)

struct PanelView: View {
    @EnvironmentObject var m: AppModel
    @Environment(\.inPanelWindow) var inPanelWindow
    @ObservedObject private var updater = Updater.shared
    @FocusState private var taskFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            header
            if m.config.firstRunDone || m.preview {
                meshBar
                if m.routerWaiting > 0 { RouterWaitingButton() }
                OwnBrowserBar()
                // 0.2.2: Snapshots and Safety are in Settings; here only a line when safety needs the person
                SafetyAlertLine()
                MovedBanner()                         // 0.2 M5: moved to another Mac
                tabSwitch
                tabContent
                Divider()
                footer
            } else {
                Card {
                    Text("Turtle is not set up yet.").font(.headline)
                    Button("Set up Turtle...") { m.windows.showSetup() }.buttonStyle(.borderedProminent)
                }
                Divider()
                HStack { Spacer(); Button("Quit") { m.quit() }.buttonStyle(.borderless) }
            }
        }
        .padding(16)
        .frame(width: 380)
        .modifier(AbandonConfirm(from: "panel"))
        // 0.2.4-test.6: What happened in a task (a notification, a Results row)
        .sheet(item: $m.story) { s in StoryView(s: s).environmentObject(m) }
        // whether the panel is on screen is asked of its window (review M9), not counted from appear/disappear
        .background(WindowReader { w in m.watchPanel(w) })
        .onAppear {
            if m.focusTask { m.tab = .now; taskFocused = true; m.focusTask = false }
        }
        .onChangeOf(m.focusTask) { v in if v { m.tab = .now; taskFocused = true; m.focusTask = false } }
    }

    @ViewBuilder var tabContent: some View {
        switch m.tab {
        case .now:
            taskBox
            current
            ApprovedJobsCard()
            decisions
            requests
            results
        case .loops:
            LoopsView()
        case .artifacts:
            ArtifactsView()
        }
    }

    /// Now · Loops · Artifacts (P2.6; 0.2 M1). Artifacts says how many are new since it was last opened.
    var tabSwitch: some View {
        Picker("Show", selection: $m.tab) {
            ForEach(PanelTab.allCases) { t in
                if t == .artifacts, m.tab != .artifacts, let n = m.artifactsNew {
                    Text("Artifacts (\(n))").tag(t)
                } else {
                    Text(t.rawValue).tag(t)
                }
            }
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .accessibilityLabel("Show")
    }

    var header: some View {
        HStack(alignment: .center) {
            TurtleMark(size: 30).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text(m.turtleName).font(.headline)
                if let n = m.state?.name, n != "Turtle", n != m.turtleName { Text(n).font(.caption).foregroundColor(.secondary) }
            }
            Spacer()
            MoodPill(mood: m.mood, paused: m.state?.paused == true)
        }
    }

    /// the turtle's ID and the mesh menu, right under its name (owner 2026-12-17)
    var meshBar: some View { MeshBar() }

    var taskBox: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .bottom, spacing: 8) {
                TextField(Presenter.taskPrompt(m.turtleName), text: $m.taskText, axis: .vertical)
                    .textFieldStyle(.plain)
                    .lineLimit(1...5)
                    .focused($taskFocused)
                    .onSubmit { Task { await m.send() } }
                    .padding(10)
                    .background(RoundedRectangle(cornerRadius: 9).fill(Color(nsColor: .textBackgroundColor)))
                    .overlay(RoundedRectangle(cornerRadius: 9).stroke(Color.primary.opacity(taskFocused ? 0.35 : 0.15)))
                // the typed task becomes a loop instead of running once (P2.6)
                Menu {
                    ForEach(LoopSchedule.Choice.allCases) { c in
                        Button(c.title) { Task { await m.repeatTask(c) } }
                    }
                } label: {
                    Image(systemName: "repeat").font(.system(size: 17))
                }
                .menuStyle(.button).buttonStyle(.borderless)
                .menuIndicator(.hidden)
                .fixedSize()
                .padding(.bottom, 5)
                .disabled(m.taskText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || m.busy != nil)
                .help("Repeat... Do this task again on a schedule")
                .accessibilityLabel("Repeat...")
                Button { Task { await m.send() } } label: {
                    Image(systemName: "arrow.up.circle.fill").font(.system(size: 26))
                }
                .buttonStyle(.borderless)
                .disabled(m.taskText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || m.busy != nil)
                .help("Send (Return)")
                .accessibilityLabel("Send")
            }
            if let f = m.flash { Text(f).font(.caption).foregroundColor(.secondary) }
            if let e = m.error { Text(e).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
        }
    }

    /// Only an open decision to report: its own card asks, so this one would only repeat it (UX round 3 m1).
    var onlyDecision: Bool {
        guard let s = m.state, !m.needsApproval else { return false }
        return !Presenter.openDecisions(s).isEmpty && s.now == nil && s.waitingOn == nil && s.paused != true
            && !(s.mode == "turtle" && s.loopRunning == false)
    }

    @ViewBuilder var current: some View {
        if m.sendFailed {
            Card(tint: .orange) {
                Text("Your task is still in the box. Press Return to try again.").font(.subheadline)
                    .fixedSize(horizontal: false, vertical: true)
            }
        } else if !onlyDecision {
            statusCard
        }
    }

    var statusCard: some View {
        Card(tint: m.mood == .problem ? .red : m.mood == .waiting ? .orange : .clear) {
            Text(Presenter.headline(m.state, error: nil)).font(.subheadline)
                .fixedSize(horizontal: false, vertical: true)
            ActivityDetails(items: Presenter.activityItems(m.state))
            if let n = m.state?.now {
                CrawlingTurtle()
                HStack {
                    if let s = Presenter.since(n.minutes) { Text(s).font(.caption).foregroundColor(.secondary) }
                    Spacer()
                    Button("Watch") { m.windows.showLive() }.controlSize(.small)
                    Button("Stop Task") { Task { await m.stopTask() } }.controlSize(.small)
                    if let rq = m.runningRequest {
                        Button("Abandon") { m.askAbandon(rq) }.controlSize(.small)
                            .help("Stop this task for good: \(m.turtleName) will not go back to it")
                    }
                }
            } else if m.mood == .problem && m.state?.loopRunning == false {
                Button("Start \(m.turtleName)") { Task { await m.startTurtle() } }.buttonStyle(.borderedProminent).controlSize(.small)
            } else if let issue = Presenter.engineIssue(m.state) {
                // the engine's own line is in the headline; its fixes here unless a waiting task shows them (C3)
                if !m.feed.contains(where: { $0.waitingOn == "model" && $0.state == "waiting" }) {
                    EngineFixButtons(issue: issue)
                }
            } else if Presenter.ownEngineDown(m.state?.waitingOn) {
                ModelDownButtons()
            } else if Presenter.needsModel(m.state?.waitingOn) {
                Button("Choose a Model...") { m.chooseModel() }.buttonStyle(.borderedProminent).controlSize(.small)
            }
            if m.needsApproval {
                HStack {
                    Text("Switch on \(Brand.name) in Login Items so it keeps working when this panel is closed.")
                        .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button("Open Login Items") { m.service.openLoginItemsSettings() }.controlSize(.small)
                }
            }
        }
    }

    var results: some View {
        VStack(alignment: .leading, spacing: 6) {
            // a result of something in "You asked" is shown (and opened) there, not twice (UX round 3 M8)
            let inFeed = Set(m.feed.compactMap { $0.turnId })
            let rs = (m.state?.results ?? []).filter { !inFeed.contains($0.turnId) }
            if rs.isEmpty {
                if m.feed.isEmpty {
                    Text("Recent results").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
                    Text("Finished tasks appear here.").font(.callout).foregroundColor(.secondary).padding(.vertical, 4)
                }
            } else {
                Text("Recent results").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
                ScrollView {
                    VStack(spacing: 2) { ForEach(rs) { r in ResultRow(r: r) } }
                }
                .frame(minHeight: min(CGFloat(rs.count) * 44, Self.listCap(0.14, most: 260)),
                       maxHeight: Self.listCap(0.14, most: 260))
            }
        }
    }

    /// What you asked, newest first; stays here until it is done (a done one links to its result). 0.2.5-test.2 (owner
    /// 2026-12-31): the list scrolls inside its own height, a share of the screen, so a long list (failed rows with
    /// their reason and buttons are tall) never pushes the results and the footer off the bottom of the panel.
    @ViewBuilder var requests: some View {
        let rows = m.feed
        if !rows.isEmpty {
            let cap = Self.listCap(0.28, most: 340)
            let guess = rows.reduce(CGFloat(0)) { $0 + ($1.state == "failed" ? 92 : 48) }
            VStack(alignment: .leading, spacing: 4) {
                Text("You asked").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
                ScrollView {
                    VStack(alignment: .leading, spacing: 4) { ForEach(rows) { r in RequestRow(r: r) } }
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(minHeight: min(guess, cap), maxHeight: cap)
            }
        }
    }

    /// A list's height: this share of the screen the panel is on (its visible part), at most `most` points. The three
    /// lists of the Now tab share 0.60 of the screen (open cards 0.18, You asked 0.28, Recent results 0.14), so with
    /// all three full the task box above and the footer below still fit on a 13-inch screen.
    static func listCap(_ share: CGFloat, most: CGFloat) -> CGFloat {
        let screen = NSApp.windows.first(where: { $0.isVisible && $0.level.rawValue > NSWindow.Level.normal.rawValue })?
            .screen ?? NSScreen.main
        let h = screen?.visibleFrame.height ?? 800
        return max(90, min(most, h * share))
    }

    /// Open questions for the person (0.2.5-test.2): one card shows as it is; more scroll in their own space, so a run
    /// of cards never pushes "You asked" and the footer off the panel.
    @ViewBuilder var decisions: some View {
        let ds = m.state.map(Presenter.openDecisions) ?? []
        if ds.count <= 1 {
            ForEach(ds) { d in DecisionCard(d: d) }
        } else {
            let cap = Self.listCap(0.18, most: 300)
            ScrollView {
                VStack(spacing: 8) { ForEach(ds) { d in DecisionCard(d: d) } }
            }
            .frame(minHeight: min(CGFloat(ds.count) * 110, cap), maxHeight: cap)
        }
    }

    var footer: some View {
        HStack(spacing: 14) {
            Button { Task { await m.togglePause() } } label: {
                Label(m.state?.paused == true ? "Resume" : "Pause",
                      systemImage: m.state?.paused == true ? "play.fill" : "pause.fill")
            }
            .disabled(m.state?.loopRunning == false && m.state?.paused != true)     // nothing running to pause
            Button { m.openFolder() } label: { Label("Folder", systemImage: "folder") }
            Spacer()
            Menu {
                Button("Settings...") { m.windows.showSettings() }
                Button("Advanced...") { Task { await m.openAdvanced() } }
                if updater.enabled {
                    Button(updater.available.map { "Update Available (\($0))..." } ?? "Check for Updates...") { updater.check() }
                }
                Divider()
                Button("Quit \(Brand.name)") { m.quit() }
            } label: { Image(systemName: "ellipsis.circle") }
            .menuStyle(.button).buttonStyle(.borderless)
            .menuIndicator(.hidden)
            .fixedSize()
            .accessibilityLabel("More")
        }
        .buttonStyle(.borderless)
        .font(.callout)
    }
}

struct RequestRow: View {
    @EnvironmentObject var m: AppModel
    let r: AppState.Request
    var icon: (String, Color) {
        switch r.state ?? "" {
        case "working": return ("tortoise.fill", .green)
        case "done": return ("checkmark.circle.fill", .green)
        case "stopped": return ("minus.circle.fill", .secondary)
        case "abandoned": return ("xmark.circle", .secondary)
        case "failed": return ("exclamationmark.circle.fill", .orange)
        default: return ("clock", m.state?.waitingOn != nil ? .orange : .secondary)
        }
    }
    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            if r.state == "working" {
                TurtleMark(name: "turtle-small", size: 16).padding(.top, 1).accessibilityLabel("Working")
            } else {
                Image(systemName: icon.0).foregroundColor(icon.1).padding(.top, 1)
            }
            VStack(alignment: .leading, spacing: 2) {
                ExpandableText(text: r.asked ?? "", lines: 2)
                Text(Presenter.requestMeta(r, waitingOn: m.state?.waitingOn, name: m.turtleName)).font(.caption).foregroundColor(.secondary)
                if let ln = r.loopName, !ln.isEmpty {
                    Label("Loop: \(ln)", systemImage: "repeat").font(.caption).foregroundColor(.secondary)
                }
                if r.state == "failed" {
                    let res = m.state?.results?.first(where: { $0.turnId == r.turnId })
                    FailureDetails(reason: r.reason ?? res?.reason, details: res?.details, log: res?.log,
                                   again: r.asked, reasonKind: r.reasonKind ?? res?.reasonKind,
                                   needsFolder: r.needsFolder ?? res?.needsFolder)
                } else if r.state == "waiting", r.waitingOn == "model" {
                    // waiting because the model engine could not run: its own line and what helps (C3)
                    let line = Presenter.engineLine(fromReason: r.reason) ?? Presenter.engineIssue(m.state)?.line
                    if let reason = r.reason ?? line.map({ Presenter.engineReasonPrefix + $0 }) {
                        Text(reason).font(.caption).foregroundColor(.primary)
                            .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                    }
                    EngineFixButtons(issue: EngineIssue(line: line ?? "", fix: r.fix ?? Presenter.engineIssue(m.state)?.fix,
                                                        kind: m.state?.engineProblem?.kind), compact: true)
                } else if (r.state == "stopped" || (r.state == "waiting" && r.waitingOn == "approval")),
                          let why = r.reason, !why.isEmpty {
                    // you said no to its card / it waits for your answer: the plain why (owner 2026-12-28)
                    Text(verbatim: why).font(.caption).foregroundColor(.secondary)
                        .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                } else if r.state == "done", let f = Presenter.wantedFolder(r.needsFolder) {
                    // it finished but was refused a folder: Allow, no Try Again (review M7)
                    FailureDetails(reason: nil, details: nil, log: nil, again: nil, needsFolder: f, finished: true)
                }
            }
            Spacer(minLength: 4)
            if let img = r.image {
                Button { m.open(path: img) } label: { Thumbnail(path: img) }
                    .buttonStyle(.plain).help("Open the picture")
                    .accessibilityLabel("Open picture: \(r.asked ?? "")")
            }
            if r.state == "working" {
                Button { m.windows.showLive() } label: { Image(systemName: "eye") }
                    .buttonStyle(.borderless).help("Watch \(m.turtleName) at work").accessibilityLabel("Watch \(m.turtleName) at work")
            }
            if Presenter.canAbandon(r) {
                Button { m.askAbandon(r) } label: { Image(systemName: "xmark.bin") }
                    .buttonStyle(.borderless).help("Abandon: \(m.turtleName) will not go back to this task")
                    .accessibilityLabel("Abandon task: \(r.asked ?? "")")
            } else if r.state == "abandoned" {
                Button("Resume") { Task { await m.resumeTask(r) } }.buttonStyle(.borderless).font(.caption)
                    .help("Bring this task back: \(m.turtleName) picks it up again")
            }
            if let t = r.turnId, let res = m.state?.results?.first(where: { $0.turnId == t }), let o = res.open {
                Button { m.open(path: o) } label: { Image(systemName: "arrow.up.forward.square") }
                    .buttonStyle(.borderless).help(Presenter.openLabel(res)).accessibilityLabel(Presenter.openLabel(res))
                AllFilesMenu(r: res)
            }
        }
        .padding(.vertical, 4).padding(.horizontal, 6)
    }
}

/// "Show all files": every file a finished task made or changed, each to open or show in the Finder (only when there
/// is more than one; the Open button already opens the main one).
struct AllFilesMenu: View {
    @EnvironmentObject var m: AppModel
    let r: AppState.TurnResult

    var body: some View {
        let files = Presenter.shownFiles(r)
        if files.count > 1 {
            Menu {
                ForEach(files, id: \.self) { f in
                    Button((f as NSString).lastPathComponent) { m.open(path: f) }
                        .help(f)
                }
                Divider()
                Button("Show All in Finder") { m.revealAll(files) }
            } label: {
                Image(systemName: "doc.on.doc")
            }
            .menuStyle(.button).buttonStyle(.borderless)
            .menuIndicator(.hidden)
            .fixedSize()
            .help("Show all files (\(files.count))")
            .accessibilityLabel("Show all \(files.count) files")
        }
    }
}

/// Why a task did not finish, in plain words, then Show Details (the last log lines), Try Again and the log file.
struct FailureDetails: View {
    @EnvironmentObject var m: AppModel
    let reason: String?
    let details: [String]?
    let log: String?
    let again: String?
    /// folder_not_granted: the folder it wanted ("Allow <folder>" lets Turtle use it, then asks again; P2.6)
    var reasonKind: String? = nil
    var needsFolder: String? = nil
    /// the task finished anyway (it worked around the folder): the folder line and Allow only (review M7)
    var finished = false
    // not private: FailureDetails is also built in Tabs.swift (the Loops rows), and a private stored property would
    // make the memberwise initializer private
    @State var open = false

    var body: some View {
        let folder = finished ? Presenter.wantedFolder(needsFolder)
                              : Presenter.neededFolder(reasonKind: reasonKind, needsFolder: needsFolder)
        let text: String = folder.map {
            finished ? Presenter.folderWorkedAround($0, name: m.turtleName) : Presenter.folderRefused($0, name: m.turtleName)
        } ?? reason ?? "It ended without saying why."
        VStack(alignment: .leading, spacing: 4) {
            Text(text)
                .font(.caption).foregroundColor(.primary).fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
                .help(folder ?? "")
            HStack(spacing: 10) {
                if let f = folder {
                    let working = m.allowingFolder == f
                    Button(Presenter.allowLabel(f)) { Task { await m.allowFolder(f, again: again) } }
                        .disabled(m.allowingFolder != nil || m.busy != nil)
                        .help(again.map { _ in "Let \(m.turtleName) use \(Presenter.tilde(f)), then try the task again" }
                              ?? "Let \(m.turtleName) use \(Presenter.tilde(f))")
                    if working { ProgressView().controlSize(.small) }
                }
                if reasonKind == "engine_problem" {       // the model engine could not run the model (C3)
                    Button(Presenter.engineFixLabel(.chooseModel)) { m.chooseModel() }
                }
                if !(details ?? []).isEmpty {
                    Button(open ? "Hide Details" : "Show Details") { open.toggle() }
                }
                if let a = again, !a.isEmpty {
                    Button("Try Again") { Task { await m.tryAgain(a) } }
                        .disabled(m.allowingFolder != nil)
                }
                if let l = log {
                    Button("Open Log") { m.open(path: l) }
                }
            }
            .font(.caption).buttonStyle(.link)
            if folder != nil, m.allowingFolder == folder, let b = m.busy {
                Text(b).font(.caption).foregroundColor(.secondary)
            }
            if open, let d = details {
                ScrollView {
                    Text(d.joined(separator: "\n")).font(.system(size: 10, design: .monospaced))
                        .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 140).padding(6)
                .background(RoundedRectangle(cornerRadius: 5).fill(Color.primary.opacity(0.05)))
            }
        }
    }
}

struct ResultRow: View {
    @EnvironmentObject var m: AppModel
    let r: AppState.TurnResult
    @State private var hover = false

    var meta: String {
        var parts: [String] = []
        let word = r.failed ? "Did not finish" : Presenter.outcomeText(r.outcome)
        if !Presenter.isGood(r.outcome) && !(r.title ?? "").hasPrefix(word) { parts.append(word) }
        let ago = Presenter.ago(r.endedAt)
        if !ago.isEmpty { parts.append(ago) }
        return parts.joined(separator: " · ")
    }

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: Presenter.isGood(r.outcome) ? "checkmark.circle.fill"
                  : r.failed ? "exclamationmark.circle.fill" : "minus.circle.fill")
                .foregroundColor(Presenter.isGood(r.outcome) ? .green : r.failed ? .orange : .secondary)
                .padding(.top, 1)
            VStack(alignment: .leading, spacing: 2) {
                ExpandableText(text: r.title ?? r.asked ?? "", full: r.asked, lines: 2)
                HStack(spacing: 8) {
                    Text(meta).font(.caption).foregroundColor(.secondary)
                    if r.kind != "image" {         // 0.2.4-test.6: every task can say what happened in it
                        Button(StoryWords.title) { m.showStory(r.turnId) }
                            .font(.caption).buttonStyle(.link)
                            .accessibilityLabel("\(StoryWords.title): \(r.title ?? "")")
                            .uiProbe("story-" + r.turnId) { m.showStory(r.turnId) }
                    }
                }
                if r.failed {
                    FailureDetails(reason: r.reason, details: r.details, log: r.log,
                                   again: r.kind == "image" ? r.asked : r.again,
                                   reasonKind: r.reasonKind, needsFolder: r.needsFolder)
                } else if let f = Presenter.wantedFolder(r.needsFolder) {
                    FailureDetails(reason: nil, details: nil, log: nil, again: nil, needsFolder: f, finished: true)
                }
            }
            Spacer(minLength: 4)
            if let img = r.image {
                Button { m.open(path: img) } label: { Thumbnail(path: img) }
                    .help(r.prompt ?? "Open the picture")
                    .accessibilityLabel("Open picture: \(r.title ?? "")")
            }
            if let o = r.open {
                Button { m.open(path: o) } label: { Image(systemName: "arrow.up.forward.square") }
                    .help(Presenter.openLabel(r)).accessibilityLabel(Presenter.openLabel(r))
                Button { m.reveal(path: o, near: Presenter.shownFiles(r).first) } label: { Image(systemName: "folder") }
                    .help("Show in Finder").accessibilityLabel("Show in Finder")
                AllFilesMenu(r: r)
            }
        }
        .buttonStyle(.borderless)
        .padding(.vertical, 6).padding(.horizontal, 6)
        .background(RoundedRectangle(cornerRadius: 7).fill(Color.primary.opacity(hover ? 0.06 : 0)))
        .onHover { hover = $0 }
    }
}

/// Small pictures from files, made off the main thread (not part of the view, so not tied to the main thread).
enum ThumbnailStore {
    static let cache = NSCache<NSString, NSImage>()
    /// path -> last made image, read on the main thread without touching the disk
    static let memo = NSCache<NSString, NSImage>()
    /// path + modification time: a picture Turtle changes in place gets a new thumbnail (review m11)
    /// pixels: the longest side made (96 for rows; the Artifacts cards ask for more)
    static func key(_ path: String, _ pixels: Int = 96) -> NSString {
        let t = (try? FileManager.default.attributesOfItem(atPath: path)[.modificationDate] as? Date)?
            .timeIntervalSince1970 ?? 0
        return "\(path)|\(t)|\(pixels)" as NSString
    }
    static func load(_ path: String, pixels: Int = 96) -> NSImage? {
        let k = key(path, pixels)
        if let i = cache.object(forKey: k) { return i }
        // a small thumbnail straight from the file (ImageIO: safe off the main thread, never decodes the full picture)
        guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil),
              let cg = CGImageSourceCreateThumbnailAtIndex(src, 0, [
                  kCGImageSourceCreateThumbnailFromImageAlways: true,
                  kCGImageSourceCreateThumbnailWithTransform: true,
                  kCGImageSourceThumbnailMaxPixelSize: pixels,
              ] as CFDictionary) else { return nil }
        let t = NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
        cache.setObject(t, forKey: k)
        if pixels == 96 { memo.setObject(t, forKey: path as NSString) }       // what Thumbnail reads first
        return t
    }
}

/// A small picture from a file (loaded once per version of the file; a soft square until it is ready). Made in the
/// background only when the row is shown (owner 2026-12-17: hundreds of screenshots made the Files tab slow).
struct Thumbnail: View {
    let path: String
    var size: CGFloat = 36
    @State private var img: NSImage?

    var body: some View {
        Group {
            if let img = img ?? ThumbnailStore.memo.object(forKey: path as NSString) {
                Image(nsImage: img).resizable().aspectRatio(contentMode: .fill)
                    .clipShape(RoundedRectangle(cornerRadius: 5))
            } else {
                RoundedRectangle(cornerRadius: 5).fill(Color.secondary.opacity(0.12))
            }
        }
        .frame(width: size, height: size)
        .task(id: path) {
            let p = path
            img = await withCheckedContinuation { (c: CheckedContinuation<NSImage?, Never>) in
                DispatchQueue.global(qos: .userInitiated).async { c.resume(returning: ThumbnailStore.load(p)) }
            }
        }
    }
}

struct DecisionCard: View {
    @EnvironmentObject var m: AppModel
    let d: AppState.Decision
    var body: some View {
        Card(tint: .orange) {
            Label { Text("\(m.turtleName) needs your decision").foregroundStyle(.primary) } icon: {
                Image(systemName: "questionmark.bubble.fill").foregroundColor(.orange)
            }
            .font(.caption.weight(.semibold))
            Text(d.question ?? "").font(.callout).fixedSize(horizontal: false, vertical: true)
            let cs = Presenter.choices(d)
            if cs.isEmpty {
                Button("Answer in Advanced...") { Task { await m.openAdvanced() } }.controlSize(.small)
            } else {
                FlowButtons(choices: cs) { id in
                    Task { await m.decide(path: d.path ?? "", inputType: d.inputType, optionId: id) }
                }
            }
        }
    }
}

struct FlowButtons: View {
    let choices: [(id: String, label: String, suggested: Bool)]
    let pick: (String) -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(choices.enumerated()), id: \.offset) { _, c in
                if c.suggested {
                    Button { pick(c.id) } label: { Text(c.label).frame(maxWidth: .infinity, alignment: .leading) }
                        .buttonStyle(.borderedProminent).controlSize(.regular)
                } else {
                    Button { pick(c.id) } label: { Text(c.label).frame(maxWidth: .infinity, alignment: .leading) }
                        .buttonStyle(.bordered).controlSize(.regular)
                }
            }
        }
    }
}

// MARK: - first run

struct SetupView: View {
    @EnvironmentObject var m: AppModel
    @State private var confirmFresh = false
    @State private var bringTurtle = false

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(spacing: 12) {
                Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 56, height: 56)
                    .accessibilityHidden(true)
                Text(Brand.name).font(.title).bold()
            }
            content
        }
        .padding(28)
        .frame(width: 540, height: 520, alignment: .topLeading)
        .sheet(isPresented: $confirmFresh) {
            StartFreshSheet(shown: $confirmFresh).environmentObject(m)
        }
    }

    @ViewBuilder var content: some View {
        switch m.step {
        case .welcome:
            Text("Welcome").font(.headline)
            if let d = m.freshDone {
                Text(d).font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
            Text("Turtle works for you in the background, one task at a time, with an AI model that runs on this Mac. "
                 + "Nothing you write leaves your Mac unless you connect an online AI yourself.")
                .fixedSize(horizontal: false, vertical: true)
            Spacer()
            HStack {
                // 0.2 M5: a turtle saved on another Mac (Snapshots > Save a copy / Move) instead of a new one
                Button("Bring a Turtle from Another Mac...") { bringTurtle = true }
                Spacer()
                Button("Continue") { Task { await m.createFresh() } }.keyboardShortcut(.defaultAction)
            }
            .sheet(isPresented: $bringTurtle) {
                ImportTurtleSheet(shown: $bringTurtle).environmentObject(m)
            }
        case .existing(let orgs):
            Text("Turtle is already set up on this Mac.").font(.headline)
            Text("Keep it: your folder, tasks and settings stay exactly as they are, and this app keeps Turtle running. "
                 + "Or start fresh: everything from before moves into one backup folder (nothing is deleted) and setup "
                 + "starts as on a new Mac.")
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            ScrollView {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(orgs, id: \.path) { o in
                        Card {
                            HStack {
                                Image(systemName: "folder.fill").foregroundColor(.accentColor)
                                Text(Migration.tilde(o)).lineLimit(1).truncationMode(.middle)
                                Spacer()
                                if orgs.count > 1 { Button("Keep This Folder") { Task { await m.adopt(o) } } }
                            }
                        }
                    }
                }
            }
            .frame(maxHeight: 200)
            if let n = m.freshNote, !confirmFresh {
                Text(n).font(.callout).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            Text(DNAWords.bringAfterFresh).font(.caption).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Spacer()
            HStack {
                Spacer()
                Button("Start Fresh...") { confirmFresh = true }
                if orgs.count == 1, let o = orgs.first {
                    Button("Keep This Folder") { Task { await m.adopt(o) } }
                        .buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction)
                }
            }
        case .model:
            modelChoice
        case .ownServer(let name, _):
            let t = m.turtleName
            Text("\(t) is using a model from another app").font(.headline)
            Text("Right now \(t)'s AI model runs in \(Migration.appName(name)), which has to be open for \(t) to work. "
                 + "\(t) can run a model itself instead, including ones you already have on this Mac.")
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            Spacer()
            HStack {
                Spacer()
                Button(Migration.keepLabel(name)) { m.step = .background }
                Button("Choose a Model on This Mac") { m.step = .model }
                    .buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction)
            }
        case .working(let text):
            Text(text).font(.headline)
            if m.download != nil {
                DownloadRow()
                Text("This happens once. You can keep using your Mac.").font(.callout).foregroundColor(.secondary)
            } else if !m.setupItems.isEmpty {
                SetupChecklist(items: m.setupItems)
            } else {
                ProgressView().controlSize(.small)
            }
        case .background:
            let typed = m.nameDraft.trimmingCharacters(in: .whitespacesAndNewlines)
            let bad = !typed.isEmpty && Presenter.cleanName(typed) == nil
            let t = Presenter.cleanName(typed) ?? Presenter.defaultName
            Text("Almost done").font(.headline)
            VStack(alignment: .leading, spacing: 4) {
                Text("Give your turtle a name (optional)").font(.callout)
                TextField(Presenter.defaultName, text: $m.nameDraft)
                    .textFieldStyle(.roundedBorder).frame(width: 240)
                    .accessibilityLabel("Your turtle's name")
                    .task { await m.loadName() }
                Text(bad ? Presenter.nameRule : m.nameError ?? "You can change it later in Settings.")
                    .font(.caption).foregroundColor(bad || m.nameError != nil ? .red : .secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Toggle("Start \(t) when I log in", isOn: $m.config.startAtLogin)
            Text("\(t) keeps working on your tasks even when the panel is closed.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            Text("\(t) will tell you when a task is finished or needs you. macOS will ask once whether that's OK.")
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            Spacer()
            HStack {
                Spacer()
                Button("Finish") { Task { await m.finishSetup(notifications: true) } }.keyboardShortcut(.defaultAction)
                    .disabled(bad)
            }
        case .done:
            Text("\(m.turtleName) is ready").font(.headline)
            Text("\(m.turtleName) lives in the menu bar at the top right of your screen. Click the turtle and tell it what to do.")
                .fixedSize(horizontal: false, vertical: true)
            if m.needsApproval {
                Card(tint: .orange) {
                    Text(m.serviceNote).font(.callout).fixedSize(horizontal: false, vertical: true)
                    Button("Open Login Items") { m.service.openLoginItemsSettings() }
                }
            }
            Spacer()
            HStack { Spacer(); Button("Open \(m.turtleName)") { m.windows.closeSetup(); m.windows.showPanel(focusTask: true) }.keyboardShortcut(.defaultAction) }
        case .failed(let why):
            Text("Turtle couldn't finish setting up").font(.headline)
            Text(Presenter.setupProblem(why, folder: m.config.organismPath.map { Migration.tilde(URL(fileURLWithPath: $0)) } ?? "~/Turtle"))
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            DisclosureGroup("Show Details") {
                VStack(alignment: .leading, spacing: 6) {
                    Text(why).font(.caption).foregroundColor(.secondary).textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                    Button("Copy Details") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(why, forType: .string)
                    }.controlSize(.small)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .font(.callout)
            Spacer()
            HStack {
                Button("Quit") { NSApp.terminate(nil) }
                Spacer()
                Button("Try Again") { Task { await m.beginSetup() } }.keyboardShortcut(.defaultAction)
            }
        case .moveFirst:
            Text("Move Turtle to Applications").font(.headline)
            Text("Turtle is running from a temporary place (the disk image or Downloads). It needs to be in your Applications folder. Nothing has been changed yet.")
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            if let e = m.error { Text(e).font(.callout).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            Spacer()
            HStack {
                Spacer()
                Button("Quit") { NSApp.terminate(nil) }
                Button("Move to Applications") { m.moveToApplications() }.keyboardShortcut(.defaultAction)
            }
        }
    }

    /// Scrolls inside the fixed setup window: with Show All the found list is longer than the window (owner
    /// 2026-12-14: "clicking 'More' expands the model list but it is cut off").
    var modelChoice: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) { modelChoiceRows }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.trailing, 12)         // clear of the scroll bar
        }
    }

    @ViewBuilder var modelChoiceRows: some View {
        Text("Choose \(m.turtleName)'s AI model").font(.headline)
        if let r = m.recommendation {
            Card {
                Text(r.fits == false ? "Smallest model (needs more memory than this Mac has free for models)"
                                     : "Recommended for this Mac").font(.caption).foregroundColor(.secondary)
                Text("\(r.model.name ?? r.model.id)").font(.title3)
                Text(recommendationLine(r)).font(.caption).foregroundColor(.secondary)
                Button("Download and Use") { Task { await m.setupModel(r.model.id) } }
                    .buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction)
            }
        } else {
            ProgressView().controlSize(.small)
        }
        FoundModelsList(useLabel: "Use", expanded: m.previewFoundExpanded) { f in Task { await m.setupFound(f) } }
        HStack(spacing: 14) {
            Button("Look in a Folder...") { Task { await m.lookInFolder() } }.buttonStyle(.link)
            Button("Choose a File...") { Task { await m.setupImport() } }.buttonStyle(.link)
        }
        if let n = m.modelsNote { Text(n).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true) }
        if let e = m.error { Text(e).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
    }

    func recommendationLine(_ r: Recommendation) -> String {
        var parts: [String] = []
        if let f = r.model.forWhat, !f.isEmpty { parts.append("Good for " + f) }
        if let size = r.model.size { parts.append(String(format: "%.1f GB download", Double(size) / 1_073_741_824)) }
        if let why = r.why { parts.append(why) }
        return parts.joined(separator: " · ")
    }

}

/// A download in progress: bar, "1.2 of 5.3 GB · About 4 minutes left", and Cancel (what was downloaded is kept).
struct DownloadRow: View {
    @EnvironmentObject var m: AppModel
    var body: some View {
        if let p = m.download {
            VStack(alignment: .leading, spacing: 4) {
                ProgressView(value: p.fraction ?? 0)
                HStack {
                    Text(Presenter.downloadText(p)).font(.caption).foregroundColor(.secondary).monospacedDigit()
                    Spacer()
                    Button("Cancel") { m.cancelDownload() }
                        .controlSize(.small)
                        .disabled(m.downloadCancel == nil)
                }
            }
        }
    }
}

// MARK: - Turtle at work

/// The app icon's turtle crawling slowly across the card while a task runs (its legs step through the crawl frames
/// in Resources/Turtle); standing still at the start when Reduce Motion is on.
struct CrawlingTurtle: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    static let size: CGFloat = 24
    var body: some View {
        GeometryReader { g in
            if reduceMotion {
                TurtleMark(name: "crawl-0", size: Self.size).frame(maxWidth: .infinity, alignment: .leading)
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 8)) { tl in
                    let now = tl.date.timeIntervalSinceReferenceDate
                    let period = 16.0          // seconds for one crossing: a slow crawl
                    let t = now.truncatingRemainder(dividingBy: period * 2)
                    let forward = t < period
                    let f = forward ? t / period : (t - period) / period
                    let span = max(0, g.size.width - Self.size)
                    let x = forward ? span * f : span * (1 - f)
                    let step = Int(now * 5) % TurtleArt.crawlFrames       // five leg positions a second
                    let bob: CGFloat = step % 2 == 1 ? -0.6 : 0             // a small lift on each stride
                    TurtleMark(name: "crawl-\(step)", size: Self.size)
                        .scaleEffect(x: forward ? 1 : -1, y: 1)
                        .offset(x: x, y: bob)
                }
            }
        }
        .frame(height: Self.size)
        .accessibilityHidden(true)
    }
}

/// The other things the running step is doing, by what they are (the task it serves, notes it reads): folded under
/// "Details" so the headline stays one line (owner 2026-12-23: name the work, never "+1 more").
struct ActivityDetails: View {
    let items: [String]
    var body: some View {
        if !items.isEmpty {
            DisclosureGroup("Details") {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(items, id: \.self) { line in
                        Text(line).font(.caption).foregroundColor(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .font(.caption)
        }
    }
}

/// What Turtle is doing right now, step by step, and how long since it last did anything.
struct LiveView: View {
    @EnvironmentObject var m: AppModel
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let l = m.live, l.running == true {
                Text(Presenter.liveTitle(l)).font(.headline).lineLimit(3)
                    .help(l.activity?.task ?? l.request ?? "")
                if let t = l.activity?.task ?? l.request, ExpandableText.long(t) {
                    ExpandableText(text: t, lines: 0, font: .caption, label: "Your request")
                }
                ActivityDetails(items: (l.activity?.items ?? []).filter { !$0.isEmpty })
                CrawlingTurtle()
                let act = Presenter.activity(l, name: m.turtleName)
                Text(Presenter.liveMeta(l)).font(.caption).foregroundColor(.secondary)
                if let c = Presenter.contextLine(l) {
                    Text(c).font(.caption).foregroundColor(.secondary)
                }
                if act.stalled {
                    Label { Text(act.text).font(.callout).fixedSize(horizontal: false, vertical: true) } icon: {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundColor(.orange)
                    }
                } else if l.lastActivitySec == nil {
                    Text(act.text).font(.callout).foregroundColor(.secondary)
                }
                if l.kind == "image" {
                    if let p = l.progress, p.steps > 0 {
                        ProgressView(value: Double(p.step), total: Double(p.steps)) {
                            Text("Making the picture...").font(.callout)
                        }
                    } else {
                        Text("Getting the picture model ready...").font(.callout).foregroundColor(.secondary)
                    }
                    Text("This can take a few minutes.").font(.caption).foregroundColor(.secondary)
                } else {
                    if let a = l.model { ModelActivityView(activity: a) }
                    if l.preparing != true { LiveSteps(events: l.events ?? [], name: m.turtleName) }
                }
                Spacer(minLength: 0)
                HStack {
                    Spacer()
                    if let rq = m.runningRequest {
                        Button("Abandon Task") { m.askAbandon(rq, from: "watch") }
                            .help("Stop this task for good: \(m.turtleName) will not go back to it")
                    }
                    Button("Stop Task") { Task { await m.stopTask() } }
                }
            } else {
                Text("Nothing is running right now.").font(.headline)
                Text("When \(m.turtleName) starts a task, you can watch it here step by step.").foregroundColor(.secondary)
                Spacer()
            }
        }
        .padding(20)
        .frame(width: 480, height: 460, alignment: .topLeading)
        .modifier(AbandonConfirm(from: "watch"))
        .onDisappear { m.stopLive() }
    }
}

/// Abandon Task's question (0.1.8-test.7): abandon for good, or (when the words came from the task box) send them as
/// a new task after all. Shown only in the window that asked, and never in the menu-bar window: that window closes as
/// soon as the question takes the keyboard, taking the question with it, so its buttons could not be clicked (owner,
/// test.7). A question asked there is shown by the Turtle window instead (AppModel.askAbandon opens it).
struct AbandonConfirm: ViewModifier {
    @EnvironmentObject var m: AppModel
    @Environment(\.inPanelWindow) var inPanelWindow
    let from: String

    func body(content: Content) -> some View {
        let menuBar = from == "panel" && !inPanelWindow
        let shown = Binding<Bool>(get: { Presenter.showsAbandonQuestion(asked: m.abandonAsk?.from, here: from,
                                                                        menuBarWindow: menuBar) },
                                  set: { if !$0 && !menuBar && m.abandonAsk?.from == from { m.abandonAsk = nil } })
        return content.alert("Abandon this task?", isPresented: shown, presenting: m.abandonAsk) { a in
            Button("Abandon Task", role: .destructive) { Task { await m.abandon(a) } }
            if let typed = a.typed {
                Button("Send as a New Task") { m.abandonAsk = nil; Task { await m.submit(typed) } }
            }
            Button("Cancel", role: .cancel) { m.abandonAsk = nil }
        } message: { a in
            Text("\"\(Presenter.oneLine(a.asked, max: 120))\"\n\n\(m.turtleName) stops it now and will not go back to it, "
                 + "even after a restart. You can bring it back with Resume.")
        }
    }
}

/// Setup's last step, one row per thing being done: a tick when done, a bar when there is a real percentage.
struct SetupChecklist: View {
    let items: [SetupItem]
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(items) { it in
                HStack(alignment: .top, spacing: 8) {
                    Group {
                        switch it.state {
                        case .done: Image(systemName: "checkmark.circle.fill").foregroundColor(.green)
                        case .failed: Image(systemName: "exclamationmark.triangle.fill").foregroundColor(.orange)
                        case .doing: ProgressView().controlSize(.small)
                        case .waiting: Image(systemName: "circle").foregroundColor(.secondary)
                        }
                    }
                    .frame(width: 18)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(it.text).font(.callout).foregroundColor(it.state == .waiting ? .secondary : .primary)
                        if let p = it.progress, it.state == .doing {
                            ProgressView(value: p).frame(width: 260)
                        }
                        if let d = it.detail, !d.isEmpty {
                            Text(d).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
    }
}

/// What the local model is doing between the steps (owner 2026-12-14): loading with its real percentage, reading the
/// request with the engine's progress, the words as they are written and how fast, and why it is slow when memory
/// is the reason.
struct ModelActivityView: View {
    let activity: LiveState.ModelActivity
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let line = Presenter.modelLine(activity) {
                if let p = line.progress {
                    ProgressView(value: p) { Text(line.text).font(.callout) }
                } else {
                    HStack(spacing: 6) {
                        ProgressView().controlSize(.small)
                        Text(line.text).font(.callout)
                    }
                }
            }
            if let d = activity.detail, activity.phase == "loading" {
                Text(d).font(.caption).foregroundColor(.secondary)
            }
            if let t = activity.text, !t.isEmpty, ["thinking", "writing"].contains(activity.phase ?? "") {
                Text(t.suffix(320).trimmingCharacters(in: .whitespacesAndNewlines))
                    .font(.system(.caption, design: .monospaced))
                    .italic(activity.thinking == true)
                    .foregroundColor(.secondary)
                    .lineLimit(6).truncationMode(.head)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(8)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color.primary.opacity(0.05)))
                    .accessibilityLabel(activity.thinking == true ? "What the model is thinking" : "What the model is writing")
            }
            if let w = activity.slowWhy {
                Label { Text(w).font(.caption).fixedSize(horizontal: false, vertical: true) } icon: {
                    Image(systemName: "tortoise").foregroundColor(.secondary)
                }
            }
        }
    }
}

/// The step-by-step list of a running task: what the agent did and said in plain words; the commands it ran are
/// kept behind "Show Technical Steps" (UX round 3 M4).
struct LiveSteps: View {
    let events: [LiveState.Event]
    var name = Presenter.defaultName
    @State private var technical = false

    static func icon(_ e: LiveState.Event) -> String {
        if e.kind == "said" { return "text.bubble" }
        let t = e.text ?? ""
        if t.hasPrefix("Read ") { return "doc.text" }
        if t.hasPrefix("Wrote ") { return "square.and.pencil" }
        if t.hasPrefix("Edited ") { return "pencil" }
        if t.hasPrefix("Looked up ") { return "globe" }
        if t.hasPrefix("Searched") || t.hasPrefix("Looked through") { return "magnifyingglass" }
        if t.hasPrefix("Planned") { return "list.bullet" }
        return "hammer"
    }

    var body: some View {
        let shown = events.filter { technical || $0.kind != "command" }
        let hidden = events.count - events.filter { $0.kind != "command" }.count
        VStack(alignment: .leading, spacing: 6) {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 8) {
                        if shown.isEmpty {
                            Text("\(name)'s steps appear here as it works.").font(.callout).foregroundColor(.secondary)
                        }
                        ForEach(Array(shown.enumerated()), id: \.offset) { i, e in
                            HStack(alignment: .top, spacing: 8) {
                                Image(systemName: LiveSteps.icon(e)).foregroundColor(.secondary).frame(width: 16)
                                Text(e.text ?? "").font(.callout)
                                    .foregroundColor(e.kind == "command" ? .secondary : .primary)
                                    .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                            }
                            .id(i)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .onChangeOf(shown.count) { n in if n > 0 { proxy.scrollTo(n - 1, anchor: .bottom) } }
            }
            if hidden > 0 {
                Toggle(technical ? "Show Technical Steps" : "Show Technical Steps (\(hidden))", isOn: $technical)
                    .toggleStyle(.checkbox).font(.caption)
            }
        }
    }
}

// MARK: - models already on this Mac

/// Models other apps keep on this Mac (Hugging Face cache, LM Studio, Ollama, ...): friendly names, where they
/// came from on the detail line, the first three shown (no scroll inside a scroll; UX round 3 M1/M10).
struct FoundModelsList: View {
    @EnvironmentObject var m: AppModel
    var useLabel = "Use"
    let use: (FoundModel) -> Void
    @State private var all: Bool

    init(useLabel: String = "Use", expanded: Bool = false, use: @escaping (FoundModel) -> Void) {
        self.useLabel = useLabel
        self.use = use
        _all = State(initialValue: expanded)
    }

    var body: some View {
        // chat models only: draft, embedding and other helper files cannot be Main or Coding (C4)
        let found = FoundModel.chatOnly(m.foundModels)
        VStack(alignment: .leading, spacing: 6) {
            Text("Found on this Mac").font(.caption).foregroundColor(.secondary)
            if found.isEmpty {
                if m.lookingForModels {
                    HStack(spacing: 6) {
                        ProgressView().controlSize(.small)
                        Text("Looking for models you already have...").font(.callout).foregroundColor(.secondary)
                    }
                } else {
                    Text("None found in the usual places. Use Look in a Folder... if you keep models somewhere else.")
                        .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            } else {
                let rows = all ? found : Array(found.prefix(3))
                ForEach(rows) { f in
                    HStack(alignment: .top) {
                        VStack(alignment: .leading, spacing: 1) {
                            Text(f.displayName).font(.callout).lineLimit(1).truncationMode(.middle)
                            Text(f.detail).font(.caption).foregroundColor(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                            if let alt = f.runnableAlternative(in: found) {     // a copy of the same model that runs here
                                Button("Use the \(alt.format?.uppercased() ?? "other") copy instead") { use(alt) }
                                    .buttonStyle(.link).font(.caption).disabled(m.downloadCancel != nil)
                                    .help(alt.rawName)
                            }
                        }
                        .help(f.rawName)
                        Spacer()
                        if f.inUse(m.state?.model?.model) || (f.isServer && m.state?.model?.engine == "unsloth") {
                            Text("In use").font(.caption).foregroundColor(.secondary)
                        } else {
                            Button(useLabel) { use(f) }.controlSize(.small)
                                .disabled(!(f.runsHere ?? true) || m.downloadCancel != nil)
                        }
                    }
                }
                if found.count > 3 {
                    Button(all ? "Show Fewer" : "Show All (\(found.count))") { all.toggle() }
                        .buttonStyle(.link).font(.callout)
                }
            }
        }
    }
}

// MARK: - settings

struct SettingsView: View {
    @EnvironmentObject var m: AppModel
    @State private var cap = ""
    @State private var confirmRemove = false
    @State private var confirmFresh = false
    /// the one model picker (ModelPickerSheet), for the model in use or for "Models for each step"
    @State private var picker: PickerMode?

    var body: some View {
        // 0.2.2: Open in the Turtle window's safety line (or a notice) lands on the section it is about
        ScrollViewReader { proxy in
            settingsForm
                .onAppear { focus(proxy) }
                .onChangeOf(m.settingsFocus) { _ in focus(proxy) }
        }
    }

    func focus(_ proxy: ScrollViewProxy) {
        guard let f = m.settingsFocus else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
            withAnimation { proxy.scrollTo(f, anchor: .top) }
            m.settingsFocus = nil
        }
    }

    var settingsForm: some View {
        Form {
            Section("Name") {
                let typed = m.nameDraft.trimmingCharacters(in: .whitespacesAndNewlines)
                let bad = !typed.isEmpty && Presenter.cleanName(typed) == nil
                HStack {
                    TextField("Your turtle's name", text: $m.nameDraft, prompt: Text(Presenter.defaultName))
                        .onSubmit { if !bad { Task { await m.setTurtleName(m.nameDraft) } } }
                    Button("Save") { Task { await m.setTurtleName(m.nameDraft) } }
                        .uiProbe("name-save") {}
                        .disabled(bad || (Presenter.cleanName(typed) ?? Presenter.defaultName) == m.turtleName)
                }
                Text(bad ? Presenter.nameRule : m.nameError ?? "Shown in the Turtle window, notifications and messages. "
                     + "Leave it empty for \(Presenter.defaultName).")
                    .font(.caption).foregroundColor(bad || m.nameError != nil ? .red : .secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            PasswordSettingsSection()             // owner 2026-12-25: right under the turtle's name
            // 0.2.2 owner 2026-12-27: Snapshots and Safety live here (not as buttons in the Turtle window's header)
            Section("Snapshots") {
                SnapshotsView(embedded: true).uiProbe("settings-snapshots") {}
            }
            .id("settings-snapshots")
            Section("Safety") {
                SafetyView(embedded: true).uiProbe("settings-safety") {}
            }
            .id("settings-safety")
            FoldersSection()
            CapabilitiesSection()
            OneSection()
            AppsSection()
            MeshSection()
            ProjectsSection()
            ModelSection(picker: $picker)
            Section("Models for each step") {
                RosterList(picker: $picker)
            }
            FrontierModelsSection()
            PicturesSection()
            Section("Background") {
                Toggle("Start \(m.turtleName) when I log in", isOn: Binding(get: { m.config.startAtLogin },
                                                                   set: { v in Task { await m.setStartAtLogin(v) } }))
                if m.needsApproval {
                    HStack {
                        Text("Needs your OK in Login Items").font(.caption).foregroundColor(.secondary)
                        Spacer()
                        Button("Open Login Items") { m.service.openLoginItemsSettings() }.controlSize(.small)
                    }
                } else if !m.serviceNote.isEmpty {
                    Text(m.serviceNote).font(.caption).foregroundColor(.secondary)
                }
            }
            if let s = m.state, let line = Presenter.spendLine(s) {
                Section("Spending") {
                    Text(line).font(.callout)
                    HStack {
                        TextField("Limit in USD", text: $cap).frame(width: 120)
                        Button("Save") { Task { await m.setSpendCap(cap) } }
                    }
                }
            }
            UpdatesSection()
            Section("Where things are") {
                LabeledContent("Turtle folder") {
                    if let p = m.config.organismPath {
                        Button(Migration.tilde(URL(fileURLWithPath: p))) { m.reveal(path: p) }.buttonStyle(.link)
                    } else { Text("-") }
                }
            }
            Section {
                Button("Start Fresh...") { confirmFresh = true }
                Text("Moves \(m.turtleName)'s folder, tasks, history and this app's settings into one backup folder "
                     + "(nothing is deleted), then setup starts as on a new Mac.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                Text(DNAWords.bringAfterFresh)          // 0.2 M5: a turtle from another Mac comes in through setup
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                if let n = m.freshNote, !confirmFresh {
                    Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
                }
                Button("Remove Coherent Turtle...", role: .destructive) { confirmRemove = true }
            }
        }
        .formStyle(.grouped)
        .frame(width: 480, height: 680)
        .task { await m.loadName(reset: true); await m.loadAccess(); await m.loadModels() }
        .onAppear { openPickerIfAsked(m.showPicker) }
        .onChangeOf(m.showPicker) { v in openPickerIfAsked(v) }
        .sheet(isPresented: $confirmFresh) {
            StartFreshSheet(shown: $confirmFresh).environmentObject(m)
        }
        .sheet(item: $picker) { mode in
            ModelPickerSheet(mode: mode, close: { picker = nil }).environmentObject(m)
        }
        .confirmationDialog("Remove Coherent Turtle?", isPresented: $confirmRemove) {
            Button("Remove App, Keep Models and Folder") { Task { await m.remove(deleteModels: false, deleteOrganism: false) } }
            Button("Remove App and Move Models to Trash", role: .destructive) {
                Task { await m.remove(deleteModels: true, deleteOrganism: false) }
            }
            if m.config.createdByApp {
                Button("Remove Everything, Including the Turtle Folder", role: .destructive) {
                    Task { await m.remove(deleteModels: true, deleteOrganism: true) }
                }
            }
        } message: {
            Text("\(m.turtleName) stops and no longer starts when you log in. Then drag the app to the Trash.")
        }
    }

    /// Choose a Model... in the panel (AppModel.chooseModel): show the picker once, then clear the request.
    func openPickerIfAsked(_ asked: Bool) {
        guard asked else { return }
        m.showPicker = false
        picker = .use
    }
}

/// The text models Turtle may use, each with what it is for; Turtle picks one per step and switches between steps.
struct RosterList: View {
    @EnvironmentObject var m: AppModel
    /// Add a Model... opens the one model picker in its "add" mode (it shows why a model can't run here)
    @Binding var picker: PickerMode?
    var body: some View {
        let rows = m.roster?.textModels ?? []
        VStack(alignment: .leading, spacing: 6) {
            if rows.isEmpty {        // e.g. Turtle uses another app's model server (review m4)
                LabeledContent("Main model", value: m.modelInUse)
            }
            ForEach(Array(rows.enumerated()), id: \.element.id) { i, r in
                HStack {
                    VStack(alignment: .leading, spacing: 1) {
                        HStack(spacing: 6) {
                            Text(Presenter.friendlyName(m.modelNames[r.id] ?? r.id)).font(.callout).lineLimit(1)
                                .truncationMode(.middle).help(m.modelNames[r.id] ?? r.id)
                            if i == 0 && rows.count > 1 {
                                Text("Main").font(.caption2.weight(.semibold)).foregroundColor(Brand.teal)
                                    .padding(.horizontal, 5).padding(.vertical, 1)
                                    .background(Capsule().stroke(Brand.teal.opacity(0.6)))
                            }
                        }
                        Text(RosterList.detail(r)).font(.caption).foregroundColor(.secondary)
                    }
                    Spacer()
                    Picker("Used for", selection: Binding(get: { r.role ?? "general" },
                                                          set: { v in Task { await m.rosterChange(["role", r.id, v]) } })) {
                        Text(Presenter.roleName("general")).tag("general")
                        Text(Presenter.roleName("coding")).tag("coding")
                    }
                    .labelsHidden().frame(width: 170).controlSize(.small)
                    if rows.count > 1 {
                        Button("Remove") { Task { await m.rosterChange(["remove", r.id]) } }
                            .controlSize(.small)
                            .help("\(m.turtleName) stops using this model (the file stays on your Mac)")
                    }
                }
            }
            Button("Add a Model...") { picker = .addToRoster }.controlSize(.small)
            Text(RosterList.note(count: rows.count, switchSec: m.roster?.swaps?.medianSec, name: m.turtleName))
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    static func detail(_ r: Roster.Row) -> String {
        var parts: [String] = []
        if let mem = Presenter.memory(r.memMb) { parts.append(mem + " of memory") }
        if r.loaded == true { parts.append("loaded now") }
        if r.present == false { parts.append("file missing") }
        if let e = r.engine, !e.isEmpty { parts.append("runs on " + e) }
        return parts.joined(separator: " · ")
    }

    static func note(count: Int, switchSec: Double?, name: String = Presenter.defaultName) -> String {
        if count <= 1 { return "Add another model to let \(name) pick the best one for each step." }
        var t = "\(name) picks the right model for each step and keeps one loaded at a time."
        if let sec = switchSec, sec > 10 { t += String(format: " Switching models takes about %.0f s on this Mac.", sec) }
        return t
    }
}

/// Picture models: Turtle writes the description, unloads its text model, makes the picture, loads it back.
/// The models listed are the owner's own files found on this Mac (each copy by quant, size and where it is); a
/// download is offered only when none is found.
struct PicturesSection: View {
    @EnvironmentObject var m: AppModel

    static func getLabel(_ x: ImageModels.Row) -> String {
        let what = x.isLocal ? "Get Missing Parts" : "Get Model"
        guard let mem = Presenter.memory(x.missingMb) else { return what }
        return what + " (" + String(mem.dropFirst()) + ")"
    }

    static func caption(_ x: ImageModels.Row) -> String {
        if let why = x.cannotRun { return why }
        if let why = x.blocked { return "Can't be used: " + why + "." }
        var lead: String
        if x.isLocal {
            lead = x.ready == true ? "Everything it needs is on this Mac. "
                : x.gettable ? "Parts on this Mac are used; the missing ones are downloaded once. "
                : "A part it needs isn't on this Mac and can't be downloaded here. Get it with the app that downloaded this model (for example Unsloth), then open Settings again. "
        } else {
            lead = "No usable copy on this Mac. Parts already here are used; the rest is downloaded once. "
        }
        lead += "License: " + (x.licence ?? "see the model's page") + "."
        return lead
    }

    var body: some View {
        Section("Pictures") {
            if let note = m.imageModelsNote, m.imageModels.isEmpty {
                HStack(spacing: 6) {
                    if note.hasPrefix("Looking") { ProgressView().controlSize(.small) }
                    Text(note).font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            if let why = m.imageModelsCannotRun {
                Text(why).font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if let note = m.picturesNote {
                Text(note).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            let local = m.imageModels.filter { $0.isLocal }
            let offered = m.imageModels.filter { !$0.isLocal && $0.offer != false }
            // a model turned on earlier under the download's name keeps working with the files found here
            let earlier = m.imageModels.filter { !$0.isLocal && $0.ready == true && $0.id == m.imageModelInUse }
            let ready = local.filter { $0.ready == true && $0.cannotRun == nil } + earlier
            if !local.isEmpty {
                Picker("\(m.turtleName) makes pictures with", selection: Binding(
                    get: { m.imageModelInUse ?? "" },
                    set: { v in Task { await m.useImageModel(v.isEmpty ? nil : v) } })) {
                    Text("No pictures").tag("")
                    ForEach(ready) { x in Text(x.isLocal ? x.title : (x.name ?? x.id)).tag(x.id) }
                    if let cur = m.imageModelInUse, !ready.contains(where: { $0.id == cur }) {
                        Text("A model no longer on this Mac").tag(cur)
                    }
                }
                .disabled(ready.isEmpty && m.imageModelInUse == nil)
                Text(ready.isEmpty ? "Found on this Mac, but none can be used yet (see below)."
                     : "Found on this Mac (\(local.count)). Pick the one \(m.turtleName) uses; nothing is copied or downloaded.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            ForEach(local + offered) { x in
                VStack(alignment: .leading, spacing: 3) {
                    HStack {
                        Text(x.title).font(.callout).help(x.path ?? x.title).textSelection(.enabled)
                        Spacer()
                        if x.cannotRun != nil || x.blocked != nil {
                            EmptyView()
                        } else if !x.isLocal && x.ready == true {
                            Toggle("\(m.turtleName) can make pictures", isOn: Binding(
                                get: { m.imageModelInUse == x.id },
                                set: { on in Task { await m.useImageModel(on ? x.id : nil) } }))
                                .labelsHidden().toggleStyle(.switch).controlSize(.small)
                                .accessibilityLabel("\(m.turtleName) can make pictures with \(x.title)")
                        } else if x.ready != true && (x.gettable || !x.isLocal) {
                            Button(PicturesSection.getLabel(x)) {
                                Task { await m.getImageModel(x.id) }
                            }
                            .controlSize(.small).disabled(m.downloadCancel != nil)
                        }
                    }
                    if x.isLocal, let w = x.where_ {
                        Text(w).font(.caption).foregroundColor(.secondary).help(x.path ?? w)
                    }
                    ForEach(x.partLines, id: \.self) { line in
                        Text(line).font(.caption).foregroundColor(line.contains(": missing") ? .orange : .secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if m.downloadFor == "image" && m.downloadItem == x.id { DownloadRow() }
                    Text(PicturesSection.caption(x))
                        .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            if m.imageModelInUse != nil {
                Toggle("Make pictures faster (uses more memory)", isOn: Binding(
                    get: { (m.roster?.maxLoaded ?? 1) >= 2 },
                    set: { on in Task { await m.rosterChange(["max-loaded", on ? "2" : "1"]) } }))
                Text("Turned off, \(m.turtleName) pauses its thinking model while it makes a picture. Turned on, it keeps it "
                     + "loaded when this Mac has the memory.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

// MARK: - engine problem fixes (DESIGN_ENGINE_FIT_2 C1/C3/C5)

/// What helps when the model engine could not run the model: Choose Another Model, Use My Unsloth Server (when
/// Unsloth Studio's server answers here), and the free-memory hint with Try Again Now.
struct EngineFixButtons: View {
    @EnvironmentObject var m: AppModel
    let issue: EngineIssue
    var compact = false
    /// in Settings the model list is right there: no Choose Another Model button
    var inSettings = false

    var body: some View {
        let fixes = Presenter.engineFixes(fix: issue.fix, kind: issue.kind, unslothAvailable: !m.unslothServers.isEmpty,
                                          usingUnsloth: m.state?.model?.engine == "unsloth",
                                          unslothInstalled: m.unslothInstalled)
            .filter { !(inSettings && $0 == .chooseModel) }
        VStack(alignment: .leading, spacing: 4) {
            if fixes.contains(.freeMemory) {
                Text(Presenter.freeMemoryHint(name: m.turtleName)).font(.caption).foregroundColor(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if compact {
                HStack(spacing: 10) {
                    ForEach(fixes, id: \.self) { f in
                        Button(Presenter.engineFixLabel(f)) { Task { await m.engineFix(f) } }.disabled(m.busy != nil)
                    }
                }
                .font(.caption).buttonStyle(.link)
            } else {
                HStack(spacing: 8) {
                    ForEach(fixes, id: \.self) { f in
                        if f == fixes.first {
                            Button(Presenter.engineFixLabel(f)) { Task { await m.engineFix(f) } }
                                .buttonStyle(.borderedProminent).disabled(m.busy != nil)
                        } else {
                            Button(Presenter.engineFixLabel(f)) { Task { await m.engineFix(f) } }.disabled(m.busy != nil)
                        }
                    }
                }
                .controlSize(.small)
            }
            if let b = m.busy, b.contains("Unsloth") { Text(b).font(.caption).foregroundColor(.secondary) }
        }
    }
}

/// Turtle's own model isn't answering (the why is in the headline): Restart the Model, Choose Another Model, Try Now,
/// and Show Details (`organism model why`: state, the current engine log, what Turtle tried).
struct ModelDownButtons: View {
    @EnvironmentObject var m: AppModel
    @State private var open = false

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Button("Restart the Model") { Task { await m.restartModel() } }
                    .buttonStyle(.borderedProminent).disabled(m.busy != nil)
                Button(Presenter.engineFixLabel(.chooseModel)) { m.chooseModel() }
                Button("Try Now") { Task { await m.tryModelNow() } }.disabled(m.busy != nil)
            }
            .controlSize(.small)
            Button(open ? "Hide Details" : "Show Details") {
                open.toggle()
                if open { Task { await m.loadModelDetails() } }
            }
            .font(.caption).buttonStyle(.link)
            if let b = m.busy, b.contains("model") { Text(b).font(.caption).foregroundColor(.secondary) }
            if open {
                ScrollView {
                    Text(m.modelDetails ?? "Reading...").font(.system(size: 10, design: .monospaced))
                        .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 160).padding(6)
                .background(RoundedRectangle(cornerRadius: 5).fill(Color.primary.opacity(0.05)))
            }
        }
    }
}

// MARK: - start fresh

/// Start Fresh's confirm sheet: what moves (from `turtle start-fresh --dry-run`), models kept unless the box is
/// ticked, an optional reset of the app's macOS permissions, then the move and first-run setup.
struct StartFreshSheet: View {
    @EnvironmentObject var m: AppModel
    @Binding var shown: Bool
    // not private: the sheet is also built in Checks.swift (render-states), and a private stored property would make
    // the memberwise initializer private (as FailureDetails)
    @State var includeModels = false
    @State var resetPermissions = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Start Fresh?").font(.headline)
            Text("\(m.turtleName) stops, and everything listed here moves into one backup folder in your home folder. "
                 + "Nothing is deleted: move things back from there to undo. Then setup starts as on a new Mac.")
                .fixedSize(horizontal: false, vertical: true)
            if let p = m.freshPlan {
                ScrollView {
                    VStack(alignment: .leading, spacing: 3) {
                        ForEach(p.lines(home: m.homeURL), id: \.self) { line in
                            Text("• " + line).font(.callout).textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        if p.lines(home: m.homeURL).isEmpty {
                            Text("Nothing from an earlier setup was found.").font(.callout).foregroundColor(.secondary)
                        }
                        if let line = p.enginesLine {
                            Text(line).font(.callout).fixedSize(horizontal: false, vertical: true)
                        }
                        ForEach(p.refusedLines(home: m.homeURL), id: \.self) { line in
                            Text(line).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 170)
                if let b = p.backup {
                    Text("Into a new folder like \(Migration.tilde(URL(fileURLWithPath: b), home: m.homeURL)) (the exact name is shown when it is done)")
                        .font(.caption).foregroundColor(.secondary).textSelection(.enabled)
                }
            } else if let n = m.freshNote {
                Text(n).font(.callout).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            } else {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text("Looking for what would move...").font(.callout).foregroundColor(.secondary)
                }
            }
            Toggle("Also move downloaded models and engines", isOn: $includeModels).disabled(m.freshBusy)
            Text(FreshPlan.modelsLine(moved: includeModels, kept: m.freshPlan?.keptModels(home: m.homeURL), name: m.turtleName))
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            Toggle("Also reset macOS permissions for \(Brand.name)", isOn: $resetPermissions).disabled(m.freshBusy)
            Text("macOS forgets the permissions you gave \(Brand.name) under System Settings > Privacy & Security "
                 + "(for example access to Documents or Desktop) and asks again the next time they are needed.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            if m.freshBusy {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text("Stopping \(m.turtleName) and moving things. This can take a minute.").font(.callout)
                }
            } else if m.freshPlan != nil, let n = m.freshNote {
                Text(n).font(.callout).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                Spacer()
                Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction).disabled(m.freshBusy)
                Button("Start Fresh") {
                    Task {
                        let moved = await m.startFresh(includeModels: includeModels, resetPermissions: resetPermissions)
                        if moved {
                            shown = false
                            await m.showSetupAfterFresh()
                        }
                    }
                }
                .buttonStyle(.borderedProminent)
                .disabled(m.freshPlan == nil || m.freshBusy)
            }
        }
        .padding(20)
        .frame(width: 460)
        .task { await m.prepareFresh(includeModels: false) }
        .onChangeOf(includeModels) { v in Task { await m.prepareFresh(includeModels: v) } }
    }
}

extension AppModel {
    func importOrPick() async -> Bool {
        guard let u = chooseModelFile() else { return false }
        return await importModel(u)
    }
}

extension View {
    /// onChange that runs on macOS 13 and uses the two-value form where it exists (the one-value form is deprecated
    /// on macOS 14).
    @ViewBuilder func onChangeOf<V: Equatable>(_ value: V, perform: @escaping (V) -> Void) -> some View {
        if #available(macOS 14.0, *) {
            onChange(of: value) { _, new in perform(new) }
        } else {
            onChange(of: value, perform: perform)
        }
    }
}

/// Settings > Updates: the version, Check for Updates..., the daily check (Sparkle; Updater.swift).
struct UpdatesSection: View {
    @ObservedObject private var updater = Updater.shared

    var body: some View {
        Section("Updates") {
            LabeledContent("Version") { Text(Updater.versionLine).foregroundColor(.secondary) }
            if updater.enabled {
                Toggle("Check for updates every day", isOn: Binding(get: { updater.automaticallyChecks },
                                                                    set: { updater.automaticallyChecks = $0 }))
                HStack {
                    Button(updater.available.map { "Update Available (\($0))..." } ?? "Check for Updates...") { updater.check() }
                    Spacer()
                }
                Text("Updating keeps your Turtle folder, models and settings. A task that is running stops for the "
                     + "update and carries on after it.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                if let p = updater.problem {
                    Text(p).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
                }
            } else {
                Text("This copy can't update itself. Download the newest version from the Coherent Turtle page.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// 0.2.5-test.3 (owner 2026-12-31: "can't see my full prompt, and no way to expand"): the person's words in a row or
/// the working card, cut to a few lines with More / Less. lines 0 = folded away behind a "Your request" link.
struct ExpandableText: View {
    let text: String
    var full: String? = nil
    var lines: Int = 2
    var font: Font = .callout
    var label: String? = nil
    @State private var open = false

    static func long(_ t: String) -> Bool { t.count > 110 || t.contains("\n") }

    var body: some View {
        let whole: String = (full?.isEmpty == false ? full! : text)
        VStack(alignment: .leading, spacing: 2) {
            if open {
                Text(whole).font(font).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
            } else if lines > 0 {
                Text(text).font(font).lineLimit(lines)
            }
            if ExpandableText.long(whole) || whole != text {
                Button(open ? "Less" : (label ?? "More")) { open.toggle() }
                    .font(.caption).buttonStyle(.link)
                    .accessibilityLabel(open ? "Show less of the request" : "Show the whole request")
            }
        }
    }
}
