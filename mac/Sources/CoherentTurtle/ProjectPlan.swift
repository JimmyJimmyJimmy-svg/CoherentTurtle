import AppKit
import SwiftUI
import TurtleCore

// 0.1.7 M4 (owner directive D): Start a project = describe it, Turtle plans it and suggests a turtle per part, you
// confirm. Every button runs one toolkit command (`organism mesh plan ... --json`, core/mesh/draft.py; DraftCommands in
// TurtleCore); the plan, its checks and the suggestions are the toolkit's, shown as they come. The old form is kept
// behind "Edit details..." / "Fill in myself".

enum PlanCall {
    static func run<T: Decodable>(_ t: Toolkit, _ args: [String], as: T.Type,
                                  timeout: TimeInterval = 120) async -> (T?, String?) {
        let r = await t.run(args, timeout: timeout, env: ["TURTLE_APP_VERSION": Mesh.appVersion])
        let (v, e) = Toolkit.decodeReply(r, as: T.self)
        if v == nil { return (nil, DraftFlow.plain(e)) }
        return (v, nil)
    }
}

/// The edits file `plan confirm --edits` reads (a temporary file, removed after Confirm). Off the main actor: a
/// plain enum (Xcode 16: View types are main-actor).
enum PlanEditsFile {
    static func write(_ e: DraftEdits, id: String) -> URL? {
        guard let data = e.json() else { return nil }
        let u = FileManager.default.temporaryDirectory.appendingPathComponent("turtle-plan-edits-\(id).json")
        do { try data.write(to: u, options: .atomic) } catch { return nil }
        return u
    }

    static func remove(_ u: URL?) {
        if let u = u { try? FileManager.default.removeItem(at: u) }
    }
}

struct PlanProjectSheet: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var pm: ProjectsModel
    @Binding var shown: Bool
    let started: (String) -> Void
    @State var text: String
    @State var useFolder = false
    @State var folder: URL?
    @State var draft: ProjectDraft?
    /// the person's copy of the plan (name, purpose, parts), filled once per ready draft
    @State var name: String
    @State var purpose: String
    @State var parts: [DraftEditable]
    @State var filledFor: String?
    @State var manual = false
    @State var problem: String?
    @State var busy = false
    let sample: Bool

    init(pm: ProjectsModel, shown: Binding<Bool>, sample: ProjectDraft? = nil, sampleText: String = "",
         started: @escaping (String) -> Void) {
        self.pm = pm
        self._shown = shown
        self.started = started
        self.sample = sample != nil || !sampleText.isEmpty
        _text = State(initialValue: sampleText)
        _draft = State(initialValue: sample)
        _name = State(initialValue: sample?.draft?.name ?? "")
        _purpose = State(initialValue: sample?.draft?.purpose ?? "")
        _parts = State(initialValue: DraftFlow.editable(sample?.draft))
        _filledFor = State(initialValue: sample.map { $0.id + $0.status })
    }

    var screen: DraftScreen { draft.map { $0.screen } ?? .describe }

    /// changes while a draft is planning (or its tries change), so polling restarts only when it should
    var pollKey: String {
        guard let d = draft, d.screen == .planning else { return "" }
        return d.id + "-\(d.tries)"
    }

    var body: some View {
        if manual {
            StartProjectSheet(pm: pm, shown: $shown, name: name, purpose: purpose, started: started)
        } else {
            VStack(alignment: .leading, spacing: 12) {
                stage
                if let p = problem {
                    Text(p).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(20)
            .frame(width: screen == .ready || screen == .confirmed ? 620 : 520)
            .task { await resume() }
            .task(id: pollKey) { await poll() }
        }
    }

    @ViewBuilder var stage: some View {
        switch screen {
        case .describe, .dropped: describeStage
        case .planning: planningStage
        case .ready: readyStage
        case .needsFix: needsFixStage
        case .confirmed: confirmedStage
        }
    }

    // MARK: describe

    var trimmed: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    var describeStage: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Start a project").font(.title2).bold()
            Text("What do you want to make?").font(.headline)
            TextEditor(text: $text).font(.body).frame(height: 120)
                .overlay(RoundedRectangle(cornerRadius: 4).stroke(Color.secondary.opacity(0.3)))
                .onChangeOf(text) { v in
                    if v.count > DraftFlow.describeMax { text = String(v.prefix(DraftFlow.describeMax)) }
                }
            Text("Say it in a sentence or two. Turtle writes the plan, splits it into parts and suggests who does each "
                 + "part. Nothing starts until you confirm.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            DisclosureGroup("More options") {
                VStack(alignment: .leading, spacing: 8) {
                    Toggle("Use a shared folder instead of the internet", isOn: $useFolder)
                    if useFolder {
                        SharedFolderExplainer()
                        HStack {
                            Button(folder == nil ? "Choose Shared Folder..." : "Change Folder...") {
                                folder = m.chooseFolder("Choose the folder you share with the people you'll invite",
                                                        prompt: "Use This Folder")
                            }
                            if let f = folder { Text(f.lastPathComponent).font(.callout).foregroundColor(.secondary) }
                        }
                    }
                }
                .padding(.top, 4)
            }
            HStack {
                Button("Fill In Myself...") { manual = true }.controlSize(.small)
                Spacer()
                Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction)
                Button("Plan It") { Task { await planIt() } }
                    .keyboardShortcut(.defaultAction)
                    .disabled(busy || trimmed.count < DraftFlow.describeMin || (useFolder && folder == nil))
            }
        }
    }

    // MARK: planning

    var planningStage: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Start a project").font(.title2).bold()
            HStack(spacing: 10) {
                ProgressView().controlSize(.small)
                Text("Turtle is planning it...").font(.headline)
            }
            if let s = draft?.say { Text(s).font(.callout).fixedSize(horizontal: false, vertical: true) }
            if let d = draft?.describe, !d.isEmpty {
                Text(verbatim: "\u{201C}\(d)\u{201D}").font(.callout).foregroundColor(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text("You can close this window; the plan waits here when you open Start a Project again.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                Button("Close") { shown = false }
                Spacer()
                Button("Cancel Plan") { Task { await drop() } }.keyboardShortcut(.cancelAction).disabled(busy)
            }
        }
    }

    // MARK: ready: the filled plan

    var readyStage: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Check the plan").font(.title2).bold()
            if let s = draft?.say { Text(s).font(.callout).foregroundColor(.secondary) }
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    VStack(alignment: .leading, spacing: 6) {
                        TextField("Project name", text: $name).font(.headline)
                        TextField("What it is for, in one sentence", text: $purpose)
                    }
                    Text("Parts").font(.headline)
                    ForEach($parts) { $p in
                        PlanPartRow(part: $p, source: source(p), body: draft?.draft,
                                    canRemove: parts.count > 1) { remove(p.id) }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(minHeight: 300, maxHeight: 520)
            HStack {
                // stopped half-way (status confirming): the project exists, so only finishing it is offered
                if !halfMade {
                    Button("Drop Plan") { Task { await drop() } }.disabled(busy)
                    Button("Edit Details...") { Task { await toManual() } }.disabled(busy)
                }
                Spacer()
                if busy { ProgressView().controlSize(.small) }
                Button(halfMade ? "Finish" : "Confirm") { Task { await confirm() } }
                    .keyboardShortcut(.defaultAction)
                    .disabled(busy || parts.isEmpty || name.trimmingCharacters(in: .whitespaces).isEmpty
                              || purpose.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
    }

    var halfMade: Bool { draft?.status == "confirming" }

    func source(_ p: DraftEditable) -> DraftPart? {
        guard let was = p.was else { return nil }
        return draft?.draft?.parts.first { $0.name == was }
    }

    func remove(_ id: String) { parts.removeAll { $0.id == id } }

    // MARK: needs fix

    var needsFixStage: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("The plan needs a fix").font(.title2).bold()
            if let s = draft?.say { Text(s).font(.callout).fixedSize(horizontal: false, vertical: true) }
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array((draft?.errors ?? []).enumerated()), id: \.offset) { _, e in
                    Label(DraftFlow.plain(e), systemImage: "exclamationmark.triangle")
                        .font(.callout).foregroundColor(.orange).fixedSize(horizontal: false, vertical: true)
                }
            }
            HStack {
                Button("Cancel Plan") { Task { await drop() } }.disabled(busy)
                Button("Fill In Myself...") { Task { await toManual() } }.disabled(busy)
                Spacer()
                Button("Ask Turtle Again") { Task { await retry() } }
                    .keyboardShortcut(.defaultAction).disabled(busy)
            }
        }
    }

    // MARK: confirmed

    var confirmedStage: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 10) {
                Image(systemName: "checkmark.circle.fill").font(.system(size: 28)).foregroundColor(.green)
                Text("Project made").font(.title2).bold()
            }
            if let s = draft?.say { Text(s).font(.callout).fixedSize(horizontal: false, vertical: true) }
            ForEach(draft?.invites ?? []) { i in PlanInviteRow(invite: i) }
            HStack {
                Spacer()
                Button("Open Project") {
                    let pid = draft?.project
                    shown = false
                    if let pid = pid { started(pid) }
                }
                .keyboardShortcut(.defaultAction)
            }
        }
    }

    // MARK: actions (each one toolkit command)

    /// Opening Start a project again shows a plan that is still planning or waiting for you.
    func resume() async {
        guard !sample, !m.preview, draft == nil else { return }
        let (l, _) = await PlanCall.run(m.toolkit, DraftCommands.list, as: DraftList.self, timeout: 60)
        guard let row = l?.drafts.first(where: { DraftFlow.unfinished($0.status) }) else { return }
        let (d, _) = await PlanCall.run(m.toolkit, DraftCommands.show(row.id), as: ProjectDraft.self, timeout: 60)
        if let d = d, draft == nil { take(d) }
    }

    /// While Turtle plans: ask again every 5 s (the task view shows it working too).
    func poll() async {
        guard !sample, !m.preview, let id = draft?.id, draft?.screen == .planning else { return }
        while !Task.isCancelled {
            try? await Task.sleep(nanoseconds: 5_000_000_000)
            if Task.isCancelled { return }
            let (d, e) = await PlanCall.run(m.toolkit, DraftCommands.show(id), as: ProjectDraft.self, timeout: 60)
            if let d = d { take(d) } else { problem = e }
            if draft?.screen != .planning { return }
        }
    }

    /// A new answer from the toolkit; the person's copy of the plan is filled once per ready (or fixable) draft.
    func take(_ d: ProjectDraft) {
        draft = d
        problem = nil
        let key = d.id + d.status
        if (d.screen == .ready || d.screen == .needsFix) && filledFor != key {
            filledFor = key
            name = d.draft?.name ?? ""
            purpose = d.draft?.purpose ?? ""
            parts = DraftFlow.editable(d.draft)
        }
    }

    func planIt() async {
        busy = true
        defer { busy = false }
        problem = nil
        let args = DraftCommands.new(describe: trimmed, folder: useFolder ? folder?.path : nil)
        let (d, e) = await PlanCall.run(m.toolkit, args, as: ProjectDraft.self)
        if let d = d { take(d) } else { problem = e }
    }

    func retry() async {
        guard let id = draft?.id else { return }
        busy = true
        defer { busy = false }
        let (d, e) = await PlanCall.run(m.toolkit, DraftCommands.retry(id), as: ProjectDraft.self)
        if let d = d { take(d) } else { problem = e }
    }

    func drop() async {
        guard let id = draft?.id else { shown = false; return }
        busy = true
        defer { busy = false }
        let (_, e) = await PlanCall.run(m.toolkit, DraftCommands.drop(id), as: ProjectDraft.self)
        if let e = e { problem = e } else { shown = false }
    }

    /// The manual form, with the name and purpose carried over; the draft is dropped so it doesn't come back.
    func toManual() async {
        if let id = draft?.id {
            _ = await PlanCall.run(m.toolkit, DraftCommands.drop(id), as: ProjectDraft.self)
        }
        pm.note = nil
        manual = true
    }

    func confirm() async {
        guard let d = draft else { return }
        busy = true
        defer { busy = false }
        problem = nil
        let edits = DraftFlow.edits(original: d.draft, name: name, purpose: purpose, parts: parts)
        var file: URL?
        if !edits.isEmpty {
            file = PlanEditsFile.write(edits, id: d.id)
            if file == nil { problem = "Your changes couldn't be saved for Turtle. Try again."; return }
        }
        let (r, e) = await PlanCall.run(m.toolkit, DraftCommands.confirm(d.id, editsFile: file?.path),
                                        as: ProjectDraft.self, timeout: 600)
        PlanEditsFile.remove(file)
        if let r = r {
            take(r)
            await pm.load(m.toolkit)
        } else {
            // a confirm that stopped half-way is recorded by the toolkit (status confirming): show that state
            let (d2, _) = await PlanCall.run(m.toolkit, DraftCommands.show(d.id), as: ProjectDraft.self, timeout: 60)
            if let d2 = d2 { take(d2) }
            problem = e
        }
    }
}

/// One part of the plan: what it is, who does it, and (when another turtle does it) what leaves this Mac.
struct PlanPartRow: View {
    @Binding var part: DraftEditable
    let source: DraftPart?
    let body_: DraftBody?
    let canRemove: Bool
    let remove: () -> Void
    @State var editing = false

    init(part: Binding<DraftEditable>, source: DraftPart?, body: DraftBody?, canRemove: Bool,
         remove: @escaping () -> Void) {
        self._part = part
        self.source = source
        self.body_ = body
        self.canRemove = canRemove
        self.remove = remove
    }

    var choices: [DraftChoice] { source?.choices ?? [] }
    var picked: DraftChoice? { choices.first { $0.to == part.to } }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            header
            if editing { fields } else { summary }
            who
            if DraftFlow.showsLeaves(to: part.to) { leavesBox }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.06)))
    }

    var header: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(part.name.isEmpty ? "Part" : part.name).font(.headline)
            Text(part.folders).font(.callout).foregroundColor(.secondary)
            ForEach(part.needs, id: \.self) { n in
                Text(DraftFlow.needWords(n)).font(.caption)
                    .padding(.horizontal, 6).padding(.vertical, 1)
                    .background(Capsule().fill(Color.accentColor.opacity(0.15)))
            }
            Spacer()
            Button(editing ? "Done" : "Change") { editing.toggle() }.controlSize(.small)
            if canRemove {
                Button { remove() } label: { Image(systemName: "trash") }
                    .buttonStyle(.borderless).help("Remove this part")
            }
        }
    }

    var summary: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(verbatim: part.task).font(.callout).fixedSize(horizontal: false, vertical: true)
            Text("Check to run: ").font(.caption).foregroundColor(.secondary)
                + Text(verbatim: part.check).font(.system(.caption, design: .monospaced)).foregroundColor(.secondary)
        }
    }

    var fields: some View {
        VStack(alignment: .leading, spacing: 6) {
            TextField("Short name, e.g. web", text: $part.name)
            TextField("Its folders, e.g. web/, docs/web/", text: $part.folders)
            TextField("What to build", text: $part.task)
            TextField("How to check it works", text: $part.check).font(.system(.callout, design: .monospaced))
        }
    }

    /// You or a turtle; the suggested one is labelled. A turtle that was marked down is listed but can't be picked.
    var who: some View {
        VStack(alignment: .leading, spacing: 3) {
            if choices.isEmpty {
                Text("Who does it: \(part.to == "you" ? "You" : (source?.toName ?? part.to))").font(.callout)
            } else {
                Picker("Who does it", selection: $part.to) {
                    ForEach(choices.filter { $0.selectable || $0.to == part.to }) { c in
                        Text(label(c)).tag(c.to)
                    }
                }
                .frame(maxWidth: 420)
            }
            if let s = source?.suggested {
                Text(suggestedLine(s)).font(.caption).foregroundColor(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let c = picked, c.showsWhy {
                Text(verbatim: Projects.cap(c.why)).font(.caption).foregroundColor(.orange)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(choices.filter { !$0.selectable && $0.to != part.to }) { c in
                Text(c.name + " can't be chosen" + (c.why.isEmpty ? "" : ": " + c.why))
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    func suggestedLine(_ s: DraftSuggested) -> String {
        let why = s.why.isEmpty ? "" : ": " + s.why
        return s.to == part.to ? "Suggested" + why : "Suggested: " + s.name + why
    }

    func label(_ c: DraftChoice) -> String {
        var s = c.name
        if source?.suggested?.to == c.to { s += " (Suggested)" }
        if c.showsWhy { s += " · " + c.why }
        return s
    }

    /// A privacy condition: shown in full before Confirm, never behind a disclosure.
    var leavesBox: some View {
        let l = DraftFlow.leaves(source, to: part.to, in: body_)
        return VStack(alignment: .leading, spacing: 3) {
            Label("Leaves this Mac:", systemImage: "arrow.up.forward.circle").font(.caption).bold()
            ForEach(l.lines, id: \.self) { line in
                Text("• " + line).font(.caption).fixedSize(horizontal: false, vertical: true)
            }
            if !l.note.isEmpty {
                Text(l.note).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 6).stroke(Color.orange.opacity(0.5)))
    }
}

/// After Confirm: what happened with each invitation (sent / a code to send yourself / why it failed).
struct PlanInviteRow: View {
    let invite: DraftInvite
    @State var copied = false

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("\(invite.part): \(invite.name)").bold()
            if let e = invite.error {
                Text("Not sent: " + DraftFlow.plain(e)).font(.caption).foregroundColor(.red)
                    .fixedSize(horizontal: false, vertical: true)
            } else if invite.sent {
                Text("Invitation sent" + (invite.expiresInMinutes.map { "; they can read it for \($0) minutes" } ?? "")
                     + ". When they join, say yes to them in the project.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            } else if let c = invite.code {
                HStack {
                    Text(c).font(.system(.body, design: .monospaced)).textSelection(.enabled)
                    Spacer()
                    Button(copied ? "Copied" : "Copy") { Projects.copy(c); copied = true }.controlSize(.small)
                }
                if let s = invite.say {
                    Text(s).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 6).fill(Color.secondary.opacity(0.06)))
    }
}

// MARK: - Settings > Turtle mesh: the ability card (opt-in; off by default)

struct AbilityCardBox: View {
    @EnvironmentObject var m: AppModel
    var sample: AbilityCard? = nil
    @State var card: AbilityCard?
    @State var problem: String?
    @State var busy = false

    var c: AbilityCard? { card ?? sample }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Ability card").font(.headline)
            if let c = c {
                Toggle("Let turtles I link with see what my turtle can do",
                       isOn: Binding(get: { c.on }, set: { v in Task { await turn(v) } }))
                    .disabled(busy)
                if !c.on {
                    ForEach(c.lines, id: \.self) { l in
                        Text(l).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                    Text("Turning it on agrees to these lines.").font(.caption2).foregroundColor(.secondary)
                }
                (Text("What they see: ").font(.caption).bold() + Text(verbatim: c.words).font(.caption))
                    .fixedSize(horizontal: false, vertical: true)
                Toggle(isOn: Binding(get: { c.presence }, set: { v in Task { await setPresence(v) } })) {
                    Text(c.presenceLine).font(.caption).fixedSize(horizontal: false, vertical: true)
                }
                .disabled(!c.on || busy)
                if c.on {
                    Text(c.sharedWith.isEmpty ? "Not shared with anyone yet."
                                              : "Shared with: " + c.sharedWith.joined(separator: ", "))
                        .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            } else if problem == nil {
                ProgressView().controlSize(.small)
            }
            if let p = problem {
                Text(p).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
        .task { await load() }
    }

    /// Opening the card re-reads this Mac's model and tools first, so the preview is what would be sent now.
    func load() async {
        guard sample == nil, !m.preview else { return }
        let (r, _) = await PlanCall.run(m.toolkit, AbilityCommands.refresh, as: AbilityCard.self, timeout: 60)
        if let r = r { take(r); return }
        let (s, e) = await PlanCall.run(m.toolkit, AbilityCommands.show, as: AbilityCard.self, timeout: 60)
        if let s = s { take(s) } else { problem = e }
    }

    func take(_ r: AbilityCard) {
        card = r
        problem = nil
        m.abilityOn = r.on
    }

    func run(_ args: [String]) async {
        guard sample == nil, !m.preview else { return }
        busy = true
        defer { busy = false }
        let (r, e) = await PlanCall.run(m.toolkit, args, as: AbilityCard.self, timeout: 60)
        if let r = r, !r.version.isEmpty { take(r); return }
        if let e = e { problem = e }
        let (s, _) = await PlanCall.run(m.toolkit, AbilityCommands.show, as: AbilityCard.self, timeout: 60)
        if let s = s { card = s; m.abilityOn = s.on }
    }

    func turn(_ v: Bool) async {
        guard let c = c else { return }
        await run(v ? AbilityCommands.on(agree: c.version) : AbilityCommands.off)
    }

    func setPresence(_ v: Bool) async { await run(AbilityCommands.presence(v)) }
}

// MARK: - sample data for the CI screenshots (Checks.swift); never shown to a person

enum PlanSamples {
    static func draft(_ s: String) -> ProjectDraft? { try? JSONDecoder().decode(ProjectDraft.self, from: Data(s.utf8)) }

    static let planning = draft(#"""
    {"id":"d3f9a1b2c4","status":"planning","describe":"A browser snake game with high scores","carrier":"internet",
     "folder":null,"errors":[],"tries":0,"created_at":"2026-12-21T22:01:00Z","project":null,"invites":null,
     "say":"Turtle is planning it. It shows here when it is ready; nothing happens until you confirm.","draft":null}
    """#)

    static let ready = draft(#"""
    {"id":"d3f9a1b2c4","status":"ready","describe":"A browser snake game with high scores","carrier":"internet",
     "folder":null,"errors":[],"tries":0,"created_at":"2026-12-21T22:01:00Z","project":null,"invites":null,
     "say":"Check the plan, change anything you like, then Confirm.",
     "draft":{"name":"Snake game","purpose":"A browser snake game with a high-score list.","core":["docs/API.md"],
      "parts":[{"name":"ui","folders":["web/"],"task":"the page and the game loop","check":"node --check web/game.js",
        "needs":["browser"],"size":{"tokens":2000,"single_file":false},
        "suggested":{"to":"t1a2b3c4","name":"Jimmy","why":"it has a browser, it can read more at once than yours"},
        "choices":[{"to":"you","name":"You","fits":true,"has_tools":false,"room":3295,"busy":false,"marked_down":false,"why":"no browser"},
                   {"to":"t1a2b3c4","name":"Jimmy","fits":true,"has_tools":true,"room":18040,"busy":false,"marked_down":false,"why":""}],
        "to":"t1a2b3c4","to_name":"Jimmy",
        "leaves":["the project's name, purpose and plan, and the descriptions of its parts","a one-time invitation code for this part"],
        "leaves_note":"No files. Shared files go only when you add them yourself."},
       {"name":"scores","folders":["api/"],"task":"save and list the high scores","check":"python3 -m py_compile api/scores.py",
        "needs":[],"size":{"tokens":900,"single_file":true},
        "suggested":{"to":"you","name":"You","why":"it has room for it"},
        "choices":[{"to":"you","name":"You","fits":true,"has_tools":true,"room":3295,"busy":false,"marked_down":false,"why":""},
                   {"to":"t1a2b3c4","name":"Jimmy","fits":true,"has_tools":true,"room":18040,"busy":false,"marked_down":false,"why":""}],
        "to":"you","to_name":"You","leaves":[],"leaves_note":"Stays on this Mac."}]}}
    """#)

    static let needsFix = draft(#"""
    {"id":"d3f9a1b2c4","status":"needs_fix","describe":"A browser snake game with high scores","carrier":"internet",
     "folder":null,"errors":["part 'ui': no check: end the line with 'check <command that proves the part works>'",
                             "two parts share a folder (or one folder is inside another): every file has exactly one owner"],
     "tries":1,"created_at":"2026-12-21T22:01:00Z","project":null,"invites":null,
     "say":"Turtle's plan had problems it could not fix. Ask it again, or fill in the details yourself.","draft":null}
    """#)

    static let card = try? JSONDecoder().decode(AbilityCard.self, from: Data(#"""
    {"on": true, "presence": false, "version": "8cda6556d671",
     "lines": ["Share what your turtle can do with turtles you link with: its model size (small, medium or large), how much it can read at once, and whether it can use a browser or make pictures.",
               "They use it only to suggest which part of a project your turtle could take. Never your files, your Mac's name or anything about your work.",
               "Turn it off any time; they drop it at once, or within 3 days if they are offline."],
     "presence_line": "Also show them whether your turtle is free or busy right now (only \"free\" or \"busy\").",
     "would_send": {"model": "small", "ctx": 8192, "tools": ["browser"], "avail": ""},
     "words": "small model, reads about 8K at once, can use a browser", "shared_with": ["Bob", "Jimmy"]}
    """#.utf8))
}
