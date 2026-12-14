import AppKit
import SwiftUI
import TurtleCore

// MARK: - pieces

struct MoodIcon: View {
    let mood: Mood
    var body: some View {
        switch mood {
        case .resting: Image(systemName: "tortoise")
        case .working: Image(systemName: "tortoise.fill")
        case .needsYou: Image(systemName: "exclamationmark.bubble.fill")      // menu-bar images are one colour: a shape
        case .problem: Image(systemName: "exclamationmark.triangle.fill")
        }
    }
}

struct MoodPill: View {
    let mood: Mood
    var paused = false
    var text: String { Presenter.pill(mood, paused: paused) }
    var color: Color {
        switch mood {
        case .resting: return .secondary
        case .working: return .green
        case .needsYou: return .orange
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
    @FocusState private var taskFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            header
            if m.config.firstRunDone || m.preview {
                taskBox
                current
                ForEach(m.state.map(Presenter.openDecisions) ?? []) { d in DecisionCard(d: d) }
                requests
                results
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
        .onAppear { if m.focusTask { taskFocused = true; m.focusTask = false } }
        .onChange(of: m.focusTask) { v in if v { taskFocused = true; m.focusTask = false } }
    }

    var header: some View {
        HStack(alignment: .center) {
            Image(systemName: "tortoise.fill").font(.title2).foregroundColor(.accentColor)
            VStack(alignment: .leading, spacing: 1) {
                Text("Turtle").font(.headline)
                if let n = m.state?.name, n != "Turtle" { Text(n).font(.caption).foregroundColor(.secondary) }
            }
            Spacer()
            MoodPill(mood: m.mood, paused: m.state?.paused == true)
        }
    }

    var taskBox: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .bottom, spacing: 8) {
                TextField("What should Turtle do?", text: $m.taskText, axis: .vertical)
                    .textFieldStyle(.plain)
                    .lineLimit(1...5)
                    .focused($taskFocused)
                    .onSubmit { Task { await m.send() } }
                    .padding(10)
                    .background(RoundedRectangle(cornerRadius: 9).fill(Color(nsColor: .textBackgroundColor)))
                    .overlay(RoundedRectangle(cornerRadius: 9).stroke(Color.primary.opacity(taskFocused ? 0.35 : 0.15)))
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

    var current: some View {
        Card(tint: m.mood == .problem && m.error == nil ? .red : .clear) {
            Text(Presenter.headline(m.state, error: nil)).font(.subheadline)
                .fixedSize(horizontal: false, vertical: true)
            if let n = m.state?.now {
                CrawlingTurtle()
                HStack {
                    if let s = Presenter.since(n.minutes) { Text(s).font(.caption).foregroundColor(.secondary) }
                    Spacer()
                    Button("Watch") { m.windows.showLive() }.controlSize(.small)
                    Button("Stop this task") { Task { await m.stopTask() } }.controlSize(.small)
                }
            } else if m.mood == .problem && m.state?.loopRunning == false {
                Button("Start Turtle") { Task { await m.startTurtle() } }.buttonStyle(.borderedProminent).controlSize(.small)
            } else if Presenter.needsModel(m.state?.waitingOn) {
                Button("Use a Model on This Mac...") { m.windows.showSettings() }.buttonStyle(.borderedProminent).controlSize(.small)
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
            Text("Recent results").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
            let rs = m.state?.results ?? []
            if rs.isEmpty {
                Text("Finished tasks appear here.").font(.callout).foregroundColor(.secondary).padding(.vertical, 4)
            } else {
                ScrollView {
                    VStack(spacing: 2) { ForEach(rs) { r in ResultRow(r: r) } }
                }
                .frame(minHeight: min(CGFloat(rs.count) * 52, 260), maxHeight: 260)
            }
        }
    }

    /// What you asked, newest first; stays here until it is done (a done one links to its result).
    @ViewBuilder var requests: some View {
        let rows = m.feed
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                Text("You asked").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
                ForEach(rows) { r in RequestRow(r: r) }
            }
        }
    }

    var footer: some View {
        HStack(spacing: 14) {
            Button { Task { await m.togglePause() } } label: {
                Label(m.state?.paused == true ? "Resume" : "Pause",
                      systemImage: m.state?.paused == true ? "play.fill" : "pause.fill")
            }
            Button { m.openFolder() } label: { Label("Folder", systemImage: "folder") }
            Spacer()
            Menu {
                Button("Settings...") { m.windows.showSettings() }
                Button("Advanced...") { Task { await m.openAdvanced() } }
                if Updater.shared.enabled { Button("Check for Updates...") { Updater.shared.check() } }
                Divider()
                Button("Quit Turtle") { m.quit() }
            } label: { Image(systemName: "ellipsis.circle") }
            .menuStyle(.borderlessButton)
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
        default: return ("clock", m.state?.waitingOn != nil ? .orange : .secondary)
        }
    }
    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: icon.0).foregroundColor(icon.1).padding(.top, 1)
            VStack(alignment: .leading, spacing: 2) {
                Text(r.asked ?? "").font(.callout).lineLimit(2)
                Text(Presenter.requestMeta(r, waitingOn: m.state?.waitingOn)).font(.caption).foregroundColor(.secondary)
            }
            Spacer(minLength: 4)
            if let img = r.image { Thumbnail(path: img).onTapGesture { m.open(path: img) } }
            if r.state == "working" {
                Button { m.windows.showLive() } label: { Image(systemName: "eye") }
                    .buttonStyle(.borderless).help("Watch Turtle at work").accessibilityLabel("Watch Turtle at work")
            }
            if let t = r.turnId, let res = m.state?.results?.first(where: { $0.turnId == t }), let o = res.open {
                Button { m.open(path: o) } label: { Image(systemName: "arrow.up.forward.square") }
                    .buttonStyle(.borderless).help(Presenter.openLabel(res)).accessibilityLabel(Presenter.openLabel(res))
            }
        }
        .padding(.vertical, 4).padding(.horizontal, 6)
    }
}

struct ResultRow: View {
    @EnvironmentObject var m: AppModel
    let r: AppState.TurnResult
    @State private var hover = false

    var meta: String {
        var parts: [String] = []
        let word = Presenter.outcomeText(r.outcome)
        if !Presenter.isGood(r.outcome) && !(r.title ?? "").hasPrefix(word) { parts.append(word) }
        let ago = Presenter.ago(r.endedAt)
        if !ago.isEmpty { parts.append(ago) }
        return parts.joined(separator: " · ")
    }

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: Presenter.isGood(r.outcome) ? "checkmark.circle.fill" : "minus.circle.fill")
                .foregroundColor(Presenter.isGood(r.outcome) ? .green : .secondary)
                .padding(.top, 1)
            VStack(alignment: .leading, spacing: 2) {
                Text(r.title ?? r.asked ?? "").font(.callout).lineLimit(2)
                Text(meta).font(.caption).foregroundColor(.secondary)
            }
            Spacer(minLength: 4)
            if let img = r.image { Thumbnail(path: img).onTapGesture { m.open(path: img) } }
            if let o = r.open {
                Button { m.open(path: o) } label: { Image(systemName: "arrow.up.forward.square") }
                    .help(Presenter.openLabel(r)).accessibilityLabel(Presenter.openLabel(r))
                Button { m.reveal(path: o) } label: { Image(systemName: "folder") }
                    .help("Show in Finder").accessibilityLabel("Show in Finder")
            }
        }
        .buttonStyle(.borderless)
        .padding(.vertical, 6).padding(.horizontal, 6)
        .background(RoundedRectangle(cornerRadius: 7).fill(Color.primary.opacity(hover ? 0.06 : 0)))
        .onHover { hover = $0 }
    }
}

/// A small picture from a file (loaded once; nothing shown if it cannot be read).
struct Thumbnail: View {
    let path: String
    var size: CGFloat = 36
    static let cache = NSCache<NSString, NSImage>()
    static func load(_ path: String) -> NSImage? {
        if let i = cache.object(forKey: path as NSString) { return i }
        guard let full = NSImage(contentsOfFile: path) else { return nil }
        let t = NSImage(size: NSSize(width: 96, height: 96))       // decode once, keep a small copy
        t.lockFocus()
        full.draw(in: NSRect(x: 0, y: 0, width: 96, height: 96))
        t.unlockFocus()
        cache.setObject(t, forKey: path as NSString)
        return t
    }
    var body: some View {
        if let img = Thumbnail.load(path) {
            Image(nsImage: img).resizable().aspectRatio(contentMode: .fill).frame(width: size, height: size)
                .clipShape(RoundedRectangle(cornerRadius: 5)).accessibilityLabel("Picture")
                .help("Open the picture")
        }
    }
}

struct DecisionCard: View {
    @EnvironmentObject var m: AppModel
    let d: AppState.Decision
    var body: some View {
        Card(tint: .orange) {
            Label { Text("Turtle needs your decision").foregroundStyle(.primary) } icon: {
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

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(spacing: 12) {
                Image(systemName: "tortoise.fill").font(.system(size: 34)).foregroundColor(.accentColor)
                Text("Coherent Turtle").font(.title).bold()
            }
            content
        }
        .padding(28)
        .frame(width: 540, height: 520, alignment: .topLeading)
    }

    @ViewBuilder var content: some View {
        switch m.step {
        case .welcome:
            Text("Turtle works for you in the background, one task at a time, with an AI model that runs on this Mac. "
                 + "Nothing you write leaves your Mac unless you connect an online AI yourself.")
                .fixedSize(horizontal: false, vertical: true)
            Spacer()
            HStack { Spacer(); Button("Continue") { Task { await m.createFresh() } }.keyboardShortcut(.defaultAction) }
        case .existing(let orgs):
            Text("Turtle is already set up on this Mac.").font(.headline)
            Text("Keep using it: your folder, notes and settings stay exactly as they are. From now on this app keeps Turtle running.")
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            ForEach(orgs, id: \.path) { o in
                Card {
                    HStack {
                        Image(systemName: "folder.fill").foregroundColor(.accentColor)
                        Text(Migration.tilde(o))
                        Spacer()
                        Button("Use this one") { Task { await m.adopt(o) } }.keyboardShortcut(.defaultAction)
                    }
                }
            }
            Spacer()
            HStack {
                Text("Starting fresh creates a new, empty Turtle folder. Your current folder is not touched.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                Spacer()
                Button("Start fresh instead") { Task { await m.createFresh() } }
            }
        case .model:
            modelChoice
        case .ownServer(let name, _):
            Text("Turtle is using a model from another app").font(.headline)
            Text("Right now Turtle's AI model runs in \(Migration.appName(name)), which has to be open for Turtle to work. "
                 + "Turtle can run a model itself instead, including ones you already have on this Mac.")
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            Spacer()
            HStack {
                Button(Migration.keepLabel(name)) { m.step = .background }
                Spacer()
                Button("Choose a Model on This Mac") { m.step = .model }
                    .buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction)
            }
        case .working(let text):
            Text(text).font(.headline)
            if let p = m.download {
                ProgressView(value: p.fraction ?? 0)
                Text(progressText(p)).font(.caption).foregroundColor(.secondary)
                Text("This happens once. You can keep using your Mac.").font(.callout).foregroundColor(.secondary)
            } else {
                ProgressView().controlSize(.small)
            }
        case .background:
            Text("Almost done").font(.headline)
            Toggle("Start Turtle when I log in", isOn: $m.config.startAtLogin)
            Text("Turtle keeps working on your tasks even when the panel is closed.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            Text("Turtle will tell you when a task is finished or needs you. macOS will ask once whether that's OK.")
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            Spacer()
            HStack { Spacer(); Button("Finish") { Task { await m.finishSetup(notifications: true) } }.keyboardShortcut(.defaultAction) }
        case .done:
            Text("Turtle is ready").font(.headline)
            Text("Turtle lives in the menu bar at the top right of your screen. Click the turtle and tell it what to do.")
                .fixedSize(horizontal: false, vertical: true)
            if m.needsApproval {
                Card(tint: .orange) {
                    Text(m.serviceNote).font(.callout).fixedSize(horizontal: false, vertical: true)
                    Button("Open Login Items") { m.service.openLoginItemsSettings() }
                }
            }
            Spacer()
            HStack { Spacer(); Button("Open Turtle") { m.windows.closeSetup(); m.windows.showPanel(focusTask: true) }.keyboardShortcut(.defaultAction) }
        case .failed(let why):
            Text("Turtle couldn't finish setting up").font(.headline)
            Text(Presenter.setupProblem(why)).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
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
            Text("Turtle is running from a temporary place (the disk image or Downloads). Drag \(Brand.name) into your Applications folder, then open it from there. Nothing has been changed yet.")
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            Spacer()
            HStack { Spacer(); Button("Quit") { NSApp.terminate(nil) }.keyboardShortcut(.defaultAction) }
        }
    }

    @ViewBuilder var modelChoice: some View {
        Text("Choose Turtle's AI model").font(.headline)
        if let r = m.recommendation {
            Card {
                Text("Recommended for this Mac").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
                Text("\(r.model.name ?? r.model.id)").font(.title3)
                Text(recommendationLine(r)).font(.caption).foregroundColor(.secondary)
                Button("Download and use") { Task { await m.setupModel(r.model.id) } }
                    .buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction)
            }
        } else {
            ProgressView().controlSize(.small)
        }
        FoundModelsList(maxHeight: 120) { f in Task { await m.setupFound(f) } }
        HStack(spacing: 14) {
            Button("Look in a Folder...") { Task { await m.lookInFolder() } }.buttonStyle(.link)
            Button("Choose a File...") { Task { await m.setupImport() } }.buttonStyle(.link)
        }
        if let e = m.error { Text(e).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
    }

    func recommendationLine(_ r: Recommendation) -> String {
        var parts: [String] = []
        if let f = r.model.forWhat, !f.isEmpty { parts.append("Good for " + f) }
        if let size = r.model.size { parts.append(String(format: "%.1f GB download", Double(size) / 1_073_741_824)) }
        if let why = r.why { parts.append(why) }
        return parts.joined(separator: " · ")
    }

    func progressText(_ p: DownloadProgress) -> String {
        let got = String(format: "%.1f", Double(p.progress) / 1_073_741_824)
        if let t = p.total { return "\(got) of \(String(format: "%.1f", Double(t) / 1_073_741_824)) GB" }
        return "\(got) GB"
    }
}

// MARK: - Turtle at work

/// A small turtle crawling slowly across the card while a task runs; still when Reduce Motion is on.
struct CrawlingTurtle: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    var body: some View {
        GeometryReader { g in
            if reduceMotion {
                Image(systemName: "tortoise.fill").foregroundColor(.green).frame(maxWidth: .infinity, alignment: .leading)
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 8)) { tl in
                    let period = 16.0          // seconds for one crossing: a slow crawl
                    let t = tl.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: period * 2)
                    let forward = t < period
                    let f = forward ? t / period : (t - period) / period
                    let span = max(0, g.size.width - 22)
                    let x = forward ? span * f : span * (1 - f)
                    let bob = sin(tl.date.timeIntervalSinceReferenceDate * 3) * 0.8
                    Image(systemName: "tortoise.fill").foregroundColor(.green)
                        .scaleEffect(x: forward ? 1 : -1, y: 1)
                        .offset(x: x, y: bob)
                }
            }
        }
        .frame(height: 16)
        .accessibilityHidden(true)
    }
}

/// What Turtle is doing right now, step by step, and how long since it last did anything.
struct LiveView: View {
    @EnvironmentObject var m: AppModel
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let l = m.live, l.running == true {
                Text(l.asked ?? "Working").font(.headline).lineLimit(3)
                CrawlingTurtle()
                let act = Presenter.activity(l)
                HStack {
                    Text([Presenter.since(l.minutes).map { "Working " + $0 }, l.steps.map { "\($0) steps" }]
                            .compactMap { $0 }.joined(separator: " · "))
                        .font(.caption).foregroundColor(.secondary)
                    Spacer()
                }
                Text(act.text).font(.callout).foregroundColor(act.stalled ? .orange : .secondary)
                    .fixedSize(horizontal: false, vertical: true)
                if l.kind == "image" {
                    Text("Making a picture: the main model is unloaded while the picture model runs, then loaded again.")
                        .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                ScrollViewReader { proxy in
                    ScrollView {
                        VStack(alignment: .leading, spacing: 8) {
                            ForEach(Array((l.events ?? []).enumerated()), id: \.offset) { i, e in
                                HStack(alignment: .top, spacing: 8) {
                                    Image(systemName: e.kind == "said" ? "text.bubble" : "hammer")
                                        .foregroundColor(.secondary).frame(width: 16)
                                    Text(e.text ?? "").font(e.kind == "said" ? .callout : .callout.monospaced())
                                        .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                                }
                                .id(i)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .onChange(of: l.events?.count ?? 0) { n in if n > 0 { proxy.scrollTo(n - 1, anchor: .bottom) } }
                }
                HStack {
                    Spacer()
                    Button("Stop this task") { Task { await m.stopTask() } }
                }
            } else {
                Text("Nothing is running right now.").font(.headline)
                Text("When Turtle starts a task, you can watch it here step by step.").foregroundColor(.secondary)
                Spacer()
            }
        }
        .padding(20)
        .frame(width: 480, height: 460, alignment: .topLeading)
        .onDisappear { m.stopLive() }
    }
}

// MARK: - models already on this Mac

/// Models other apps keep on this Mac (Hugging Face cache, LM Studio, Ollama, ...), grouped by where they came from.
struct FoundModelsList: View {
    @EnvironmentObject var m: AppModel
    var maxHeight: CGFloat
    let use: (FoundModel) -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Models already on this Mac").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
            if m.foundModels.isEmpty {
                Text(m.lookingForModels ? "Looking..." : "None found in the usual places. Use Look in a Folder... "
                     + "if you keep models somewhere else.")
                    .font(.callout).foregroundColor(.secondary)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(FoundModel.grouped(m.foundModels), id: \.source) { g in
                            Text(g.source).font(.caption.weight(.semibold)).foregroundColor(.secondary)
                            ForEach(g.models) { f in
                                HStack {
                                    VStack(alignment: .leading, spacing: 1) {
                                        Text(f.displayName).font(.callout).lineLimit(1).truncationMode(.middle)
                                        Text(f.detail).font(.caption).foregroundColor(.secondary)
                                    }
                                    Spacer()
                                    if f.inUse(m.state?.model?.model) {
                                        Text("In use").font(.caption).foregroundColor(.secondary)
                                    } else {
                                        Button("Use") { use(f) }.controlSize(.small).disabled(!(f.runsHere ?? true))
                                    }
                                }
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: maxHeight)
            }
        }
    }
}

// MARK: - settings

struct SettingsView: View {
    @EnvironmentObject var m: AppModel
    @State private var cap = ""
    @State private var confirmRemove = false

    var body: some View {
        Form {
            Section("Models Turtle can use") {
                LabeledContent("Main model", value: m.modelInUse)
                RosterList()
                FoundModelsList(maxHeight: 140) { f in Task { _ = await m.useFound(f) } }
                HStack {
                    Button("Look in a Folder...") { Task { await m.lookInFolder() } }
                    Button("Choose a File...") { Task { _ = await m.importOrPick() } }
                    if let r = m.recommendation, r.model.id != m.state?.model?.model {
                        Button("Download \(r.model.name ?? r.model.id)") { Task { _ = await m.useModel(r.model.id) } }
                    }
                }
                if let p = m.download { ProgressView(value: p.fraction ?? 0) }
                if let e = m.error { Text(e).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            }
            PicturesSection()
            Section("Background") {
                Toggle("Start Turtle when I log in", isOn: Binding(get: { m.config.startAtLogin },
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
            Section("Where things are") {
                LabeledContent("Turtle folder") {
                    if let p = m.config.organismPath {
                        Button(Migration.tilde(URL(fileURLWithPath: p))) { m.reveal(path: p) }.buttonStyle(.link)
                    } else { Text("-") }
                }
            }
            Section {
                Button("Remove Coherent Turtle...", role: .destructive) { confirmRemove = true }
            }
        }
        .formStyle(.grouped)
        .frame(width: 480, height: 620)
        .task { await m.loadModels() }
        .confirmationDialog("Remove Coherent Turtle?", isPresented: $confirmRemove) {
            Button("Remove, keep my models and folder") { Task { await m.remove(deleteModels: false, deleteOrganism: false) } }
            Button("Remove and move downloaded models to the Trash", role: .destructive) {
                Task { await m.remove(deleteModels: true, deleteOrganism: false) }
            }
            if m.config.createdByApp {
                Button("Remove, and move models and the Turtle folder to the Trash", role: .destructive) {
                    Task { await m.remove(deleteModels: true, deleteOrganism: true) }
                }
            }
        } message: {
            Text("Turtle stops and no longer starts at log-in. Then drag the app to the Trash.")
        }
    }
}

/// The text models Turtle may use, each with what it is for; Turtle picks one per step and switches between steps.
struct RosterList: View {
    @EnvironmentObject var m: AppModel
    var body: some View {
        let rows = m.roster?.textModels ?? []
        VStack(alignment: .leading, spacing: 6) {
            ForEach(rows) { r in
                HStack {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(m.modelNames[r.id] ?? r.id).font(.callout).lineLimit(1).truncationMode(.middle)
                        Text(RosterList.detail(r)).font(.caption).foregroundColor(.secondary)
                    }
                    Spacer()
                    Picker("Used for", selection: Binding(get: { r.role ?? "general" },
                                                          set: { v in Task { await m.rosterChange(["role", r.id, v]) } })) {
                        Text(Presenter.roleName("general")).tag("general")
                        Text(Presenter.roleName("coding")).tag("coding")
                    }
                    .labelsHidden().frame(width: 170).controlSize(.small)
                    Button { Task { await m.rosterChange(["remove", r.id]) } } label: { Image(systemName: "minus.circle") }
                        .buttonStyle(.borderless).disabled(rows.count <= 1)
                        .help("Turtle stops using this model (the file stays)").accessibilityLabel("Stop using this model")
                }
            }
            let addable = m.models.filter { $0.here == true && !(m.roster?.has($0.id) ?? false) }
            if !addable.isEmpty {
                Menu("Also Use...") {
                    ForEach(addable) { x in Button(x.name ?? x.id) { Task { await m.addToRoster(x.id) } } }
                }
                .controlSize(.small).fixedSize()
            }
            Text(RosterList.note(count: rows.count, switchSec: m.roster?.swaps?.medianSec))
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    static func detail(_ r: Roster.Row) -> String {
        var parts: [String] = []
        if let mem = Presenter.memory(r.memMb) { parts.append(mem + " of memory") }
        if r.loaded == true { parts.append("loaded now") }
        if r.present == false { parts.append("file missing") }
        return parts.joined(separator: " · ")
    }

    static func note(count: Int, switchSec: Double?) -> String {
        if count <= 1 { return "Add another model to let Turtle pick the best one for each step." }
        var t = "Turtle picks a model for each step (coding models for building and fixing) and keeps one in memory "
        t += "at a time, switching between steps and grouping steps that use the same model."
        if let sec = switchSec { t += String(format: " A switch takes about %.0f s here.", sec) }
        return t
    }
}

/// Picture models: Turtle writes the description, unloads its text model, makes the picture, loads it back.
struct PicturesSection: View {
    @EnvironmentObject var m: AppModel

    static func getLabel(_ x: ImageModels.Row) -> String {
        guard let mem = Presenter.memory(x.missingMb) else { return "Get It" }
        return "Get It (" + String(mem.dropFirst()) + ")"
    }

    static func caption(_ x: ImageModels.Row) -> String {
        if let why = x.cannotRun { return why }
        let lead = x.ready == true ? "Found on this Mac. " : "Parts already on this Mac are used; the rest is downloaded once. "
        return lead + "Licence: " + (x.licence ?? "see the model's page") + "."
    }

    var body: some View {
        Section("Pictures") {
            if let note = m.imageModelsNote, m.imageModels.isEmpty {
                Text(note).font(.callout).foregroundColor(.secondary)
            }
            ForEach(m.imageModels) { x in
                VStack(alignment: .leading, spacing: 3) {
                    HStack {
                        Text(x.name ?? x.id).font(.callout)
                        Spacer()
                        if x.cannotRun != nil {
                            EmptyView()
                        } else if x.ready == true {
                            Toggle("Turtle can make pictures", isOn: Binding(
                                get: { m.roster?.has(x.id) ?? false },
                                set: { on in Task { await m.rosterChange(on ? ["add", x.id, "image"] : ["remove", x.id]) } }))
                                .labelsHidden().toggleStyle(.switch).controlSize(.small)
                                .accessibilityLabel("Turtle can make pictures with \(x.name ?? x.id)")
                        } else {
                            Button(PicturesSection.getLabel(x)) {
                                Task { await m.getImageModel(x.id) }
                            }
                            .controlSize(.small).disabled(m.download != nil)
                        }
                    }
                    Text(PicturesSection.caption(x))
                        .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            Toggle("Keep the main model loaded while making a picture", isOn: Binding(
                get: { (m.roster?.maxLoaded ?? 1) >= 2 },
                set: { on in Task { await m.rosterChange(["max-loaded", on ? "2" : "1"]) } }))
            Text("Off: Turtle unloads the main model for each picture and loads it again after (less memory). "
                 + "On: faster, needs more memory; Turtle still unloads it when memory is short.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }
}

extension AppModel {
    func importOrPick() async -> Bool {
        guard let u = chooseModelFile() else { return false }
        return await importModel(u)
    }
}
