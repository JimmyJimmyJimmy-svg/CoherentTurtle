import AppKit
import SwiftUI
import TurtleCore

// 0.2 M2: items other turtles shared, in the Artifacts tab: the details sheet, Use in a Task, and the refused list.
// Contract: core/turtle/quarantine.py (`received ... --json`). Plain words only on screen (no internal vocabulary).
// Sheets open in the Turtle window, which is also what the menu-bar turtle shows (one surface since 0.2.0-test.9).

/// An action chosen in the details sheet, run once that sheet has gone.
struct ReceivedAction: Equatable {
    var kind: String          // "details" | "delete"
    var item: Artifact
}

/// The sheets the Artifacts tab can show for a received item.
enum ReceivedSheet: Identifiable {
    case details(Artifact), use(Artifact)
    /// 0.2 M3: Share... and Shared With... (own items too)
    case share(Artifact), shareStatus(Artifact)
    var id: String {
        switch self {
        case .details(let a): return "details:" + a.id
        case .use(let a): return "use:" + a.id
        case .share(let a): return "share:" + a.id
        case .shareStatus(let a): return "shared-with:" + a.id
        }
    }
}

/// Where a received item came from, what it is, and what can be done with it. The sender's words (name, title, note)
/// are cleaned and shown as plain text only (never markdown or links).
struct ReceivedDetailsSheet: View {
    @EnvironmentObject var m: AppModel
    let a: Artifact
    /// the Turtle window: Open (Quick Look / the jail) is offered
    var window: Bool = true
    let close: () -> Void
    /// runs an action after the sheet is closed (Open, Save a Copy, Use in a Task, Delete)
    let act: (ArtifactAct) -> Void
    @State var purging = false
    @State var problem: String?
    @State var busy = false

    var name: String { Presenter.sharedByName(a) }
    var acts: [ArtifactAct] { Presenter.artifactActs(a, window: window) }
    var paused: Bool { m.received?.isPaused(a.link) == true }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(verbatim: Presenter.artifactTitle(a)).font(.title2).bold().lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
            facts
            if let n = Received.shownNote(a.note) { noteBox(n) }
            Label(Received.keptApartLine(a), systemImage: "lock.shield")
                .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            actions
            if !Share.outgoing(m.shares, artifact: a.id).isEmpty {
                Text("You shared it with").font(.caption).foregroundColor(.secondary)
                ShareOutRows(artifact: a.id)
            }
            if let l = a.link, !l.isEmpty {
                Divider()
                linkControls(l)
            }
            if let p = problem {
                Text(verbatim: p).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            HStack { Spacer(); Button("Done") { close() }.keyboardShortcut(.defaultAction) }
        }
        .padding(20)
        .frame(width: 460)
        .task { if !m.preview { await m.loadReceived() } }
        .confirmationDialog("Delete everything from \(name)?", isPresented: $purging) {
            Button("Delete Everything", role: .destructive) { linkAct(.purge) }
        } message: {
            Text("Everything \(name) shared is removed from this Mac, and nothing more is accepted from them until "
                 + "you accept again.")
        }
    }

    var facts: some View {
        Grid(alignment: .leading, horizontalSpacing: 14, verticalSpacing: 6) {
            GridRow {
                Text("From").foregroundColor(.secondary)
                Label { Text(verbatim: "Shared by \(name)") } icon: { Image(systemName: "person.2.fill") }
                    .foregroundColor(Brand.teal)
            }
            if let f = Received.shortFingerprint(a.sharedBy?.fingerprint) {
                GridRow {
                    Text("Their ID").foregroundColor(.secondary)
                    Text(verbatim: f).font(.system(.callout, design: .monospaced))
                        .help(Received.cleanFingerprint(a.sharedBy?.fingerprint) ?? f)
                }
            }
            let when = Presenter.ago(a.madeAt)
            if !when.isEmpty {
                GridRow { Text("When").foregroundColor(.secondary); Text(verbatim: when) }
            }
            if let b = a.bytes {
                GridRow { Text("Size").foregroundColor(.secondary); Text(verbatim: Presenter.size(b)) }
            }
            GridRow {
                Text("Kind").foregroundColor(.secondary)
                Text(verbatim: Presenter.artifactKindWord(a.shownKind)
                     + (Received.cleanExt(a.ext).map { " (." + $0 + ")" } ?? ""))
            }
            if let h = a.sha256, !h.isEmpty {
                GridRow(alignment: .top) {
                    Text("Checksum").foregroundColor(.secondary)
                    Text(verbatim: Received.cleanFingerprint(h) ?? "")
                        .font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .help("SHA-256 of the file: compare it with the sender's to check it is the same file")
                }
            }
        }
        .font(.callout)
    }

    func noteBox(_ n: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Their note").font(.caption).foregroundColor(.secondary)
            Text(verbatim: n).font(.callout).fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(8)
                .background(RoundedRectangle(cornerRadius: 6).fill(Color.secondary.opacity(0.08)))
        }
    }

    var actions: some View {
        HStack(spacing: 8) {
            if acts.contains(.preview) || acts.contains(.jail) {
                Button("Open") { done(acts.contains(.jail) ? .jail : .preview) }
                    .help(acts.contains(.jail) ? "Runs in its own window, cut off from the internet and your files"
                          : "A preview only")
            }
            if acts.contains(.save) {
                Button("Save a Copy...") { done(.save) }
                    .help("The copy keeps the downloaded-file mark, so your Mac treats it as from the internet")
            }
            if acts.contains(.use) { Button("Use in a Task...") { done(.use) } }
            // 0.2.0-test.9: Share from the opened item too; shown off with why rather than hidden
            if window {
                Button { done(.share) } label: { Label("Share...", systemImage: "square.and.arrow.up") }
                    .disabled(Share.cardShare(a) != .on)
                    .help(Share.cardShareHelp(a))
            }
            Spacer()
            Button("Delete...", role: .destructive) { done(.delete) }
        }
        .controlSize(.small)
    }

    @ViewBuilder func linkControls(_ l: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if paused {
                Text(verbatim: "Not accepting anything from \(name).").font(.callout).foregroundColor(.secondary)
            }
            HStack(spacing: 8) {
                if paused {
                    Button("Accept again") { linkAct(.resume) }
                } else {
                    Button { linkAct(.pause) } label: { Text(verbatim: "Stop accepting from \(name)") }
                }
                Button { purging = true } label: { Text(verbatim: "Delete everything from \(name)...") }
                if busy { ProgressView().controlSize(.small) }
            }
            .controlSize(.small)
            .disabled(busy)
        }
    }

    func done(_ x: ArtifactAct) {
        act(x)
        close()
    }

    func linkAct(_ x: ReceivedLinkAct) {
        guard let l = a.link else { return }
        busy = true
        let n = name
        Task {
            let e = await m.receivedLink(x, l, name: n)
            busy = false
            if let e = e { problem = e } else if x == .purge { close() }
        }
    }
}

/// "Use in a Task...": what Turtle should do with the item, and the plain warning about safe mode.
struct ReceivedUseSheet: View {
    @EnvironmentObject var m: AppModel
    let a: Artifact
    let close: () -> Void
    @State var text = ""
    @State var problem: String?
    @State var sending = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Use in a Task").font(.title2).bold()
            Text(verbatim: Presenter.artifactTitle(a) + " · " + Presenter.sharedByLine(a))
                .font(.callout).foregroundColor(.secondary).lineLimit(2)
            Text("What should \(m.turtleName) do with it?").font(.callout)
            TextField("e.g. Summarise it in five lines", text: $text, axis: .vertical)
                .lineLimit(3...6)
                .textFieldStyle(.roundedBorder)
            Label(Received.useWarning(name: m.turtleName), systemImage: "exclamationmark.shield")
                .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            if let p = problem {
                Text(verbatim: p).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                if sending { ProgressView().controlSize(.small) }
                Spacer()
                Button("Cancel") { close() }.keyboardShortcut(.cancelAction)
                Button("Send") { send() }
                    .keyboardShortcut(.defaultAction)
                    .disabled(sending || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
        .padding(20)
        .frame(width: 460)
    }

    func send() {
        sending = true
        let words = text
        Task {
            let e = await m.useReceived(a, message: words)
            sending = false
            if let e = e { problem = e } else { close() }
        }
    }
}

/// Under the Artifacts header (Shared with me, or the list open): "N items were refused" (last 7 days), which opens
/// the list in place, and every paused connection with "Accept again".
struct ReceivedLines: View {
    @EnvironmentObject var m: AppModel
    @State var busy: String?

    var body: some View {
        if let r = m.received {
            VStack(alignment: .leading, spacing: 4) {
                refusals(r)
                ForEach(r.pausedLinks.map { $0.id }, id: \.self) { id in paused(id, r.links[id]) }
            }
        }
    }

    @ViewBuilder func refusals(_ r: ReceivedList) -> some View {
        let recent = r.recentRefusals()
        if let line = Received.refusedLine(recent.count) {
            Button { m.refusedOpen.toggle() } label: {
                Label(line, systemImage: m.refusedOpen ? "chevron.down" : "chevron.right")
            }
            .buttonStyle(.link)
            .font(.caption)
            .help("Things other turtles tried to share that were not let in, and why")
            if m.refusedOpen {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(Array(recent.prefix(30).enumerated()), id: \.offset) { _, x in
                        Text(verbatim: Received.refusalLine(x)).font(.caption).foregroundColor(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .padding(.leading, 14)
            }
        }
    }

    func paused(_ id: String, _ info: ReceivedList.LinkInfo?) -> some View {
        let name = Presenter.shownText(info?.name, max: 40) ?? "another turtle"
        return HStack(spacing: 6) {
            Image(systemName: "pause.circle").foregroundColor(.orange).accessibilityHidden(true)
            Text(verbatim: "Not accepting from \(name)").font(.caption).lineLimit(1)
            Spacer()
            if busy == id { ProgressView().controlSize(.mini) }
            Button("Accept again") {
                busy = id
                Task { _ = await m.receivedLink(.resume, id, name: name); busy = nil }
            }
            .controlSize(.small)
            .disabled(busy != nil)
        }
    }
}
