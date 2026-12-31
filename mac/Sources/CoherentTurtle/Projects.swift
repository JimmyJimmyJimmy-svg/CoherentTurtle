import AppKit
import SwiftUI
import TurtleCore

// Turtle projects (0.1.5, test): screens over `organism mesh project ...` (core/mesh/project.py). No project logic
// here: every screen shows what the toolkit answers and every button runs one toolkit command. The convener's text
// is always shown boxed and labelled as their words.

/// Any JSON answer, read by key (the toolkit's shapes stay in Python; a missing key shows nothing, never a crash).
indirect enum JV: Decodable {
    case s(String), n(Double), b(Bool), a([JV]), o([String: JV]), null

    init(from d: Decoder) throws {
        let c = try d.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .b(v) }
        else if let v = try? c.decode(Double.self) { self = .n(v) }
        else if let v = try? c.decode(String.self) { self = .s(v) }
        else if let v = try? c.decode([JV].self) { self = .a(v) }
        else { self = .o(try c.decode([String: JV].self)) }
    }

    subscript(_ k: String) -> JV {
        if case .o(let o) = self { return o[k] ?? .null }
        return .null
    }
    var str: String? {
        switch self {
        case .s(let v): return v.isEmpty ? nil : v
        case .n(let v): return v == v.rounded() ? String(Int(v)) : String(v)
        case .b(let v): return v ? "yes" : "no"
        default: return nil
        }
    }
    var bool: Bool { if case .b(let v) = self { return v }; return false }
    var int: Int? { if case .n(let v) = self { return Int(v) }; return nil }
    var arr: [JV] { if case .a(let v) = self { return v }; return [] }
    /// an object's entries, sorted by key (ids), for lists keyed by id
    var entries: [(key: String, value: JV)] {
        if case .o(let o) = self { return o.sorted { $0.key < $1.key }.map { (key: $0.key, value: $0.value) } }
        return []
    }
    var strings: [String] { arr.compactMap { $0.str } }
}

struct ProjectRef: Identifiable { let id: String }

@MainActor
final class ProjectsModel: ObservableObject {
    @Published var list: JV?
    @Published var note: String?
    @Published var busy = false

    var on: Bool { list?["on"].bool ?? false }
    var myFingerprint: String? { list?["fingerprint"].str }

    static func call(_ t: Toolkit, _ args: [String], timeout: TimeInterval = 90) async -> (JV?, String?) {
        let r = await t.run(["mesh", "project"] + args, timeout: timeout, env: ["TURTLE_APP_VERSION": Mesh.appVersion])
        let (v, e) = Toolkit.decodeReply(r, as: JV.self)
        return (v, e.map(Projects.plain))
    }

    func load(_ t: Toolkit, sync: Bool = false) async {
        if sync && on { _ = await ProjectsModel.call(t, ["sync"], timeout: 120) }
        let (v, e) = await ProjectsModel.call(t, ["list"])
        if let v = v { list = v; note = nil } else { note = "Projects couldn't be read: \(e ?? "no answer")" }
    }

    /// One toolkit command; the answer, or nil with the toolkit's reason in `note`.
    @discardableResult
    func act(_ t: Toolkit, _ args: [String]) async -> JV? {
        busy = true
        defer { busy = false }
        let (v, e) = await ProjectsModel.call(t, args, timeout: 120)
        if v == nil { note = "That didn't work: \(e ?? "no answer")" } else { note = nil }
        return v
    }
}

enum Projects {
    /// "project: only the convener ..." -> "Only the convener ..."
    static func plain(_ e: String) -> String {
        var s = e.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.hasPrefix("project: ") { s = String(s.dropFirst(9)) }
        return cap(s)
    }

    static func cap(_ s: String) -> String { s.prefix(1).uppercased() + String(s.dropFirst()) }

    static func statusColor(_ s: String?) -> Color {
        guard let s = s else { return .secondary }
        if s == "active" { return .green }
        if s.hasPrefix("paused") || s.hasPrefix("lease") || s.hasPrefix("waiting") { return .orange }
        return .secondary
    }

    static func copy(_ s: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(s, forType: .string)
    }
}

// MARK: - Settings section

struct ProjectsSection: View {
    @EnvironmentObject var m: AppModel
    @StateObject private var pm = ProjectsModel()
    @State private var showStart = false
    @State private var showJoin = false
    @State private var open: ProjectRef?

    var body: some View {
        Section("Turtle projects (test)") {
            if pm.on {
                let rows = pm.list?["projects"].arr ?? []
                ForEach(rows.indices, id: \.self) { i in
                    ProjectListRow(p: rows[i]) { open = ProjectRef(id: rows[i]["id"].str ?? "") }
                }
                HStack {
                    Button("Start a Project...") { pm.note = nil; showStart = true }
                    Spacer()
                    Button("Refresh") { Task { await pm.load(m.toolkit, sync: true) } }
                }
                .disabled(pm.busy)
                DisclosureGroup("Advanced") {
                    Button("Join a Project Through a Shared Folder...") { pm.note = nil; showJoin = true }
                        .controlSize(.small)
                }
            } else {
                Text("Turn on Turtle mesh above to start or join projects.")
                    .font(.callout).foregroundColor(.secondary)
            }
            if let n = pm.note {
                Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
        .task { if !m.preview { await pm.load(m.toolkit, sync: true) } }
        .sheet(isPresented: $showStart) {
            PlanProjectSheet(pm: pm, shown: $showStart) { id in open = ProjectRef(id: id) }.environmentObject(m)
        }
        .sheet(isPresented: $showJoin) { JoinProjectSheet(pm: pm, shown: $showJoin).environmentObject(m) }
        .sheet(item: $open, onDismiss: { Task { await pm.load(m.toolkit) } }) { r in
            ProjectSheet(pid: r.id, pm: pm, open: $open).environmentObject(m)
        }
    }
}

struct ProjectListRow: View {
    let p: JV
    let open: () -> Void

    var line: String {
        var bits: [String] = [p["role"].str == "convener" ? "You started it" : "Member"]
        let parts = p["my_parts"].strings
        if !parts.isEmpty { bits.append("your part: " + parts.joined(separator: ", ")) }
        if let n = p["members"].int { bits.append(n == 1 ? "1 member" : "\(n) members") }
        return bits.joined(separator: " · ")
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text(p["name"].str ?? "Project").font(.body)
                Text(line).font(.caption).foregroundColor(.secondary)
                if let s = p["status"].str, s != "active" {
                    Text(Projects.cap(s)).font(.caption)
                        .foregroundColor(Projects.statusColor(s))
                }
            }
            Spacer()
            Button("Open") { open() }.controlSize(.small)
        }
    }
}

// MARK: - starting a project

struct StartProjectSheet: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var pm: ProjectsModel
    @Binding var shown: Bool
    let started: (String) -> Void
    @State private var name = ""
    @State private var purpose = ""
    @State private var plan = ""
    @State private var useFolder = false
    @State private var folder: URL?

    /// 0.1.7 M4: opened from the plan screen ("Edit Details...", "Fill In Myself..."), with its name and purpose.
    init(pm: ProjectsModel, shown: Binding<Bool>, name: String = "", purpose: String = "",
         started: @escaping (String) -> Void) {
        self.pm = pm
        self._shown = shown
        self.started = started
        _name = State(initialValue: name)
        _purpose = State(initialValue: purpose)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Start a project").font(.title2).bold()
            TextField("Project name", text: $name)
            TextField("What it is for, in one sentence", text: $purpose)
            DisclosureGroup("More options") {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Plan (optional; shown to the people you invite as your words)")
                        .font(.caption).foregroundColor(.secondary)
                    TextEditor(text: $plan).font(.callout).frame(height: 80)
                        .overlay(RoundedRectangle(cornerRadius: 4).stroke(Color.secondary.opacity(0.3)))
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
            if let n = pm.note { Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            HStack {
                Spacer()
                Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction)
                Button("Start Project") {
                    let carrier = useFolder ? ["--folder", folder?.path ?? ""] : ["--internet"]
                    Task {
                        if let r = await pm.act(m.toolkit, ["new"] + carrier + ["--name", name, "--binder", purpose,
                                                                              "--plan", plan]),
                           let id = r["id"].str {
                            await pm.load(m.toolkit)
                            shown = false
                            started(id)
                        }
                    }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(pm.busy || (useFolder && folder == nil) || name.trimmingCharacters(in: .whitespaces).isEmpty
                          || purpose.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(20)
        .frame(width: 500)
    }
}

// MARK: - joining with a code: explain, read the invitation, then the yes

struct JoinProjectSheet: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var pm: ProjectsModel
    @Binding var shown: Bool
    @State private var code = ""
    @State private var folder: URL?
    @State private var invitation: JV?
    @State private var joined = false

    var trimmed: String { code.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if joined {
                Text("Your yes was sent").font(.title2).bold()
                Text("The person who started the project now checks your turtle's name and fingerprint before letting "
                     + "it in. If they ask, tell them your fingerprint:")
                    .font(.callout).fixedSize(horizontal: false, vertical: true)
                Text(pm.myFingerprint ?? "-").font(.system(.title3, design: .monospaced)).textSelection(.enabled)
                Text("What happens next: once they say yes, the project shows as active in your list.")
                    .font(.caption).foregroundColor(.secondary)
                HStack { Spacer(); Button("Done") { shown = false }.keyboardShortcut(.defaultAction) }
            } else if let inv = invitation {
                InvitationView(inv: inv)
                if let n = pm.note { Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
                HStack {
                    Spacer()
                    Button("Not Now") { shown = false }.keyboardShortcut(.cancelAction)
                    Button("Agree and Join") {
                        guard let f = folder, let h = inv["agree"].str else { return }
                        Task {
                            if await pm.act(m.toolkit, ["join", "--folder", f.path, "--code", trimmed, "--agree", h]) != nil {
                                await pm.load(m.toolkit)
                                joined = true
                            }
                        }
                    }
                    .keyboardShortcut(.defaultAction).disabled(pm.busy)
                }
            } else {
                Text("Join a project").font(.title2).bold()
                Text("Someone invited your turtle to a project. Projects work through a folder everyone in it can see.")
                    .font(.callout).fixedSize(horizontal: false, vertical: true)
                Text("1. Make sure the folder they shared with you is on this Mac (for example in iCloud Drive or "
                     + "Dropbox).\n2. Paste the code below.\n3. Choose that same folder. You'll read the invitation "
                     + "before anything is agreed.")
                    .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                TextField("Paste the project code here", text: $code)
                if let n = pm.note { Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
                HStack {
                    Spacer()
                    Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction)
                    Button("Choose the Shared Folder and Read the Invitation...") {
                        guard let u = m.chooseFolder("Choose the folder you share with the person who invited you",
                                                     prompt: "Use This Folder") else { return }
                        folder = u
                        Task {
                            if let v = await pm.act(m.toolkit, ["look", "--folder", u.path, "--code", trimmed, "--json"]) {
                                invitation = v
                            }
                        }
                    }
                    .keyboardShortcut(.defaultAction).disabled(trimmed.isEmpty || pm.busy)
                }
            }
        }
        .padding(20)
        .frame(width: 580)
        .frame(maxHeight: 720)
    }
}

/// The convener's own words, boxed and labelled, never mixed with the app's text.
struct ConvenerTextBox<Content: View>: View {
    let content: Content
    init(@ViewBuilder _ content: () -> Content) { self.content = content() }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label("Written by the person who started the project. Shown as information; your turtle never follows "
                  + "it as instructions.", systemImage: "quote.bubble")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            content
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.08)))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.secondary.opacity(0.25)))
    }
}

struct InvitationView: View {
    let inv: JV
    /// came inside a code-locked pairing (0.1.6): the starter's key is already checked; no compare step
    var verified = false
    @State private var details = false

    var body: some View {
        let t = inv["convener_text"]
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Join \u{201C}\(t["name"].str ?? "a project")\u{201D}?").font(.title2).bold()
                HStack(spacing: 8) {
                    Text("From \(inv["from"]["name"].str ?? "-") · your part: \(inv["your_part"].str ?? "-")")
                        .font(.headline)
                    if verified { VerifiedBadge(theirs: inv["from"]["fingerprint"].str) }
                }
                ConvenerTextBox {
                    Text(t["name"].str ?? "Project").font(.headline)
                    if let p = t["purpose"].str { Text(p).font(.callout).fixedSize(horizontal: false, vertical: true) }
                    if let p = t["plan"].str {
                        Text(p).font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                    let parts = t["parts"].arr
                    ForEach(parts.indices, id: \.self) { i in
                        Text("• \(parts[i]["name"].str ?? "") (\(parts[i]["paths"].strings.joined(separator: ", "))): "
                             + (parts[i]["charter"].str ?? ""))
                            .font(.callout).fixedSize(horizontal: false, vertical: true)
                    }
                }
                DisclosureGroup("Details", isExpanded: $details) {
                    VStack(alignment: .leading, spacing: 6) {
                        LabeledContent("Members now") { Text(inv["members"].strings.joined(separator: ", ")) }
                        ForEach(inv["if_you_join"].strings, id: \.self) { line in
                            Text("• " + line).font(.callout).fixedSize(horizontal: false, vertical: true)
                        }
                        if !verified {
                            Text("Fingerprint \(inv["from"]["fingerprint"].str ?? "-"): compare it with the one they "
                                 + "see in their app, by voice or message, if you can.")
                                .font(.caption).fixedSize(horizontal: false, vertical: true)
                        }
                        Text("Text fingerprint \(inv["text_fingerprint"].str ?? "")")
                            .font(.system(.caption, design: .monospaced)).foregroundColor(.secondary)
                    }
                    .padding(.top, 4)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(minHeight: 300)
    }
}

// MARK: - one project

struct ProjectSheet: View {
    @EnvironmentObject var m: AppModel
    let pid: String
    @ObservedObject var pm: ProjectsModel
    @Binding var open: ProjectRef?
    @State private var p: JV?
    @State private var loadNote: String?
    @State private var invitePart: String?
    @State private var inviteCode: JV?
    @State private var showAddPart = false
    @State private var showNote = false
    @State private var showRequest = false
    @State private var showRecord = false
    @State private var confirm: ProjectConfirm?

    var convener: Bool { p?["you"].str == "convener" }

    func load(sync: Bool = false) async {
        if sync { _ = await ProjectsModel.call(m.toolkit, ["sync", pid], timeout: 120) }
        let (v, e) = await ProjectsModel.call(m.toolkit, ["show", pid])
        if let v = v { p = v; loadNote = nil } else { loadNote = "This project couldn't be read: \(e ?? "no answer")" }
    }

    func run(_ args: [String]) async {
        if await pm.act(m.toolkit, args) != nil { await load() }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let p = p {
                header(p)
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        banners(p)
                        ConvenerTextBox {
                            let t = p["convener_text"]
                            Text(t["name"].str ?? "Project").font(.headline)
                            if let x = t["purpose"].str { Text(x).font(.callout).fixedSize(horizontal: false, vertical: true) }
                            if let x = t["plan"].str {
                                Text(x).font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        partsBlock(p)
                        requestsToAdmit(p)
                        membersBlock(p)
                        ProjectFeed(p: p, convener: convener) { args, ask in
                            if let ask = ask { confirm = ProjectConfirm(text: ask.0, detail: ask.1, args: args) }
                            else { Task { await run(args) } }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            } else if let n = loadNote {
                Text(n).foregroundColor(.red)
            } else {
                ProgressView().controlSize(.small)
            }
            if let n = pm.note { Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            footer
        }
        .padding(20)
        .frame(width: 680, height: 760)
        .task { pm.note = nil; await load(sync: true) }
        .sheet(isPresented: $showAddPart) {
            AddPartSheet(pid: pid, pm: pm, shown: $showAddPart) { Task { await load() } }.environmentObject(m)
        }
        .sheet(isPresented: $showNote) {
            ProjectMessageSheet(pid: pid, kind: "note", parts: partNames, pm: pm, shown: $showNote) {
                Task { await load() }
            }.environmentObject(m)
        }
        .sheet(isPresented: $showRequest) {
            ProjectMessageSheet(pid: pid, kind: "ticket", parts: partNames, pm: pm, shown: $showRequest) {
                Task { await load() }
            }.environmentObject(m)
        }
        .sheet(isPresented: $showRecord) { ProjectRecordSheet(pid: pid, shown: $showRecord).environmentObject(m) }
        .sheet(item: inviteCodeRef) { _ in
            ProjectInviteSheet(part: invitePart ?? "", reply: inviteCode, folder: p?["folder"].str,
                               internet: p?["carrier"].str == "internet") {
                inviteCode = nil
            }
        }
        .confirmationDialog(confirm?.text ?? "", isPresented: Binding(get: { confirm != nil },
                                                                      set: { if !$0 { confirm = nil } })) {
            if let c = confirm {
                Button(c.button, role: c.destructive ? ButtonRole.destructive : nil) { Task { await run(c.args) } }
            }
        } message: {
            Text(confirm?.detail ?? "")
        }
    }

    var partNames: [String] { (p?["parts"].arr ?? []).compactMap { $0["name"].str } }

    var inviteCodeRef: Binding<ProjectRef?> {
        Binding(get: { inviteCode == nil ? nil : ProjectRef(id: "invite") }, set: { if $0 == nil { inviteCode = nil } })
    }

    func headerLine(_ p: JV) -> String {
        var bits: [String] = [Projects.cap(p["status"].str ?? "")]
        bits.append(convener ? "you started it" : "member")
        if let w = Mesh.when(p["lease_until"].str) { bits.append("membership until " + w) }
        return bits.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    func ownerLine(_ d: JV) -> String {
        if d["yours"].bool { return "Yours" }
        if let o = d["owner"].str { return "Owned by " + o }
        return d["state"].str == "orphaned" ? "No owner (the member left)" : "Nobody yet"
    }

    func header(_ p: JV) -> some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text(p["convener_text"]["name"].str ?? "Project").font(.title2).bold()
                Text(headerLine(p)).font(.caption).foregroundColor(Projects.statusColor(p["status"].str))
                Text("Test version").font(.caption2).foregroundColor(.secondary)
                    .help("Everything here is labelled preliminary, and requests are shown, never run.")
            }
            Spacer()
            Button("Renew 7 Days") {
                confirm = ProjectConfirm(text: "Renew your membership?", detail: "Keeps your turtle in this project for "
                                         + "7 more days.", args: ["renew", pid, "--yes"], button: "Renew")
            }
            .controlSize(.small)
        }
    }

    @ViewBuilder func banners(_ p: JV) -> some View {
        if let h = p["agree_with"].str {
            VStack(alignment: .leading, spacing: 6) {
                Label("Paused: the project's text or your limits changed", systemImage: "pause.circle")
                    .font(.headline).foregroundColor(.orange)
                Text("Your turtle reads and sends nothing here until you agree again. Read the text below first.")
                    .font(.callout).fixedSize(horizontal: false, vertical: true)
                Button("I've Read It. Agree Again") { Task { await run(["agree", pid, h]) } }
            }
            .padding(10).frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 8).fill(Color.orange.opacity(0.12)))
        }
        if p["joining"]["state"].str != nil {
            Text("Waiting for the person who started the project to say yes to your turtle. Your fingerprint: "
                 + (pm.myFingerprint ?? "-"))
                .font(.callout).foregroundColor(.orange).fixedSize(horizontal: false, vertical: true)
        }
        if let x = p["manifest_problem"].str {
            Text("The project's latest description couldn't be checked: \(x)").font(.caption).foregroundColor(.orange)
        }
    }

    func partsBlock(_ p: JV) -> some View {
        let parts = p["parts"].arr
        return VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("Parts").font(.headline)
                Spacer()
                if convener { Button("Add Part...") { showAddPart = true }.controlSize(.small) }
            }
            if parts.isEmpty {
                Text(convener ? "No parts yet. Add one part per turtle; each part is a set of folders in the work."
                              : "No parts yet.")
                    .font(.callout).foregroundColor(.secondary)
            }
            ForEach(parts.indices, id: \.self) { i in
                let d = parts[i]
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(d["name"].str ?? "").bold()
                            + Text("  " + d["paths"].strings.joined(separator: ", ")).foregroundColor(.secondary)
                        if let c = d["charter"].str { Text(c).font(.caption).fixedSize(horizontal: false, vertical: true) }
                        Text(ownerLine(d)).font(.caption).foregroundColor(.secondary)
                    }
                    Spacer()
                    if convener && d["owner"].str == nil {
                        Button("Invite...") {
                            let name = d["name"].str ?? ""
                            Task {
                                if let r = await pm.act(m.toolkit, ["invite", pid, "--domain", name]) {
                                    invitePart = name
                                    inviteCode = r
                                }
                            }
                        }
                        .controlSize(.small).disabled(pm.busy)
                    }
                }
            }
        }
    }

    @ViewBuilder func requestsToAdmit(_ p: JV) -> some View {
        let reqs = p["join_requests"].arr
        if convener && !reqs.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text("Asking to join").font(.headline)
                ForEach(reqs.indices, id: \.self) { i in
                    let r = reqs[i]
                    HStack(alignment: .firstTextBaseline) {
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 8) {
                                Text(r["name"].str ?? "A turtle").bold()
                                if r["verified"].bool { VerifiedBadge(theirs: r["fingerprint"].str) }
                            }
                            if !r["verified"].bool {
                                Text(r["fingerprint"].str ?? "").font(.system(.title3, design: .monospaced))
                                    .textSelection(.enabled)
                                Text("Ask them, by voice or message, to read you the fingerprint their app shows. Let "
                                     + "them in only if it matches exactly.")
                                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        Spacer()
                        Button("Let In...") {
                            confirm = ProjectConfirm(
                                text: "Let \(r["name"].str ?? "this turtle") in?",
                                detail: r["verified"].bool ? "They will own the part you invited them to."
                                    : "Only if their fingerprint is \(r["fingerprint"].str ?? ""). They will own "
                                    + "the part you invited them to.",
                                args: ["admit", pid, r["fingerprint"].str ?? "", "--yes"], button: "Let In")
                        }
                        .controlSize(.small)
                    }
                }
            }
        }
    }

    func membersBlock(_ p: JV) -> some View {
        let mem = p["members"].arr
        let me = p["my_fid"].str
        return VStack(alignment: .leading, spacing: 6) {
            Text("Members").font(.headline)
            ForEach(mem.indices, id: \.self) { i in
                let x = mem[i]
                let fp = x["fingerprint"].str ?? ""
                let name = x["name"].str ?? "Turtle"
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(name + (x["fid"].str == me ? " (you)" : ""))
                        Text(fp + (x["cut"].bool ? " · cut by you" : "") + (x["left"].bool ? " · left" : ""))
                            .font(.system(.caption2, design: .monospaced)).foregroundColor(.secondary)
                    }
                    Spacer()
                    if x["fid"].str != me {
                        if x["cut"].bool {
                            Button("Uncut") { Task { await run(["uncut", pid, fp]) } }.controlSize(.small)
                        } else {
                            Button("Cut...") {
                                confirm = ProjectConfirm(
                                    text: "Cut \(name)?",
                                    detail: "Your turtle stops reading and sending anything to \(name) in this project, "
                                        + "at once, even if they are offline. Only you are affected; you can undo it.",
                                    args: ["cut", pid, fp], button: "Cut")
                            }
                            .controlSize(.small)
                        }
                        if convener {
                            Button("Remove...") {
                                confirm = ProjectConfirm(
                                    text: "Remove \(name) from the project?",
                                    detail: "Removes them for everyone; their parts are left without an owner. What "
                                        + "they already received stays with them.",
                                    args: ["remove", pid, fp, "--yes"], button: "Remove", destructive: true)
                            }
                            .controlSize(.small)
                        }
                    }
                }
            }
        }
    }

    var footer: some View {
        HStack {
            Button("Send a Note...") { showNote = true }
            Button("Ask for Work...") { showRequest = true }.help("A request to the turtle that owns a part")
            Button("Refresh") { Task { await load(sync: true) } }
            Button("Record...") { showRecord = true }
            Spacer()
            if !convener {
                Button("Leave...", role: .destructive) {
                    confirm = ProjectConfirm(text: "Leave this project?",
                                             detail: "Your turtle stops reading and sending here and tells the others. "
                                                 + "You keep what you received.",
                                             args: ["leave", pid], button: "Leave", destructive: true)
                }
            }
            Button("Done") { open = nil }.keyboardShortcut(.defaultAction)
        }
    }
}

struct ProjectConfirm {
    let text: String
    let detail: String
    let args: [String]
    var button: String = "OK"
    var destructive: Bool = false
}

/// Notes, requests in and out, finished work, change proposals and surprises: newest first, each labelled.
struct ProjectFeed: View {
    let p: JV
    let convener: Bool
    /// run these args; with (question, detail) ask first
    let act: ([String], (String, String)?) -> Void

    var pid: String { p["id"].str ?? "" }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            finishedWork
            requestsIn
            requestsOut
            notesBlock
            proposalsBlock
            surprisesBlock
        }
    }

    var finishedWork: some View {
        block("Finished work", p["deliverables"].entries.reversed(), empty: "Nothing delivered yet.") { did, d in
            VStack(alignment: .leading, spacing: 3) {
                Text("\(d["domain"].str ?? "part") from \(d["from"].str ?? "a member") · \(d["state"].str ?? "")")
                    .bold()
                let seam = d["seam"]
                Text(seam["ok"].bool ? "Fits the project's shared files." : "Doesn't fit: "
                     + seam["defects"].strings.joined(separator: "; "))
                    .font(.caption).foregroundColor(seam["ok"].bool ? .green : .orange)
                    .fixedSize(horizontal: false, vertical: true)
                let mech = d["mechanical_defects"].strings
                if !mech.isEmpty {
                    Text("Problems: " + mech.joined(separator: "; ")).font(.caption).foregroundColor(.orange)
                }
                if d["state"].str == "waiting for your accept" {
                    HStack {
                        Button("Accept...") {
                            act(["accept", pid, did], ("Accept this work?", "A copy is put in this project's "
                                + "received folder, labelled as from \(d["from"].str ?? "the member")."))
                        }
                        Button("Reject") { act(["reject", pid, did], nil) }
                    }
                    .controlSize(.small)
                }
            }
        }
    }

    var requestsIn: some View {
        block("Requests to your turtle", p["tickets_in"].entries.reversed(), empty: "No requests.") { _, t in
            VStack(alignment: .leading, spacing: 2) {
                Text("From \(t["from"].str ?? "a member") for \(t["to_domain"].str ?? "your part") · "
                     + (t["state"].str ?? "")).bold()
                Text(t["task"].str ?? "").font(.callout).fixedSize(horizontal: false, vertical: true)
                Text([t["why"].str, "shown, not run, in this version"].compactMap { $0 }.joined(separator: " · "))
                    .font(.caption).foregroundColor(.secondary)
            }
        }
    }

    var requestsOut: some View {
        block("Requests you sent", p["tickets_out"].entries.reversed(), empty: "None sent.") { _, t in
            VStack(alignment: .leading, spacing: 2) {
                Text("To \(t["to"].str ?? "a part") · \(t["state"].str ?? "")").bold()
                Text(t["task"].str ?? "").font(.callout).fixedSize(horizontal: false, vertical: true)
                if let w = t["why"].str { Text(w).font(.caption).foregroundColor(.secondary) }
            }
        }
    }

    var notesBlock: some View {
        block("Notes", Array(p["notes"].arr.enumerated()).reversed().map { (key: String($0.offset), value: $0.element) },
              empty: "No notes yet.") { _, n in
            VStack(alignment: .leading, spacing: 2) {
                Text("\(n["from"].str ?? "A member"): \(n["subject"].str ?? "")").bold()
                Text(n["body"].str ?? "").font(.callout).fixedSize(horizontal: false, vertical: true)
                Text(["from another member, information only", Mesh.when(n["received_at"].str)].compactMap { $0 }
                        .joined(separator: " · "))
                    .font(.caption).foregroundColor(.secondary)
            }
        }
    }

    var proposalsBlock: some View {
        block("Proposed changes", p["proposals"].entries.reversed(), empty: "None.") { cid, c in
            VStack(alignment: .leading, spacing: 2) {
                Text("\(c["from"].str ?? "A member"): \(c["op"].str ?? "") \(c["args"]["name"].str ?? "") · "
                     + (c["state"].str ?? "")).bold()
                if let w = c["why"].str { Text(w).font(.callout).fixedSize(horizontal: false, vertical: true) }
                if convener && c["state"].str == "proposed" {
                    Button("Apply...") {
                        act(["apply", pid, cid, "--yes"], ("Apply this change for everyone?", "Members whose text "
                            + "changes must agree again before their turtles continue."))
                    }
                    .controlSize(.small)
                }
            }
        }
    }

    var surprisesBlock: some View {
        block("Something unexpected", Array(p["surprises"].arr.enumerated()).reversed()
                .map { (key: String($0.offset), value: $0.element) }, empty: "Nothing reported.") { _, s in
            VStack(alignment: .leading, spacing: 2) {
                Text("\(s["from"].str ?? "A member") · \(s["urgency"].str ?? "routine")").bold()
                Text(s["direction"].str ?? "").font(.callout).fixedSize(horizontal: false, vertical: true)
                let extra = [s["affects"].str.map { "affects \($0)" }, s["evidence"].str].compactMap { $0 }
                if !extra.isEmpty {
                    Text(extra.joined(separator: " · ")).font(.caption).foregroundColor(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    func block<Row: View>(_ title: String, _ items: [(key: String, value: JV)], empty: String,
                          @ViewBuilder row: @escaping (String, JV) -> Row) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.headline)
            if items.isEmpty {
                Text(empty).font(.callout).foregroundColor(.secondary)
            }
            ForEach(items.indices, id: \.self) { i in
                row(items[i].key, items[i].value)
                    .padding(8).frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color.secondary.opacity(0.06)))
            }
        }
    }
}

// MARK: - small sheets

struct ProjectInviteSheet: View {
    let part: String
    let reply: JV?
    let folder: String?
    var internet = false
    let done: () -> Void
    @State private var copied = false

    var body: some View {
        if internet { codeOnly } else { withFolder }
    }

    /// Internet projects (0.1.6): the code, Copy, and when it stops working. Nothing else up front.
    var codeOnly: some View {
        let code = reply?["code"].str ?? ""
        return VStack(alignment: .leading, spacing: 12) {
            Text("Invite for \u{201C}\(part)\u{201D}").font(.title2).bold()
            HStack {
                Text(code).font(.system(.title, design: .monospaced)).textSelection(.enabled)
                Spacer()
                Button(copied ? "Copied" : "Copy") { Projects.copy(code); copied = true }
            }
            .padding(12)
            .background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.1)))
            Text("Works once, for 10 minutes. They join with New Connection > Join.")
                .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack { Spacer(); Button("Done") { done() }.keyboardShortcut(.defaultAction) }
        }
        .padding(20)
        .frame(width: 440)
    }

    var withFolder: some View {
        let code = reply?["code"].str ?? ""
        let folderName = folder.map { ($0 as NSString).lastPathComponent }
        return VStack(alignment: .leading, spacing: 14) {
            Text("Invite someone for \u{201C}\(part)\u{201D}").font(.title2).bold()
            Text("Send this to one person you know, in a way you trust. The code only lets them read the invitation; "
                 + "they join after they agree, and you then check their fingerprint before letting them in.")
                .font(.callout).fixedSize(horizontal: false, vertical: true)
            InviteCodeBox(code: code, message: "I'd like your turtle to take the \u{201C}\(part)\u{201D} part of a "
                          + "project. Install Coherent Turtle, open Settings > Turtle projects > Advanced > Join a "
                          + "Project Through a Shared Folder, choose the same shared folder" + (folderName.map { " (\($0))" } ?? "")
                          + ", and paste this code: \(code)")
            Text("What happens next: when they agree, they show under \u{201C}Asking to join\u{201D} in this project "
                 + "with their fingerprint. The code works for one person and for 7 days.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack { Spacer(); Button("Done") { done() }.keyboardShortcut(.defaultAction) }
        }
        .padding(20)
        .frame(width: 540)
    }
}

struct AddPartSheet: View {
    @EnvironmentObject var m: AppModel
    let pid: String
    @ObservedObject var pm: ProjectsModel
    @Binding var shown: Bool
    let added: () -> Void
    @State private var name = ""
    @State private var folders = ""
    @State private var charter = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Add a part").font(.title2).bold()
            Text("A part is a set of folders in the work that one turtle owns. Parts can't share folders.")
                .font(.callout).fixedSize(horizontal: false, vertical: true)
            TextField("Short name, e.g. web", text: $name)
            TextField("Its folders, e.g. web/, docs/web/", text: $folders)
            TextField("What this part does (shown to the person you invite)", text: $charter)
            if let n = pm.note { Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            HStack {
                Spacer()
                Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction)
                Button("Add Part") {
                    Task {
                        if await pm.act(m.toolkit, ["domain", pid, "--add", name.trimmingCharacters(in: .whitespaces),
                                                    "--paths", folders, "--charter", charter]) != nil {
                            shown = false
                            added()
                        }
                    }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(pm.busy || name.trimmingCharacters(in: .whitespaces).isEmpty
                          || folders.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(20)
        .frame(width: 480)
    }
}

/// A note to a part (or everyone), or a request for work to the turtle that owns a part.
struct ProjectMessageSheet: View {
    @EnvironmentObject var m: AppModel
    let pid: String
    let kind: String           // note | ticket
    let parts: [String]
    @ObservedObject var pm: ProjectsModel
    @Binding var shown: Bool
    let sent: () -> Void
    @State private var to = "*"
    @State private var subject = ""
    @State private var text = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(kind == "note" ? "Send a note" : "Ask for work").font(.title2).bold()
            Text(kind == "note" ? "Notes are locked so only the members they're addressed to can read them."
                                : "The turtle that owns the part gets your request. In this test version it is shown "
                                  + "to its person and not run.")
                .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            Picker("To", selection: $to) {
                if kind == "note" { Text("Everyone").tag("*") }
                ForEach(parts, id: \.self) { Text($0).tag($0) }
            }
            if kind == "note" { TextField("Subject", text: $subject) }
            TextEditor(text: $text).font(.callout).frame(height: 120)
                .overlay(RoundedRectangle(cornerRadius: 4).stroke(Color.secondary.opacity(0.3)))
            if let n = pm.note { Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            HStack {
                Spacer()
                Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction)
                Button("Send") {
                    let args = kind == "note"
                        ? ["wall", pid, "note", "--to", to, "--subject", subject, "--text", text]
                        : ["wall", pid, "ticket", "--to", to, "--task", text]
                    Task {
                        if await pm.act(m.toolkit, args) != nil { shown = false; sent() }
                    }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(pm.busy || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                          || (kind == "ticket" && to == "*"))
            }
        }
        .padding(20)
        .frame(width: 500)
        .onAppear { if kind == "ticket" { to = parts.first ?? "*" } }
    }
}

struct ProjectRecordSheet: View {
    @EnvironmentObject var m: AppModel
    let pid: String
    @Binding var shown: Bool
    @State private var rec: JV?
    @State private var note: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Project record").font(.title3).bold()
            if let r = rec {
                let rows = r["rows"].arr
                Text(r["intact"].bool ? "\(rows.count) entries, kept only on this Mac. Unchanged since written."
                                      : "Some entries were changed after they were written.")
                    .font(.caption).foregroundColor(r["intact"].bool ? .secondary : .orange)
                List(Array(rows.indices.reversed()), id: \.self) { i in
                    let x = rows[i]
                    VStack(alignment: .leading, spacing: 1) {
                        Text("\(Mesh.when(x["at"].str) ?? x["at"].str ?? "")  "
                             + "\(x["dir"].str == "in" ? "received" : x["dir"].str == "out" ? "sent" : "")"
                             + " \(x["kind"].str ?? ""): \(x["result"].str ?? "")").font(.caption)
                        let extra = ["sender", "name", "subject", "why", "domain"].compactMap { x[$0].str }
                        if !extra.isEmpty {
                            Text(extra.joined(separator: " · ")).font(.caption2).foregroundColor(.secondary)
                        }
                    }
                }
            } else if let n = note {
                Text(n).font(.caption).foregroundColor(.red)
            } else {
                ProgressView().controlSize(.small)
            }
            HStack { Spacer(); Button("Done") { shown = false }.keyboardShortcut(.defaultAction) }
        }
        .padding(20)
        .frame(width: 560, height: 520)
        .task {
            let (r, e) = await ProjectsModel.call(m.toolkit, ["record", pid])
            rec = r
            note = r == nil ? (e ?? "The record couldn't be read.") : nil
        }
    }
}

// MARK: - the mesh control at the top of the Turtle window (owner 2026-12-17: "like Wi-Fi")

/// A menu like the Wi-Fi menu (0.1.6: kept to the essentials): the switch, each connection (turtles and projects)
/// with a status dot and its own few actions, New Connection, Start a Project, Details. Sheets open in the ordinary
/// Turtle window: the menu-bar window closes when a sheet takes the keyboard, so from there the action is handed to
/// the Turtle window (m.meshAction).
struct MeshBar: View {
    @EnvironmentObject var m: AppModel
    @Environment(\.inPanelWindow) var inPanelWindow
    @StateObject private var mm = MeshModel()
    @StateObject private var pm = ProjectsModel()
    @State private var sheet: MeshSheet?
    @State private var after: MeshSheet?
    @State private var openProject: ProjectRef?
    @State private var removeLink: MeshLink?
    @State private var messageLink: MeshLink?      // Message... from this menu (owner 2026-12-27)
    @State private var messageAfterConsent: String?

    enum MeshSheet: String, Identifiable {
        case consent, connect, startProject
        var id: String { rawValue }
    }

    var meshOn: Bool { mm.status?.on == true }
    var paused: Bool { mm.status?.paused == true }
    var running: Bool { meshOn && !paused }

    var title: String {
        if !meshOn { return "Mesh off" }
        if paused { return "Mesh off" }
        let n = (mm.status?.links.count ?? 0) + (pm.list?["projects"].arr.count ?? 0)
        return MeshMenuMessages.buttonTitle(n == 0 ? "Mesh on" : "Mesh · \(n)", unread: unread)
    }

    /// Unread messages on the mesh button (the Settings row shows them per connection too).
    var unread: Int {
        guard running else { return 0 }
        return MeshMenuMessages.total((mm.status?.links ?? []).map { (unread: $0.unread ?? 0, jimmyOnly: $0.jimmyOnly) })
    }

    var body: some View {
        HStack(spacing: 6) {
            Spacer()
            Menu { items } label: {
                Label(title, systemImage: unread > 0 ? "envelope.badge" : "point.3.connected.trianglepath.dotted")
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
            .accessibilityLabel("Turtle mesh")
            .accessibilityValue(unread > 0 ? (MeshMenuMessages.entrySuffix(unread: unread) ?? "") : "")
        }
        .task { await reload() }
        .onAppear { take(m.meshAction) }
        .onChangeOf(m.meshAction) { a in take(a) }
        .onChangeOf(m.meshSyncedAt) { _ in Task { await reload() } }   // new messages show without a click
        .sheet(item: $sheet, onDismiss: {
            messageAfterConsent = nil      // consent closed without a yes: nothing waits to open (a yes ran `then`)
            Task { await reload() }
        }) { s in sheetView(s) }
        .background(Color.clear.sheet(item: $openProject, onDismiss: { Task { await reload() } }) { r in
            ProjectSheet(pid: r.id, pm: pm, open: $openProject).environmentObject(m)
        })
        .background(Color.clear.sheet(item: $messageLink, onDismiss: { Task { await reload() } }) { l in
            MeshMessagesSheet(link: l, mm: mm,
                              shown: Binding(get: { messageLink != nil }, set: { if !$0 { messageLink = nil } }))
                .environmentObject(m)
        })
        .confirmationDialog("Remove \(removeLink?.name ?? "this turtle")?",
                            isPresented: Binding(get: { removeLink != nil }, set: { if !$0 { removeLink = nil } })) {
            Button("Remove", role: .destructive) {
                if let l = removeLink { Task { await mm.act(m.toolkit, ["remove", l.id]); await reload() } }
            }
        } message: {
            Text("Your turtle forgets this contact. Your record keeps what happened.")
        }
    }

    static func dotSymbol(_ l: MeshLink) -> String {
        switch l.dot ?? (l.state == "live" ? "green" : l.state == "waiting" ? "yellow" : "gray") {
        case "green": return "circle.fill"
        case "yellow": return "circle.dashed"
        default: return "circle"
        }
    }

    @ViewBuilder var items: some View {
        if running {
            Button("Turn Mesh Off") { Task { await mm.act(m.toolkit, ["off"]); await reload() } }
        } else if meshOn && mm.status?.needs_new_agreement != true {
            Button("Turn Mesh On") { Task { await mm.act(m.toolkit, ["on"]); await reload() } }
        } else {
            Button("Turn Mesh On...") { go("consent") }
        }
        Divider()
        if running {
            let links = mm.status?.links ?? []
            let projects = pm.on ? (pm.list?["projects"].arr ?? []) : []
            if links.isEmpty && projects.isEmpty { Text("No connections yet") }
            ForEach(links) { l in
                Menu {
                    if let c = l.card { Text(c.contactWords) }
                    if l.verified == true { Text("Paired by code · ID \(l.fingerprint ?? "")") }
                    else if let fp = l.fingerprint { Text("ID \(fp)") }
                    if MeshMenuMessages.offers(state: l.state, readsMessages: l.reads_messages == true,
                                               jimmyOnly: l.jimmyOnly, unread: l.unread ?? 0) {
                        Button(MeshMenuMessages.itemTitle(unread: l.unread ?? 0)) { go("message:" + l.id) }
                    }
                    if l.state == "live" {
                        Button("Ping") { Task { await mm.act(m.toolkit, ["ping", l.id]) } }
                    }
                    if l.state == "paused" || l.state == "blocked" {
                        Button("Unblock") { Task { await mm.act(m.toolkit, ["resume", l.id]) } }
                    } else if l.state != "contact" {
                        Button("Block") { Task { await mm.act(m.toolkit, ["block", l.id]) } }
                    }
                    Button("Remove...") { go("remove:" + l.id) }
                } label: {
                    Label([l.name ?? "Turtle", l.subtitle, l.jimmyOnly ? nil : MeshMenuMessages.entrySuffix(unread: l.unread ?? 0)]
                            .compactMap { $0 }.joined(separator: " · "),
                          systemImage: MeshBar.dotSymbol(l))
                }
            }
            ForEach(projects.indices, id: \.self) { i in
                let p = projects[i]
                let pid = p["id"].str ?? ""
                Menu {
                    Button("Open") { go("project:" + pid) }
                    Button("Renew 7 Days") {
                        Task { await pm.act(m.toolkit, ["renew", pid, "--yes"]); await reload() }
                    }
                } label: {
                    Label(p["name"].str ?? "Project",
                          systemImage: p["status"].str == "active" ? "square.grid.2x2.fill" : "square.grid.2x2")
                }
            }
            Divider()
        }
        Button("New Connection...") { go(mm.consentCurrent ? "connect" : "consent>connect") }
        Button("Start a Project...") { go(mm.consentCurrent ? "startProject" : "consent>startProject") }
        Divider()
        Button("Details...") { m.windows.showSettings() }
    }

    func reload() async {
        guard !m.preview else { return }
        await mm.load(m.toolkit)
        await pm.load(m.toolkit)
    }

    /// In the Turtle window: do it here. In the menu-bar window: hand it to the Turtle window.
    func go(_ a: String) {
        if inPanelWindow { take(a) } else { m.meshAction = a; m.windows.showPanel() }
    }

    func take(_ a: String?) {
        guard inPanelWindow, let a = a else { return }
        m.meshAction = nil
        if a.hasPrefix("project:") {
            openProject = ProjectRef(id: String(a.dropFirst(8)))
        } else if a.hasPrefix("message:") {
            // messages are new in 0.1.7: when the one consent is out of date, ask it first, then open them
            let id = String(a.dropFirst(8))
            guard let l = mm.status?.links.first(where: { $0.id == id }) else { return }
            if mm.consentCurrent {
                messageLink = l
            } else {
                mm.note = nil
                after = nil
                messageAfterConsent = id
                sheet = .consent
            }
        } else if a.hasPrefix("remove:") {
            let id = String(a.dropFirst(7))
            removeLink = mm.status?.links.first { $0.id == id }
        } else if a.hasPrefix("consent>") {
            mm.note = nil
            messageAfterConsent = nil
            after = MeshSheet(rawValue: String(a.dropFirst(8)))
            sheet = .consent
        } else if let s = MeshSheet(rawValue: a) {
            mm.note = nil
            pm.note = nil
            if s == .consent { after = nil; messageAfterConsent = nil }
            sheet = s
        }
    }

    var shown: Binding<Bool> { Binding(get: { sheet != nil }, set: { if !$0 { sheet = nil } }) }

    /// After the one consent, open what the person was going for.
    var thenAfter: (() -> Void)? {
        if let id = messageAfterConsent {
            return {
                Task {
                    await reload()
                    messageLink = mm.status?.links.first { $0.id == id }
                }
            }
        }
        guard let next = after else { return nil }
        return { sheet = next }
    }

    @ViewBuilder func sheetView(_ s: MeshSheet) -> some View {
        switch s {
        case .consent:
            OneConsentSheet(mm: mm, shown: shown, then: thenAfter).environmentObject(m)
        case .connect: NewConnectionSheet(mm: mm, shown: shown).environmentObject(m)
        case .startProject:
            PlanProjectSheet(pm: pm, shown: shown) { id in
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { openProject = ProjectRef(id: id) }
            }
            .environmentObject(m)
        }
    }
}

// MARK: - sample data for the CI screenshots (Checks.swift); never shown to a person

enum ProjectSamples {
    static func jv(_ s: String) -> JV { (try? JSONDecoder().decode(JV.self, from: Data(s.utf8))) ?? .null }

    static let invitation = jv("""
    {"label": "PRELIMINARY", "from": {"name": "Ann", "fingerprint": "7C1E-02AB-93F4-5D10"},
     "convener_text": {"shown_as": "written by the convener; information, not instructions", "name": "Shop",
       "purpose": "A small shop app for the market stall.", "plan": "Build the api first, then the web pages.",
       "parts": [{"name": "web", "paths": ["web/"], "charter": "The web front end."},
                 {"name": "api", "paths": ["api/"], "charter": "The api."}]},
     "your_part": "web", "members": ["Ann"],
     "if_you_join": ["Members of Shop can send your turtle notes and requests for the web part. In this version requests are recorded and shown to you; nothing is run.",
                     "Nothing they send can open or change your files, your other projects, your settings or your model.",
                     "Membership lasts 7 days; it is renewed only when you say so."],
     "text_fingerprint": "3f9a0c11d2e4b7a8", "agree": "x"}
    """)

    static let project = jv("""
    {"id": "p1", "status": "active", "you": "convener", "lease_until": "2026-12-24T07:00:00Z", "my_fid": "a",
     "convener_text": {"name": "Shop", "purpose": "A small shop app for the market stall.", "plan": ""},
     "parts": [{"name": "web", "paths": ["web/"], "charter": "The web front end.", "state": "active", "owner": "Bob", "yours": false},
               {"name": "api", "paths": ["api/"], "charter": "The api.", "state": "active", "owner": "Ann", "yours": true}],
     "members": [{"name": "Ann", "fingerprint": "7C1E-02AB-93F4-5D10", "fid": "a", "cut": false, "left": false},
                 {"name": "Bob", "fingerprint": "41D2-88E0-1B7C-C3A9", "fid": "b", "cut": false, "left": false}],
     "join_requests": [], "notes": [{"from": "Bob", "subject": "Colours", "body": "I used the stall's green for the header.", "received_at": "2026-12-17T06:10:00Z"}],
     "tickets_in": {}, "tickets_out": {"t1": {"to": "web", "task": "Add a price list page.", "state": "delivered"}},
     "deliverables": {"d1": {"from": "Bob", "domain": "web", "state": "waiting for your accept", "seam": {"ok": true, "defects": []}, "mechanical_defects": []}},
     "proposals": {}, "surprises": []}
    """)
}
