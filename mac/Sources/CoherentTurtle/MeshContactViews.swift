import AppKit
import SwiftUI
import TurtleCore

// 0.1.7 M3: the sheets behind the contact menu (MeshContactMenu in TurtleCore). Each button runs one toolkit verb
// (`organism mesh message|messages|invite-to|shared ... --json`); every word about the other turtle comes from the
// toolkit, and what they typed is shown as plain text, never as instructions.

/// Messages with one turtle: what you both sent (newest last), project invitations with a Join button, and a box to
/// write a short message.
struct MeshMessagesSheet: View {
    @EnvironmentObject var m: AppModel
    let link: MeshLink
    @ObservedObject var mm: MeshModel
    @Binding var shown: Bool
    var sample: JV? = nil            // CI screenshots
    @State var reply: JV?
    @State var text = ""
    @State var problem: String?
    @State var busy = false
    @State var joinCode: String?
    @State var invitation: JV?        // what `project look --code` read: the real invitation, not the sender's words

    var messages: [JV] { (reply ?? sample)?["messages"].arr ?? [] }
    var canSend: Bool { (reply ?? sample)?["can_send"].bool ?? (link.reads_messages == true) }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(link.name ?? "Turtle").font(.title2).bold()
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 8) {
                        if messages.isEmpty {
                            Text("No messages yet.").foregroundColor(.secondary).padding(.vertical, 20)
                        }
                        ForEach(Array(messages.enumerated()), id: \.offset) { i, x in row(x).id(i) }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(minHeight: 220, maxHeight: 360)
                .onChangeOf(messages.count) { n in if n > 0 { proxy.scrollTo(n - 1, anchor: .bottom) } }
            }
            if canSend {
                VStack(alignment: .leading, spacing: 4) {
                    TextField("Message", text: $text, axis: .vertical)
                        .lineLimit(2...5)
                        .textFieldStyle(.roundedBorder)
                    HStack {
                        let left = MeshContactMenu.bytesLeft(text)
                        Text(left >= 0 ? "Only these words are sent. \(left) left." : "Too long by \(-left).")
                            .font(.caption).foregroundColor(left >= 0 ? .secondary : .red)
                        Spacer()
                        Button("Send") { Task { await send() } }
                            .keyboardShortcut(.return, modifiers: .command)
                            .disabled(busy || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || left < 0)
                    }
                }
            } else {
                Text((reply ?? sample)?["why_not"].str ?? "\(link.name ?? "This turtle") needs Turtle 0.1.7 or later to read messages.")
                    .font(.callout).foregroundColor(.secondary)
            }
            if let p = problem {
                Text(p).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            HStack { Spacer(); Button("Done") { shown = false }.keyboardShortcut(.cancelAction) }
        }
        .padding(20)
        .frame(width: 460)
        .task { await refresh(sync: false); await keepFresh() }
        .sheet(item: Binding(get: { joinCode.map { JoinCode(code: $0) } }, set: { joinCode = $0?.code })) { j in
            NewConnectionSheet(mm: mm, shown: Binding(get: { joinCode != nil }, set: { if !$0 { joinCode = nil } }),
                               stage: .project, entered: j.code,
                               result: .o(["code": .s(j.code), "invitation": invitation ?? .null])).environmentObject(m)
        }
    }

    struct JoinCode: Identifiable { let code: String; var id: String { code } }

    @ViewBuilder
    func row(_ x: JV) -> some View {
        let mine = x["dir"].str == "out"
        VStack(alignment: mine ? .trailing : .leading, spacing: 3) {
            if x["kind"].str == "invite" {
                VStack(alignment: .leading, spacing: 4) {
                    Text(mine ? "You invited \(link.name ?? "them") to a project" : "Invitation to a project")
                        .font(.caption).foregroundColor(.secondary)
                    Text("\(x["project"].str ?? "-"), part \"\(x["part"].str ?? "-")\"").bold()
                    if x["expired"].bool {
                        Text("This code has expired; ask for a new invitation.").font(.caption).foregroundColor(.secondary)
                    } else if !mine, let c = x["code"].str {
                        Button("Read the Invitation...") { Task { await look(c) } }.controlSize(.small).disabled(busy)
                    }
                }
                .padding(8)
                .background(RoundedRectangle(cornerRadius: 8).stroke(Color.secondary.opacity(0.35)))
            } else {
                Text(verbatim: x["text"].str ?? "")
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 10).padding(.vertical, 6)
                    .background(RoundedRectangle(cornerRadius: 10)
                        .fill(mine ? Color.accentColor.opacity(0.18) : Color.secondary.opacity(0.12)))
            }
            if let w = Mesh.when(x["at"].str) { Text(w).font(.caption2).foregroundColor(.secondary) }
        }
        .frame(maxWidth: .infinity, alignment: mine ? .trailing : .leading)
    }

    /// Project codes only: `project look --code` pairs as a project joiner and refuses anything else (a turtle code
    /// sent as an "invitation" never links you to a stranger). The sheet then shows the convener's real invitation.
    func look(_ code: String) async {
        busy = true
        defer { busy = false }
        problem = nil
        let (v, e) = await ProjectsModel.call(m.toolkit, ["look", "--code", code, "--json"], timeout: 120)
        if let v = v { invitation = v; joinCode = code } else { problem = e ?? "That invitation could not be read." }
    }

    func refresh(sync: Bool) async {
        guard !m.preview else { return }
        if sync { _ = await Mesh.call(m.toolkit, ["sync"], as: MeshOK.self) }
        let (r, e) = await Mesh.call(m.toolkit, ["messages", link.id], as: JV.self)
        if let r = r { reply = r } else if let e = e { problem = MeshModel.plain(e) }
    }

    /// While the sheet is open, new messages show within a few seconds.
    func keepFresh() async {
        guard !m.preview else { return }
        while shown && !Task.isCancelled {
            try? await Task.sleep(nanoseconds: 5_000_000_000)
            await refresh(sync: true)
        }
    }

    func send() async {
        busy = true
        defer { busy = false }
        problem = nil
        let (_, e) = await Mesh.call(m.toolkit, MeshContactMenu.args(.sendMessage, link: link.id, text: text),
                                     as: MeshOK.self)
        if let e = e { problem = MeshModel.plain(e); return }
        text = ""
        await refresh(sync: false)
    }
}

/// Invite a connected turtle to one of your internet projects: pick the project and the part; the one-time code goes
/// to that turtle inside your link. They read the invitation and decide; you still say yes to them in the project.
struct MeshInviteToSheet: View {
    @EnvironmentObject var m: AppModel
    let link: MeshLink
    @Binding var shown: Bool
    var sample: [JV]? = nil          // CI screenshots: projects with their parts
    @State var projects: [JV] = []
    @State var pid = ""
    @State var parts: [JV] = []
    @State var part = ""
    @State var sent: JV?
    @State var problem: String?
    @State var busy = false
    @State var loaded = false

    var mine: [JV] {
        (sample ?? projects).filter { $0["role"].str == "convener" && $0["carrier"].str == "internet"
            && $0["status"].str == "active" }
    }
    /// parts nobody owns yet (`project show`: owner null)
    var openParts: [String] { parts.filter { !$0["yours"].bool && $0["owner"].str == nil }.compactMap { $0["name"].str } }
    var projectIds: [String] { mine.compactMap { $0["id"].str } }
    func projectName(_ id: String) -> String { mine.first { $0["id"].str == id }?["name"].str ?? "-" }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Invite \(link.name ?? "this turtle") to a project").font(.title2).bold()
            if let s = sent {
                HStack(spacing: 10) {
                    Image(systemName: "paperplane.circle.fill").font(.system(size: 28)).foregroundColor(.green)
                    VStack(alignment: .leading, spacing: 3) {
                        Text("Invitation sent").font(.title3).bold()
                        Text("\(link.name ?? "They") can read it for \(s["expires_in_minutes"].int ?? 10) minutes "
                             + "while their Turtle is open. When they join, say yes to them in the project.")
                            .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
            } else if loaded && mine.isEmpty {
                Text("You have no project to invite to. Projects you start over the internet appear here; projects "
                     + "in a shared folder are invited from the project itself.")
                    .foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            } else {
                Picker("Project", selection: $pid) {
                    ForEach(projectIds, id: \.self) { id in Text(projectName(id)).tag(id) }
                }
                Picker("Part they would own", selection: $part) {
                    ForEach(openParts, id: \.self) { d in Text(d).tag(d) }
                }
                .disabled(openParts.isEmpty)
                if !pid.isEmpty && openParts.isEmpty && loaded {
                    Text("Every part of this project already has an owner. Add a part in the project first.")
                        .font(.caption).foregroundColor(.secondary)
                }
                Text("They see the project's name, its description and this part, and decide. Nothing else is sent.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if let p = problem {
                Text(p).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                Spacer()
                if sent == nil {
                    Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction)
                    Button("Send Invitation") { Task { await invite() } }
                        .keyboardShortcut(.defaultAction).disabled(busy || pid.isEmpty || part.isEmpty)
                } else {
                    Button("Done") { shown = false }.keyboardShortcut(.defaultAction)
                }
            }
        }
        .padding(20)
        .frame(width: 460)
        .task { await load() }
        .onChangeOf(pid) { v in Task { await loadParts(v) } }
    }

    func load() async {
        if let s = sample {
            projects = s
            pid = mine.first?["id"].str ?? ""
            parts = mine.first?["parts"].arr ?? []
            part = openParts.first ?? ""
            loaded = true
            return
        }
        guard !m.preview else { return }
        let (v, e) = await ProjectsModel.call(m.toolkit, ["list"])
        projects = v?["projects"].arr ?? []
        if v == nil { problem = e }
        loaded = true
        pid = mine.first?["id"].str ?? ""
    }

    /// The parts of the chosen project; the first part nobody owns yet is preselected.
    func loadParts(_ id: String) async {
        guard sample == nil, !id.isEmpty, !m.preview else { return }
        let (v, _) = await ProjectsModel.call(m.toolkit, ["show", id])
        parts = v?["parts"].arr ?? []
        part = openParts.first ?? ""
    }

    func invite() async {
        busy = true
        defer { busy = false }
        problem = nil
        let (r, e) = await Mesh.call(m.toolkit, MeshContactMenu.args(.inviteToProject, link: link.id, project: pid,
                                                                     part: part), as: JV.self)
        if let r = r { sent = r } else { problem = MeshModel.plain(e) }
    }
}

/// What we share with one turtle: what travels on this connection, what never does, and the projects you are both in.
struct MeshSharedSheet: View {
    @EnvironmentObject var m: AppModel
    let link: MeshLink
    @Binding var shown: Bool
    var sample: JV? = nil
    var sampleShares: ShareList? = nil      // CI screenshots (0.2 M3)
    @State var reply: JV?
    @State var problem: String?

    var r: JV? { reply ?? sample }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("You and \(link.name ?? "this turtle")").font(.title2).bold()
            if let r = r {
                Grid(alignment: .leading, horizontalSpacing: 14, verticalSpacing: 6) {
                    GridRow { Text("Connected").foregroundColor(.secondary)
                        Text(r["carrier"].str == "internet" ? "Over the internet, paired by code"
                             : "Through a shared folder") }
                    if let v = r["their_version"].str {
                        GridRow { Text("Their Turtle").foregroundColor(.secondary); Text(v) }
                    }
                    if let w = Mesh.when(r["last_seen"].str) {
                        GridRow { Text("Last heard from").foregroundColor(.secondary); Text(w) }
                    }
                    GridRow { Text("Messages").foregroundColor(.secondary)
                        Text("\(r["value"]["messages_sent"].int ?? r["messages_sent"].int ?? 0) sent, "
                             + "\(r["value"]["messages_received"].int ?? r["messages_received"].int ?? 0) received") }
                }
                .font(.callout)
                if r["value"]["summary"].str != nil {
                    Divider()
                    MeshValueSection(v: r["value"])
                }
                Divider()
                Text("What travels between you").font(.headline)
                ForEach(r["what_travels"].strings, id: \.self) { s in Label(s, systemImage: "checkmark").font(.callout) }
                Text("Never: \(r["never"].str ?? "")").font(.callout).foregroundColor(.secondary)
                Divider()
                Text("Projects you share").font(.headline)
                let ps = r["projects"].arr
                if ps.isEmpty {
                    Text(r["carrier"].str == "internet" ? "None yet." : "Not shown for shared-folder connections.")
                        .font(.callout).foregroundColor(.secondary)
                }
                ForEach(Array(ps.enumerated()), id: \.offset) { _, p in
                    Text("\(p["name"].str ?? "-")" + (p["their_part"].str.map { ", their part \"\($0)\"" } ?? "")
                         + (p["you_convene"].bool ? " (you started it)" : ""))
                        .font(.callout)
                }
                if link.state != "contact" {
                    Divider()
                    ShareAskFirstRow(link: link.id, name: link.name ?? "This turtle", sample: sampleShares)
                }
            } else if problem == nil {
                ProgressView().controlSize(.small)
            }
            if let p = problem {
                Text(p).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            HStack { Spacer(); Button("Done") { shown = false }.keyboardShortcut(.defaultAction) }
        }
        .padding(20)
        .frame(width: 440)
        .task {
            guard sample == nil, !m.preview else { return }
            let (v, e) = await Mesh.call(m.toolkit, MeshContactMenu.args(.showShared, link: link.id), as: JV.self)
            if let v = v { reply = v } else { problem = MeshModel.plain(e) }
        }
    }
}

/// 0.2 M6: what this connection gave you. Counts worked out on this Mac from Turtle's own records (`mesh shared` ->
/// "value", core/mesh/value.py); nothing about them is sent anywhere.
struct MeshValueSection: View {
    let v: JV

    func n(_ k: String) -> Int { v[k].int ?? 0 }

    var itemsLine: String {
        var extra: [String] = []
        if n("opened") > 0 { extra.append("\(n("opened")) opened") }
        if n("saved") > 0 { extra.append("\(n("saved")) saved") }
        if n("used_in_task") > 0 { extra.append("\(n("used_in_task")) given to a task") }
        return "\(n("received"))" + (extra.isEmpty ? "" : " (" + extra.joined(separator: ", ") + ")")
    }

    var daysLine: String {
        guard n("days") > 0, let f = v["first"].str, let l = v["last"].str else { return "None yet" }
        return f == l ? "\(n("days")), on \(f)" : "\(n("days")), from \(f) to \(l)"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("What this connection gave you").font(.headline)
            Text(v["summary"].str ?? "").font(.callout).fixedSize(horizontal: false, vertical: true)
            Grid(alignment: .leading, horizontalSpacing: 14, verticalSpacing: 4) {
                GridRow { Text("Items from them").foregroundColor(.secondary); Text(itemsLine) }
                if n("parts_accepted") > 0 {
                    GridRow { Text("Project parts you accepted").foregroundColor(.secondary)
                        Text("\(n("parts_accepted"))") }
                }
                GridRow { Text("Items you shared").foregroundColor(.secondary); Text("\(n("shared_with_them"))") }
                if n("refused") > 0 {
                    GridRow { Text("Refused from them").foregroundColor(.secondary); Text("\(n("refused"))") }
                }
                GridRow { Text("Days with an exchange").foregroundColor(.secondary); Text(daysLine) }
            }
            .font(.callout)
            Text("Counted on this Mac from your own records. These numbers never leave your Mac.")
                .font(.caption).foregroundColor(.secondary)
        }
    }
}

/// Menus can't be captured on a runner; this draws the contact menu's items (the same list the row's menu shows).
struct MeshContactMenuPicture: View {
    let name: String
    let items: [MeshContactAction]

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(name).font(.caption).foregroundColor(.secondary).padding(.horizontal, 10).padding(.top, 6)
            ForEach(items) { a in
                if (a == .pause || a == .resume) && items.first != a { Divider().padding(.vertical, 2) }
                VStack(alignment: .leading, spacing: 1) {
                    Text(a.title).foregroundColor(a == .remove ? .red : .primary)
                    Text(a.explain).font(.caption2).foregroundColor(.secondary)
                }
                .padding(.horizontal, 10).padding(.vertical, 3)
            }
        }
        .padding(.bottom, 6)
        .frame(width: 300, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color(nsColor: .windowBackgroundColor)))
        .padding(16)
    }
}

extension MeshSamples {
    static func link(_ s: String) -> MeshLink { try! JSONDecoder().decode(MeshLink.self, from: Data(s.utf8)) }

    static let bob = link(#"""
    {"id": "l-bob", "name": "Bob", "state": "live", "fingerprint": "7C1E-02AB-93F4-5D10", "version": "0.1.7",
     "carrier": "internet", "verified": true, "dot": "green", "unread": 1, "reads_messages": true}
    """#)

    static let messages = ProjectSamples.jv(#"""
    {"id": "l-bob", "name": "Bob", "can_send": true, "messages": [
     {"dir": "out", "kind": "msg", "at": "2026-12-21T15:02:00Z", "text": "Hi Bob, is your turtle free this week?"},
     {"dir": "in", "kind": "msg", "at": "2026-12-21T15:04:00Z", "text": "Yes, it has a browser and a 64K model."},
     {"dir": "out", "kind": "invite", "at": "2026-12-21T15:05:00Z", "project": "Shop", "part": "web",
      "code": "4721-amber-falcon", "expires": 1766330000, "expired": false},
     {"dir": "in", "kind": "invite", "at": "2026-12-21T15:06:00Z", "project": "Garden planner", "part": "api",
      "code": "88-ocean-maple", "expires": 1766330100, "expired": false}]}
    """#)

    static let projects: [JV] = ProjectSamples.jv(#"""
    {"projects": [{"id": "p1", "name": "Shop", "role": "convener", "carrier": "internet", "status": "active",
      "parts": [{"name": "api", "owner": "Ann", "yours": true}, {"name": "web", "owner": null, "yours": false},
                {"name": "tests", "owner": null, "yours": false}]}]}
    """#)["projects"].arr

    static let shared = ProjectSamples.jv(#"""
    {"id": "l-bob", "name": "Bob", "carrier": "internet", "fingerprint": "7C1E-02AB-93F4-5D10", "their_version": "0.1.7",
     "last_seen": "2026-12-21T15:06:00Z", "messages_sent": 2, "messages_received": 2,
     "value": {"name": "Bob", "shared_with_them": 1, "received": 3, "opened": 3, "saved": 1, "used_in_task": 0,
               "refused": 0, "bytes_received": 2400000, "bytes_sent": 900000, "messages_sent": 5,
               "messages_received": 4, "parts_accepted": 1, "days": 4, "first": "2026-12-18", "last": "2026-12-21",
               "summary": "Gave you 3 items (3 opened, 1 saved), 1 project part you accepted and 4 messages, on 4 different days. You shared 1 item with them."},
     "projects": [{"id": "p1", "name": "Shop", "their_part": "web", "you_convene": true}],
     "what_travels": ["your turtle's name and Turtle version", "pings and replies",
                      "messages and project invitations you send"],
     "never": "files, folders, prompts, chats, results, models or keys"}
    """#)

    static let status = try! JSONDecoder().decode(MeshStatus.self, from: Data(#"""
    {"on": true, "paused": false, "explain_version": "x", "links": []}
    """#.utf8))

    static let settings = try! JSONDecoder().decode(MeshSettingsReply.self, from: Data(#"""
    {"relay": "", "relay_spec": "", "relay_only": false, "running": true}
    """#.utf8))
}
