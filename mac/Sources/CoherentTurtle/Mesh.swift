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
}

struct MeshStatus: Decodable {
    let on: Bool
    let paused: Bool
    let explain_version: String
    let needs_new_agreement: Bool?
    let me: MeshMe?
    let links: [MeshLink]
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
    let who: String?
    let h: String
    var id: String { h }
}

struct MeshLedger: Decodable { let intact: Bool; let count: Int; let rows: [MeshRow] }

struct MeshOK: Decodable { let accepted: Int?; let seq: Int?; let deleted: Bool? }

enum Mesh {
    static var appVersion: String { (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "0" }

    static func call<T: Decodable>(_ t: Toolkit, _ args: [String], as: T.Type) async -> (T?, String?) {
        let r = await t.run(["mesh"] + args + ["--json"], timeout: 60, env: ["TURTLE_APP_VERSION": appVersion])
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
        case "blocked": return "Blocked"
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

struct MeshSection: View {
    @EnvironmentObject var m: AppModel
    @StateObject private var mm = MeshModel()
    @State private var showConsent = false
    @State private var showLedger = false
    @State private var showJoin = false
    @State private var confirmLeave = false

    var body: some View {
        Section("Turtle mesh") {
            if let s = mm.status, s.on {
                if let me = s.me {
                    LabeledContent("Your turtle") {
                        Text("\(me.name ?? "-")  ·  \(me.fingerprint ?? "")").textSelection(.enabled)
                    }
                }
                if s.paused {
                    Text("Paused: your turtle isn't reading or sending anything. Your contacts and record are kept.")
                        .font(.caption).foregroundColor(.orange).fixedSize(horizontal: false, vertical: true)
                }
                if s.needs_new_agreement == true {
                    Button("The explanation changed. Read it again...") { showConsent = true }
                }
                ForEach(s.links) { l in MeshLinkRow(l: l, mm: mm) }
                HStack {
                    Button("Invite a Turtle...") {
                        if let u = m.chooseFolder("Choose a folder you share with the other person") {
                            Task { await mm.invite(m.toolkit, folder: u.path) }
                        }
                    }
                    Button("Join with a Code...") { showJoin = true }
                }
                .disabled(mm.busy || s.paused)
                if let c = mm.lastCode {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Send this code to the other person, in a way you trust. They choose the same shared "
                             + "folder and paste it in Join with a Code. It works for one turtle.")
                            .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                        HStack {
                            Text(c).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                                .lineLimit(2).fixedSize(horizontal: false, vertical: true)
                            Button("Copy") {
                                NSPasteboard.general.clearContents()
                                NSPasteboard.general.setString(c, forType: .string)
                            }.controlSize(.small)
                        }
                    }
                }
                HStack {
                    Button("Your Record...") { showLedger = true }
                    Button(s.paused ? "Resume Mesh" : "Pause Mesh") {
                        Task { await mm.act(m.toolkit, [s.paused ? "unpause" : "pause"]) }
                    }
                    Spacer()
                    Button("Leave...", role: .destructive) { confirmLeave = true }
                }
                .disabled(mm.busy)
            } else {
                Text("Off. Turtle mesh lets your turtle ping turtles run by people you know: \"are you there?\" and "
                     + "\"yes, I'm here\". Nothing is shared unless you turn it on.")
                    .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                Button("Learn More...") { showConsent = true }.disabled(m.preview)
            }
            if let n = mm.note {
                Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
        .task { if !m.preview { await mm.load(m.toolkit) } }
        .sheet(isPresented: $showConsent) { MeshConsentSheet(mm: mm, shown: $showConsent).environmentObject(m) }
        .sheet(isPresented: $showLedger) { MeshLedgerSheet(shown: $showLedger).environmentObject(m) }
        .sheet(isPresented: $showJoin) { MeshJoinSheet(mm: mm, shown: $showJoin).environmentObject(m) }
        .confirmationDialog("Leave turtle mesh?", isPresented: $confirmLeave) {
            Button("Leave and Delete My Record", role: .destructive) {
                Task { await mm.act(m.toolkit, ["leave", "--delete"]); mm.lastCode = nil }
            }
        } message: {
            Text("Deletes your mesh keys, contacts and record from this Mac and removes the notes your turtle left in "
                 + "shared folders. What other turtles already received stays in their own record.")
        }
    }
}

struct MeshLinkRow: View {
    @EnvironmentObject var m: AppModel
    let l: MeshLink
    @ObservedObject var mm: MeshModel
    @State private var confirmRemove = false

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack {
                VStack(alignment: .leading, spacing: 1) {
                    Text(l.name ?? "Turtle").font(.body)
                    Text([l.subtitle, Mesh.stateLine(l)].compactMap { $0 }.joined(separator: " · "))
                        .font(.caption).foregroundColor(.secondary)
                }
                Spacer()
                if l.state == "live" {
                    Button("Ping") { Task { await mm.act(m.toolkit, ["ping", l.id]) } }.controlSize(.small)
                }
                if l.state == "paused" || l.state == "blocked" {
                    Button("Unblock") { Task { await mm.act(m.toolkit, ["resume", l.id]) } }.controlSize(.small)
                } else if l.state != "contact" {
                    Button("Block") { Task { await mm.act(m.toolkit, ["block", l.id]) } }.controlSize(.small)
                }
                Button("Remove") { confirmRemove = true }.controlSize(.small)
            }
            .disabled(mm.busy)
            if let fp = l.fingerprint {
                Text("Fingerprint \(fp)").font(.system(.caption2, design: .monospaced)).foregroundColor(.secondary)
                    .textSelection(.enabled)
            }
            let seen = [Mesh.when(l.last_pong).map { "last answered \($0)" },
                        l.waiting_reply == true ? "ping waiting for an answer" : nil,
                        Mesh.when(l.last_seen).map { "last heard \($0)" },
                        l.folder_name.map { "folder \($0)" }].compactMap { $0 }
            if !seen.isEmpty { Text(seen.joined(separator: " · ")).font(.caption2).foregroundColor(.secondary) }
            if let n = l.note {
                Text(n).font(.caption).foregroundColor(l.state == "paused" ? .orange : .secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .confirmationDialog("Remove \(l.name ?? "this turtle")?", isPresented: $confirmRemove) {
            Button("Remove", role: .destructive) { Task { await mm.act(m.toolkit, ["remove", l.id]) } }
        } message: {
            Text("Your turtle forgets this contact and removes the notes it left for it. Your record keeps what "
                 + "happened.")
        }
    }
}

/// The full explanation, the name others will see, and the choice. Turning on records the version of this text.
struct MeshConsentSheet: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var mm: MeshModel
    @Binding var shown: Bool
    @State private var name = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(mm.explain?.title ?? "Turtle mesh").font(.title2).bold()
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if let x = mm.explain {
                        ForEach(x.sections, id: \.heading) { p in
                            VStack(alignment: .leading, spacing: 3) {
                                Text(p.heading).font(.headline)
                                Text(p.text).font(.callout).fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    } else {
                        ProgressView().controlSize(.small)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            TextField("The name other turtles will see", text: $name)
            if let n = mm.note { Text(n).font(.caption).foregroundColor(.red) }
            HStack {
                Spacer()
                Button("Not Now") { shown = false }.keyboardShortcut(.cancelAction)
                Button(mm.status?.on == true ? "I Agree" : "Turn On") {
                    guard let v = mm.explain?.version else { return }
                    Task {
                        if await mm.act(m.toolkit, ["on", "--agree", v, "--name", name]) { shown = false }
                    }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(mm.explain == nil || mm.busy || name.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(20)
        .frame(width: 520, height: 600)
        .task {
            name = mm.status?.me?.name ?? m.turtleName
            await mm.loadExplain(m.toolkit)
        }
    }
}

struct MeshJoinSheet: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var mm: MeshModel
    @Binding var shown: Bool
    @State private var code = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Join with a code").font(.title3).bold()
            Text("Paste the code the other person sent you, then choose the folder you share with them.")
                .font(.callout).fixedSize(horizontal: false, vertical: true)
            TextField("turtle-mesh1-...", text: $code)
            HStack {
                Spacer()
                Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction)
                Button("Choose Shared Folder and Join") {
                    guard let u = m.chooseFolder("Choose the folder you share with the other person") else { return }
                    Task {
                        if await mm.act(m.toolkit, ["join", "--code", code, "--folder", u.path]) { shown = false }
                    }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(code.trimmingCharacters(in: .whitespaces).isEmpty || mm.busy)
            }
        }
        .padding(20)
        .frame(width: 460)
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
                        let extra = (r.who != nil ? [r.who, r.note] : [r.link.map { "turtle \($0)" }, r.name, r.note]).compactMap { $0 }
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
