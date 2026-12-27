import AppKit
import SwiftUI
import TurtleCore

// 0.2 M5: Turtle's snapshots, password and the move to another Mac. The toolkit keeps signed, encrypted snapshots of
// the files that make the turtle itself (core/turtle/dna.py); the app holds each turtle's snapshot keys in its own
// Keychain item and hands them, and any password or transfer code, to a command on stdin. Snapshots lives in the
// ordinary Turtle window only, next to Safety; its questions and sheets are hosted there (never in the menu-bar
// panel, which closes when it loses the keyboard). The rules are TurtleCore DNA.swift (tested on Linux).

extension AppModel {
    var dna: DNA? { state?.dna }

    /// The Turtle window on Snapshots; highlight: a snapshot to point at (from a safety alert).
    func showSnapshots(highlight: String? = nil) {
        dnaHighlight = highlight
        safetyShown = false
        snapshotsShown = false
        windows.showSettings()            // 0.2.2: Snapshots lives in Settings
    }

    func dnaSay(_ note: String?, error: Bool = false) {
        dnaNote = note
        dnaNoteIsError = error
    }

    /// This turtle's snapshot keys (made and kept the first time they are needed). nil: they cannot be reached, and
    /// the note says so unless quiet (an existing Keychain item is never replaced: DNARules.keysPlan).
    /// Read off the main thread: after an update macOS may ask once whether this build may read the item, and that
    /// question must never freeze the app (mac-app 51683925014: Sparkle could not install while it waited).
    func dnaKeys(quiet: Bool = false) async -> (org: String, keys: DNAKeys)? {
        guard let org = dna?.orgId, !org.isEmpty else {
            if !quiet { dnaSay("Snapshots cannot be read right now. Try again in a moment.", error: true) }
            return nil
        }
        let seq = dna?.seq ?? 0
        let found = await Task.detached(priority: .utility) { DNAKeyStore.keys(for: org, startSeq: seq) }.value
        guard let k = found else {
            if !quiet { dnaSay(DNAWords.keysUnreachable + ". " + DNAWords.keysHelp, error: true) }
            return nil
        }
        return (org, k)
    }

    /// One `turtle dna` command: keys on stdin line 1, the secret on the next line. After an answer that carries a
    /// sequence number the highest one seen is kept with the keys.
    func dnaRun(_ args: [String]?, keys: (org: String, keys: DNAKeys)?, secret: [String: String]?,
                timeout: TimeInterval = 300) async -> DNAOutcome {
        guard let a = args else { return .refused("That can't be done from here.") }
        let r = await toolkit.run(a, timeout: timeout, input: DNARules.input(keys: keys?.keys, secret: secret))
        let o = DNARules.outcome(r)
        if let k = keys, let answer = o.answer {
            await Task.detached(priority: .utility) { _ = DNAKeyStore.noteSeq(k.org, k.keys, answer: answer) }.value
        }
        return o
    }

    private var keysProblem: DNAOutcome { .refused(dnaNote ?? DNAWords.keysUnreachable) }

    /// At launch and hourly (DNARules.autoDue, from poll): silent. The toolkit takes one only when something changed.
    func dnaAuto() async {
        guard !preview, let k = await dnaKeys(quiet: true) else { return }
        let o = await dnaRun(DNARules.autoArgs, keys: k, secret: nil)
        if o.answer?.taken == true { await refreshSafety() }
    }

    /// After an import the person looked and this turtle is their own: put back what was held.
    func dnaPutBackHeld() async {
        guard !preview else { return }
        dnaBusy = "held"
        defer { dnaBusy = nil }
        let o = await dnaRun(DNARules.putBackHeldArgs, keys: nil, secret: nil)
        if o.answer != nil {
            dnaSay("Put back. Turtle is still paused: resume it when you are ready.")
        } else if let e = o.message {
            dnaSay("That didn't work: \(e)", error: true)
        }
        await refreshSafety()
    }

    func dnaTakeSnapshot() async {
        guard !preview, dnaBusy == nil, let k = await dnaKeys() else { return }
        dnaBusy = "take"
        defer { dnaBusy = nil }
        let o = await dnaRun(DNARules.snapshotArgs, keys: k, secret: nil)
        if let a = o.answer {
            dnaSay("Snapshot taken" + (DNARules.filesWords(a.files).map { ": \($0)." } ?? "."))
        } else {
            dnaSay("That didn't work: \(o.message ?? "")", error: true)
        }
        await refreshSafety()
    }

    func dnaRestore(_ s: DNA.Snapshot, password: String?, olderOk: Bool) async -> DNAOutcome {
        guard !preview else { return .ok(DNAAnswer()) }
        guard let k = await dnaKeys() else { return keysProblem }
        dnaBusy = s.id
        defer { dnaBusy = nil }
        let o = await dnaRun(DNARules.restoreArgs(s.id, olderOk: olderOk), keys: k,
                             secret: DNARules.openSecret(lock: "password", typed: password), timeout: 600)
        if let a = o.answer {
            dnaHighlight = nil
            dnaSay(DNARules.restored(undo: a.undo))
            await refreshSafety()
        }
        return o
    }

    func dnaPassword(_ action: DNARules.PasswordAction, secret: [String: String]) async -> DNAOutcome {
        guard !preview else { return .ok(DNAAnswer()) }
        guard let k = await dnaKeys() else { return keysProblem }
        dnaBusy = "password"
        defer { dnaBusy = nil }
        let o = await dnaRun(DNARules.passwordArgs(action), keys: k, secret: secret, timeout: 600)
        if o.answer != nil {
            switch action {
            case .set: dnaSay("Snapshots are protected with your password now.")
            case .change: dnaSay("The password is changed.")
            case .remove: dnaSay("The password is removed. Snapshots on this Mac open without it.")
            }
            await refreshSafety()
        }
        return o
    }

    /// Where to save a copy for another Mac (outside the turtle's folder); nil when cancelled.
    func chooseExportURL(forMove: Bool) -> URL? {
        let p = NSSavePanel()
        p.title = forMove ? "Move This Turtle to Another Mac" : "Save a Copy for Another Mac"
        p.message = "Save it outside the turtle's folder, then bring the file to the other Mac (AirDrop or a USB stick)."
        p.nameFieldStringValue = DNARules.exportName(turtleName)
        p.canCreateDirectories = true
        p.directoryURL = FileManager.default.urls(for: .desktopDirectory, in: .userDomainMask).first
        NSApp.activate(ignoringOtherApps: true)
        guard p.runModal() == .OK, let u = p.url else { return nil }
        if DNARules.inside(u.path, folder: config.organismPath) {
            dnaSay("Save it outside the turtle's folder: choose another place.", error: true)
            return nil
        }
        return u
    }

    /// password + sentence: when a password is set (typed every time); nil: a transfer code is made and shown once.
    func dnaExport(to url: URL, forMove: Bool, password: String?, sentence: String) async -> DNAOutcome {
        guard !preview else { return .ok(DNAAnswer()) }
        guard let k = await dnaKeys() else { return keysProblem }
        dnaBusy = "export"
        defer { dnaBusy = nil }
        let o = await dnaRun(DNARules.exportArgs(out: url.path, forMove: forMove), keys: k,
                             secret: DNARules.exportSecret(password: password, sentence: sentence), timeout: 900)
        if let a = o.answer {
            if let c = a.code {
                dnaPendingCode = DNAPendingCode(code: c, fingerprint: a.fingerprint)
            }
            let at = Migration.tilde(a.exported.map { URL(fileURLWithPath: $0) } ?? url)
            var line = "Saved to \(at)."
            if forMove { line += " This turtle's connections to other turtles are off here now." }
            if let f = DNARules.fingerprintLine(a.fingerprint) { line += " " + f }
            if let n = a.note { line += " " + n }
            dnaSay(line)
            await refreshSafety()
        }
        return o
    }

    func dnaUnmove(sentence: String) async -> DNAOutcome {
        guard !preview else { return .ok(DNAAnswer()) }
        dnaBusy = "unmove"
        defer { dnaBusy = nil }
        let o = await dnaRun(DNARules.unmoveArgs, keys: nil, secret: ["sentence": sentence], timeout: 60)
        if o.answer != nil {
            dnaSay("This turtle stays on this Mac. Its connections to other turtles stay off until you turn them on again.")
            await refreshSafety()
        }
        return o
    }

    // MARK: bringing a turtle from another Mac (first run: no turtle folder is needed)

    func chooseTurtleFile() -> URL? {
        let p = NSOpenPanel()
        p.title = "Choose the File From Your Other Mac"
        p.message = "The file ends in .turtledna"
        p.canChooseFiles = true
        p.canChooseDirectories = false
        p.allowsMultipleSelection = false
        NSApp.activate(ignoringOtherApps: true)
        return p.runModal() == .OK ? p.url : nil
    }

    /// A new folder for the turtle (the import makes it); nil when cancelled.
    func chooseNewFolder(_ current: String) -> String? {
        let p = NSSavePanel()
        p.title = "Where Should the Turtle Live?"
        p.prompt = "Choose"
        p.message = "A new folder, or an empty one."
        let u = URL(fileURLWithPath: current)
        p.nameFieldStringValue = u.lastPathComponent
        p.directoryURL = u.deletingLastPathComponent()
        p.canCreateDirectories = true
        NSApp.activate(ignoringOtherApps: true)
        return p.runModal() == .OK ? p.url?.path : nil
    }

    func dnaPeek(_ file: URL) async -> DNAOutcome {
        await dnaRun(DNARules.peekArgs(file.path), keys: nil, secret: nil, timeout: 60)
    }

    func dnaImport(_ file: URL, into: String, lock: String?, typed: String) async -> DNAOutcome {
        await dnaRun(DNARules.importArgs(file.path, into: into), keys: nil,
                     secret: DNARules.openSecret(lock: lock, typed: typed), timeout: 900)
    }

    /// The imported turtle's keys go into this app's Keychain under its id (never over an item macOS did not let the
    /// app read). False: not kept.
    func keepImportedKeys(_ a: DNAAnswer) -> Bool {
        guard let org = a.orgId, !org.isEmpty, let k = a.keys else { return false }
        guard let has = DNAKeyStore.has(org) else { return false }
        let now = has ? DNAKeyStore.get(org) : nil
        if has && now == nil { return false }       // an item macOS did not hand over: never written over
        return DNAKeyStore.put(org, k.with(seq: now?.seq))
    }

    /// This app runs the imported turtle from now on, as it takes over any existing turtle folder (adopt). Models do
    /// not travel: setup then asks for one on this Mac.
    func useImported(_ root: String) async {
        dnaAutoTried = nil
        await adopt(URL(fileURLWithPath: root))
        if step == .background { step = .model }
    }
}

/// The clock in the Turtle window's header: opens Snapshots.
struct SnapshotsButton: View {
    @EnvironmentObject var m: AppModel

    var body: some View {
        Button { toggle() } label: {
            HStack(spacing: 3) {
                Image(systemName: "clock.arrow.circlepath").foregroundColor(.secondary)
                Text(DNAWords.title)
            }
        }
        .buttonStyle(.bordered)
        .help(m.snapshotsShown ? "Back to \(m.turtleName)" : "Snapshots and the password")
        .uiProbe("snapshots") { toggle() }
        .accessibilityLabel(DNAWords.title)
    }

    func toggle() {
        if m.snapshotsShown && !m.safetyShown { m.snapshotsShown = false } else { m.showSnapshots() }
    }
}

/// The window's banner after a move: this turtle's connections are off here; "It did not move..." undoes that.
struct MovedBanner: View {
    @EnvironmentObject var m: AppModel
    @State var undoShown = false

    var body: some View {
        if m.state?.dna?.moved != nil {
            Card(tint: .orange) {
                HStack(alignment: .top, spacing: 8) {
                    Image(systemName: "shippingbox").foregroundColor(.orange)
                    Text(DNAWords.movedBanner).font(.callout).fixedSize(horizontal: false, vertical: true)
                }
                Button(DNAWords.didNotMove) { undoShown = true }.controlSize(.small)
            }
            .sheet(isPresented: $undoShown) {
                UnmoveSheet(shown: $undoShown).environmentObject(m)
            }
        }
    }
}

/// A question asked in Snapshots (one alert host).
enum SnapshotAsk: Identifiable {
    case restore(DNA.Snapshot)
    /// the toolkit's words on why it is older
    case older(DNA.Snapshot, String)
    case move
    case putBackHeld

    var id: String {
        switch self {
        case .restore(let s): return "restore-" + s.id
        case .older(let s, _): return "older-" + s.id
        case .move: return "move"
        case .putBackHeld: return "held"
        }
    }

    var title: String {
        switch self {
        case .restore(let s): return DNARules.restoreTitle(s)
        case .older: return DNAWords.olderTitle
        case .move: return "Move this turtle to another Mac?"
        case .putBackHeld: return "Put back what was held?"
        }
    }

    var message: String {
        switch self {
        case .restore: return DNARules.restoreMessage
        case .older(_, let why): return why
        case .move: return DNAWords.moveQuestion
        case .putBackHeld: return "Hooks, plugins and tool servers run commands on this Mac, and shared folders let "
            + "Turtle's helpers work in them. Put them back only if you saved this turtle yourself."
        }
    }

    var confirm: String {
        switch self {
        case .restore: return "Restore"
        case .older: return "Go Back"
        case .move: return "Continue"
        case .putBackHeld: return "Put Back"
        }
    }
}

/// What a password sheet is for.
enum DNASecretPurpose {
    case set, change, remove
    case export(URL, forMove: Bool)
    case restore(DNA.Snapshot, olderOk: Bool)

    var id: String {
        switch self {
        case .set: return "set"
        case .change: return "change"
        case .remove: return "remove"
        case .export(let u, let mv): return "export-\(mv)-" + u.path
        case .restore(let s, let o): return "restore-\(o)-" + s.id
        }
    }

    /// The severe warning and the typed sentence come first.
    var warns: Bool {
        switch self {
        case .set, .change, .export: return true
        case .remove, .restore: return false
        }
    }

    var needsOld: Bool {
        switch self {
        case .change, .remove: return true
        default: return false
        }
    }

    /// a new password, typed twice
    var needsNew: Bool {
        switch self {
        case .set, .change: return true
        default: return false
        }
    }

    var title: String {
        switch self {
        case .set: return DNAWords.passwordTitle
        case .change: return "Change the password"
        case .remove: return "Remove the password"
        case .export(_, let mv): return mv ? "Move this turtle to another Mac" : "Save a copy for another Mac"
        case .restore: return "This snapshot is protected with your password"
        }
    }

    var action: String {
        switch self {
        case .set: return "Set Password"
        case .change: return "Change Password"
        case .remove: return "Remove Password"
        case .export(_, let mv): return mv ? "Move" : "Save Copy"
        case .restore: return "Restore"
        }
    }
}

/// A sheet shown from Snapshots (one sheet host).
struct DNAPendingCode: Equatable {
    let code: String
    let fingerprint: String?
}

enum SnapshotSheet: Identifiable {
    case secret(DNASecretPurpose)
    case code(String, String?)

    var id: String {
        switch self {
        case .secret(let p): return "secret-" + p.id
        case .code(let c, _): return "code-" + c
        }
    }
}

/// Snapshots in the Turtle window: the list, take one now, restore, the password, another Mac.
struct SnapshotsView: View {
    @EnvironmentObject var m: AppModel
    /// shown inside Settings > Snapshots (no title, Done or password block: Settings has Password right above)
    var embedded = false
    @State var ask: SnapshotAsk?
    @State var sheet: SnapshotSheet?

    var dna: DNA? { m.state?.dna }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            top
            note
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        heldSection
                        list
                        if !embedded { passwordSection }
                        otherMacSection
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(minHeight: min(scrollHeight, 460), maxHeight: 460)
                .onAppear { if let h = m.dnaHighlight { proxy.scrollTo(h, anchor: .center) } }
            }
        }
        .alert(ask?.title ?? "", isPresented: Binding(get: { ask != nil }, set: { if !$0 { ask = nil } }),
               presenting: ask) { a in
            Button(a.confirm) { confirm(a) }
            Button("Cancel", role: .cancel) {}
        } message: { a in
            Text(a.message)
        }
        .sheet(item: $sheet) { s in
            sheetView(s)
        }
        .onReceive(m.$dnaPendingCode) { p in
            if let p = p, sheet == nil { sheet = .code(p.code, p.fingerprint) }
        }
    }

    @ViewBuilder func sheetView(_ s: SnapshotSheet) -> some View {
        switch s {
        case .secret(let p):
            DNASecretSheet(purpose: p, close: { sheet = nil }, older: { snap, why in
                later { ask = .older(snap, why) }
            })
            .environmentObject(m)
        case .code(let c, let fp):
            TransferCodeSheet(code: c, fingerprint: fp) {
                sheet = nil
                m.dnaPendingCode = nil
            }
        }
    }

    /// Roughly what the list needs, so the window is not drawn with an empty scroll area.
    var scrollHeight: CGFloat {
        CGFloat(max(1, dna?.snapshots.count ?? 0)) * 62 + 250
    }

    var top: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                if !embedded { Text(DNAWords.title).font(.headline) }
                Spacer()
                Button(DNAWords.takeNow) { Task { await m.dnaTakeSnapshot() } }
                    .controlSize(.small)
                    .disabled(m.dnaBusy != nil || dna?.orgId == nil)
                if !embedded {
                    Button("Done") {
                        m.snapshotsShown = false
                        m.dnaHighlight = nil
                    }
                    .controlSize(.small)
                }
            }
            Text(DNAWords.about).font(.caption).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder var note: some View {
        if m.dnaBusy == "take" || m.dnaBusy == "export" {
            HStack(spacing: 6) {
                ProgressView().controlSize(.small)
                Text(m.dnaBusy == "take" ? "Taking a snapshot..." : "Saving the copy...")
                    .font(.caption).foregroundColor(.secondary)
            }
        } else if let n = m.dnaNote {
            Text(verbatim: n).font(.caption).foregroundColor(m.dnaNoteIsError ? .red : .secondary)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
        }
    }

    @ViewBuilder var list: some View {
        let snaps = dna?.snapshots ?? []
        if dna == nil {
            Text("Snapshots cannot be read right now.").font(.callout).foregroundColor(.secondary)
        } else if snaps.isEmpty {
            Text(DNAWords.none).font(.callout).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        } else {
            ForEach(snaps) { s in
                SnapshotRow(s: s) { ask = .restore(s) }
                    .id(s.id)
            }
            if let k = dna?.keep {
                Text("Turtle keeps the \(k) newest, plus one a day for a week and one a week for a month.")
                    .font(.caption).foregroundColor(.secondary)
            }
        }
    }

    var passwordSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Password").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
            PasswordControls { sheet = .secret($0) }
        }
    }

    @ViewBuilder var heldSection: some View {
        if let h = dna?.held, !h.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text("Held back after the move").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
                Text(verbatim: "So nothing ran before you looked, Turtle held back: " + DNARules.heldWords(h) + ".")
                    .font(.callout).fixedSize(horizontal: false, vertical: true)
                if let u = dna?.heldUrls, !u.isEmpty {
                    Text(verbatim: "Its model settings would send your tasks to: " + u.joined(separator: ", "))
                        .font(.callout.weight(.semibold)).foregroundColor(.orange)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(dna?.heldNotes ?? [], id: \.self) { n in
                    Text(verbatim: "With them, " + n + ".").font(.callout.weight(.semibold)).foregroundColor(.orange)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Text("Put them back only if this turtle came from your own Mac.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                Button("Put Them Back") { ask = .putBackHeld }
                    .controlSize(.small)
                    .disabled(m.dnaBusy != nil)
            }
        }
    }

    var otherMacSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Another Mac").font(.caption).foregroundColor(.secondary).textCase(.uppercase)
            Text("A copy is always locked: with your password, or with a transfer code Turtle shows you once.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 6) {
                Button(DNAWords.saveCopy) { startExport(forMove: false) }
                Button(DNAWords.move) { ask = .move }
            }
            .controlSize(.small)
        }
        .disabled(m.dnaBusy != nil || dna?.orgId == nil)
    }

    // MARK: actions

    /// After an alert has closed (a sheet or a panel shown while it is closing may not appear).
    func later(_ f: @escaping @MainActor () -> Void) {
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 300_000_000)
            f()
        }
    }

    func confirm(_ a: SnapshotAsk) {
        switch a {
        case .restore(let s): proceedRestore(s, olderOk: false)
        case .older(let s, _): proceedRestore(s, olderOk: true)
        case .move: later { startExport(forMove: true) }
        case .putBackHeld: Task { await m.dnaPutBackHeld() }
        }
    }

    func proceedRestore(_ s: DNA.Snapshot, olderOk: Bool) {
        if s.needsPassword {
            later { sheet = .secret(.restore(s, olderOk: olderOk)) }
        } else {
            Task { await runRestore(s, olderOk: olderOk) }
        }
    }

    func runRestore(_ s: DNA.Snapshot, olderOk: Bool) async {
        let o = await m.dnaRestore(s, password: nil, olderOk: olderOk)
        switch o {
        case .ok: break
        case .older(let why): ask = .older(s, why)
        case .refused(let e), .wrongSecret(let e): m.dnaSay("That didn't work: \(e)", error: true)
        }
    }

    func startExport(forMove: Bool) {
        guard let u = m.chooseExportURL(forMove: forMove) else { return }
        if dna?.password == true {
            sheet = .secret(.export(u, forMove: forMove))
            return
        }
        Task {
            let o = await m.dnaExport(to: u, forMove: forMove, password: nil, sentence: "")
            if o.answer?.code == nil, let e = o.message {      // a code is shown from m.dnaPendingCode
                m.dnaSay("That didn't work: \(e)", error: true)
            }
        }
    }
}

/// One snapshot: when, how it was taken, how many files, a lock when it needs the password, Restore.
struct SnapshotRow: View {
    @EnvironmentObject var m: AppModel
    let s: DNA.Snapshot
    let restore: () -> Void

    var highlighted: Bool { m.dnaHighlight == s.id }

    var body: some View {
        Card(tint: highlighted ? Color.accentColor : Color.clear) {
            HStack(alignment: .center, spacing: 8) {
                details
                Spacer()
                if m.dnaBusy == s.id { ProgressView().controlSize(.small) }
                if !s.damaged {
                    Button("Restore...") { restore() }
                        .controlSize(.small)
                        .disabled(m.dnaBusy != nil)
                }
            }
        }
    }

    var details: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 5) {
                Text(verbatim: DNARules.rowTitle(s)).font(.callout.weight(.medium))
                if s.needsPassword {
                    Image(systemName: "lock.fill").font(.caption).foregroundColor(.secondary)
                        .help("Protected with your password")
                        .accessibilityLabel("Protected with your password")
                }
            }
            Text(verbatim: DNARules.rowDetail(s)).font(.caption).foregroundColor(s.damaged ? .orange : .secondary)
                .fixedSize(horizontal: false, vertical: true)
            if highlighted {
                Text("The newest snapshot from before the safety alert.").font(.caption).foregroundColor(.accentColor)
            }
        }
    }
}

/// The password's state and its buttons (Set / Change / Remove), on Snapshots and in Settings right under the
/// turtle's name (owner 2026-12-25: "Should be right under turtle name"). Both open the same DNASecretSheet: the
/// same warning, typed sentence and rules; nothing new.
struct PasswordControls: View {
    @EnvironmentObject var m: AppModel
    let open: (DNASecretPurpose) -> Void

    var dna: DNA? { m.state?.dna }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if dna?.password == true {
                Label("Snapshots are protected with your password.", systemImage: "lock.fill").font(.callout)
                HStack(spacing: 6) {
                    Button("Change Password...") { open(.change) }
                    Button("Remove Password...") { open(.remove) }
                }
                .controlSize(.small)
            } else {
                Text(DNAWords.passwordTitle).font(.callout)
                Button("Set Password...") { open(.set) }.controlSize(.small)
                    .uiProbe("set-password", enabled: m.dnaBusy == nil && dna?.orgId != nil) { open(.set) }
            }
            Text(DNAWords.passwordNote).font(.caption).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .disabled(m.dnaBusy != nil || dna?.orgId == nil)
    }
}

/// Settings > Password (under Name): PasswordControls with its own sheet host (Settings is an ordinary window), and
/// a way to Snapshots, where the password is used.
struct PasswordSettingsSection: View {
    @EnvironmentObject var m: AppModel
    @State var sheet: SnapshotSheet?

    var body: some View {
        Section("Password") {
            PasswordControls { sheet = .secret($0) }
            Button("Open Snapshots") { m.windows.showPanel(snapshots: true) }
                .buttonStyle(.link).font(.caption)
                .help("The password locks snapshots and copies for another Mac")
        }
        .sheet(item: $sheet) { s in
            if case .secret(let p) = s {
                DNASecretSheet(purpose: p, close: { sheet = nil }).environmentObject(m)
            }
        }
    }
}

/// Set, change or remove the password; type it to save a copy or to restore a protected snapshot. Setting it,
/// changing it and every copy for another Mac first show the toolkit's severe warning and need its sentence typed
/// exactly. There is no skip and nothing is remembered.
struct DNASecretSheet: View {
    @EnvironmentObject var m: AppModel
    let purpose: DNASecretPurpose
    let close: () -> Void
    var older: @MainActor (DNA.Snapshot, String) -> Void = { _, _ in }
    @State var typed = ""
    @State var accepted = false
    @State var old = ""
    @State var pw = ""
    @State var again = ""
    @State var problem: String?
    @State var busy = false

    var dna: DNA? { m.state?.dna }
    var warningStage: Bool { purpose.warns && !accepted }
    var matches: Bool { DNARules.sentenceMatches(typed, dna?.sentence) }

    var ready: Bool {
        if purpose.needsOld && old.isEmpty { return false }
        if purpose.needsNew { return !pw.isEmpty && !again.isEmpty }
        if case .remove = purpose { return true }
        return !pw.isEmpty
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(purpose.title).font(.headline)
            if warningStage { warningPart } else { fieldsPart }
            if let p = problem {
                Text(verbatim: p).font(.callout).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            buttons
        }
        .padding(22)
        .frame(width: 460)
        .interactiveDismissDisabled(true)
    }

    var warningPart: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "exclamationmark.octagon.fill")
                    .font(.system(size: 28))
                    .foregroundColor(.red)
                    .accessibilityHidden(true)
                Text(verbatim: dna?.warning ?? "")
                    .font(.body.weight(.bold))
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 8).fill(Color.red.opacity(0.12)))
            Text("To continue, type this sentence exactly as it is written:").font(.callout)
            Text(verbatim: dna?.sentence ?? "")
                .font(.system(.callout, design: .monospaced))
                .fixedSize(horizontal: false, vertical: true)
            TextField("Type the sentence", text: $typed)
                .textFieldStyle(.roundedBorder)
                .autocorrectionDisabled()
            Text(matches ? "The sentence matches." : "Continue stays off until the sentence matches exactly.")
                .font(.caption)
                .foregroundColor(matches ? .green : .secondary)
        }
    }

    var fieldsPart: some View {
        VStack(alignment: .leading, spacing: 8) {
            if purpose.needsOld {
                SecureField("Current password", text: $old).textFieldStyle(.roundedBorder)
            }
            if purpose.needsNew {
                SecureField("New password", text: $pw).textFieldStyle(.roundedBorder)
                SecureField("New password again", text: $again).textFieldStyle(.roundedBorder)
                Text(DNAWords.passwordNote).font(.caption).foregroundColor(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            } else if !purpose.needsOld {
                SecureField("Password", text: $pw).textFieldStyle(.roundedBorder)
            }
        }
    }

    var buttons: some View {
        HStack {
            if busy { ProgressView().controlSize(.small) }
            Spacer()
            Button("Cancel") { close() }
                .keyboardShortcut(.cancelAction)
                .disabled(busy)
            if warningStage {
                Button("Continue") {
                    accepted = true
                    problem = nil
                }
                .keyboardShortcut(.defaultAction)
                .disabled(!matches)
            } else {
                Button(purpose.action) { Task { await submit() } }
                    .keyboardShortcut(.defaultAction)
                    .disabled(busy || !ready)
            }
        }
    }

    func submit() async {
        busy = true
        problem = nil
        let o: DNAOutcome
        switch purpose {
        case .set:
            o = await m.dnaPassword(.set, secret: DNARules.setSecret(password: pw, confirm: again, sentence: typed))
        case .change:
            o = await m.dnaPassword(.change, secret: DNARules.changeSecret(old: old, password: pw, confirm: again,
                                                                           sentence: typed))
        case .remove:
            o = await m.dnaPassword(.remove, secret: DNARules.removeSecret(old: old))
        case .export(let u, let mv):
            o = await m.dnaExport(to: u, forMove: mv, password: pw, sentence: typed)
        case .restore(let s, let ok):
            o = await m.dnaRestore(s, password: pw, olderOk: ok)
        }
        busy = false
        switch o {
        case .ok:
            old = ""; pw = ""; again = ""
            close()
        case .wrongSecret(let e):
            problem = e
            if purpose.needsOld { old = "" } else { pw = "" }
        case .refused(let e):
            problem = e
        case .older(let e):
            if case .restore(let s, _) = purpose {
                pw = ""
                close()
                older(s, e)
            } else {
                problem = e
            }
        }
    }
}

/// The transfer code of a copy saved without a password: shown once, large, grouped, with Copy.
struct TransferCodeSheet: View {
    let code: String
    let fingerprint: String?
    let done: () -> Void
    @State var copied = false

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(DNAWords.codeTitle).font(.headline)
            Text(verbatim: DNARules.codeGroups(code))
                .font(.system(size: 22, weight: .semibold, design: .monospaced))
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.vertical, 6)
                .accessibilityLabel("Transfer code " + DNARules.codeGroups(code))
            HStack {
                Button(copied ? "Copied" : "Copy") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(code, forType: .string)
                    copied = true
                }
                Spacer()
            }
            Text(DNAWords.codeNote).font(.callout.weight(.semibold)).fixedSize(horizontal: false, vertical: true)
            if let f = DNARules.fingerprintLine(fingerprint) {
                Text(verbatim: f).font(.caption).foregroundColor(.secondary).textSelection(.enabled)
            }
            HStack {
                Spacer()
                Button("Done") { done() }.keyboardShortcut(.defaultAction)
            }
        }
        .padding(22)
        .frame(width: 460)
        .interactiveDismissDisabled(true)
    }
}

/// "It did not move...": type the toolkit's sentence exactly; the turtle's connections stay off until turned on.
struct UnmoveSheet: View {
    @EnvironmentObject var m: AppModel
    @Binding var shown: Bool
    @State var typed = ""
    @State var problem: String?
    @State var busy = false

    var sentence: String? { m.state?.dna?.undoSentence }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Did this turtle stay on this Mac?").font(.headline)
            Text("If you did not move it after all, type this sentence exactly as it is written:").font(.callout)
                .fixedSize(horizontal: false, vertical: true)
            Text(verbatim: sentence ?? "").font(.system(.callout, design: .monospaced))
                .fixedSize(horizontal: false, vertical: true)
            TextField("Type the sentence", text: $typed)
                .textFieldStyle(.roundedBorder)
                .autocorrectionDisabled()
            if let p = problem {
                Text(verbatim: p).font(.callout).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                if busy { ProgressView().controlSize(.small) }
                Spacer()
                Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction).disabled(busy)
                Button("It Did Not Move") { Task { await submit() } }
                    .keyboardShortcut(.defaultAction)
                    .disabled(busy || !DNARules.sentenceMatches(typed, sentence))
            }
        }
        .padding(22)
        .frame(width: 440)
    }

    func submit() async {
        busy = true
        problem = nil
        let o = await m.dnaUnmove(sentence: typed)
        busy = false
        if o.answer != nil { shown = false } else { problem = o.message }
    }
}

/// "Bring a turtle from another Mac": choose the file, check its fingerprint against the other Mac, type the
/// transfer code or the password, choose a new folder, bring it; then this app runs that turtle (setup continues).
struct ImportTurtleSheet: View {
    @EnvironmentObject var m: AppModel
    @Binding var shown: Bool
    /// CI screenshots: a file already looked at
    var sample: DNAAnswer? = nil
    @State var file: URL?
    @State var peek: DNAAnswer?
    @State var secret = ""
    @State var folder = ""
    @State var problem: String?
    @State var busy = false
    @State var done: DNAAnswer?
    @State var keysKept = false

    var looked: DNAAnswer? { peek ?? sample }
    var target: String {
        folder.isEmpty ? DNARules.importFolder(home: NSHomeDirectory(), name: looked?.name,
                                               exists: { FileManager.default.fileExists(atPath: $0) }) : folder
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Bring a turtle from another Mac").font(.headline)
            content
            if let p = problem {
                Text(verbatim: p).font(.callout).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            buttons
        }
        .padding(22)
        .frame(width: 480)
        .interactiveDismissDisabled(busy)
    }

    @ViewBuilder var content: some View {
        if let d = done {
            doneView(d)
        } else if let p = looked {
            if p.signatureOk != true {
                refusal(DNAWords.signatureBad)
            } else if p.kind != "export" {
                refusal(DNAWords.notAnExport)
            } else {
                confirmView(p)
            }
        } else {
            Text("On your other Mac, open Snapshots in the Turtle window and choose Save a copy for another Mac or "
                 + "Move this turtle to another Mac. Bring the file here (AirDrop or a USB stick), then choose it.")
                .font(.callout).fixedSize(horizontal: false, vertical: true)
            if busy { ProgressView().controlSize(.small) }
        }
    }

    func refusal(_ text: String) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "xmark.octagon.fill").foregroundColor(.red)
            Text(text).font(.callout).fixedSize(horizontal: false, vertical: true)
        }
    }

    func confirmView(_ p: DNAAnswer) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if let w = p.warning {
                HStack(alignment: .top, spacing: 8) {
                    Image(systemName: "exclamationmark.triangle.fill").foregroundColor(.orange)
                    Text(verbatim: w).font(.callout.weight(.semibold)).fixedSize(horizontal: false, vertical: true)
                }
            }
            Card {
                Text(verbatim: p.name ?? Presenter.defaultName).font(.title3.weight(.semibold))
                Text(verbatim: savedLine(p)).font(.caption).foregroundColor(.secondary)
                if let f = DNARules.fingerprintLine(p.fingerprint) {
                    Text(verbatim: f).font(.system(.callout, design: .monospaced))
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            if p.lock == "code" {
                Text("Type the transfer code you wrote down on the other Mac.").font(.callout)
                TextField("Transfer code", text: $secret)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(.body, design: .monospaced))
                    .autocorrectionDisabled()
            } else {
                Text("Type the password that protects this turtle's snapshots.").font(.callout)
                SecureField("Password", text: $secret).textFieldStyle(.roundedBorder)
            }
            HStack(spacing: 6) {
                Text("It will live in").font(.callout)
                Text(verbatim: Migration.tilde(URL(fileURLWithPath: target)))
                    .font(.callout).lineLimit(1).truncationMode(.middle)
                Spacer()
                Button("Change...") {
                    if let f = m.chooseNewFolder(target) { folder = f }
                }
                .controlSize(.small)
                .disabled(busy)
            }
        }
    }

    func savedLine(_ p: DNAAnswer) -> String {
        let w = DNARules.when(p.createdAt)
        return [w.isEmpty ? nil : "Saved " + w, DNARules.filesWords(p.files)].compactMap { $0 }.joined(separator: " · ")
    }

    func doneView(_ d: DNAAnswer) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(verbatim: "\(d.name ?? Presenter.defaultName) is on this Mac.").font(.callout.weight(.semibold))
            if let n = d.next { Text(verbatim: n).font(.callout).fixedSize(horizontal: false, vertical: true) }
            if !keysKept {
                Text(DNAWords.keysUnreachable + ". " + DNAWords.keysHelp)
                    .font(.callout).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
                Button("Try Again") { keysKept = m.keepImportedKeys(d) }.controlSize(.small)
            }
        }
    }

    var buttons: some View {
        HStack {
            if busy && looked != nil { ProgressView().controlSize(.small) }
            Spacer()
            if let d = done {
                Button("Continue") {
                    shown = false
                    let root = d.root
                    Task { @MainActor in
                        try? await Task.sleep(nanoseconds: 300_000_000)
                        if let r = root { await m.useImported(r) }
                    }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(!keysKept || d.root == nil)
            } else {
                Button("Cancel") { shown = false }.keyboardShortcut(.cancelAction).disabled(busy)
                if looked == nil || looked?.signatureOk != true || looked?.kind != "export" {
                    Button(looked == nil ? "Choose File..." : "Choose Another File...") { choose() }
                        .keyboardShortcut(.defaultAction)
                        .disabled(busy)
                } else {
                    Button("Bring It Here") { Task { await bring() } }
                        .keyboardShortcut(.defaultAction)
                        .disabled(busy || secret.isEmpty)
                }
            }
        }
    }

    func choose() {
        guard let u = m.chooseTurtleFile() else { return }
        file = u
        peek = nil
        folder = ""
        secret = ""
        problem = nil
        busy = true
        Task {
            let o = await m.dnaPeek(u)
            busy = false
            if let a = o.answer { peek = a } else { problem = o.message }
        }
    }

    func bring() async {
        guard let f = file, let p = looked else { return }
        busy = true
        problem = nil
        let into = target
        let o = await m.dnaImport(f, into: into, lock: p.lock, typed: secret)
        busy = false
        switch o {
        case .ok(let a):
            secret = ""
            done = a
            keysKept = m.keepImportedKeys(a)
        case .wrongSecret(let e):
            problem = e
            secret = ""
        case .refused(let e), .older(let e):
            problem = e
        }
    }
}
