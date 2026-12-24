import AppKit
import QuickLook
import SwiftUI
import TurtleCore

// P2.6 (DESIGN_P2_6.md): the panel's Loops and Files views, and Settings' "Folders Turtle can use" and "What Turtle
// can do". Views built here are constructed from other files, so their @State is not private (a private stored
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

// MARK: - Files

/// Everything Turtle created or edited, newest first, grouped by task: Open, Show in Finder, and Quick Look in the
/// "Turtle" window. A file that is gone is greyed and says so.
///
/// Quick Look is not offered in the menu-bar window (review M9): its panel takes the keyboard, the menu-bar window
/// closes when it loses it, and the preview's presenting view goes with it. There, Open (and double-click) is the way
/// to look at a file. Unverified on a Mac; see reports/p26_swift_fixes.md.
struct FilesView: View {
    @EnvironmentObject var m: AppModel
    @Environment(\.inPanelWindow) var inPanelWindow
    @State var previewing: URL?

    var body: some View {
        if inPanelWindow {
            list.quickLookPreview($previewing)
        } else {
            list
        }
    }

    var list: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Files \(m.turtleName) made or changed").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
            if let n = m.filesNote {
                Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            if let groups = m.fileGroups {
                let shown = groups.filter { !$0.files.isEmpty }
                if shown.isEmpty {
                    Text("When \(m.turtleName) creates or changes a file, it shows here, newest first, with the task it "
                         + "was for.")
                        .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                        .padding(.vertical, 4)
                } else {
                    let rows = shown.reduce(0) { $0 + $1.files.count + 1 }
                    ScrollView {
                        // Lazy: rows (and their thumbnails) are made only when scrolled into view; 20 files a page,
                        // the next page when the end comes into view (owner 2026-12-17)
                        LazyVStack(alignment: .leading, spacing: 12) {
                            ForEach(shown) { g in FileGroupView(g: g, previewing: $previewing) }
                            if m.filesMore {
                                HStack(spacing: 6) {
                                    ProgressView().controlSize(.small)
                                    Text("Loading more...").font(.caption).foregroundColor(.secondary)
                                }
                                .padding(.horizontal, 6)
                                .onAppear { Task { await m.moreFiles() } }
                            }
                        }
                    }
                    .frame(minHeight: min(CGFloat(rows) * 40, 420), maxHeight: 420)
                }
            } else if m.filesNote == nil {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text("Reading the list...").font(.callout).foregroundColor(.secondary)
                }
            }
        }
    }
}

struct FileGroupView: View {
    let g: ArtifactList.Group
    @Binding var previewing: URL?

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline) {
                Text(Presenter.groupTitle(g)).font(.caption.weight(.semibold)).lineLimit(2)
                Spacer(minLength: 4)
                Text(Presenter.ago(g.t)).font(.caption).foregroundColor(.secondary)
            }
            .padding(.horizontal, 6)
            ForEach(g.files) { f in FileRow(f: f, previewing: $previewing) }
        }
    }
}

struct FileRow: View {
    @EnvironmentObject var m: AppModel
    @Environment(\.inPanelWindow) var inPanelWindow
    let f: ArtifactList.File
    @Binding var previewing: URL?
    @State var hover = false

    /// A picture's own thumbnail only for files in Turtle's own folder that the listing saw (exists true): reading a
    /// file in Documents or Desktop just to draw a list would make macOS ask the person about the app (review M2).
    var thumbnail: Bool {
        guard f.kind == "image", f.seenThere else { return false }
        if m.preview { return true }
        guard let own = m.config.organismPath else { return false }
        return f.path.hasPrefix(own + "/")
    }

    func show() { previewing = URL(fileURLWithPath: f.path) }

    var body: some View {
        let name = f.displayName
        HStack(spacing: 8) {
            if thumbnail {
                Thumbnail(path: f.path, size: 26)
            } else {
                Image(systemName: Presenter.fileIcon(f.kind)).font(.system(size: 17)).frame(width: 26, height: 26)
                    .foregroundColor(f.isThere ? Brand.teal : .secondary)
            }
            VStack(alignment: .leading, spacing: 1) {
                Text(name).font(.callout).lineLimit(1).truncationMode(.middle).help(Presenter.tilde(f.path))
                Text(Presenter.fileMeta(f)).font(.caption).foregroundColor(.secondary)
            }
            Spacer(minLength: 4)
            if f.isThere {
                if inPanelWindow {
                    Button { show() } label: { Image(systemName: "eye") }
                        .help("Preview").accessibilityLabel("Preview \(name)")
                }
                Button { m.open(path: f.path) } label: { Image(systemName: "arrow.up.forward.square") }
                    .help("Open").accessibilityLabel("Open \(name)")
                Button { m.reveal(path: f.path) } label: { Image(systemName: "folder") }
                    .help("Show in Finder").accessibilityLabel("Show \(name) in Finder")
            }
        }
        .buttonStyle(.borderless)
        .foregroundColor(f.isThere ? .primary : .secondary)
        .opacity(f.isThere ? 1 : 0.6)
        .padding(.vertical, 4).padding(.horizontal, 6)
        .background(RoundedRectangle(cornerRadius: 7).fill(Color.primary.opacity(hover && f.isThere ? 0.06 : 0)))
        .contentShape(Rectangle())
        .onHover { hover = $0 }
        .onTapGesture(count: 2) { if f.isThere { m.open(path: f.path) } }
        .contextMenu {
            if f.isThere {
                if inPanelWindow { Button("Preview") { show() } }
                Button("Open") { m.open(path: f.path) }
                Button("Show in Finder") { m.reveal(path: f.path) }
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
