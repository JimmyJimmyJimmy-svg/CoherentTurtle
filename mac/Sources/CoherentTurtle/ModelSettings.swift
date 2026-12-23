import SwiftUI
import TurtleCore

// Settings > Model (0.1.7 M2): the model in use (badge, size, context, fit) with Unload and Change...; the advisor's
// words when it has measured a better setup for this Mac; the downloaded models (Use, Delete...); the model finder.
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
    @Binding var finderShown: Bool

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
                ModelLine(row: c, showWhy: true)
                Spacer()
                HStack(spacing: 6) {
                    // the toolkit refuses while a task uses the model; the button says so before that
                    let busy = m.state?.now != nil
                    Button("Unload") { Task { await m.unloadModel() } }
                        .controlSize(.small).disabled(busy || c.source == "server")
                        .help(busy ? "Turtle is working on a task with this model; unload it when the task ends."
                              : "Stop the model now: its memory goes back to your apps. The next task loads it again.")
                    Button("Change...") { finderShown = true }.controlSize(.small)
                }
            }
        } else {
            HStack {
                Text(m.finder == nil ? (m.finderNote ?? "Reading the models...") : "No model yet.")
                    .font(.callout).foregroundColor(.secondary)
                Spacer()
                Button("Find Models...") { finderShown = true }.controlSize(.small)
            }
        }
    }
}

struct DownloadedModelsSection: View {
    @EnvironmentObject var m: AppModel
    @Binding var finderShown: Bool
    @Binding var plan: DeletePlan?

    var body: some View {
        Section("Downloaded models") {
            let rows = m.finder?.downloaded ?? []
            if rows.isEmpty {
                Text("None yet.").font(.callout).foregroundColor(.secondary)
            }
            ForEach(rows) { r in
                HStack(alignment: .top) {
                    ModelLine(row: r)
                    Spacer()
                    if r.inUse {
                        Text("In use").font(.caption).foregroundColor(.secondary)
                    } else {
                        Button("Use") { Task { _ = await m.useModel(r.id) } }
                            .controlSize(.small).disabled(!r.fit.runs || m.downloadCancel != nil)
                            .help(r.fit.runs ? "" : (r.fit.why ?? ""))
                        Button(r.source == "imported" ? "Forget..." : "Delete...") {
                            Task { plan = await m.deletePlan(r.id) }
                        }
                        .controlSize(.small).disabled(!r.deletable)
                    }
                }
            }
            Button("Find Models...") { finderShown = true }.controlSize(.small)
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

/// Find models: search, filters, rows grouped by family with the fit badge; models other apps keep on this Mac
/// below (used where they are, never copied).
struct ModelFinderSheet: View {
    @EnvironmentObject var m: AppModel
    @Binding var shown: Bool
    // not private: Views.swift and Checks.swift build this sheet (a private stored property makes the init private)
    @State var search = ""
    @State var fitsOnly = true
    @State var tag = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Find models").font(.headline)
                Spacer()
                Button("Done") { shown = false }.keyboardShortcut(m.modelPathDraft.isEmpty ? .defaultAction : nil)
            }
            TextField("Search by name or family", text: $search).textFieldStyle(.roundedBorder)
            HStack {
                Toggle("Fits this Mac", isOn: $fitsOnly).toggleStyle(.checkbox)
                Spacer()
                Picker("Show", selection: $tag) {
                    Text("All").tag("")
                    Text("Coding").tag("coding")
                    Text("Small").tag("small")
                }
                .pickerStyle(.segmented).labelsHidden().frame(width: 200)
            }
            if m.downloadFor == "model" { DownloadRow() }
            ScrollView { list.padding(.trailing, 6) }
        }
        .padding(18).frame(width: 560, height: 600)
    }

    @ViewBuilder var list: some View {
        let rows = ModelFinder.filter(m.finder?.rows ?? [], search: search, fitsOnly: fitsOnly, tag: tag.isEmpty ? nil : tag)
        VStack(alignment: .leading, spacing: 12) {
            if rows.isEmpty {
                Text(fitsOnly ? "No model here matches that and fits this Mac. Turn off Fits this Mac to see all."
                     : "No model matches that.")
                    .font(.callout).foregroundColor(.secondary)
            }
            ForEach(ModelFinder.groups(rows)) { g in
                VStack(alignment: .leading, spacing: 8) {
                    Text(g.label).font(.caption.weight(.semibold)).foregroundColor(.secondary)
                    ForEach(g.rows) { r in finderRow(r) }
                }
            }
            Divider()
            FoundModelsList(useLabel: "Use") { f in Task { if await m.useFound(f) { shown = false } } }
            HStack {
                Button("Choose a File...") { Task { if await m.importOrPick() { shown = false } } }
                Button("Look in a Folder...") { Task { await m.lookInFolder() } }
            }
            .controlSize(.small)
            ModelPathField { Task { if await m.importTyped() { shown = false } } }
            if let e = m.error { Text(e).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            Text("Models from other apps and files you choose are used where they are and are not tested by Turtle.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    func finderRow(_ r: ModelFinder.Row) -> some View {
        HStack(alignment: .top) {
            ModelLine(row: r, showWhy: true)
            Spacer()
            if let label = r.actionLabel {
                Button(label) { Task { if await m.useModel(r.id) { shown = false } } }
                    .controlSize(.small).disabled(!r.fit.runs || m.downloadCancel != nil)
            } else {
                Text("In use").font(.caption).foregroundColor(.secondary)
            }
        }
    }
}
