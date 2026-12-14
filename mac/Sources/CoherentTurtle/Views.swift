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
    var text: String {
        switch mood {
        case .resting: return "Resting"
        case .working: return "Working"
        case .needsYou: return "Needs you"
        case .problem: return "Problem"
        }
    }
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
            MoodPill(mood: m.mood)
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
        Card(tint: m.mood == .problem ? .red : .clear) {
            Text(Presenter.headline(m.state, error: nil)).font(.subheadline)
                .fixedSize(horizontal: false, vertical: true)
            if let n = m.state?.now {
                HStack {
                    if let s = Presenter.since(n.minutes) { Text(s).font(.caption).foregroundColor(.secondary) }
                    Spacer()
                    Button("Stop this task") { Task { await m.stopTask() } }.controlSize(.small)
                }
            } else if m.mood == .problem && m.state?.loopRunning == false {
                Button("Start Turtle") { Task { await m.startTurtle() } }.controlSize(.small)
            }
            if m.needsApproval {
                HStack {
                    Text("Allow Turtle in Login Items to keep it running.").font(.caption).foregroundColor(.secondary)
                    Spacer()
                    Button("Open Settings") { m.service.openLoginItemsSettings() }.controlSize(.small)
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

struct ResultRow: View {
    @EnvironmentObject var m: AppModel
    let r: AppState.TurnResult
    @State private var hover = false

    var meta: String {
        var parts: [String] = []
        if !Presenter.isGood(r.outcome) { parts.append(Presenter.outcomeText(r.outcome)) }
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
            if let o = r.open {
                Button { m.open(path: o) } label: { Image(systemName: "arrow.up.forward.square") }
                    .help(Presenter.openLabel(r)).accessibilityLabel(Presenter.openLabel(r))
                Button { m.reveal(path: o) } label: { Image(systemName: "magnifyingglass") }
                    .help("Show in Finder").accessibilityLabel("Show in Finder")
            }
        }
        .buttonStyle(.borderless)
        .padding(.vertical, 6).padding(.horizontal, 6)
        .background(RoundedRectangle(cornerRadius: 7).fill(Color.primary.opacity(hover ? 0.06 : 0)))
        .onHover { hover = $0 }
    }
}

struct DecisionCard: View {
    @EnvironmentObject var m: AppModel
    let d: AppState.Decision
    var body: some View {
        Card(tint: .orange) {
            Label("Turtle needs your decision", systemImage: "questionmark.bubble.fill")
                .font(.caption).foregroundColor(.orange)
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
    let choices: [(id: String, label: String)]
    let pick: (String) -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(choices.enumerated()), id: \.offset) { _, c in
                Button(c.label) { pick(c.id) }.controlSize(.small)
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
            Spacer(minLength: 0)
        }
        .padding(28)
        .frame(width: 520, height: 440, alignment: .topLeading)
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
            Text("Keep using it: your folder, notes and settings stay as they are. This app runs it from now on.")
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            ForEach(orgs, id: \.path) { o in
                Card {
                    HStack {
                        Image(systemName: "folder.fill").foregroundColor(.accentColor)
                        Text(Migration.tilde(o)).font(.body.monospaced())
                        Spacer()
                        Button("Use this one") { Task { await m.adopt(o) } }.keyboardShortcut(.defaultAction)
                    }
                }
            }
            Spacer()
            HStack { Spacer(); Button("Start fresh instead") { Task { await m.createFresh() } } }
        case .model:
            modelChoice
        case .ownServer(let name, let url):
            Text("Your Turtle uses its own model server.").font(.headline)
            Text("It runs on \(url) (\(name)). Keep it, or let Turtle run the model itself: then you no longer need to start that server.")
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            Spacer()
            HStack {
                Button("Run models without it...") { Task { await m.setupImport() } }
                Spacer()
                Button("Keep my server") { m.step = .background }.keyboardShortcut(.defaultAction)
            }
        case .working(let text):
            Text(text).font(.headline)
            if let p = m.download {
                ProgressView(value: p.fraction ?? 0)
                Text(progressText(p)).font(.caption).foregroundColor(.secondary)
            } else {
                ProgressView().controlSize(.small)
            }
        case .background:
            Text("Almost done").font(.headline)
            Toggle("Start Turtle when I log in", isOn: $m.config.startAtLogin)
            Text("Turtle tells you when a task is finished or when it needs you. macOS asks once whether that is allowed.")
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
            Text("Something went wrong").font(.headline)
            Text(why).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
            Spacer()
            HStack { Spacer(); Button("Try again") { Task { await m.beginSetup() } } }
        }
    }

    @ViewBuilder var modelChoice: some View {
        Text("Choose the model Turtle thinks with").font(.headline)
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
        Button("Use a model I already have...") { Task { await m.setupImport() } }.buttonStyle(.link)
        if let e = m.error { Text(e).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
    }

    func recommendationLine(_ r: Recommendation) -> String {
        var parts: [String] = []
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

// MARK: - settings

struct SettingsView: View {
    @EnvironmentObject var m: AppModel
    @State private var cap = ""
    @State private var confirmRemove = false

    var body: some View {
        Form {
            Section("Model") {
                LabeledContent("In use", value: Presenter.modelLine(m.state?.model))
                HStack {
                    Button("Change model...") { Task { _ = await m.importOrPick() } }
                    if let r = m.recommendation, r.model.id != m.state?.model?.model {
                        Button("Use \(r.model.name ?? r.model.id)") { Task { _ = await m.useModel(r.model.id) } }
                    }
                }
                if let p = m.download { ProgressView(value: p.fraction ?? 0) }
            }
            Section("Background") {
                Toggle("Start Turtle when I log in", isOn: Binding(get: { m.config.startAtLogin },
                                                                   set: { v in Task { await m.setStartAtLogin(v) } }))
                if !m.serviceNote.isEmpty { Text(m.serviceNote).font(.caption).foregroundColor(.secondary) }
                LabeledContent("Runs as", value: m.config.serviceMode == "login-item" ? "Login item" :
                                m.config.serviceMode == "launch-agent" ? "Launch agent" : "When you open the app")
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
                LabeledContent("Turtle folder", value: m.config.organismPath.map { Migration.tilde(URL(fileURLWithPath: $0)) } ?? "-")
                LabeledContent("Toolkit", value: "inside this app")
                if let f = m.config.migratedFrom { LabeledContent("Moved from", value: Migration.tilde(URL(fileURLWithPath: f))) }
            }
            Section {
                Button("Remove Coherent Turtle...", role: .destructive) { confirmRemove = true }
            }
        }
        .formStyle(.grouped)
        .frame(width: 460, height: 520)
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

extension AppModel {
    func importOrPick() async -> Bool {
        guard let u = chooseModelFile() else { return false }
        return await importModel(u)
    }
}
