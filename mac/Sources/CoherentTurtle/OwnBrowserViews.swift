import AppKit
import SwiftUI
import TurtleCore

// "Use your own browser" (0.2 milestone B): the indicator with Stop, the questions Turtle asks before a new site or a
// risky step, the guided Chrome setup and the recent activity. Plain words; the gates themselves are in the toolkit.

/// In the panel: while Turtle drives the person's Chrome, and whenever it is waiting for an answer.
struct OwnBrowserBar: View {
    @EnvironmentObject var m: AppModel
    var body: some View {
        if let s = m.ownBrowser {
            VStack(alignment: .leading, spacing: 8) {
                if s.stopped == true {
                    HStack(spacing: 8) {
                        Image(systemName: "pause.circle").foregroundColor(.secondary)
                        Text("\(m.turtleName) is not using your Chrome (you pressed Stop).").font(.callout)
                        Spacer()
                        Button("Resume") { Task { await m.resumeOwnBrowser() } }
                    }
                } else if let line = OwnBrowser.drivingLine(s, turtle: m.turtleName)
                            ?? OwnBrowser.batchLines(s).first
                            ?? OwnBrowser.waitingLine(s, turtle: m.turtleName) {
                    HStack(spacing: 8) {
                        Image(systemName: "globe").foregroundColor(.green)
                        Text(line).font(.callout)
                        Spacer()
                        if s.enabled == true {          // Stop is the browser's; One has its own switch (Settings)
                            Button("Stop") { Task { await m.stopOwnBrowser() } }
                                .help("Turtle lets go of Chrome now, closes its Turtle tabs and stays off until you resume. Your other tabs are untouched.")
                        }
                    }
                    .accessibilityElement(children: .combine)
                }
                ForEach(s.asks ?? []) { a in OwnBrowserAskCard(ask: a) }
                if let n = m.ownBrowserNote {
                    Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

/// Approved jobs still open (browser and One) in the Now tab with where each stands (owner 0.2.4-test.2: they showed
/// as grey lines above Now / Loops / Artifacts and read as queued tasks; finished ones drop off, Settings > One lists
/// them).
struct ApprovedJobsCard: View {
    @EnvironmentObject var m: AppModel
    var lines: [String] {
        (m.ownBrowser?.stopped == true ? [] : OwnBrowser.openBatchLines(m.ownBrowser)) + OneLink.batchLines(m.one)
    }
    var body: some View {
        if !lines.isEmpty {
            Card {
                Text("Approved jobs").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
                ForEach(Array(lines.enumerated()), id: \.offset) { _, l in
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Image(systemName: l.hasPrefix("Finished") ? "checkmark.circle" : l.hasPrefix("Under way")
                              ? "arrow.triangle.2.circlepath" : "clock")
                            .foregroundColor(l.hasPrefix("Finished") ? .green : .secondary)
                        Text(l).font(.callout).fixedSize(horizontal: false, vertical: true)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
        }
    }
}

struct OwnBrowserAskCard: View {
    @EnvironmentObject var m: AppModel
    let ask: OwnBrowserState.Ask
    @State private var more = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(OwnBrowser.question(ask, turtle: m.turtleName)).font(.callout.weight(.semibold))
                .fixedSize(horizontal: false, vertical: true)
            if let t = OwnBrowser.typedLine(ask) {
                Text(t).font(.system(.callout, design: .monospaced))
                    .lineLimit(ask.kind == "batch" || ask.kind == "one" ? nil : 8)     // a One yes shows all it approves
                    .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                    .accessibilityLabel(t)
            }
            if ask.kind == "risky", let w = ask.why, !w.isEmpty {
                Text("Turtle asks first because \(w).").font(.caption).foregroundColor(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 8) {
                if ask.kind == "one" {
                    Button("Yes, this change") { Task { await m.answerOwnBrowser(ask.id, "yes") } }
                    Button("No") { Task { await m.answerOwnBrowser(ask.id, "no") } }
                } else if ask.kind == "batch" {
                    Button("Approve the whole batch") { Task { await m.answerOwnBrowser(ask.id, "yes") } }
                    Button("No") { Task { await m.answerOwnBrowser(ask.id, "no") } }
                } else if ask.kind == "site" {
                    Button("Allow once") { Task { await m.answerOwnBrowser(ask.id, "once") } }
                    Button("Always for this site") { Task { await m.answerOwnBrowser(ask.id, "always") } }
                    Button("Never for this site") { Task { await m.answerOwnBrowser(ask.id, "never") } }
                } else {
                    Button("Yes, once") { Task { await m.answerOwnBrowser(ask.id, "yes") } }
                    Button("No") { Task { await m.answerOwnBrowser(ask.id, "no") } }
                }
                Spacer()
                Button(more ? "Less" : "Learn more") { more.toggle() }.buttonStyle(.borderless).font(.caption)
            }
            if more {
                Text(ask.kind == "site"
                     ? "Turtle opens pages only in its own Turtle tab group in your Chrome, signed in as you. It asks once per site; you can change your answer later in Settings."
                     : ask.kind == "one"
                     ? "Turtle reads in One without asking. A change it makes there waits for your yes; this yes covers exactly the change shown, once, and One records it as made by Turtle."
                     : ask.kind == "batch"
                     ? "One yes covers the whole job: sending, posting, submitting, deleting and cancelling on the sites shown, up to the number shown; other buttons there run without asking and are not counted. Paying, passwords, signing out and uploads still ask unless the card says otherwise. Every step is logged (Settings > Use your own browser > Recent activity). The approval belongs to this job (its later sessions continue it) and lasts until its counted actions are used up, you press Stop, or 24 hours pass."
                     : "Paying, sending, posting, deleting, account settings, passwords and codes always wait for your yes, and each yes is used once. The page was \(ask.url ?? "-").")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.orange.opacity(0.10)))
    }
}

/// In Settings, under "Use your own browser" when it is on: connect Chrome (guided), sites, recent activity.
struct OwnBrowserSetup: View {
    @EnvironmentObject var m: AppModel
    @State private var showActivity = false

    var body: some View {
        let s = m.ownBrowser
        VStack(alignment: .leading, spacing: 8) {
            if s?.connected == true {
                Label("Chrome is connected.", systemImage: "checkmark.circle.fill").font(.callout).foregroundColor(.green)
            } else {
                Text("Connect Chrome (once):").font(.callout.weight(.semibold))
                Text("1. Open Chrome's extensions page and turn on Developer mode (top right).")
                    .font(.caption).fixedSize(horizontal: false, vertical: true)
                Button("Open Chrome's extensions page") { openExtensionsPage() }
                Text("2. Click Load unpacked and choose the Turtle extension folder.")
                    .font(.caption).fixedSize(horizontal: false, vertical: true)
                Button("Show the Turtle extension folder") { showFolder(s?.extensionFolder) }
                    .disabled(s?.extensionFolder == nil)
                Text("3. That's it: this turns green when Chrome is connected.").font(.caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let sites = s?.sites, !sites.isEmpty {
                Text("Sites").font(.caption.weight(.semibold))
                ForEach(sites.keys.sorted(), id: \.self) { k in
                    HStack {
                        Text(k).font(.caption)
                        Text(sites[k] == "always" ? "allowed" : "not allowed").font(.caption).foregroundColor(.secondary)
                        Spacer()
                        Button("Forget") { Task { _ = await m.toolkit.run(OwnBrowser.forgetArgs(k)); await m.readOwnBrowser() } }
                            .buttonStyle(.borderless).font(.caption)
                    }
                }
            }
            DisclosureGroup("Recent browser activity", isExpanded: $showActivity) {
                let rows = s?.activity ?? []
                if rows.isEmpty {
                    Text("Nothing yet.").font(.caption).foregroundColor(.secondary)
                } else {
                    ForEach(Array(rows.prefix(30).enumerated()), id: \.offset) { _, r in
                        Text("\(r.ts ?? "")  \(r.site ?? "")  \(r.action ?? "")  \(r.result ?? "")")
                            .font(.system(.caption, design: .monospaced)).foregroundColor(.secondary).lineLimit(1).truncationMode(.tail)
                    }
                }
            }
            .font(.caption)
        }
        .task { await m.readOwnBrowser() }
    }

    func openExtensionsPage() {
        let chrome = URL(fileURLWithPath: "/Applications/Google Chrome.app")
        let cfg = NSWorkspace.OpenConfiguration()
        if let u = URL(string: "chrome://extensions"), FileManager.default.fileExists(atPath: chrome.path) {
            NSWorkspace.shared.open([u], withApplicationAt: chrome, configuration: cfg)
        } else {
            m.ownBrowserNote = "Google Chrome isn't in Applications. Install Chrome first."
        }
    }

    func showFolder(_ p: String?) {
        guard let p = p else { return }
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: p)])
    }
}
