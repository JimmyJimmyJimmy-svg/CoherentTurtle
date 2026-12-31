import SwiftUI
import AppKit
import TurtleCore

// 0.2.4-test.6 (owner bug 2026-12-29 on test.5): "no where in the UX can I see the handoff it has for me / why it
// failed ... make it possible for the user to see what went wrong instead of a silent fail with a 1 sentence
// notification". What happened: a sheet in the Turtle window (never a second surface) with what the task was asked,
// its steps, where and why it stopped, its result, and what to do next: Try Again, Copy details, Save logs for
// support. Its notification and its row open it. The words come cleaned from the toolkit (core/turtle/plain.py).

extension AppModel {
    /// Opens What happened for one task (from a notification, a Results row, a problem notice).
    func showStory(_ turnId: String) {
        guard !turnId.isEmpty else { windows.showPanel(); return }
        storyNote = nil
        story = nil                  // the same task again shows its newest account (independent check #12)
        windows.showPanel()
        Task { @MainActor in
            let r = await toolkit.run(StoryCommands.story(turnId), timeout: 60)
            self.story = r.out.isEmpty ? TaskStory.failed(turnId, r.err.isEmpty ? StoryWords.unreadable : r.err)
                                       : TaskStory.parse(r.out, turnId: turnId)
        }
    }

    func copyStory(_ s: TaskStory) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(s.copyText, forType: .string)
        storyNote = StoryWords.copied
    }

    /// Save logs for support: a zip in Downloads, shown in Finder. Nothing is sent anywhere.
    func saveSupportLogs() {
        guard !storyBusy else { return }
        storyBusy = true
        storyNote = StoryWords.saving
        Task { @MainActor in
            let keys = KeyStore.input(RouterModel.allProviders)      // redacted in the zip, never written there
            let r = await toolkit.run(StoryCommands.supportBundle(appVersion: Mesh.appVersion), timeout: 300,
                                      input: keys)
            let (path, err) = StoryCommands.bundleResult(r.out)
            self.storyBusy = false
            if let p = path {
                self.storyNote = StoryWords.saved(p)
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: p)])
            } else {
                self.storyNote = StoryWords.notSaved(err ?? (r.err.isEmpty ? "no answer" : r.err))
            }
        }
    }
}

struct StoryView: View {
    @EnvironmentObject var m: AppModel
    let s: TaskStory
    @State private var showSteps = true
    @State private var showSaid = false
    @State private var showNotes = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(StoryWords.title).font(.headline)
                Spacer()
                Button("Close") { m.story = nil; m.storyNote = nil }.keyboardShortcut(.cancelAction)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    if let a = s.asked { row("Task", a, detail: s.detail) }
                    if let e = s.ended {
                        HStack(spacing: 6) {
                            Image(systemName: s.good == true ? "checkmark.circle.fill" : "exclamationmark.circle.fill")
                                .foregroundColor(s.good == true ? .green : .orange)
                            Text(e + ((s.minutes ?? 0) > 0 ? " · \(minutes(s.minutes ?? 0))" : ""))
                                .font(.callout.weight(.semibold))
                        }
                    }
                    if let w = s.why { row(s.good == true ? "What it did" : "Why", w) }
                    if let w = s.where { row("Where it stopped", w) }
                    if let r = s.result { row("Result", r) }
                    if let st = s.steps, !st.isEmpty {
                        DisclosureGroup(isExpanded: $showSteps) {
                            VStack(alignment: .leading, spacing: 3) {
                                ForEach(Array(st.enumerated()), id: \.offset) { i, x in
                                    Text("\(i + 1 + (s.moreSteps ?? 0)). " + x).font(.caption)
                                        .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                                }
                            }.frame(maxWidth: .infinity, alignment: .leading)
                        } label: {
                            Text("Steps (\(st.count + (s.moreSteps ?? 0)))").font(.caption.weight(.semibold))
                        }
                    }
                    if let said = s.said, !said.isEmpty {
                        DisclosureGroup(isExpanded: $showSaid) {
                            Text(said).font(.caption).textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        } label: { Text("Its last words").font(.caption.weight(.semibold)) }
                    }
                    if let n = s.notes, !n.isEmpty {
                        DisclosureGroup(isExpanded: $showNotes) {
                            Text(n).font(.system(size: 10, design: .monospaced)).textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        } label: { Text("Its notes").font(.caption.weight(.semibold)) }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 380)
            if let n = m.storyNote {
                Text(n).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            actions
        }
        .padding(16)
        .frame(width: 400)
        .uiProbe("story-sheet") {}
    }

    var actions: some View {
        HStack(spacing: 8) {
            ForEach(s.actions) { a in
                switch a.id {
                case "try_again":
                    Button(a.label ?? "Try Again") {
                        let t = a.again ?? ""
                        m.story = nil
                        Task { await m.tryAgain(t) }
                    }.buttonStyle(.borderedProminent)
                case "choose_model":
                    Button(a.label ?? "Choose a model") { m.story = nil; m.chooseModel() }
                case "allow_folder":
                    if let f = a.folder {
                        Button(a.label ?? "Allow the folder") {
                            m.story = nil
                            Task { await m.allowFolder(f, again: nil) }
                        }
                    }
                case "copy":
                    Button(a.label ?? StoryWords.copy) { m.copyStory(s) }
                        .uiProbe("story-copy") { m.copyStory(s) }
                case "save_logs":
                    Button(a.label ?? StoryWords.saveLogs) { m.saveSupportLogs() }
                        .disabled(m.storyBusy).help(StoryWords.logsHelp)
                default:
                    EmptyView()
                }
            }
        }
        .controlSize(.small)
    }

    func row(_ head: String, _ text: String, detail: String? = nil) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(head).font(.caption).foregroundColor(.secondary)
            Text(text).font(.callout).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
            if let d = detail, !d.isEmpty {
                Text(d).font(.caption).foregroundColor(.secondary).lineLimit(3).textSelection(.enabled)
            }
        }
    }

    func minutes(_ m: Double) -> String { m < 1 ? "under a minute" : "\(Int(m.rounded())) min" }
}
