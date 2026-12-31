import SwiftUI
import TurtleCore

// Settings > Model (0.1.7 M2, one picker 0.1.8): the model in use (badge, size, the context it runs at, fit) with
// Unload and Change...; the advisor's words when it has measured a better setup for this Mac. Change... opens the
// one model picker (ModelPickerSheet): recommended models, the models on this Mac (Use, Delete...), other apps.
// No fixed "Download <model>" button: a download is offered only when it makes the result better (no model, the
// model in use does not fit, or a measured gain), from `organism model finder --json` (core/model/finder.py).

/// Our own neutral family badge: a coloured tile with the family's initial (no brand logos without permission).
struct FamilyBadge: View {
    let badge: ModelFinder.Badge
    var size: CGFloat = 22
    static let tones: [Color] = [Brand.teal, .blue, .orange, .purple, .pink, .indigo, .green, .brown]

    var color: Color { badge.tone >= 0 ? FamilyBadge.tones[badge.tone % FamilyBadge.tones.count] : .gray }

    var body: some View {
        Text(badge.initial)
            .font(.system(size: size * 0.55, weight: .semibold, design: .rounded))
            .foregroundColor(.white)
            .frame(width: size, height: size)
            .background(RoundedRectangle(cornerRadius: size * 0.27).fill(color))
            .help(badge.label)
            .accessibilityLabel(badge.label)
    }
}

/// "Fits this Mac" / "Tight fit" / "Won't fit", coloured; the reason on hover.
struct FitChip: View {
    let fit: ModelFinder.Fit
    var color: Color {
        switch fit.state {
        case "fits": return .green
        case "tight": return .orange
        case "wont_fit": return .red
        default: return .secondary
        }
    }
    var body: some View {
        Text(fit.label)
            .font(.caption2.weight(.semibold)).foregroundColor(color)
            .padding(.horizontal, 6).padding(.vertical, 1)
            .background(Capsule().stroke(color.opacity(0.6)))
            .help(fit.why ?? "")
            .fixedSize()
    }
}

/// One model: badge, name, the facts line, the fit chip, and labels for test and untested models.
struct ModelLine: View {
    let row: ModelFinder.Row
    var showWhy = false

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            FamilyBadge(badge: row.badge)
            VStack(alignment: .leading, spacing: 2) {
                Text(Presenter.friendlyName(row.name)).font(.callout).lineLimit(1).truncationMode(.middle)
                    .help(row.name)
                HStack(spacing: 6) {
                    FitChip(fit: row.fit)
                    Text(ModelLine.facts(row)).font(.caption).foregroundColor(.secondary).lineLimit(1)
                }
                if showWhy && row.fit.state != "fits", let why = row.fit.why, !why.isEmpty {
                    Text(why).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    static func facts(_ r: ModelFinder.Row) -> String {
        var p = [r.badge.label]
        if !r.detail.isEmpty { p.append(r.detail) }
        if r.experimental == true { p.append("test model") }
        if !r.isTested { p.append("not tested by Turtle") }
        return p.joined(separator: " · ")
    }
}

/// The advisor (A3) or the fit rule, only when changing would help: its words and one button.
struct SuggestionCard: View {
    @EnvironmentObject var m: AppModel
    let s: ModelFinder.Suggestion

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label(s.why == "advisor" ? "A better setup for this Mac" : "Suggested for this Mac",
                  systemImage: "lightbulb").font(.callout.weight(.semibold))
            if let t = s.text {
                Text(t).font(.callout).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                if let id = s.id {
                    // a measured setup names its context; the fit rule's pick keeps following this Mac's fit
                    Button(s.buttonLabel) {
                        Task { _ = await m.useModel(id, context: s.why == "advisor" ? s.startContext : nil) }
                    }
                        .controlSize(.small).disabled(m.downloadCancel != nil)
                }
                if let gb = s.downloadGb, s.here != true {
                    Text(String(format: "%.1f GB download", gb)).font(.caption).foregroundColor(.secondary)
                }
            }
            Text("Turtle never switches by itself.").font(.caption).foregroundColor(.secondary)
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.accentColor.opacity(0.08)))
    }
}

/// The advisor's note when nothing needs changing but it has something to say (small steps; bigger windows here).
struct AdvisorNote: View {
    let advice: ModelFinder.Advice
    var body: some View {
        if advice.advice == "small_steps", let t = advice.text {
            Label(t, systemImage: "tortoise").font(.caption).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

struct ModelSection: View {
    @EnvironmentObject var m: AppModel
    /// set to .use to open the model picker (SettingsView presents it)
    @Binding var picker: PickerMode?

    var body: some View {
        Section("Model") {
            if let issue = Presenter.engineIssue(m.state) {
                // the chosen model could not run: the engine's own words, and the fixes besides choosing another
                Text("The model could not run. The model engine said: \(issue.line)")
                    .font(.caption).foregroundColor(.orange).fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                EngineFixButtons(issue: issue, compact: true, inSettings: true)
            }
            current
            if let s = m.finder?.suggestion { SuggestionCard(s: s) }
            if let a = m.finder?.advice { AdvisorNote(advice: a) }
            if m.downloadFor == "model" { DownloadRow() }
            if let n = m.modelsNote {
                Text(n).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if let e = m.error { Text(e).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
        }
    }

    @ViewBuilder var current: some View {
        if let c = m.finder?.current {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 3) {
                    ModelLine(row: c, showWhy: true)
                    if let line = ModelFinder.contextLine(c.fit, inUse: c.context) {
                        Text(line).font(.caption.weight(.semibold)).padding(.leading, 30)
                    }
                    if let g = c.contextGuard {
                        Text(ModelFinder.guardLine(g)).font(.caption).foregroundColor(.orange)
                            .fixedSize(horizontal: false, vertical: true).padding(.leading, 30)
                        Button("Reset to normal") { Task { await m.resetContext() } }
                            .controlSize(.small).padding(.leading, 30)
                            .help("Use the normal context again from the next task. Turtle checks memory first and "
                                  + "says so if other apps still need it.")
                            .uiProbe("model.context.reset") { Task { await m.resetContext() } }
                    }
                }
                Spacer()
                HStack(spacing: 6) {
                    // the toolkit refuses while a task uses the model; the button says so before that
                    let busy = m.state?.now != nil
                    Button("Unload") { Task { await m.unloadModel() } }
                        .controlSize(.small).disabled(busy || c.source == "server")
                        .help(busy ? "Turtle is working on a task with this model; unload it when the task ends."
                              : "Stop the model now: its memory goes back to your apps. The next task loads it again.")
                    Button("Change...") { picker = .use }.controlSize(.small)
                }
            }
        } else {
            HStack {
                Text(m.finder == nil ? (m.finderNote ?? "Reading the models...") : "No model yet.")
                    .font(.callout).foregroundColor(.secondary)
                Spacer()
                Button("Find Models...") { picker = .use }.controlSize(.small)
            }
        }
    }
}

/// sheet(item:) needs an Identifiable value.
struct PlanBox: Identifiable {
    let plan: DeletePlan
    var id: String { plan.id }
}

struct DeleteModelSheet: View {
    @EnvironmentObject var m: AppModel
    let plan: DeletePlan
    let close: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(plan.action == "forget" ? "Forget this model?" : "Delete this model?").font(.headline)
            Text(plan.sentence).font(.callout).fixedSize(horizontal: false, vertical: true)
            HStack {
                Spacer()
                Button(plan.ok ? "Cancel" : "OK") { close() }.keyboardShortcut(.cancelAction)
                if plan.ok {
                    Button(plan.confirmLabel, role: .destructive) {
                        let id = plan.id
                        close()
                        Task { await m.deleteModel(id) }
                    }
                    .keyboardShortcut(.defaultAction)
                }
            }
        }
        .padding(20).frame(width: 420)
    }
}

/// What the model picker does with a model: use it now (Settings > Model, Choose a Model...), or add it to
/// "Models for each step".
enum PickerMode: String, Identifiable {
    case use, addToRoster
    var id: String { rawValue }
}

/// The one model picker (0.1.8): models recommended for this Mac (Turtle's list and trusted Hugging Face
/// accounts, one size each, with the context each runs at here), the models on this Mac, and a model another app
/// is serving. Opened from Settings > Model, Choose a Model..., the engine fixes and "Models for each step".
struct ModelPickerSheet: View {
    @EnvironmentObject var m: AppModel
    let mode: PickerMode
    let close: () -> Void
    // not private: Checks.swift builds this sheet (a private stored property makes the init private)
    @State var search = ""
    @State var showAll = false
    @State var deletePlan: DeletePlan?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            TextField("Search by name or account", text: $search).textFieldStyle(.roundedBorder)
            if m.downloadFor == "model" { DownloadRow() }
            if let e = m.error { Text(e).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            ScrollView { content.padding(.trailing, 6) }
        }
        .padding(18).frame(width: 580, height: 640)
        .onAppear {
            Task { await m.loadUnsloth() }
            Task { await m.refreshHub() }
        }
        .sheet(item: Binding(get: { deletePlan.map { PlanBox(plan: $0) } }, set: { deletePlan = $0?.plan })) { box in
            DeleteModelSheet(plan: box.plan) { deletePlan = nil }.environmentObject(m)
        }
    }

    var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(mode == .use ? "Choose a model" : "Add a model for the steps").font(.headline)
                Spacer()
                Button("Done") { close() }.keyboardShortcut(.defaultAction)
            }
            Text("Each model shows the context it will run at on this Mac.")
                .font(.caption).foregroundColor(.secondary)
            ForEach(m.finder?.hubNotes ?? [], id: \.self) { n in
                Text(n).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if m.hubLooking {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text("Looking up models on Hugging Face...").font(.caption).foregroundColor(.secondary)
                }
            }
        }
    }

    var rows: [ModelFinder.Row] {
        ModelFinder.filter(m.finder?.rows ?? [], search: search, fitsOnly: false, tag: nil)
    }

    @ViewBuilder var content: some View {
        VStack(alignment: .leading, spacing: 14) {
            if m.finder == nil {
                Text(m.finderNote ?? "Reading the models...").font(.callout).foregroundColor(.secondary)
            }
            recommended
            Divider()
            onThisMac
            if mode == .use && !m.unslothServers.isEmpty {
                Divider()
                otherApp
            }
        }
    }

    @ViewBuilder var recommended: some View {
        let get = ModelFinder.toGet(rows)
        VStack(alignment: .leading, spacing: 10) {
            Text("Recommended for this Mac").font(.subheadline.weight(.semibold))
            if get.runs.isEmpty {
                Text(search.isEmpty ? "No other model to download fits this Mac." : "No model to download matches that.")
                    .font(.callout).foregroundColor(.secondary)
            }
            ForEach(get.runs) { r in
                PickerModelRow(row: r, mode: mode, close: close, askDelete: askDelete)
            }
            if !get.wontRun.isEmpty {
                Toggle("Show models that don't fit (\(get.wontRun.count))", isOn: $showAll).toggleStyle(.checkbox)
                    .font(.caption)
                if showAll {
                    ForEach(get.wontRun) { r in
                        PickerModelRow(row: r, mode: mode, close: close, askDelete: askDelete)
                    }
                }
            }
        }
    }

    @ViewBuilder var onThisMac: some View {
        let here = rows.filter { $0.isHere }
        VStack(alignment: .leading, spacing: 10) {
            Text("On this Mac").font(.subheadline.weight(.semibold))
            if here.isEmpty {
                Text(search.isEmpty ? "No model downloaded yet." : "No model on this Mac matches that.")
                    .font(.callout).foregroundColor(.secondary)
            }
            ForEach(here) { r in
                PickerModelRow(row: r, mode: mode, close: close, askDelete: askDelete)
            }
            if mode == .use {
                FoundModelsList(useLabel: "Use") { f in Task { if await m.useFound(f) { close() } } }
            } else {
                FoundModelsList(useLabel: "Add") { f in Task { if await m.addFoundToRoster(f) { close() } } }
            }
            HStack {
                Button("Choose a File...") {
                    Task {
                        var ok = false
                        if mode == .use { ok = await m.importOrPick() } else { ok = await m.addFileToRoster() }
                        if ok { close() }
                    }
                }
                Button("Look in a Folder...") { Task { await m.lookInFolder() } }
            }
            .controlSize(.small)
            Text("Models from other apps and files you choose are used where they are and are not tested by Turtle.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder var otherApp: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Running in another app").font(.subheadline.weight(.semibold))
            ForEach(m.unslothServers) { u in
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(Presenter.friendlyName(u.name ?? "Unsloth Studio")).font(.callout).lineLimit(1)
                            .truncationMode(.middle)
                        Text("Served by Unsloth Studio. Keep it open while Turtle works.")
                            .font(.caption).foregroundColor(.secondary)
                    }
                    Spacer()
                    if m.state?.model?.engine == "unsloth" {
                        Text("In use").font(.caption).foregroundColor(.secondary)
                    } else {
                        Button("Use") { Task { await m.useUnsloth() } }
                            .controlSize(.small).disabled(m.busy != nil)
                    }
                }
            }
        }
    }

    func askDelete(_ id: String) {
        Task { deletePlan = await m.deletePlan(id) }
    }
}

/// One model in the picker: the model line, the context it runs at here, who made it, and its buttons.
struct PickerModelRow: View {
    @EnvironmentObject var m: AppModel
    let row: ModelFinder.Row
    let mode: PickerMode
    let close: () -> Void
    let askDelete: (String) -> Void

    var body: some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 3) {
                ModelLine(row: row, showWhy: true)
                if let line = ModelFinder.contextLine(row.fit) {
                    Text(line).font(.caption.weight(.semibold))
                        .foregroundColor(row.fit.runs ? .primary : .secondary).padding(.leading, 30)
                }
                if let src = row.sourceLine {
                    Text(src).font(.caption).foregroundColor(.secondary).padding(.leading, 30)
                }
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 4) {
                if row.here { hereActions } else { getActions }
            }
        }
    }

    /// Models to download: Download and Use (and the other sizes), or a note in the steps picker.
    @ViewBuilder var getActions: some View {
        if mode == .addToRoster {
            Text("Download it first").font(.caption).foregroundColor(.secondary)
        } else {
            if row.fit.runs {
                Button("Download and Use") { Task { if await m.useModel(row.id) { close() } } }
                    .controlSize(.small).disabled(m.downloadCancel != nil)
            }
            if let others = row.otherSizes, !others.isEmpty {
                Menu("Other sizes") {
                    ForEach(others) { o in
                        Button(o.label) { Task { if await m.useModel(o.id) { close() } } }
                            .disabled(!o.runs || m.downloadCancel != nil)
                    }
                }
                .controlSize(.small).fixedSize()
            }
        }
    }

    /// Models on this Mac: Use (or In use) and Delete.../Forget..., or Add in the steps picker.
    @ViewBuilder var hereActions: some View {
        if mode == .addToRoster {
            if m.roster?.has(row.id) == true {
                Text("Added").font(.caption).foregroundColor(.secondary)
            } else {
                Button("Add") { Task { await m.addToRoster(row.id); if m.error == nil { close() } } }
                    .controlSize(.small).disabled(!row.fit.runs)
                    .help(row.fit.runs ? "" : (row.fit.why ?? ""))
            }
        } else if row.inUse {
            Text("In use").font(.caption).foregroundColor(.secondary)
        } else {
            HStack(spacing: 6) {
                Button("Use") { Task { if await m.useModel(row.id) { close() } } }
                    .controlSize(.small).disabled(!row.fit.runs || m.downloadCancel != nil)
                    .help(row.fit.runs ? "" : (row.fit.why ?? ""))
                Button(row.source == "imported" ? "Forget..." : "Delete...") { askDelete(row.id) }
                    .controlSize(.small).disabled(!row.deletable)
            }
        }
    }
}
