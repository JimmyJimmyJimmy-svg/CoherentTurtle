import AppKit
import SwiftUI
import TurtleCore

// Turtle 0.1.6 (N3): the simple mesh (owner 2026-12-17: "the experience from a user perspective should be as seamless
// and frictionless as possible"). One consent, once (three lines; the full texts behind Learn more). Connect = one
// code: New Connection -> Invite shows a code, Join takes one. The key check happens inside the code-locked pairing
// and shows as a small "Paired by code" badge. Relay, Relay only, limits, record and fingerprints live behind Details and
// Advanced. Every word shown comes from the toolkit (`organism mesh consent|connect|settings --json`) or is a label.

struct MeshConsentText: Decodable {
    struct Part: Decodable { let heading: String; let text: String }
    struct Group: Decodable { let title: String; let version: String; let sections: [Part] }
    let version: String
    let title: String
    let lines: [String]
    let new_line: String?
    let details: [Group]
}

struct MeshConsentState: Decodable { let version: String; let current: Bool; let new_line: String? }
struct MeshPairing: Decodable { let id: String; let code: String?; let until: Int? }
struct MeshSettingsReply: Decodable {
    let relay: String?
    let relay_spec: String?
    let relay_only: Bool?
    let running: Bool?
    let relay_ignored: String?    // an own relay set under 0.1.6 that fails the https + public-name rule (not used)
}

extension MeshModel {
    /// Everything (pings, projects, internet) agreed in its current version.
    var consentCurrent: Bool { status?.on == true && status?.consent?.current == true }

    func loadConsent(_ t: Toolkit) async {
        let (x, e) = await Mesh.call(t, ["consent"], as: MeshConsentText.self)
        if let x = x { consentText = x } else { note = e ?? "Couldn't read the text. Try again in a moment." }
    }

    func agreeAll(_ t: Toolkit, name: String) async -> Bool {
        guard let v = consentText?.version else { return false }
        return await act(t, ["on", "--agree-all", v, "--name", name])
    }

    func loadSettings(_ t: Toolkit) async {
        let (s, _) = await Mesh.call(t, ["settings"], as: MeshSettingsReply.self)
        if let s = s { settings = s }
    }

    func setSettings(_ t: Toolkit, _ args: [String]) async {
        busy = true
        defer { busy = false }
        let (s, e) = await Mesh.call(t, ["settings"] + args, as: MeshSettingsReply.self)
        if let s = s { settings = s; note = nil } else { note = "That didn't work: \(e ?? "no answer")" }
    }

    static func plain(_ e: String?) -> String {
        var s = (e ?? "no answer").trimmingCharacters(in: .whitespacesAndNewlines)
        for p in ["mesh: ", "project: "] where s.hasPrefix(p) { s = String(s.dropFirst(p.count)) }
        return Projects.cap(s)
    }
}

/// A small green "Paired by code" badge; tap shows the fingerprints (detail on demand). It says what the code proves
/// (whoever answered had the code), not more: comparing fingerprints with the person is what verifies them (F8).
struct VerifiedBadge: View {
    let theirs: String?
    var mine: String?
    @State private var show = false

    var body: some View {
        Button { show.toggle() } label: {
            Label("Paired by code", systemImage: "checkmark.seal.fill").font(.caption).foregroundColor(.green)
        }
        .buttonStyle(.plain)
        .help("Linked with the one-time code; compare fingerprints to be sure")
        .popover(isPresented: $show) {
            VStack(alignment: .leading, spacing: 6) {
                Text("This turtle's key came inside the one-time code, so only someone who had the code could "
                     + "answer it. To be sure the code reached the right person, compare these fingerprints with "
                     + "them.").fixedSize(horizontal: false, vertical: true)
                if let f = theirs { Text("Theirs  \(f)").font(.system(.caption, design: .monospaced)).textSelection(.enabled) }
                if let f = mine { Text("Yours   \(f)").font(.system(.caption, design: .monospaced)).textSelection(.enabled) }
            }
            .font(.callout).padding(12).frame(width: 300)
        }
    }
}

struct StatusDot: View {
    let dot: String?
    var body: some View {
        Circle().fill(dot == "green" ? Color.green : dot == "yellow" ? Color.orange : Color.secondary.opacity(0.5))
            .frame(width: 8, height: 8)
    }
}

// MARK: - the one consent

struct OneConsentSheet: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var mm: MeshModel
    @Binding var shown: Bool
    /// what to open after the yes (New Connection, Start a Project), so the person lands where they were going
    var then: (() -> Void)?
    /// CI screenshots only
    var sample: MeshConsentText?
    var sampleOneLine = false
    @State var more = false
    @State var name = ""

    /// Already on with an older yes: one line + Agree, never the whole screen again.
    var oneLine: Bool { sampleOneLine || (mm.status?.on == true && mm.status?.consent?.current == false) }

    var body: some View {
        let x = sample ?? mm.consentText
        VStack(alignment: .leading, spacing: 12) {
            Text("Turtle mesh").font(.title2).bold()
            if let x = x {
                VStack(alignment: .leading, spacing: 6) {
                    if oneLine {
                        Text(x.new_line ?? "").fixedSize(horizontal: false, vertical: true)
                    } else {
                        ForEach(x.lines, id: \.self) { Text($0).fixedSize(horizontal: false, vertical: true) }
                    }
                }
                .font(.body)
                DisclosureGroup("Learn more", isExpanded: $more) {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 10) {
                            TextField("Name others see", text: $name)
                            ForEach(x.details, id: \.title) { g in
                                Text(g.title).font(.headline).padding(.top, 4)
                                ForEach(g.sections, id: \.heading) { p in
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(p.heading).font(.subheadline).bold()
                                        Text(p.text).font(.callout).foregroundColor(.secondary)
                                            .fixedSize(horizontal: false, vertical: true)
                                    }
                                }
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(height: 300)
                }
            } else {
                ProgressView().controlSize(.small)
            }
            if let n = mm.note { Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            HStack {
                Spacer()
                if sample == nil && mm.consentCurrent {
                    Button("Done") { shown = false }.keyboardShortcut(.defaultAction)
                } else {
                Button("Not Now") { shown = false }.keyboardShortcut(.cancelAction)
                Button(oneLine ? "Agree" : "Turn On") {
                    Task {
                        let n = name.trimmingCharacters(in: .whitespaces)
                        if await mm.agreeAll(m.toolkit, name: n.isEmpty ? m.turtleName : n) {
                            shown = false
                            if let then = then { DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { then() } }
                        }
                    }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(x == nil || mm.busy)
                }
            }
        }
        .padding(20)
        .frame(width: 460)
        .onAppear { more = false }
        .task {
            name = mm.status?.me?.name ?? m.turtleName
            if sample == nil && !m.preview { mm.note = nil; await mm.loadConsent(m.toolkit) }
        }
    }
}

// MARK: - New Connection: Invite (shows a code) or Join (takes one)

struct NewConnectionSheet: View {
    enum Stage: Equatable { case choose, invite, join, project, done }

    @EnvironmentObject var m: AppModel
    @ObservedObject var mm: MeshModel
    @Binding var shown: Bool
    @State var stage: Stage = .choose
    @State var code: String?          // the code we made (Invite)
    @State var linkId: String?
    @State var entered = ""           // the code typed (Join)
    @State var result: JV?            // what Join brought back (a turtle, or a project invitation)
    @State var doneName: String?
    @State var doneVerified = false
    @State var doneLine: String?
    @State var copied = false
    @State var problem: String?
    @State var busy = false

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            switch stage {
            case .choose: choose
            case .invite: invite
            case .join: join
            case .project: project
            case .done: done
            }
            if let p = problem {
                Text(p).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(20)
        .frame(width: stage == .project ? 580 : 420)
        .task(id: stage) { if stage == .invite { await waitForJoin() } }
    }

    var choose: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("New connection").font(.title2).bold()
            HStack(spacing: 12) {
                bigButton("Invite", "person.crop.circle.badge.plus") { stage = .invite; Task { await makeCode() } }
                bigButton("Join", "arrow.right.circle") { stage = .join }
            }
            HStack { Spacer(); Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction) }
        }
    }

    func bigButton(_ title: String, _ image: String, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 6) {
                Image(systemName: image).font(.system(size: 26))
                Text(title).font(.headline)
            }
            .frame(maxWidth: .infinity, minHeight: 84)
        }
        .buttonStyle(.bordered)
    }

    var invite: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Invite").font(.title2).bold()
            if let c = code {
                HStack {
                    Text(c).font(.system(.title, design: .monospaced)).textSelection(.enabled)
                    Spacer()
                    Button(copied ? "Copied" : "Copy") {
                        Projects.copy(c)
                        copied = true
                    }
                }
                .padding(12)
                .background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.1)))
                Text("Works once, for 10 minutes.").font(.callout).foregroundColor(.secondary)
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text("Waiting…").font(.callout).foregroundColor(.secondary)
                }
            } else if problem == nil {
                ProgressView().controlSize(.small)
            }
            HStack { Spacer(); Button("Done") { shown = false }.keyboardShortcut(.defaultAction) }
        }
    }

    var join: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Join").font(.title2).bold()
            TextField("Code", text: $entered)
                .font(.system(.title3, design: .monospaced))
                .onSubmit { Task { await useCode() } }
            HStack {
                Spacer()
                Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction)
                Button("Connect") { Task { await useCode() } }
                    .keyboardShortcut(.defaultAction)
                    .disabled(busy || entered.trimmingCharacters(in: .whitespaces).isEmpty)
            }
            if busy { ProgressView().controlSize(.small) }
        }
    }

    /// A project code: the invitation is shown (the starter's text, boxed), and Join is the yes to it.
    var project: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let inv = result?["invitation"] {
                InvitationView(inv: inv, verified: true).frame(maxHeight: 520)
                HStack {
                    Spacer()
                    Button("Not Now") { shown = false }.keyboardShortcut(.cancelAction)
                    Button("Join") { Task { await joinProject(inv) } }
                        .keyboardShortcut(.defaultAction).disabled(busy)
                }
            }
        }
    }

    var done: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 10) {
                Image(systemName: "checkmark.circle.fill").font(.system(size: 30)).foregroundColor(.green)
                VStack(alignment: .leading, spacing: 3) {
                    Text(doneLine ?? "Connected to \(doneName ?? "the other turtle")").font(.title3).bold()
                        .fixedSize(horizontal: false, vertical: true)
                    if doneVerified { VerifiedBadge(theirs: nil, mine: mm.status?.me?.fingerprint) }
                }
            }
            HStack { Spacer(); Button("Done") { shown = false }.keyboardShortcut(.defaultAction) }
        }
    }

    // MARK: actions (each one toolkit command)

    func makeCode() async {
        guard !m.preview else { return }
        problem = nil
        let (r, e) = await Mesh.call(m.toolkit, ["connect", "invite"], as: JV.self)
        if let c = r?["code"].str {
            code = c
            linkId = r?["id"].str
        } else {
            problem = MeshModel.plain(e)
        }
    }

    /// Invite: the app syncs every 3 s while the code is shown; when the other turtle used it, the link appears.
    func waitForJoin() async {
        guard !m.preview else { return }
        while stage == .invite && !Task.isCancelled {
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            guard let id = linkId, !Task.isCancelled else { continue }
            _ = await Mesh.call(m.toolkit, ["sync"], as: MeshOK.self)
            await mm.load(m.toolkit)
            if let l = mm.status?.links.first(where: { $0.id == id }) {
                doneName = l.name
                doneVerified = true
                stage = .done
                return
            }
            if !(mm.status?.pairing ?? []).contains(where: { $0.id == id }) {
                problem = "The code wasn't used in time. Make a new one."
                code = nil
                stage = .choose
                return
            }
        }
    }

    func useCode() async {
        let c = entered.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !c.isEmpty, !busy else { return }
        busy = true
        defer { busy = false }
        problem = nil
        let (r, e) = await Mesh.call(m.toolkit, ["connect", "join", "--code", c], as: JV.self)
        guard let r = r else { problem = MeshModel.plain(e); return }
        result = r
        if r["kind"].str == "project" {
            stage = .project
        } else {
            doneName = r["name"].str
            doneVerified = r["verified"].bool
            await mm.load(m.toolkit)
            stage = .done
        }
    }

    func joinProject(_ inv: JV) async {
        guard let h = inv["agree"].str, let c = result?["code"].str else { return }
        busy = true
        defer { busy = false }
        let (v, e) = await ProjectsModel.call(m.toolkit, ["join", "--code", c, "--agree", h], timeout: 120)
        if v == nil { problem = e ?? "That didn't work."; return }
        let starter = inv["from"]["name"].str ?? "the starter"
        doneLine = "Asked to join \(inv["convener_text"]["name"].str ?? "the project"). You're in when \(starter) says yes."
        doneVerified = false
        stage = .done
    }
}

// MARK: - Connect to Jimmy (0.1.8): its own yes, a status line, Disconnect

/// One row under the connections. On Jimmy's own turtle it says how many turtles joined (they are listed above as
/// connections, marked "Joined via Jimmy").
struct MeshJimmyRow: View {
    @EnvironmentObject var m: AppModel
    let j: MeshJimmy
    @ObservedObject var mm: MeshModel
    var connect: () -> Void

    var meLine: String {
        let n = j.joined ?? 0
        let who = n == 1 ? "1 turtle" : "\(n) turtles"
        let tail = j.door == true ? "." : "; they can join while the mesh is on."
        return "This turtle is Jimmy. " + who + " joined through it" + tail
    }

    var body: some View {
        if j.is_me == true {
            Text(meLine)
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
        } else {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                StatusDot(dot: j.state == "connected" ? "green" : j.state == "waiting" ? "yellow" : "gray")
                VStack(alignment: .leading, spacing: 2) {
                    Text(j.label ?? "Not connected")
                    if let w = j.knock_problem ?? j.why {
                        Text(w).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
                Spacer()
                if j.agreed == true {
                    Button("Disconnect") { Task { await mm.act(m.toolkit, ["jimmy", "disconnect"]) } }
                        .controlSize(.small)
                        .help("Says goodbye to Jimmy and cuts the connection on this Mac")
                } else {
                    Button("Connect to Jimmy...") { connect() }
                        .controlSize(.small)
                        .disabled(j.available != true)
                }
            }
            .disabled(mm.busy)
        }
    }
}

/// The yes: the toolkit's own lines (what Jimmy sees, and never sees), Jimmy's ID, Connect.
struct MeshJimmySheet: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var mm: MeshModel
    @Binding var shown: Bool
    var sample: MeshJimmy?           // CI screenshots

    var body: some View {
        let j = sample ?? mm.status?.jimmy
        VStack(alignment: .leading, spacing: 12) {
            Text("Connect to Jimmy").font(.title2).bold()
            VStack(alignment: .leading, spacing: 6) {
                ForEach(j?.lines ?? [], id: \.self) { Text($0).fixedSize(horizontal: false, vertical: true) }
            }
            .font(.body)
            if let f = j?.fingerprint {
                Text("Jimmy's ID  \(f)").font(.system(.caption, design: .monospaced)).foregroundColor(.secondary)
                    .textSelection(.enabled)
            }
            if j?.test_card == true {
                Text("This is a test Jimmy, not the Originator turtle.").font(.caption).foregroundColor(.orange)
            }
            if let n = mm.note { Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true) }
            HStack {
                Spacer()
                Button("Not Now") { shown = false }.keyboardShortcut(.cancelAction)
                Button("Connect") {
                    guard let v = j?.version else { return }
                    Task { if await mm.act(m.toolkit, ["jimmy", "connect", "--agree", v]) { shown = false } }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(j?.version == nil || j?.available != true || mm.busy || sample != nil)
            }
        }
        .padding(20)
        .frame(width: 460)
        .task { if sample == nil { mm.note = nil } }
    }
}

// MARK: - Settings: details and advanced (all optional)

struct MeshAdvanced: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var mm: MeshModel
    var startOpen = false            // CI screenshots
    @State var open = false
    @State var ownRelay = false      // "Use my own relay server" shown
    @State var relay = ""
    @State var relayProblem: String?
    @State var relaySaved = false
    @State var showInviteFolder = false
    @State var showJoinFolder = false

    /// 0.1.7 M3 (owner: "the Advanced card is confusing"): one plain switch, one line under it; your own relay is
    /// behind its own disclosure and is checked as you type (the toolkit's rule), applied with Return or Use.
    var body: some View {
        DisclosureGroup("Advanced", isExpanded: $open) {
            VStack(alignment: .leading, spacing: 10) {
                Toggle("Hide my internet address from other turtles", isOn: Binding(
                    get: { mm.settings?.relay_only ?? false },
                    set: { v in Task { await mm.setSettings(m.toolkit, ["--relay-only", v ? "on" : "off"]) } }))
                    .disabled(mm.busy)
                Text("Connections go through a relay. A little slower; other turtles see the relay, not you.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)

                DisclosureGroup("Use my own relay server (for experts)", isExpanded: $ownRelay) {
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            TextField("https://relay.example.com", text: $relay)
                                .font(.system(.callout, design: .monospaced))
                                .onSubmit { Task { await applyRelay() } }
                            Button(relay.isEmpty ? "Use Turtle's Relay" : "Use") { Task { await applyRelay() } }
                                .disabled(mm.busy || relayProblem != nil)
                        }
                        if let p = relayProblem {
                            Text(p).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
                        } else if relaySaved {
                            Text(relay.isEmpty ? "Using Turtle's relay." : "Using your relay.")
                                .font(.caption).foregroundColor(.green)
                        }
                        Text(currentRelayLine).font(.caption).foregroundColor(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                        Text("Turtles that use Turtle's relay may not reach you through yours. Leave it empty to use "
                             + "Turtle's relay.")
                            .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                    .padding(.top, 4)
                }
                .onChangeOf(relay) { v in relayProblem = RelayInput.problem(v); relaySaved = false }

                if let l = mm.status?.limits {
                    Text("Limits per connection: \(l.in_per_day ?? 0) messages in and \(l.out_per_day ?? 0) out a day, "
                         + "\(l.message_bytes ?? 0) bytes each. Each project has its own limits (open the project).")
                        .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                HStack {
                    Button("Invite Through a Shared Folder...") { mm.lastCode = nil; showInviteFolder = true }
                    Button("Join Through a Shared Folder...") { showJoinFolder = true }
                }
                .controlSize(.small)
            }
            .padding(.top, 4)
        }
        .task {
            open = startOpen
            guard !m.preview else { return }
            await mm.loadSettings(m.toolkit)
            relay = mm.settings?.relay_spec ?? ""
            ownRelay = !relay.isEmpty
        }
        .sheet(isPresented: $showInviteFolder) { MeshInviteSheet(mm: mm, shown: $showInviteFolder).environmentObject(m) }
        .sheet(isPresented: $showJoinFolder) { MeshJoinSheet(mm: mm, shown: $showJoinFolder).environmentObject(m) }
    }

    var currentRelayLine: String {
        if let s = mm.settings?.relay_spec, !s.isEmpty, mm.settings?.relay_ignored == nil { return "Now: your relay." }
        if let bad = mm.settings?.relay_ignored {
            return "Your earlier relay (\(bad)) is not used: a relay needs https and a public name."
        }
        return "Now: Turtle's relay."
    }

    /// Applies only valid input (no greyed-out Save); the toolkit checks again and its reason is shown if it refuses.
    func applyRelay() async {
        relayProblem = RelayInput.problem(relay)
        guard relayProblem == nil else { return }
        await mm.setSettings(m.toolkit, ["--relay", relay.filter { !$0.isWhitespace }])
        if mm.note == nil { relaySaved = true } else { relayProblem = mm.note; mm.note = nil }
    }
}

// MARK: - the Wi-Fi-style menu drawn as a plain view, for the CI screenshots of the first-run flow

/// Menus can't be captured on a runner; this draws the same items MeshBar puts in its menu.
struct MeshMenuPicture: View {
    let on: Bool
    let links: [(String, String, Bool)]      // name, dot, verified
    var unread: [Int] = []                   // per link (Message... and the count; owner 2026-12-27)
    var expanded: Int? = nil                 // draw this link's submenu items under it

    func n(_ i: Int) -> Int { i < unread.count ? unread[i] : 0 }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            let total = MeshMenuMessages.total(unread.map { (unread: $0, jimmyOnly: false) })
            if total > 0 {
                Label(MeshMenuMessages.buttonTitle("Mesh · \(links.count)", unread: total), systemImage: "envelope.badge")
                    .font(.callout.bold()).padding(.horizontal, 10).padding(.bottom, 4)
            }
            row(on ? "Turn Mesh Off" : "Turn Mesh On...")
            Divider().padding(.vertical, 4)
            if on && links.isEmpty { row("No connections yet", dim: true) }
            ForEach(links.indices, id: \.self) { i in
                HStack(spacing: 8) {
                    StatusDot(dot: links[i].1)
                    Text([links[i].0, MeshMenuMessages.entrySuffix(unread: n(i))].compactMap { $0 }.joined(separator: " · "))
                    if links[i].2 { Image(systemName: "checkmark.seal.fill").foregroundColor(.green).font(.caption) }
                    Spacer()
                    Image(systemName: "chevron.right").font(.caption).foregroundColor(.secondary)
                }
                .padding(.horizontal, 10).padding(.vertical, 3)
                if expanded == i {
                    VStack(alignment: .leading, spacing: 0) {
                        row(MeshMenuMessages.itemTitle(unread: n(i)))
                        row("Ping")
                        row("Block")
                        row("Remove...")
                    }
                    .padding(.leading, 24)
                }
            }
            if on || !links.isEmpty { Divider().padding(.vertical, 4) }
            row("New Connection...")
            row("Start a Project...")
            Divider().padding(.vertical, 4)
            row("Details...")
        }
        .padding(.vertical, 6)
        .frame(width: 260)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color(nsColor: .windowBackgroundColor)))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.secondary.opacity(0.3)))
        .padding(16)
    }

    func row(_ s: String, dim: Bool = false) -> some View {
        Text(s).foregroundColor(dim ? .secondary : .primary).padding(.horizontal, 10).padding(.vertical, 3)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

enum MeshSamples {
    static let consent = MeshConsentText(
        version: "x", title: "Turtle mesh",
        lines: ["Link your turtle with people you choose.",
                "Your Mac connects directly to people you link with; they can see your internet address.",
                "It accepts connections only from them, while needed."],
        new_line: "New: your Mac connects directly to people you link with; they can see your internet address.",
        details: [.init(title: "Internet connections", version: "x",
                        sections: [.init(heading: "Direct connections",
                                         text: "Your turtle connects directly, over the internet, to the turtles you link with.")])])
}
