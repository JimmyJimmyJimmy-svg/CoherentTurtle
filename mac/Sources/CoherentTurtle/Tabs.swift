import AppKit
import QuickLook
import SwiftUI
import TurtleCore

// P2.6 (DESIGN_P2_6.md): the panel's Loops and Artifacts (0.2 M1; was Files) views, and Settings' "Folders Turtle
// can use" and "What Turtle can do". Views built here are constructed from other files, so their @State is not private (a private stored
// property makes the memberwise initializer private).

// MARK: - Loops

/// Tasks Turtle does again on a schedule: name, schedule in plain words, on/off, next run, last result, Run Now,
/// Edit, Delete. The New Loop / Edit form opens in place (no sheet: a sheet over the menu-bar window can close it).
struct LoopsView: View {
    @EnvironmentObject var m: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if m.loopDraft != nil {
                LoopEditor()
            } else {
                HStack {
                    Text("Loops").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
                    Spacer()
                    Button { m.loopDraft = LoopDraft() } label: { Label("New Loop", systemImage: "plus") }
                        .controlSize(.small)
                }
                if let f = m.flash { Text(f).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true) }
                if let n = m.loopsNote {
                    Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
                }
                if let loops = m.loops {
                    if loops.isEmpty {
                        Text("A loop is a task \(m.turtleName) does again on a schedule. For example: every morning, read my "
                             + "notes and write a summary. Or: every 30 minutes, check the BTC price.")
                            .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                            .padding(.vertical, 4)
                        Text("Type a task in Now and choose Repeat, or click New Loop.")
                            .font(.caption).foregroundColor(.secondary)
                    } else {
                        ScrollView {
                            VStack(spacing: 6) { ForEach(loops) { l in LoopRow(l: l) } }
                        }
                        .frame(minHeight: min(CGFloat(loops.count) * 78, 380), maxHeight: 380)
                    }
                } else if m.loopsNote == nil {
                    HStack(spacing: 6) {
                        ProgressView().controlSize(.small)
                        Text("Reading loops...").font(.callout).foregroundColor(.secondary)
                    }
                }
            }
        }
    }
}

struct LoopRow: View {
    @EnvironmentObject var m: AppModel
    let l: TurtleLoop
    @State var confirmDelete = false

    var body: some View {
        let bad = Presenter.loopLastBad(l)
        let running = l.lastResult == "working" || l.lastResult == "queued"
        let changing = m.loopsBusy.contains(l.id)          // a change on its way: wait for it (review m6)
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .top, spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(l.title).font(.callout.weight(.medium)).lineLimit(1).help(l.task ?? "")
                    Text(Presenter.shownSchedule(l.scheduleWords) + " · " + Presenter.loopNext(l)).font(.caption).foregroundColor(.secondary)
                    HStack(spacing: 4) {
                        if bad { Image(systemName: "exclamationmark.circle.fill").foregroundColor(.orange) }
                        if running { TurtleMark(name: "turtle-small", size: 12).accessibilityHidden(true) }
                        Text(Presenter.loopLast(l)).foregroundColor(bad ? .orange : .secondary)
                    }
                    .font(.caption)
                }
                Spacer(minLength: 4)
                Toggle("On", isOn: Binding(get: { l.isOn }, set: { v in Task { await m.setLoop(l, on: v) } }))
                    .labelsHidden().toggleStyle(.switch).controlSize(.small)
                    .disabled(changing)
                    .help(l.isOn ? "On: \(m.turtleName) runs this on its schedule" : "Off: this loop does not run")
                    .accessibilityLabel("\(l.title): on")
            }
            // why the last run did not finish, and "Allow <folder>" when it was refused one (review M8); Run Now
            // below is this loop's Try Again
            if l.lastFailed {
                FailureDetails(reason: l.lastReason, details: l.lastDetails, log: nil, again: nil,
                               reasonKind: l.lastReasonKind, needsFolder: l.lastNeedsFolder)
            } else if l.lastResult == "done", let f = l.lastWantedFolder {
                FailureDetails(reason: nil, details: nil, log: nil, again: nil, needsFolder: f, finished: true)
            }
            if confirmDelete {
                HStack(spacing: 8) {
                    Text("Delete this loop? Files it made are kept.").font(.caption)
                    Spacer()
                    Button("Cancel") { confirmDelete = false }
                    Button("Delete", role: .destructive) { Task { await m.removeLoop(l) } }
                        .disabled(changing)
                    if changing { ProgressView().controlSize(.small) }
                }
                .controlSize(.small)
            } else {
                HStack(spacing: 14) {
                    Button("Run Now") { Task { await m.runLoopNow(l) } }
                        .disabled(running || changing)
                        .help(running ? "This loop is running now" : "Run it once now; the schedule stays the same")
                    Button("Edit") { m.loopDraft = LoopDraft(l) }
                        .disabled(changing)
                    Button("Delete") { confirmDelete = true }
                        .disabled(changing)
                }
                .font(.caption).buttonStyle(.link)
            }
        }
        .padding(.vertical, 7).padding(.horizontal, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 7).fill(Color.primary.opacity(0.045)))
    }
}

/// New Loop / Edit Loop: name (optional), the task, how often (a time of day for daily and weekday loops), and
/// whether to be told after each run.
struct LoopEditor: View {
    @EnvironmentObject var m: AppModel
    @State var saving = false

    var body: some View {
        let d = Binding(get: { m.loopDraft ?? LoopDraft() }, set: { m.loopDraft = $0 })
        let editing = d.wrappedValue.editing != nil
        let empty = d.wrappedValue.task.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        Card {
            Text(editing ? "Edit Loop" : "New Loop").font(.headline)
            VStack(alignment: .leading, spacing: 4) {
                Text("What should \(m.turtleName) do each time?").font(.caption).foregroundColor(.secondary)
                TextField("For example: check the BTC price and tell me if it moved more than 3%", text: d.task,
                          axis: .vertical)
                    .textFieldStyle(.roundedBorder).lineLimit(2...5)
            }
            TextField("Name (optional)", text: d.name).textFieldStyle(.roundedBorder)
            Picker("Repeat", selection: d.choice) {
                if let k = d.wrappedValue.keep {
                    // the toolkit's words, as the Loops row says it (review m8)
                    Text(Presenter.shownSchedule(d.wrappedValue.keepWords ?? k.words) + " (as now)").tag(LoopSchedule.Choice?.none)
                }
                ForEach(LoopSchedule.Choice.allCases) { c in Text(c.title).tag(Optional(c)) }
            }
            .fixedSize()
            if d.wrappedValue.choice?.needsTime == true {
                DatePicker("At", selection: d.time, displayedComponents: .hourAndMinute)
                    .datePickerStyle(.stepperField)
                    .fixedSize()
            }
            Toggle("Tell me when each run is done", isOn: d.notify)
            if let n = m.loopsNote {
                Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                Spacer()
                Button("Cancel") { m.cancelLoopDraft() }
                Button(editing ? "Save" : "Make Loop") {
                    Task { saving = true; await m.saveLoopDraft(); saving = false }
                }
                .buttonStyle(.borderedProminent)
                .keyboardShortcut(.defaultAction)
                .disabled(empty || saving || d.wrappedValue.schedule == nil)
            }
            .controlSize(.small)
        }
    }
}

// MARK: - Artifacts (0.2 M1; was Files)

/// Finished outputs of Turtle's work (a video, a picture, an app, a document), newest first, as a grid of cards.
/// Work files are not listed: they stay in the Turtle folder (a link at the bottom opens it). All / Mine /
/// Shared with me; "Add a file..." puts any file the person picks on the list.
///
/// Received items (shared by another turtle) carry "Shared by <name>", never get a thumbnail and are never opened
/// with their default app: Quick Look (or the jail) in the "Turtle" window, Details and Delete in the menu-bar window
/// (Presenter.artifactActs). What a task in safe mode made is held the same way until the person clears safe mode
/// (RC A-B1: no default app, no Finder, no thumbnail, no share). Quick Look is not offered in the menu-bar window (review M9: its panel takes the
/// keyboard and the menu-bar window closes).
///
/// 0.2 M2: received items also get Details, Save a Copy, Use in a Task and Delete; a single-file app opens only in
/// its jail (ReceivedAppJail.swift). Sheets and the delete question need the ordinary Turtle window: from the
/// menu-bar window they were handed over until 0.2.0-test.9; now the Turtle window is the menu-bar window.
struct ArtifactsView: View {
    @EnvironmentObject var m: AppModel
    @Environment(\.inPanelWindow) var inPanelWindow
    @State var previewing: URL?
    @State var sheet: ReceivedSheet?
    @State var deleting: Artifact?
    /// an action chosen in the details sheet, run once that sheet has gone (onDismiss)
    @State var afterSheet: ReceivedAction?

    var body: some View {
        framed
            .sheet(item: $sheet, onDismiss: afterDismiss) { s in sheetView(s).environmentObject(m) }
            .confirmationDialog(deleteTitle, isPresented: Binding(get: { deleting != nil },
                                                                   set: { if !$0 { deleting = nil } })) {
                Button("Delete", role: .destructive) {
                    if let a = deleting { Task { await m.deleteReceived(a) } }
                }
            } message: {
                Text("It is removed from this Mac.")
            }
    }

    @ViewBuilder var framed: some View {
        if inPanelWindow {
            content.quickLookPreview($previewing)
        } else {
            content
        }
    }

    var deleteTitle: String { "Delete \(deleting.map { Presenter.artifactTitle($0) } ?? "this item")?" }

    var content: some View {
        VStack(alignment: .leading, spacing: 8) {
            header
            if let n = m.artifactsNote {
                Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            if let f = m.artifactsFlash {
                Text(verbatim: f).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if m.artifactFilter == .shared || m.refusedOpen { ReceivedLines() }
            if m.artifactFilter == .shared { ShareIncomingSection() }      // 0.2 M3: Accept / on the way
            list
            workFiles
        }
    }

    @ViewBuilder func sheetView(_ s: ReceivedSheet) -> some View {
        switch s {
        case .details(let a):
            ReceivedDetailsSheet(a: a, window: true, close: { sheet = nil }) { x in
                afterSheet = ReceivedAction(kind: Self.actName(x), item: a)     // run once this sheet has gone
            }
        case .use(let a):
            ReceivedUseSheet(a: a, close: { sheet = nil })
        case .share(let a):
            ShareSheet(a: a, close: { sheet = nil })
        case .shareStatus(let a):
            ShareStatusSheet(a: a, close: { sheet = nil })
        }
    }

    /// Every card action. Quick Look of a received item tells the toolkit it was opened.
    func run(_ x: ArtifactAct, _ a: Artifact) {
        switch x {
        case .open: m.openArtifact(a)
        case .preview:
            if let p = a.path, !p.isEmpty {
                previewing = URL(fileURLWithPath: p)
                if a.isShared { m.receivedOpened(a) }
            }
        case .reveal: m.revealArtifact(a)
        case .remove: Task { await m.removeArtifact(a) }
        case .jail: Task { await m.openReceivedApp(a) }
        case .save: Task { await m.saveReceived(a) }
        case .details: here("details", a) { sheet = .details(a) }
        case .use: here("use", a) { sheet = .use(a) }
        case .delete: here("delete", a) { deleting = a }
        case .share: here("share", a) { sheet = .share(a) }
        case .shareStatus: here("shared-with", a) { sheet = .shareStatus(a) }
        }
    }

    func afterDismiss() {
        guard let p = afterSheet else { return }
        afterSheet = nil
        if let x = Self.act(p.kind) { run(x, p.item) }
    }

    static func actName(_ x: ArtifactAct) -> String {
        switch x {
        case .preview: return "preview"
        case .jail: return "jail"
        case .save: return "save"
        case .use: return "use"
        case .delete: return "delete"
        case .share: return "share"
        case .shareStatus: return "shared-with"
        default: return "details"
        }
    }

    static func act(_ name: String) -> ArtifactAct? {
        let byName: [String: ArtifactAct] = ["preview": .preview, "jail": .jail, "save": .save, "use": .use,
                                             "delete": .delete, "share": .share, "shared-with": .shareStatus]
        return byName[name]
    }

    /// One surface since 0.2.0-test.9 (the Turtle window is the menu-bar window): sheets open where they are asked.
    func here(_ kind: String, _ a: Artifact, _ now: () -> Void) { now() }

    /// 0.2.2 owner 2026-12-27: All / Mine / Shared with me is a small menu here, not a second row of tabs.
    var header: some View {
        HStack {
            filter
            Spacer()
            if m.artifactAdding { ProgressView().controlSize(.small) }
            Button { Task { await m.addArtifact() } } label: { Label("Add a file...", systemImage: "plus") }
                .controlSize(.small)
                .disabled(m.artifactAdding)
                .help("Put a file you choose on this list (the file stays where it is)")
        }
    }

    var filter: some View {
        Menu {
            Picker("Show", selection: $m.artifactFilter) {
                ForEach(ArtifactFilter.allCases) { f in Text(f.title).tag(f) }
            }
            .pickerStyle(.inline)
            .labelsHidden()
        } label: {
            HStack(spacing: 3) {
                Image(systemName: "line.3.horizontal.decrease.circle").accessibilityHidden(true)
                Text(m.artifactFilter.title)
            }
            .font(.callout)
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .help("Show all artifacts, only yours, or only what other turtles shared with you")
        .accessibilityLabel("Show artifacts: \(m.artifactFilter.title)")
        .uiProbe("artifact-filter") {}
    }

    @ViewBuilder var list: some View {
        if let items = m.artifacts {
            if items.isEmpty {
                Text(Presenter.artifactsEmpty(m.artifactFilter, name: m.turtleName))
                    .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                    .padding(.vertical, 4)
            } else {
                grid(items)
            }
        } else if m.artifactsNote == nil {
            HStack(spacing: 6) {
                ProgressView().controlSize(.small)
                Text("Reading the list...").font(.callout).foregroundColor(.secondary)
            }
        }
    }

    /// Cards about 150-170 pt wide: two side by side in the panel.
    static let cardWidth: ClosedRange<CGFloat> = 150...170
    static let columns = [GridItem(.adaptive(minimum: cardWidth.lowerBound, maximum: cardWidth.upperBound),
                                   spacing: 12, alignment: .top)]
    /// one height for every card so the grid reads calm (owner 2026-12-27); extra lines are capped inside the card
    static let cardHeight: CGFloat = 236

    func grid(_ items: [Artifact]) -> some View {
        let rows = CGFloat((items.count + 1) / 2)
        return ScrollView {
            // Lazy: cards (and their pictures) are made only when scrolled into view; 20 a page, the next page when
            // the end comes into view
            LazyVStack(alignment: .leading, spacing: 10) {
                LazyVGrid(columns: Self.columns, alignment: .leading, spacing: 12) {
                    ForEach(items) { a in ArtifactCard(a: a) { x in run(x, a) } }
                }
                if m.artifactsMore {
                    HStack(spacing: 6) {
                        ProgressView().controlSize(.small)
                        Text("Loading more...").font(.caption).foregroundColor(.secondary)
                    }
                    .padding(.horizontal, 6)
                    .onAppear { Task { await m.moreArtifacts() } }
                }
            }
        }
        .frame(minHeight: min(rows * (Self.cardHeight + 12), 424), maxHeight: 424)
    }

    var workFiles: some View {
        HStack(spacing: 4) {
            Text("Work files are in the \(m.turtleName) folder.").font(.caption).foregroundColor(.secondary)
            Button("Open \(m.turtleName) folder") { m.openFolder() }
                .font(.caption).buttonStyle(.link)
                .disabled(m.config.organismPath == nil)
        }
    }
}

/// One artifact: its picture (own pictures in Turtle's folder) or its kind's symbol, title, one line of facts, who
/// shared it, and a warning when its name and content disagree. Click: Open (own) or Quick Look / Show in Finder
/// (received). Right-click: Open, Preview, Show in Finder, Remove from Artifacts.
/// 0.2.0-test.9 (owner 2026-12-25: Share could not be found): every card also shows a Share button and a "..."
/// button with the same menu as right-click. Share is never hidden: off with its reason for what safe mode made or
/// what is gone (Share.cardShare).
struct ArtifactCard: View {
    @EnvironmentObject var m: AppModel
    @Environment(\.inPanelWindow) var inPanelWindow
    let a: Artifact
    /// does an action (ArtifactsView.run)
    let run: (ArtifactAct) -> Void
    @State var hover = false

    var acts: [ArtifactAct] { Presenter.artifactActs(a, window: inPanelWindow) }

    func primary() {
        if let x = Presenter.artifactPrimary(a, window: inPanelWindow) { run(x) }
    }

    var hint: String {
        switch Presenter.artifactPrimary(a, window: inPanelWindow) {
        case .open?: return a.appAddress != nil ? "Open the app" : "Open"
        case .preview?: return a.isShared ? "Preview (shared files open as a preview only)"
            : a.isHeld ? "Preview (made in safe mode: a preview only until you clear safe mode)" : "Preview"
        case .jail?: return a.isHeld
            ? "Open (made in safe mode: runs in its own window, cut off from the internet and your files)"
            : "Open (a shared app runs in its own window, cut off from the internet and your files)"
        case .details?: return "Details"
        case .reveal?: return "Show in Finder"
        default: return a.isHeld && a.isThere ? "Made in safe mode: it opens only after you clear safe mode" : "No longer there"
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            about
            Spacer(minLength: 0)
            actionRow
        }
        .padding(10)
        .frame(maxWidth: .infinity, minHeight: ArtifactsView.cardHeight, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: 9)
            .fill(Color.primary.opacity(hover && a.isThere ? 0.09 : 0.045)))
        .contentShape(Rectangle())
        .onHover { hover = $0 }
        .onTapGesture { primary() }        // a click (a double-click does the same; no wait for a second click)
        .help(hint)
        .contextMenu { menu }
    }

    /// The picture and words: one accessibility element (a button doing the click); the action row stays separate so
    /// VoiceOver reaches Share and More on their own.
    var about: some View {
        VStack(alignment: .leading, spacing: 4) {
            picture
            Text(Presenter.artifactTitle(a)).font(.callout.weight(.semibold)).lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
            Text(Presenter.artifactMeta(a)).font(.caption).foregroundColor(.secondary).lineLimit(1)
            if a.isShared { sharedLine }
            // one notice line at most (the content-vs-name warning first); the pointer shows every notice in full
            let notes = [Presenter.artifactWarning(a), Presenter.artifactHeldLine(a)].compactMap { $0 }
            if let h = notes.first {
                Text(h).font(.caption2).foregroundColor(.orange).lineLimit(1).truncationMode(.tail)
                    .help(notes.joined(separator: "\n"))
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .opacity(a.isThere ? 1 : 0.6)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { primary() }
    }

    /// Share (visible, never hidden) and More (the right-click menu as a button). A click in this row never does the
    /// card's own click (a greyed-out Share must not open the item instead).
    var actionRow: some View {
        HStack(spacing: 6) {
            shareButton
            Spacer(minLength: 0)
            Menu { menu } label: { Image(systemName: "ellipsis.circle") }
                .menuStyle(.button).buttonStyle(.borderless)
                .menuIndicator(.hidden)
                .fixedSize()
                .help("More: everything you can do with it (the same as right-click)")
                .accessibilityLabel("More")
        }
        .contentShape(Rectangle())
        .onTapGesture {}
    }

    var shareButton: some View {
        let on = Share.cardShare(a) == .on
        return Button { run(.share) } label: { Label("Share", systemImage: "square.and.arrow.up") }
            .controlSize(.small)
            .disabled(!on)
            .uiProbe("share", enabled: on) { run(.share) }
            .help(Share.cardShareHelp(a))
            .accessibilityLabel("Share")
            .accessibilityHint(Share.cardShareHelp(a))
    }

    var picture: some View {
        ZStack(alignment: .topLeading) {
            if Presenter.artifactThumbnail(a, ownFolder: m.config.organismPath, preview: m.preview), let p = a.path {
                ArtifactPicture(path: p)
            } else {
                RoundedRectangle(cornerRadius: 6).fill(Color.secondary.opacity(0.10))
                Image(systemName: Presenter.artifactIcon(a.shownKind)).font(.system(size: 30))
                    .foregroundColor(a.isThere ? Brand.teal : .secondary)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            if a.isShared {
                Image(systemName: "person.2.fill").font(.system(size: 10)).foregroundColor(.white)
                    .padding(4).background(Circle().fill(Brand.teal)).padding(5)
                    .accessibilityHidden(true)
            }
        }
        .overlay(alignment: .topTrailing) {
            if a.isShared {
                Button { run(.details) } label: {
                    Image(systemName: "info.circle.fill").font(.system(size: 14)).foregroundColor(Brand.teal)
                        .background(Circle().fill(Color(nsColor: .windowBackgroundColor)))
                }
                .buttonStyle(.plain)
                .padding(5)
                .help("Details: who shared it, when, and what you can do with it")
                .accessibilityLabel("Details")
            }
        }
        .frame(maxWidth: .infinity)
        .frame(height: 88)
        .clipShape(RoundedRectangle(cornerRadius: 6))
    }

    var sharedLine: some View {
        HStack(spacing: 4) {
            Image(systemName: "person.2.fill").accessibilityHidden(true)
            Text(Presenter.sharedByLine(a)).lineLimit(1).truncationMode(.tail)
        }
        .font(.caption)
        .foregroundColor(Brand.teal)
    }

    @ViewBuilder var menu: some View {
        if a.isShared { sharedMenu } else { ownMenu }
    }

    /// Received items: Open (a preview, or the jail for an app), Details, Save a Copy, Use in a Task, Delete; in the
    /// menu-bar window Details and Delete only.
    @ViewBuilder var sharedMenu: some View {
        if acts.contains(.jail) { Button("Open") { run(.jail) } }
        if acts.contains(.preview) { Button("Open") { run(.preview) } }
        Button("Details...") { run(.details) }
        if acts.contains(.save) { Button("Save a Copy...") { run(.save) } }
        if acts.contains(.use) { Button("Use in a Task...") { run(.use) } }
        shareItems
        Divider()
        Button("Delete...") { run(.delete) }
    }

    @ViewBuilder var ownMenu: some View {
        if acts.contains(.jail) { Button("Open") { run(.jail) } }        // made in safe mode (RC A-B1)
        if acts.contains(.open) { Button(a.appAddress != nil ? "Open App" : "Open") { run(.open) } }
        if acts.contains(.preview) { Button("Preview") { run(.preview) } }
        if acts.contains(.reveal) { Button("Show in Finder") { run(.reveal) } }
        shareItems
        Divider()
        Button("Remove from Artifacts (the file is kept)") { run(.remove) }
    }

    /// 0.2 M3: Share... and, once shared, Shared With... 0.2.0-test.9: always listed; off (with why) for what a
    /// safe-mode task made and for what is gone (Share.cardShare).
    @ViewBuilder var shareItems: some View {
        Divider()
        switch Share.cardShare(a) {
        case .on:
            Button("Share...") { run(.share) }
            if !Share.outgoing(m.shares, artifact: a.id).isEmpty {
                Button("Shared With...") { run(.shareStatus) }
            }
        case .off(let why):
            Button("Share... (\(a.isHeld ? "made in safe mode" : "no longer there"))") {}
                .disabled(true)
                .help(why)
        }
    }
}

/// A card-sized picture of an own image file, made off the main thread (ThumbnailStore) when the card is shown.
struct ArtifactPicture: View {
    let path: String
    @State private var img: NSImage?

    var body: some View {
        Rectangle().fill(Color.secondary.opacity(0.12))
            .overlay(Group {
                if let i = img { Image(nsImage: i).resizable().aspectRatio(contentMode: .fill) }
            })
            .clipped()
            .task(id: path) {
                let p = path
                img = await withCheckedContinuation { (c: CheckedContinuation<NSImage?, Never>) in
                    DispatchQueue.global(qos: .userInitiated).async {
                        c.resume(returning: ThumbnailStore.load(p, pixels: 360))
                    }
                }
            }
    }
}

// MARK: - Settings: folders and what Turtle can do

/// "Folders Turtle can use": add (the macOS folder picker, folders only), remove, and whether Turtle can open each.
struct FoldersSection: View {
    @EnvironmentObject var m: AppModel

    var body: some View {
        Section("Folders \(m.turtleName) can use") {
            let list = m.folders?.folders ?? []
            ForEach(list) { f in
                HStack(alignment: .top, spacing: 8) {
                    Image(systemName: "folder.fill").foregroundColor(Brand.teal).padding(.top, 1)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(f.name).font(.callout)
                        Text(Presenter.tilde(f.path)).font(.caption).foregroundColor(.secondary)
                            .lineLimit(1).truncationMode(.middle).help(f.path)
                        let a = Presenter.folderAccess(f, name: m.turtleName, app: Brand.name)
                        if let t = a.text {
                            HStack(alignment: .top, spacing: 5) {
                                if f.isChecking { ProgressView().controlSize(.mini) }
                                Text(t).font(.caption).foregroundColor(a.warn ? .orange : .secondary)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        // refused: macOS will not ask again; only the person can switch it on (review M4)
                        if Presenter.folderNeedsPrivacySettings(f) {
                            Button("Open Privacy Settings") { m.openPrivacySettings() }
                                .controlSize(.small).padding(.top, 2)
                        }
                    }
                    Spacer()
                    Button("Remove") { Task { await m.removeFolder(f.path) } }
                        .controlSize(.small)
                        .help("\(m.turtleName) stops using this folder (nothing in it is changed)")
                }
            }
            if m.folders != nil && list.isEmpty {
                Text("Add a folder to let \(m.turtleName) read and change the files in it.")
                    .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 10) {
                Button("Add Folder...") { Task { await m.addFolder() } }.disabled(m.checkingFolders)
                    .uiProbe("add-folder") {}
                if !list.isEmpty {
                    Button("Check Access") { Task { await m.checkFolders() } }
                        .disabled(m.checkingFolders || m.folders?.checking == true)
                        .help("\(m.turtleName) opens each folder in the background, the way it does when it works")
                }
                if m.checkingFolders { ProgressView().controlSize(.small) }
            }
            .controlSize(.small)
            if let own = m.folders?.own {
                Text("\(m.turtleName) can always use its own folder, \(Presenter.tilde(own)).")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if let n = m.foldersNote {
                Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// "What Turtle can do": each capability with its status (works / needs setup / needs a key / not on this Mac), and a
/// switch where it can be turned on or off.
struct CapabilitiesSection: View {
    @EnvironmentObject var m: AppModel

    static func color(_ t: StatusTone) -> Color {
        switch t {
        case .good: return .green
        case .attention: return .orange
        case .unavailable, .off: return .secondary
        }
    }

    var body: some View {
        Section("What \(m.turtleName) can do") {
            if let caps = m.capabilities {
                ForEach(caps) { c in
                    let st = Presenter.capabilityStatus(c)
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(c.name ?? c.id).font(.callout)
                            HStack(spacing: 5) {
                                Circle().fill(CapabilitiesSection.color(st.tone)).frame(width: 7, height: 7)
                                Text(st.text).font(.caption).foregroundColor(.secondary)
                            }
                            .accessibilityElement(children: .combine)
                            if let d = c.detail, !d.isEmpty {
                                Text(d).font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        Spacer()
                        if c.canSwitch == true {
                            Toggle(c.name ?? c.id, isOn: Binding(get: { c.on == true },
                                                                 set: { v in Task { await m.setCapability(c.id, on: v) } }))
                                .labelsHidden().toggleStyle(.switch).controlSize(.small)
                        }
                    }
                    // 0.2 M4: "Also with cloud models" belongs to "Use your own browser" (switchable only while it is on)
                    .padding(.leading, c.id == "own_browser_cloud" ? 16 : 0)
                    if c.id == "own_browser" && c.on == true { OwnBrowserSetup().padding(.leading, 4) }
                }
            } else if m.capabilitiesNote == nil {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text("Checking what \(m.turtleName) can do...").font(.callout).foregroundColor(.secondary)
                }
            }
            if let n = m.capabilitiesNote {
                Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// "Apps Turtle built": apps Turtle made that use its text model, pictures or browser. Per app: its address, a switch
/// for each use it asked for, when it was last used, Open, Revoke (every use off and its key changed) and Remove.
/// DESIGN_APP_RUNTIME_0_1_2 §A.
struct AppsSection: View {
    @EnvironmentObject var m: AppModel

    var body: some View {
        Section("Apps \(m.turtleName) built") {
            if let list = m.apps {
                ForEach(list) { a in BuiltAppRow(a: a) }
                if list.isEmpty {
                    Text("When \(m.turtleName) builds an app that uses its model, pictures or browser, it shows here. "
                         + "Nothing to set up.")
                        .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            } else if m.appsNote == nil {
                if m.preview {
                    Text("When \(m.turtleName) builds an app that uses its model, pictures or browser, it shows here. "
                         + "Nothing to set up.")
                        .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                } else {
                    HStack(spacing: 6) {
                        ProgressView().controlSize(.small)
                        Text("Looking for apps \(m.turtleName) built...").font(.callout).foregroundColor(.secondary)
                    }
                }
            }
            if let n = m.appsNote {
                Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// One app in "Apps Turtle built".
struct BuiltAppRow: View {
    @EnvironmentObject var m: AppModel
    let a: AppRow
    @State var confirmRevoke = false
    @State var confirmRemove = false

    var body: some View {
        let busy = m.appsBusy.contains(a.id)
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "app.dashed").foregroundColor(Brand.teal).padding(.top, 1)
            VStack(alignment: .leading, spacing: 3) {
                Text(a.shownName).font(.callout)
                if let u = a.url, !u.isEmpty {
                    Text(u).font(.caption).foregroundColor(.secondary).textSelection(.enabled)
                        .lineLimit(1).truncationMode(.middle)
                }
                Text(Presenter.appLastUsed(a)).font(.caption).foregroundColor(.secondary)
                if a.revoked == true && !a.askedUses.contains(where: { a.isOn($0) }) {
                    Text("Revoked. Switch a use back on to let it use \(m.turtleName) again.")
                        .font(.caption).foregroundColor(.orange).fixedSize(horizontal: false, vertical: true)
                }
                ForEach(a.askedUses, id: \.self) { use in
                    Toggle(Presenter.appUseName(use),
                           isOn: Binding(get: { a.isOn(use) },
                                         set: { v in Task { await m.setAppUse(a.id, use: use, on: v) } }))
                        .toggleStyle(.switch).controlSize(.mini).font(.caption)
                        .disabled(busy)
                        .accessibilityLabel("\(a.shownName) may use \(Presenter.appUseName(use).lowercased())")
                }
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 4) {
                if let u = a.url, Presenter.isAppURL(u) {
                    Button("Open") { m.open(path: u) }
                        .help("Open \(a.shownName) in your browser")
                }
                Button("Revoke") { confirmRevoke = true }
                    .disabled(busy)
                    .help("\(a.shownName) can no longer use \(m.turtleName)")
                Button("Remove") { confirmRemove = true }
                    .disabled(busy)
                    .help("Take \(a.shownName) off this list (its files stay)")
            }
            .controlSize(.small)
        }
        .confirmationDialog("Revoke \(a.shownName)?", isPresented: $confirmRevoke, titleVisibility: .visible) {
            Button("Revoke", role: .destructive) { Task { await m.revokeApp(a.id) } }
        } message: {
            Text("The app can no longer use \(m.turtleName) until you switch its uses back on.")
        }
        .confirmationDialog("Remove \(a.shownName)?", isPresented: $confirmRemove, titleVisibility: .visible) {
            Button("Remove", role: .destructive) { Task { await m.removeApp(a.id) } }
        } message: {
            Text("It comes off this list and can no longer use \(m.turtleName). Its folder and files stay where they are.")
        }
    }
}
