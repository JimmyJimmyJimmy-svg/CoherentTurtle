import AppKit
import SwiftUI
import TurtleCore

// Turtle mesh (0.1.4): opt-in pings between turtles. Everything here asks `organism mesh ... --json`
// (core/mesh/mesh.py); the explanation shown before turning it on is the toolkit's own text, and turning it on
// records the version of exactly that text.

struct MeshExplain: Decodable {
    struct Part: Decodable { let heading: String; let text: String }
    let version: String
    let title: String
    let sections: [Part]
}

struct MeshMe: Decodable { let name: String?; let fingerprint: String? }

struct MeshLink: Decodable, Identifiable {
    let id: String
    let name: String?
    let subtitle: String?
    let state: String
    let fingerprint: String?
    let version: String?
    let last_seen: String?
    let last_ping: String?
    let last_pong: String?
    let note: String?
    let folder_name: String?
    let waiting_reply: Bool?
    let is_jimmy: Bool?
    let contact_only: Bool?
    let carrier: String?          // 0.1.6: "internet" (linked by code) or "folder"
    let verified: Bool?           // the key came inside the code-locked pairing (no manual compare needed)
    let dot: String?              // green / yellow / gray
    let unread: Int?              // 0.1.7: messages not yet opened
    let reads_messages: Bool?     // 0.1.7: the other turtle's Turtle reads messages and invitations
    let card: AbilityFacts?       // 0.1.7 M4: what that turtle shares about itself (a claim, not a trust mark)
    let card_shared: Bool?        // we sent ours to it
    let joined_via_jimmy: Bool?   // 0.1.8, Jimmy's own turtle: this turtle joined through Jimmy's door
    let online: Bool?             // 0.1.8, joined turtles: it reached Jimmy in the last 5 minutes
    let last_online: String?
    let reads_shares: Bool?       // 0.2 M3: the other turtle's Turtle can receive shared items

    /// The connection with Jimmy (either side) carries names, online state and ability cards only.
    var jimmyOnly: Bool { joined_via_jimmy == true || (is_jimmy == true && state != "contact") }
}

/// Connect to Jimmy (0.1.8): its own yes. `is_me` = this turtle is Jimmy (it lists who joined instead).
struct MeshJimmy: Decodable {
    let is_me: Bool?
    let available: Bool?
    let agreed: Bool?
    let state: String?            // connected / waiting / off
    let label: String?            // "Connected to Jimmy" / "Waiting for Jimmy" / "Not connected"
    let why: String?
    let version: String?
    let lines: [String]?
    let fingerprint: String?
    let test_card: Bool?
    let knock_problem: String?
    let joined: Int?              // Jimmy's side
    let door: Bool?               // Jimmy's side
}

struct MeshLimits: Decodable { let message_bytes: Int?; let in_per_day: Int?; let out_per_day: Int? }

struct MeshStatus: Decodable {
    let on: Bool
    let paused: Bool
    let explain_version: String
    let needs_new_agreement: Bool?
    let me: MeshMe?
    let links: [MeshLink]
    let consent: MeshConsentState?
    let pairing: [MeshPairing]?
    let limits: MeshLimits?
    let jimmy: MeshJimmy?
    let share_active: Bool?       // 0.2 M3: something is being sent or arriving
}

struct MeshInvite: Decodable { let id: String; let code: String }

struct MeshRow: Decodable, Identifiable {
    let at: String
    let link: String?
    let dir: String
    let kind: String
    let result: String
    let note: String?
    let name: String?
    let h: String
    var id: String { h }
}

struct MeshLedger: Decodable { let intact: Bool; let count: Int; let rows: [MeshRow] }

struct MeshOK: Decodable { let accepted: Int?; let seq: Int?; let deleted: Bool? }

enum Mesh {
    static var appVersion: String { (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "0" }

    static func call<T: Decodable>(_ t: Toolkit, _ args: [String], as: T.Type,
                                   timeout: TimeInterval = 60) async -> (T?, String?) {
        let r = await t.run(["mesh"] + args + ["--json"], timeout: timeout, env: ["TURTLE_APP_VERSION": appVersion])
        return Toolkit.decodeReply(r, as: T.self)
    }

    /// "2026-12-17T01:51:47Z" -> "Dec 17, 1:51 AM" in the person's own time zone.
    static func when(_ iso: String?) -> String? {
        guard let iso = iso, let d = ISO8601DateFormatter().date(from: iso) else { return nil }
        let f = DateFormatter()
        f.dateStyle = .medium
        f.timeStyle = .short
        return f.string(from: d)
    }

    static func stateLine(_ l: MeshLink) -> String {
        switch l.state {
        case "contact": return "Contact"
        case "waiting": return "Waiting for the other turtle to say hello"
        case "live": return "Linked"
        case "paused": return "Paused"
        case "blocked": return "Paused by you"
        default: return l.state
        }
    }
}

@MainActor
final class MeshModel: ObservableObject {
    @Published var status: MeshStatus?
    @Published var explain: MeshExplain?
    @Published var note: String?
    @Published var busy = false
    @Published var lastCode: String?
    @Published var consentText: MeshConsentText?
    @Published var settings: MeshSettingsReply?

    func load(_ t: Toolkit) async {
        let (s, e) = await Mesh.call(t, ["status"], as: MeshStatus.self)
        if let s = s { status = s; note = nil } else if let e = e { note = "Turtle mesh couldn't be read: \(e)" }
    }

    func loadExplain(_ t: Toolkit) async {
        let (x, e) = await Mesh.call(t, ["explain"], as: MeshExplain.self)
        if let x = x { explain = x } else { note = e ?? "The explanation couldn't be read. Try again in a moment." }
    }

    @discardableResult
    func act(_ t: Toolkit, _ args: [String]) async -> Bool {
        busy = true
        defer { busy = false }
        let (_, e) = await Mesh.call(t, args, as: MeshOK.self)
        await load(t)
        if let e = e { note = "That didn't work: \(e)"; return false }
        return true
    }

    func invite(_ t: Toolkit, folder: String) async {
        busy = true
        defer { busy = false }
        let (r, e) = await Mesh.call(t, ["invite", "--folder", folder], as: MeshInvite.self)
        await load(t)
        if let r = r { lastCode = r.code } else { note = "That didn't work: \(e ?? "no answer")" }
    }
}

/// Settings > Turtle mesh (0.1.6): the switch, the connections, New Connection; everything else behind Details and
/// Advanced.
struct MeshSection: View {
    @EnvironmentObject var m: AppModel
    @StateObject private var mm = MeshModel()
    @State private var showConsent = false
    @State private var showConnect = false
    @State private var showLedger = false
    @State private var confirmLeave = false
    @State private var showJimmy = false
    @State private var consentThen: (() -> Void)?

    var on: Bool { mm.status?.on == true && mm.status?.paused != true }

    var body: some View {
        Section("Turtle mesh") {
            Toggle("Turtle mesh", isOn: Binding(get: { on }, set: { v in switchTo(v) }))
                .disabled(mm.busy || m.preview)
            if on {
                let links = mm.status?.links ?? []
                ForEach(links) { l in
                    MeshLinkRow(l: l, mm: mm, mine: mm.status?.me?.fingerprint) { then in
                        consentThen = then
                        showConsent = true
                    }
                }
                if let j = mm.status?.jimmy {
                    MeshJimmyRow(j: j, mm: mm) {
                        if mm.consentCurrent {
                            showJimmy = true
                        } else {
                            consentThen = { showJimmy = true }
                            showConsent = true
                        }
                    }
                }
                Button("New Connection...") { connect() }.disabled(mm.busy)
            }
            if mm.status?.on == true {
                DisclosureGroup("Details") {
                    VStack(alignment: .leading, spacing: 8) {
                        if let me = mm.status?.me {
                            Text("\(me.name ?? "-")  ·  ID \(me.fingerprint ?? "")").font(.callout).textSelection(.enabled)
                        }
                        HStack {
                            Button("Your Record...") { showLedger = true }
                            Button("Learn More...") { consentThen = nil; showConsent = true }
                            Spacer()
                            Button("Leave...", role: .destructive) { confirmLeave = true }
                        }
                        .controlSize(.small)
                    }
                    .padding(.top, 4)
                }
                AbilityCardBox()
                MeshAdvanced(mm: mm)
            }
            if let n = mm.note {
                Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
        .task { if !m.preview { await mm.load(m.toolkit) } }
        .sheet(isPresented: $showConsent, onDismiss: { Task { await mm.load(m.toolkit) } }) {
            OneConsentSheet(mm: mm, shown: $showConsent, then: consentThen).environmentObject(m)
        }
        .sheet(isPresented: $showConnect, onDismiss: { Task { await mm.load(m.toolkit) } }) {
            NewConnectionSheet(mm: mm, shown: $showConnect).environmentObject(m)
        }
        .sheet(isPresented: $showLedger) { MeshLedgerSheet(shown: $showLedger).environmentObject(m) }
        .sheet(isPresented: $showJimmy, onDismiss: { Task { await mm.load(m.toolkit) } }) {
            MeshJimmySheet(mm: mm, shown: $showJimmy).environmentObject(m)
        }
        .confirmationDialog("Leave turtle mesh?", isPresented: $confirmLeave) {
            Button("Leave and Delete My Record", role: .destructive) {
                Task { await mm.act(m.toolkit, ["leave", "--delete"]); mm.lastCode = nil }
            }
        } message: {
            Text("Deletes your mesh keys, contacts and record from this Mac. What other turtles already received stays "
                 + "in their own record.")
        }
    }

    /// On: the one consent if it was never given (or is out of date), else just resume. Off: pause everything.
    func switchTo(_ v: Bool) {
        if v && (mm.status?.on != true || mm.status?.needs_new_agreement == true) {
            consentThen = nil
            showConsent = true
        } else {
            Task { await mm.act(m.toolkit, [v ? "on" : "off"]) }
        }
    }

    func connect() {
        if mm.consentCurrent {
            showConnect = true
        } else {
            consentThen = { showConnect = true }
            showConsent = true
        }
    }
}

struct MeshLinkRow: View {
    @EnvironmentObject var m: AppModel
    let l: MeshLink
    @ObservedObject var mm: MeshModel
    var mine: String?
    /// Messages and invitations are new in 0.1.7: when the one consent is out of date, ask it first, then go on.
    var askConsent: (@escaping () -> Void) -> Void = { $0() }
    @State private var confirmRemove = false
    @State private var sheet: MeshContactAction?

    var items: [MeshContactAction] {
        let all = MeshContactMenu.items(state: l.state, readsMessages: l.reads_messages == true)
        return l.jimmyOnly ? all.filter { $0 != .sendMessage && $0 != .inviteToProject } : all
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 8) {
                StatusDot(dot: l.dot ?? (l.state == "live" ? "green" : l.state == "waiting" ? "yellow" : "gray"))
                Text(l.name ?? "Turtle")
                if let s = l.subtitle { Text(s).font(.caption).foregroundColor(.secondary) }
                if l.verified == true { VerifiedBadge(theirs: l.fingerprint, mine: mine) }
                if let n = l.unread, n > 0 {
                    Button { open(.sendMessage) } label: {
                        Text(n == 1 ? "1 new message" : "\(n) new messages").font(.caption).bold()
                            .padding(.horizontal, 6).padding(.vertical, 1)
                            .background(Capsule().fill(Color.accentColor.opacity(0.18)))
                    }
                    .buttonStyle(.plain)
                }
                Spacer()
                if l.state == "live" {
                    Button("Ping") { Task { await mm.act(m.toolkit, ["ping", l.id]) } }.controlSize(.small)
                }
                Menu {
                    ForEach(items, id: \.self) { a in
                        if (a == .pause || a == .resume) && items.first != a { Divider() }
                        Button(a.title, role: a == .remove ? .destructive : nil) { open(a) }.help(a.explain)
                    }
                    if l.state == "live" && l.reads_messages != true && !l.jimmyOnly {
                        Text("Messages need Turtle 0.1.7 on their Mac")
                    }
                    if let fp = l.fingerprint { Divider(); Text("ID \(fp)") }
                    if let w = Mesh.when(l.last_pong) { Text("Last answered \(w)") }
                } label: { Image(systemName: "ellipsis.circle") }
                .menuStyle(.borderlessButton).fixedSize()
                .help("Actions for \(l.name ?? "this turtle")")
            }
            .disabled(mm.busy)
            if l.joined_via_jimmy == true && l.online != true {
                Text(offlineLine)
                    .font(.caption).foregroundColor(.secondary)
            }
            if let c = l.card {
                Text(c.contactWords).font(.caption).foregroundColor(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let n = l.note, l.state == "paused" || l.state == "blocked" {
                Text(n).font(.caption).foregroundColor(.orange).fixedSize(horizontal: false, vertical: true)
            }
        }
        .help(l.fingerprint.map { "ID \($0)" } ?? "")
        .confirmationDialog("Remove \(l.name ?? "this turtle")?", isPresented: $confirmRemove) {
            Button("Remove", role: .destructive) {
                Task { await mm.act(m.toolkit, MeshContactMenu.args(.remove, link: l.id)) }
            }
        } message: {
            Text("Your turtle forgets this contact. Your record keeps what happened.")
        }
        .sheet(item: $sheet, onDismiss: { Task { await mm.load(m.toolkit) } }) { a in
            switch a {
            case .inviteToProject:
                MeshInviteToSheet(link: l, shown: shownBinding).environmentObject(m)
            case .showShared:
                MeshSharedSheet(link: l, shown: shownBinding).environmentObject(m)
            default:
                MeshMessagesSheet(link: l, mm: mm, shown: shownBinding).environmentObject(m)
            }
        }
    }

    var offlineLine: String {
        guard let w = Mesh.when(l.last_online) else { return "Offline" }
        return "Offline · last seen " + w
    }

    var shownBinding: Binding<Bool> { Binding(get: { sheet != nil }, set: { if !$0 { sheet = nil } }) }

    func open(_ a: MeshContactAction) {
        switch a {
        case .pause, .resume:
            Task { await mm.act(m.toolkit, MeshContactMenu.args(a, link: l.id)) }
        case .remove:
            confirmRemove = true
        case .showShared:
            sheet = a
        case .sendMessage, .inviteToProject:
            if mm.consentCurrent { sheet = a } else { askConsent { sheet = a } }
        }
    }
}


/// What a shared folder is, said before any file dialog opens (owner 2026-12-17: "Invite a Turtle opens Finder with
/// an Allow button -- how is this inviting a turtle?"). Used by the ping invite/join and by projects.
struct SharedFolderExplainer: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Turtles talk through a folder that both of you can see. Your turtle leaves sealed notes there and "
                 + "reads the other turtle's notes from it.")
                .fixedSize(horizontal: false, vertical: true)
            Text("Good shared folders: a shared iCloud Drive folder, a shared Dropbox folder, a Syncthing folder, or a "
                 + "USB stick you pass back and forth. Share the folder with the other person first, the usual way for "
                 + "that service.")
                .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        .font(.callout)
    }
}

/// A code shown big, with Copy and a ready-to-send message.
struct InviteCodeBox: View {
    let code: String
    let message: String
    @State private var copied: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(code).font(.system(.title3, design: .monospaced)).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.1)))
            HStack {
                Button("Copy Code") { copy(code, "Code copied") }
                Button("Copy Message") { copy(message, "Message copied") }
                if let c = copied { Text(c).font(.caption).foregroundColor(.secondary) }
            }
            GroupBox("Ready to send") {
                Text(message).font(.callout).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    func copy(_ s: String, _ said: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(s, forType: .string)
        copied = said
    }
}

struct MeshInviteSheet: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var mm: MeshModel
    @Binding var shown: Bool
    @State private var folder: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Invite a turtle").font(.title2).bold()
            if let c = mm.lastCode {
                Text("Send this to the other person, in a way you trust (a message or email you already use).")
                    .font(.callout).fixedSize(horizontal: false, vertical: true)
                InviteCodeBox(code: c, message: "I'd like to link our turtles. Install Coherent Turtle, open Settings > "
                              + "Turtle mesh > Advanced > Join Through a Shared Folder, choose the same shared folder"
                              + (folder.map { " (\($0))" } ?? "") + ", and paste this code: \(c)")
                Text("What happens next: when they join, they show in your list as waiting, then as linked once both "
                     + "turtles have said hello. The code works for one turtle.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            } else {
                SharedFolderExplainer()
                Text("Next, choose that folder here. Your turtle then makes a one-time code for you to send.")
                    .font(.callout).fixedSize(horizontal: false, vertical: true)
            }
            if let n = mm.note { Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            HStack {
                Spacer()
                if mm.lastCode == nil {
                    Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction)
                    Button("Choose Shared Folder...") {
                        guard let u = m.chooseFolder("Choose the folder you share with the other person",
                                                     prompt: "Use This Folder",
                                                     message: "Pick the folder both of you can see (iCloud Drive, "
                                                         + "Dropbox, Syncthing or a USB stick).") else { return }
                        folder = u.lastPathComponent
                        Task { await mm.invite(m.toolkit, folder: u.path) }
                    }
                    .keyboardShortcut(.defaultAction).disabled(mm.busy)
                } else {
                    Button("Done") { shown = false }.keyboardShortcut(.defaultAction)
                }
            }
        }
        .padding(20)
        .frame(width: 520)
    }
}

struct MeshJoinSheet: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var mm: MeshModel
    @Binding var shown: Bool
    @State private var code = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Join with a code").font(.title2).bold()
            Text("Someone sent you a code to link your turtles. Their turtle and yours will talk through a folder you "
                 + "both can see.")
                .font(.callout).fixedSize(horizontal: false, vertical: true)
            Text("1. Make sure the folder they shared with you is on this Mac (for example in iCloud Drive or "
                 + "Dropbox, or on the USB stick they gave you).\n2. Paste the code below.\n3. Choose that same folder.")
                .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            TextField("Paste the code here", text: $code)
            Text("What happens next: your turtle says hello in the folder; when the other turtle answers, they show "
                 + "as linked in your list.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            if let n = mm.note { Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            HStack {
                Spacer()
                Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction)
                Button("Choose the Shared Folder and Join...") {
                    guard let u = m.chooseFolder("Choose the folder you share with the person who sent the code",
                                                 prompt: "Use This Folder") else { return }
                    Task {
                        if await mm.act(m.toolkit, ["join", "--code", code.trimmingCharacters(in: .whitespacesAndNewlines),
                                                    "--folder", u.path]) { shown = false }
                    }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(code.trimmingCharacters(in: .whitespaces).isEmpty || mm.busy)
            }
        }
        .padding(20)
        .frame(width: 520)
    }
}

/// Your own record: every hello, ping and reply sent and received, newest first.
struct MeshLedgerSheet: View {
    @EnvironmentObject var m: AppModel
    @Binding var shown: Bool
    @State private var ledger: MeshLedger?
    @State private var note: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Your mesh record").font(.title3).bold()
            if let l = ledger {
                Text(l.intact ? "\(l.count) entries, kept only on this Mac. Unchanged since written."
                              : "\(l.count) entries. Some entries were changed after they were written.")
                    .font(.caption).foregroundColor(l.intact ? .secondary : .orange)
                List(Array(l.rows.reversed())) { r in
                    VStack(alignment: .leading, spacing: 1) {
                        Text("\(Mesh.when(r.at) ?? r.at)  \(r.dir == "in" ? "received" : r.dir == "out" ? "sent" : "")"
                             + " \(r.kind): \(r.result)").font(.caption)
                        let extra = [r.link.map { "turtle \($0)" }, r.name, r.note].compactMap { $0 }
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
        .frame(width: 520, height: 520)
        .task {
            let (l, e) = await Mesh.call(m.toolkit, ["ledger", "--limit", "500"], as: MeshLedger.self)
            ledger = l
            note = l == nil ? (e ?? "Your record couldn't be read.") : nil
        }
    }
}
