import AppKit
import SwiftUI
import TurtleCore

// 0.2 M3: share one artifact with a linked turtle. Contract: core/mesh/share.py docstring (`organism mesh share ...
// --json`, through Mesh.call like every mesh verb; a refusal is the toolkit's sentence, shown as it is). The rules
// live in TurtleCore (Share, SharePlanner, SharePoll); these views only draw and run one verb per button. Sheets open
// in the ordinary Turtle window only (never in the menu-bar panel, which closes when it loses the keyboard).
// Everything another turtle wrote (names, titles, notes) is cleaned and shown with Text(verbatim:).

/// "Share...": to whom, an optional note, and exactly what leaves (hidden details removed unless kept), what they
/// can and cannot do with it. Send starts the share; the sheet closes with "Sharing with <name>".
struct ShareSheet: View {
    @EnvironmentObject var m: AppModel
    let a: Artifact
    let close: () -> Void
    var sample: SharePrepare? = nil           // CI screenshots
    @State var prep: SharePrepare?
    @State var keep = false
    @State var to = ""
    @State var note = ""
    @State var problem: String?
    @State var busy = false
    @State var loading = false

    var p: SharePrepare? { prep ?? sample }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(verbatim: "Share " + Presenter.artifactTitle(a)).font(.title2).bold().lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
            if let p = p {
                recipients(p)
                noteField
                leaves(p)
                theyCan(p)
            } else if problem == nil {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text("Getting a copy ready...").font(.callout).foregroundColor(.secondary)
                }
            }
            if let x = problem {
                Text(verbatim: x).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            buttons
        }
        .padding(20)
        .frame(width: 480)
        .task { await start() }
        .onChangeOf(keep) { _ in Task { await load() } }
        .onAppear { m.shareSheetOpen = true }
        .onDisappear { m.shareSheetOpen = false }
    }

    @ViewBuilder func recipients(_ p: SharePrepare) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            if let hint = Share.noRecipientHint(p) {
                Label { Text(verbatim: hint) } icon: { Image(systemName: "person.2.slash") }
                    .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            } else {
                Picker("Share with", selection: $to) {
                    ForEach(p.recipients) { r in
                        Text(verbatim: Share.recipientLine(r)).tag(r.id).disabled(!r.can)
                    }
                }
                ForEach(p.recipients.filter { !$0.can }) { r in
                    Text(verbatim: Share.name(r) + ": " + (Presenter.shownText(r.whyNot, max: 200) ?? "can't receive now."))
                        .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    var noteField: some View {
        VStack(alignment: .leading, spacing: 3) {
            TextField("Note (optional)", text: $note, axis: .vertical)
                .lineLimit(1...4)
                .textFieldStyle(.roundedBorder)
            let left = Share.bytesLeft(note)
            Text(left >= 0 ? "Sent with the item. \(left) left." : "Too long by \(-left).")
                .font(.caption).foregroundColor(left >= 0 ? .secondary : .red)
        }
    }

    func leaves(_ p: SharePrepare) -> some View {
        GroupBox {
            VStack(alignment: .leading, spacing: 5) {
                Label { Text(verbatim: Share.fileLine(p)) } icon: { Image(systemName: Presenter.artifactIcon(p.artifact.kind)) }
                    .font(.callout.weight(.medium))
                    .help(p.artifact.realPath ?? "")
                if let r = Share.realPathNote(p, cardPath: a.path) {
                    Text(verbatim: r).font(.caption).foregroundColor(.secondary).lineLimit(2).truncationMode(.middle)
                        .help(p.artifact.realPath ?? "")
                }
                ForEach(p.leaves, id: \.self) { s in
                    Text(verbatim: "· " + s).font(.caption).foregroundColor(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let r = Share.removedLine(p) {
                    Text(verbatim: r).font(.caption).fixedSize(horizontal: false, vertical: true)
                }
                if let k = Share.keptLine(p) {
                    Text(verbatim: k).font(.caption).foregroundColor(.orange).fixedSize(horizontal: false, vertical: true)
                }
                Toggle("Keep hidden details", isOn: $keep)
                    .font(.caption)
                    .disabled(loading || busy || sample != nil)
                    .help("Off: details like the place a photo was taken or the author's name are removed from the copy")
                if !p.canSend, let w = Presenter.shownText(p.whyNot, max: 300) {
                    Text(verbatim: w).font(.caption).foregroundColor(.orange).fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        } label: {
            Text("What leaves your Mac")
        }
    }

    func theyCan(_ p: SharePrepare) -> some View {
        HStack(alignment: .top, spacing: 14) {
            lines("They can", p.theyCan, "checkmark")
            lines("They cannot", p.theyCannot, "xmark")
        }
    }

    func lines(_ head: String, _ items: [String], _ icon: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(head).font(.caption).foregroundColor(.secondary)
            ForEach(items, id: \.self) { s in
                Label { Text(verbatim: s) } icon: { Image(systemName: icon) }
                    .font(.caption).fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    var sendProblem: String? { p.flatMap { Share.sendProblem($0, recipient: to.isEmpty ? nil : to, note: note) } }

    var buttons: some View {
        HStack {
            if busy || loading { ProgressView().controlSize(.small) }
            if let p = p, let w = sendProblem, Share.noRecipientHint(p) == nil, p.canSend {
                Text(verbatim: w).font(.caption).foregroundColor(.secondary).lineLimit(2)
            }
            Spacer()
            Button("Cancel") { close() }.keyboardShortcut(.cancelAction)
            if let p = p, Share.noRecipientHint(p) == nil {
                Button("Send") { Task { await send() } }
                    .keyboardShortcut(.defaultAction)
                    .disabled(busy || loading || sendProblem != nil)
            }
        }
    }

    func start() async {
        if let s = sample {
            to = Share.defaultRecipient(s, current: nil) ?? ""
            return
        }
        await load()
    }

    /// `share prepare` (again when "Keep hidden details" changes): makes the copy to see what leaves, sends nothing.
    func load() async {
        guard sample == nil, !m.preview else { return }
        loading = true
        defer { loading = false }
        let (r, e) = await Mesh.call(m.toolkit, Share.prepareArgs(a.id, keepDetails: keep), as: SharePrepare.self,
                                     timeout: 120)      // a 100 MB file is copied, cleaned and checked first
        if let r = r {
            prep = r
            to = Share.defaultRecipient(r, current: to.isEmpty ? nil : to) ?? ""
            problem = nil
        } else {
            problem = MeshModel.plain(e ?? "This item couldn't be read.")
        }
    }

    func send() async {
        guard sample == nil, !m.preview, !to.isEmpty else { return }
        busy = true
        defer { busy = false }
        problem = nil
        let chosen = to
        let who = p?.recipients.first(where: { $0.id == chosen }).map { Share.name($0) } ?? "the other turtle"
        let (r, e) = await Mesh.call(m.toolkit, Share.sendArgs(a.id, to: to, note: note, keepDetails: keep,
                                                                  seen: p?.seen ?? ""),
                                     as: ShareSendReply.self, timeout: 120)
        if let e = e { problem = MeshModel.plain(e); return }      // the sheet stays; the toolkit says why
        m.artifactsFlash = r.map { Share.sentLine($0, fallback: who) } ?? "Sharing with \(who)"
        m.shareActiveHint = true
        Task { await m.reloadShares() }
        close()
    }
}

/// Who an artifact was shared with and how far it got: Withdraw while it has not reached them, "Ask <name> to
/// delete their copy" once it has.
struct ShareOutRows: View {
    @EnvironmentObject var m: AppModel
    let artifact: String
    var sample: ShareList? = nil
    @State var asking: ShareList.Out?
    @State var busy: String?
    @State var problem: String?

    var rows: [ShareList.Out] { Share.outgoing(sample ?? m.shares, artifact: artifact) }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(rows) { o in row(o) }
            if let x = problem {
                Text(verbatim: x).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
        .confirmationDialog(askTitle, isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } })) {
            Button("Ask to Delete", role: .destructive) {
                if let o = asking { act(o, delete: true) }
            }
        } message: {
            Text(Share.deleteConfirm)
        }
    }

    var askTitle: String {
        "Ask \(Presenter.shownText(asking?.name, max: 40) ?? "them") to delete their copy?"
    }

    func row(_ o: ShareList.Out) -> some View {
        HStack(spacing: 8) {
            Image(systemName: icon(o.state)).foregroundColor(Brand.teal).accessibilityHidden(true)
            Text(verbatim: Share.outLine(o)).font(.callout).fixedSize(horizontal: false, vertical: true)
            Spacer()
            if busy == o.offer { ProgressView().controlSize(.small) }
            if Share.canWithdraw(o) {
                Button("Withdraw") { act(o, delete: false) }
                    .help("Stop sending it. Nothing has reached them yet.")
            } else if Share.canAskDelete(o) {
                Button {
                    asking = o
                } label: {
                    Text(verbatim: "Ask \(Presenter.shownText(o.name, max: 40) ?? "them") to delete their copy")
                }
                .help(Share.deleteConfirm)
            }
        }
        .controlSize(.small)
        .disabled(busy != nil)
    }

    func icon(_ state: String?) -> String {
        switch state ?? "" {
        case "queued": return "clock"
        case "sending": return "arrow.up.circle"
        case "delivered": return "checkmark.circle"
        default: return "xmark.circle"
        }
    }

    func act(_ o: ShareList.Out, delete: Bool) {
        guard sample == nil else { return }
        busy = o.offer
        Task {
            let e = await m.withdrawShare(o, delete: delete)
            busy = nil
            problem = e
        }
    }
}

/// "Shared With...": the rows for one artifact, in a sheet of its own.
struct ShareStatusSheet: View {
    @EnvironmentObject var m: AppModel
    let a: Artifact
    let close: () -> Void
    var sample: ShareList? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(verbatim: Presenter.artifactTitle(a)).font(.title2).bold().lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
            Text("Shared with").font(.headline)
            if Share.outgoing(sample ?? m.shares, artifact: a.id).isEmpty {
                Text("Not shared with anyone yet.").font(.callout).foregroundColor(.secondary)
            }
            ShareOutRows(artifact: a.id, sample: sample)
            HStack { Spacer(); Button("Done") { close() }.keyboardShortcut(.defaultAction) }
        }
        .padding(20)
        .frame(width: 480)
        .task { if sample == nil && !m.preview { await m.reloadShares() } }
        .onAppear { m.shareSheetOpen = true }
        .onDisappear { m.shareSheetOpen = false }
    }
}

/// In Shared with me: items another turtle wants to share (Accept / Decline) or that are on their way (a bar), and
/// a short line for those that did not arrive in the last 7 days. Received ones are cards in the grid already.
struct ShareIncomingSection: View {
    @EnvironmentObject var m: AppModel
    var sample: ShareList? = nil
    @State var busy: String?
    @State var problem: String?

    var list: ShareList? { sample ?? m.shares }
    var cards: [ShareList.In] { Share.incomingCards(list) }
    var ended: [ShareList.In] { Array(Share.incomingEnded(list).prefix(10)) }

    var body: some View {
        if !cards.isEmpty || !ended.isEmpty || problem != nil {
            VStack(alignment: .leading, spacing: 6) {
                ForEach(cards) { r in card(r) }
                ForEach(ended) { r in
                    Text(verbatim: Share.endedLine(r)).font(.caption).foregroundColor(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let x = problem {
                    Text(verbatim: x).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    func card(_ r: ShareList.In) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 6) {
                Image(systemName: "person.2.fill").foregroundColor(Brand.teal).accessibilityHidden(true)
                Text(verbatim: Share.cardLine(r)).font(.callout.weight(.medium)).lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .help(Received.cleanFingerprint(r.fingerprint).map { "Their ID " + $0 } ?? "")
            if let n = Received.shownNote(r.note) {
                Text(verbatim: n).font(.caption).fixedSize(horizontal: false, vertical: true)
                    .padding(6)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color.secondary.opacity(0.08)))
            }
            if r.state == "ask" { answer(r) } else { arriving(r) }
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 9).fill(Color.primary.opacity(0.045)))
    }

    func answer(_ r: ShareList.In) -> some View {
        HStack(spacing: 8) {
            Text("It will be kept apart from your files.").font(.caption).foregroundColor(.secondary)
            Spacer()
            if busy == r.offer { ProgressView().controlSize(.small) }
            Button("Decline") { act(r, accept: false) }
            Button("Accept") { act(r, accept: true) }
        }
        .controlSize(.small)
        .disabled(busy != nil)
    }

    func arriving(_ r: ShareList.In) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            ProgressView(value: Share.progress(r))
            HStack(spacing: 8) {
                Text(verbatim: Presenter.shownText(r.stateWords, max: 60) ?? "Arriving")
                    .font(.caption).foregroundColor(.secondary)
                Spacer()
                if r.state == "fetching" {          // stop an item that is arriving (it never has to be waited out)
                    if busy == r.offer { ProgressView().controlSize(.small) }
                    Button("Stop") { act(r, accept: false) }
                        .controlSize(.small)
                        .disabled(busy != nil)
                        .help("Stop receiving it. The sender is told you declined.")
                }
            }
        }
    }

    func act(_ r: ShareList.In, accept: Bool) {
        guard sample == nil else { return }
        busy = r.offer
        Task {
            let e = await m.answerShare(r, accept: accept)
            busy = nil
            problem = e
        }
    }
}

/// In a contact's "What we share": "Ask me before receiving shared items" for that turtle.
struct ShareAskFirstRow: View {
    @EnvironmentObject var m: AppModel
    let link: String
    let name: String
    var sample: ShareList? = nil
    @State var busy = false
    @State var problem: String?

    var list: ShareList? { sample ?? m.shares }
    var info: ShareList.LinkInfo? { list?.links[link] }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Shared items").font(.headline)
            Toggle("Ask me before receiving shared items",
                   isOn: Binding(get: { info?.askFirst == true }, set: { v in set(v) }))
                .disabled(busy || info == nil || sample != nil)
            if list?.autoReceive == false {
                Text(Share.waitsForAccept).font(.caption).foregroundColor(.secondary)
            }
            if info?.readsShares == false {
                Text(verbatim: "\(name) needs Turtle 0.2 to share items with you.")
                    .font(.caption).foregroundColor(.secondary)
            }
            if let x = problem {
                Text(verbatim: x).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
        .task { if sample == nil && !m.preview { await m.reloadShares() } }
    }

    func set(_ on: Bool) {
        busy = true
        Task {
            problem = await m.setAskFirst(link, on: on)
            busy = false
        }
    }
}

/// 0.2 M3 sample data: what `organism mesh share prepare|list --json` print (core/mesh/share.py).
@MainActor
enum ShareSamples {
    static func prepare(_ s: String) -> SharePrepare? { try? JSONDecoder().decode(SharePrepare.self, from: Data(s.utf8)) }

    static let leaves = #""leaves": ["The file (with its hidden details removed unless you keep them), its title and size, "#
        + #"and your note.", "It travels locked, so only that turtle can open it; a direct connection shows them your "#
        + #"internet address."],"#
        + #" "they_can": ["Preview it, save a copy and share it on.", "Give it to their turtle as a task (in safe mode)."],"#
        + #" "they_cannot": ["Run it outside a sealed window with no internet.", "Reach your Mac, your files or your turtle."]"#

    static let ready = prepare(#"""
    {"artifact": {"id": "a5", "title": "Harbour at dawn", "kind": "image", "ext": "jpg", "bytes": 2412000,
      "file": "harbour.jpg", "real_path": "/Users/you/Turtle/pictures/harbour.jpg", "origin": "own"},
     "details": {"found": ["location", "camera", "date taken"], "removed": ["location", "camera", "date taken"],
                 "kept": []},
     "bytes_after": 2398110, "can_send": true,
     "recipients": [{"id": "l-bob", "name": "Bob", "can": true, "today_left": 1073741824, "queued": 0},
                    {"id": "l-ann", "name": "Ann", "can": false,
                     "why_not": "Ann runs an older Turtle that can't receive shared items (it needs 0.2).",
                     "today_left": 1073741824, "queued": 0}],
     "caps": {"artifact": 104857600, "link_day": 1073741824},
    """# + leaves + "}")

    static let nobody = prepare(#"""
    {"artifact": {"id": "a6", "title": "Quarterly report", "kind": "document", "ext": "docx", "bytes": 81234,
      "file": "report.docx", "real_path": "/Users/you/Turtle/report.docx", "origin": "own"},
     "details": {"found": ["author"], "removed": [], "kept": ["author"]},
     "bytes_after": 81234, "can_send": true,
     "recipients": [{"id": "l-ann", "name": "Ann", "can": false,
                     "why_not": "Ann runs an older Turtle that can't receive shared items (it needs 0.2).",
                     "today_left": 1073741824, "queued": 0}],
     "caps": {"artifact": 104857600, "link_day": 1073741824},
    """# + leaves + "}")

    static let list: ShareList = (try? JSONDecoder().decode(ShareList.self, from: Data("""
    {"v": 1,
     "out": [
      {"offer": "o3", "artifact": "a5", "title": "Harbour at dawn", "kind": "image", "bytes": 2398110, "to": "l-bob",
       "name": "Bob", "state": "sending", "state_words": "Sending", "at": "\(Checks.iso(-2))"},
      {"offer": "o2", "artifact": "a5", "title": "Harbour at dawn", "kind": "image", "bytes": 2398110, "to": "l-cy",
       "name": "Cy", "state": "delivered", "state_words": "Delivered", "at": "\(Checks.iso(-90))"},
      {"offer": "o1", "artifact": "a5", "title": "Harbour at dawn", "kind": "image", "bytes": 2398110, "to": "l-dee",
       "name": "Dee", "state": "refused", "state_words": "Refused", "why": "today's limit from this turtle is reached",
       "at": "\(Checks.iso(-300))"}],
     "in": [
      {"offer": "l-bob:i3", "from": "l-bob", "name": "Bob", "fingerprint": "7C1E02AB9F3D44E1", "title": "Garden plan.pdf",
       "note": "The plan for Saturday, see page 2.", "kind": "document", "bytes": 512000, "state": "ask",
       "state_words": "Waiting for you", "progress": 0, "at": "\(Checks.iso(-3))"},
      {"offer": "l-cy:i2", "from": "l-cy", "name": "Cy", "title": "Birthday video.mp4", "kind": "video",
       "bytes": 48000000, "state": "fetching", "state_words": "Arriving", "progress": 0.42, "at": "\(Checks.iso(-6))"},
      {"offer": "l-cy:i1", "from": "l-cy", "name": "Cy", "title": "Old notes.txt", "kind": "document", "bytes": 900,
       "state": "withdrawn", "state_words": "Withdrawn by the sender", "progress": 0, "at": "\(Checks.iso(-400))"}],
     "links": {"l-bob": {"name": "Bob", "ask_first": true, "reads_shares": true},
               "l-cy": {"name": "Cy", "ask_first": false, "reads_shares": true}},
     "auto_receive": false, "active": true}
    """.utf8))) ?? ShareList()

    static var artifact: Artifact {
        Artifact(id: "a5", kind: "image", title: "Harbour at dawn", path: "/Users/you/Turtle/pictures/harbour.jpg",
                 bytes: 2412000, origin: "own")
    }

    static var document: Artifact {
        Artifact(id: "a6", kind: "document", title: "Quarterly report", path: "/Users/you/Turtle/report.docx",
                 bytes: 81234, origin: "own")
    }
}
