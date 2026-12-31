import AppKit
import Foundation
import TurtleCore
import UniformTypeIdentifiers

/// One row of setup's last step: what is being done, and how far (a real percentage only when one is measured).
struct SetupItem: Identifiable, Equatable {
    enum State: Equatable { case waiting, doing, done, failed }
    let id: String
    var text: String
    var state: State = .waiting
    var progress: Double? = nil
    var detail: String? = nil
}

enum SetupStep: Equatable {
    case welcome
    case existing([URL])            // an earlier install runs these organisms
    case model                      // recommended model / use one I have
    case ownServer(String, String)  // migrated organism uses its own model server (name, url)
    case working(String)            // something is being set up (text)
    case background                 // notifications + background
    case done
    case failed(String)
    case moveFirst                  // opened from the disk image or a temporary copy: move to Applications first
}

/// The panel's three views: today's panel, the loops, the files Turtle made or changed.
enum PanelTab: String, CaseIterable, Identifiable {
    case now = "Now", loops = "Loops", artifacts = "Artifacts"
    var id: String { rawValue }
}

/// The New Loop / Edit Loop form (shown in the Loops view; editing nil = a new loop).
struct LoopDraft: Equatable {
    var editing: String?
    var name = ""
    var task = ""
    var choice: LoopSchedule.Choice? = .hourly      // nil = keep the loop's own schedule (one the menu does not offer)
    var keep: LoopSchedule?                         // that schedule
    var keepWords: String?                          // the toolkit's own words for it (as the Loops row says it)
    var fromTaskBox: String?                        // opened by Repeat with the task box's text: Cancel puts it back
    var time = Calendar.current.date(bySettingHour: 9, minute: 0, second: 0, of: Date()) ?? Date()
    var notify = true

    var schedule: LoopSchedule? {
        guard let c = choice else { return keep }
        let hm = Calendar.current.dateComponents([.hour, .minute], from: time)
        return c.schedule(time: Presenter.clock(hour: hm.hour ?? 9, minute: hm.minute ?? 0))
    }

    init() {}

    init(_ l: TurtleLoop) {
        editing = l.id
        name = l.name ?? ""
        task = l.task ?? ""
        notify = l.notify != false
        let s = LoopSchedule(l)
        choice = s?.choice
        keep = s?.choice == nil ? s : nil
        if keep != nil { keepWords = l.scheduleWords }
        if s == nil { choice = .hourly }
        if let t = s?.time, let hm = Presenter.parseClock(t),
           let d = Calendar.current.date(bySettingHour: hm.hour, minute: hm.minute, second: 0, of: Date()) {
            time = d
        }
    }
}

@MainActor
final class AppModel: ObservableObject {
    static let shared = AppModel()

    // what the views show
    @Published var state: AppState?
    @Published var error: String?
    @Published var busy: String?
    @Published var modelDetails: String?    // Show Details for "the model isn't answering" (organism model why)
    @Published var flash: String?           // a short confirmation under the task box
    @Published var pendingTask: String?     // sent, not yet picked up (until the next state shows it)
    @Published var config = AppConfig()
    @Published var step: SetupStep = .welcome
    @Published var download: DownloadProgress?
    /// setup's last step, one row per thing it does (owner 2026-12-14: never a bare spinner)
    @Published var setupItems: [SetupItem] = []
    @Published var recommendation: Recommendation?
    @Published var models: [ModelRow] = []
    /// Settings > Model (0.1.7 M2): `organism model finder --json` (badges, fit, the advisor, a suggestion only when
    /// it helps)
    @Published var finder: ModelFinder?
    @Published var finderNote: String?
    /// "Choose a Model..." outside Settings: Settings opens and shows the model picker at once (SettingsView reads
    /// this and clears it)
    @Published var showPicker = false
    /// the picker is asking Hugging Face for the trusted accounts' models (`organism model hub --refresh`)
    @Published var hubLooking = false
    private var hubLookedAt: Date?
    @Published var foundModels: [FoundModel] = []
    @Published var roster: Roster?
    @Published var imageModels: [ImageModels.Row] = []
    @Published var imageModelsNote: String? = "Looking for picture models..."
    /// Why this Mac cannot make pictures at all (e.g. the macOS version), from `organism image models --json`.
    @Published var imageModelsCannotRun: String?
    @Published var live: LiveState?
    private var liveTimer: Timer?
    private var liveBusy = false
    private var foundGeneration = 0
    /// set when the folder could not be taken over after the app moved; shown until a later launch succeeds
    @Published var adoptProblem: String?
    @Published var lookingForModels = false
    @Published var serviceNote: String = ""
    @Published var needsApproval = false
    @Published var taskText = "" { didSet { if taskText.isEmpty { sendFailed = false } } }
    /// Turtle's state could not be read (or the folder could not be taken over after a move): the look is Problem
    @Published var stateError: String?
    /// a stopped model download, shown under the models until the next download
    @Published var modelsNote: String?
    @Published var focusTask = false
    var downloadGeneration = 0
    /// the download running now can be stopped (Cancel); nil = none running
    @Published var downloadCancel: CancelToken?
    /// the last send failed: the task is still in the box (the card says so instead of the turtle's state)
    @Published var sendFailed = false
    private var downloadClock = DownloadClock()
    /// what is downloading: "model" or "image" (the progress shows in that section)
    @Published var downloadFor: String?
    @Published var downloadItem: String?
    @Published var picturesNote: String?    // e.g. a stopped picture-model download, shown in Pictures
    /// the name saved last from this app (shown until a state read carries it, e.g. during setup)
    @Published var savedName: String?
    /// the name being typed (setup's last step, Settings)
    @Published var nameDraft = ""
    // P2.6: loops, files, folders, what Turtle can do (DESIGN_P2_6 frozen contract)
    @Published var tab: PanelTab = .now { didSet { if tab != oldValue { Task { await self.tabOpened() } } } }
    @Published var loops: [TurtleLoop]?
    @Published var loopsNote: String?       // why the loops could not be read or a change did not work
    @Published var loopDraft: LoopDraft?    // the New Loop / Edit form, when open
    /// The Artifacts tab (0.2 M1; was Files): finished outputs, newest first
    @Published var artifacts: [Artifact]?
    /// why the list couldn't be read, or why Add / Remove didn't work (the toolkit's own sentence)
    @Published var artifactsNote: String?
    /// paging: how many are asked for, and whether the list has more (20 at a time, more on scroll)
    @Published var artifactsWanted = 20
    @Published var artifactsMore = false
    /// a file being added from "Add a file..."
    @Published var artifactAdding = false
    /// All / Mine / Shared with me (--which); a change reads the list again from its first page
    @Published var artifactFilter: ArtifactFilter = .all {
        didSet {
            guard artifactFilter != oldValue, !preview else { return }
            artifactsWanted = AppModel.artifactsPage
            artifacts = nil
            Task {
                await self.loadArtifacts()
                if self.artifactFilter == .shared {
                    await self.loadReceived()      // 0.2 M2: refusals, paused
                    await self.loadShares()        // 0.2 M3: items waiting for Accept or on the way
                }
            }
        }
    }
    /// 0.2 M2: what other turtles shared (`received list`): refusals and paused connections. Read only when Shared
    /// with me, the refused list or a received item's details are shown, never on a poll.
    @Published var received: ReceivedList?
    /// the "N items were refused" list is open
    @Published var refusedOpen = false {
        didSet { if refusedOpen && !oldValue && !preview { Task { await self.loadReceived() } } }
    }
    /// what an action on a received item did ("Saved to ~/Desktop/Menu.pdf"), shown under the Artifacts header
    @Published var artifactsFlash: String?
    /// a mesh action chosen in the menu-bar window, done by the Turtle window (sheets need an ordinary window)
    @Published var meshAction: String?
    /// Bumped after every mesh sync and whenever the window comes on screen: the window's mesh button reads the
    /// mesh again (new messages and their count, 0.2.3; review: its own MeshModel otherwise read only once)
    @Published var meshSyncedAt = 0
    /// 0.2 M3: `mesh share list` (what you shared, what others share with you). Read after each mesh sync while
    /// something travels or Shared with me / a Share sheet is shown; otherwise at most once a minute (notices).
    @Published var shares: ShareList?
    /// a Share sheet is open (the list is then read after every sync)
    var shareSheetOpen = false
    /// something was just sent: sync often until a list read says nothing travels
    var shareActiveHint = false
    private var meshSyncing = false
    private var sharesLoading = false
    private var sharesReadAt: Date?
    static let artifactsPage = 20
    @Published var folders: FolderList?
    @Published var foldersNote: String?
    @Published var capabilities: [CapabilityList.Capability]?
    @Published var capabilitiesNote: String?
    /// 0.1.2: apps Turtle built that may use its text model, pictures and browser (`organism app list --json`)
    @Published var apps: [AppRow]?
    @Published var appsNote: String?
    /// apps with a change on its way (their switches and buttons wait for it)
    @Published var appsBusy: Set<String> = []
    @Published var checkingFolders = false
    /// "Allow <folder>" is working for this folder (its buttons are disabled until it is done)
    @Published var allowingFolder: String?
    /// loops with a change on its way (their switch, Run Now and Delete wait for it)
    @Published var loopsBusy: Set<String> = []
    /// the panel windows (the menu-bar window and the "Turtle" window), watched for being on screen: the visible tab
    /// is read on the poll only while one is (CHECK_p26_swift M9; onAppear/onDisappear of MenuBarExtra content are not
    /// reliable on every macOS 13/14 build)
    private var panelWindows: [WeakWindow] = []
    private var panelWasShowing = false
    private var folderWatch = false
    private var tabBusy = false
    private var tabAgain = false            // a read was asked for while one ran: read once more after it
    private var tabReadAt = Date.distantPast
    /// Loops and Files are read on the poll at most this often (a tab being opened reads at once)
    static let tabPollSeconds: TimeInterval = 30
    /// why the name typed was not saved (shown under the name field)
    @Published var nameError: String?
    // engine fit 2: Unsloth Studio's server when one answers here (for "Use My Unsloth Server"); Start Fresh
    @Published var unslothServers: [UnslothServer] = []
    /// Unsloth (Studio or Desktop) is installed on this Mac, running or not (F5)
    @Published var unslothInstalled = false
    private var unslothCheckedFor: String?
    /// what Start Fresh would move (`turtle start-fresh --dry-run`), for its confirm sheet
    @Published var freshPlan: FreshPlan?
    @Published var freshNote: String?
    @Published var freshBusy = false
    /// shown on the first setup screen after Start Fresh (where the old things are now)
    @Published var freshDone: String?
    private var freshGeneration = 0
    /// render-states only: draw the found-models list expanded
    var previewFoundExpanded = false
    /// screenshots: the delete confirm sheet's plan
    var previewDeletePlan: DeletePlan?

    let places: Places
    let toolkit: Toolkit

    /// Quitting stops turtle-net, the internet helper (0.1.6.1, F7): `organism mesh project net stop` is started
    /// and left to finish after the app has quit. Turtle starts the helper again the next time it is needed.
    func stopNetworkHelper() {
        let p = Process()
        p.executableURL = toolkit.organismCommand
        p.arguments = ["mesh", "project", "net", "stop"]
        p.environment = toolkit.environment()
        p.currentDirectoryURL = URL(fileURLWithPath: NSHomeDirectory())
        p.standardInput = FileHandle.nullDevice
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        try? p.run()
    }
    let service = BackgroundService()
    /// 0.1.8-test.1: frontier models (opt-in): Settings > Frontier models and the ask window (Frontier.swift)
    let router = RouterModel()
    /// asks waiting for the person's yes (the main window's line); from `router status`
    @Published var routerWaiting = 0
    @Published var ownBrowser: OwnBrowserState?          // 0.2 B: the person's Chrome (indicator, asks, activity)
    @Published var ownBrowserNote: String?
    @Published var one: OneState?                    // Turtle x One: the connection to One for Mac (OneViews.swift)
    @Published var oneNote: String?
    @Published var onePairing: OneCode?              // the code shown while the person types it in One
    var onePairTask: Task<Void, Never>?
    var oneKeyRefused = false                        // the Keychain did not give One's key: no retry every tick
    // 0.2 M4: Turtle's safety checks (SafetyViews.swift; the rules are TurtleCore Safety.swift)
    /// the Turtle window shows the Safety place instead of Now / Loops / Artifacts
    @Published var safetyShown = false
    /// what the last safety action did, or why it did not work (shown at the top of the Safety place)
    @Published var safetyNote: String?
    @Published var safetyNoteIsError = false
    /// the alert (or "check") a command is running for
    @Published var safetyBusy: String?
    /// alerts the person acted on (pause / stop): their card then shows what was done and Dismiss
    @Published var safetyActed: [String: String] = [:]
    /// a helper paused from an alert, for "Let <helper> work again"
    @Published var safetyPaused: String?
    /// the stopped-checks notice is decided from one read to the next, in memory only
    var safetyLateWatch = SafetyLateWatch()
    // 0.2 M5: snapshots, password, move to another Mac (SnapshotViews.swift; the rules are TurtleCore DNA.swift)
    /// the Turtle window shows Snapshots instead of Now / Loops / Artifacts (Safety, when shown, comes first)
    @Published var snapshotsShown = false
    /// 0.2.2: the Settings section to scroll to when Settings opens (settings-snapshots | settings-safety)
    @Published var settingsFocus: String?
    /// what the last snapshot action did, or why it did not work (shown at the top of Snapshots)
    @Published var dnaNote: String?
    // 0.2.4-test.6 (owner bug test.5): What happened in a task, Copy details, Save logs for support (StoryViews.swift)
    /// the task shown in What happened (a sheet in the Turtle window)
    @Published var story: TaskStory?
    /// what Copy details / Save logs did (shown in the sheet)
    @Published var storyNote: String?
    @Published var storyBusy = false
    @Published var dnaNoteIsError = false
    /// what a snapshot command is running for ("take", a snapshot id, "export", ...)
    @Published var dnaBusy: String?
    /// the snapshot to point at (a safety alert's "Restore a snapshot from before this")
    @Published var dnaHighlight: String?
    /// a transfer code not yet shown (kept here, not in the view: leaving Snapshots mid-export must not lose it)
    @Published var dnaPendingCode: DNAPendingCode?
    /// when `dna auto` was last tried (at launch, then hourly: DNARules.autoDue)
    var dnaAutoTried: Date?
    let appStarted = Date()
    lazy var windows = Windows(model: self)
    private var timer: Timer?
    private var polling = false
    private var meshTick = 0
    /// 0.1.7 M4: the ability card is on (nil = not read yet); while on, this Mac's model and tools are re-read before
    /// each mesh sync so the card other turtles get is current
    var abilityOn: Bool?
    var console: Process?      // (Updater stops it before an update)
    let preview: Bool

    var mood: Mood { Presenter.mood(stateError == nil ? state : nil, error: stateError) }   // review M1

    /// What the person calls their turtle ("Turtle" until they name it; owner 2026-12). The app's own name stays.
    var turtleName: String {
        Presenter.cleanName(state?.turtleName) ?? Presenter.cleanName(savedName) ?? Presenter.defaultName
    }

    init(preview: Bool = false, state: AppState? = nil) {
        self.preview = preview
        self.places = Places(appName: Brand.name)
        let env = ProcessInfo.processInfo.environment
        let kit = env["COHERENT_TURTLE_KIT"].map { URL(fileURLWithPath: $0) }
            ?? Bundle.main.resourceURL!.appendingPathComponent("toolkit")
        self.toolkit = Toolkit(kit: kit)
        self.state = state
        router.preview = preview
        if !preview {
            config = AppConfig.load(from: places.config)
            if let p = config.organismPath { toolkit.organism = URL(fileURLWithPath: p) }
        }
    }

    // MARK: start

    /// Opened from the disk image, or from a copy macOS runs from a temporary place (an app not yet moved out of
    /// Downloads). Setting up from there would point the Turtle folder and the background agents at a path that
    /// disappears, so the app asks to be moved to Applications first.
    static func runsFromTemporaryPlace(_ bundlePath: String = Bundle.main.bundlePath) -> Bool {
        let ro = (try? URL(fileURLWithPath: bundlePath).resourceValues(forKeys: [.volumeIsReadOnlyKey]))?.volumeIsReadOnly ?? false
        return AppLocation.isTemporary(bundlePath, readOnlyVolume: ro)
    }

    func start() {
        Notifier.shared.model = self
        Notifier.shared.setUp()
        if AppModel.runsFromTemporaryPlace() {
            step = .moveFirst
            windows.showSetup()
            return
        }
        if config.firstRunDone, let p = config.organismPath,
           FileManager.default.fileExists(atPath: p + "/.organism/organism.json") {
            serviceNote = AppModel.backgroundNote(config.serviceMode)   // never the stored trace (older versions kept it there)
            Task {
                // the app was moved since it took this folder over: run it from here (prints nothing otherwise),
                // and set the background run up again, since it starts the toolkit by its old path
                let ad = await self.toolkit.run(["turtle", "adopt", "--if-moved"], timeout: 300)
                if !ad.ok {
                    self.adoptProblem = "Turtle couldn't update its folder after the app was moved. Quit and open it again."
                } else if !ad.out.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, self.config.startAtLogin {
                    self.config.serviceDetail = await self.service.disable(toolkit: self.toolkit, mode: self.config.serviceMode)
                    self.config.serviceMode = nil
                    self.apply(await self.service.enable(toolkit: self.toolkit, places: self.places))
                    _ = await self.service.kick(mode: self.config.serviceMode, toolkit: self.toolkit)
                }
                await self.afterUpdate()
                self.startPolling()
                await self.refreshBackgroundIfNeeded()
            }
        } else {
            config.firstRunDone = false
            Task {
                _ = await self.toolkit.run(["turtle", "app-update", "release", "--json"], timeout: 60)
                self.config.lastAppBuild = Updater.build
                await self.beginSetup()
            }
        }
    }

    /// The first open of this version: lift the hold the previous version set before Sparkle replaced the app
    /// (Updater.holdForUpdate), or, after a copy installed by hand (0.1.0 had no updater) or on quit, restart what may
    /// still run from the older copy; then start the loop again, and the model engine when it was running before.
    /// Same version and no hold (an ordinary launch): nothing happens.
    func afterUpdate() async {
        let build = Updater.build
        let rel = UpdateHold.parse(await toolkit.run(["turtle", "app-update", "release", "--json"], timeout: 60).out)
        var engine = rel.engineWasRunning
        let changed = config.lastAppBuild != build
        if changed && !rel.released {
            let h = UpdateHold.parse(await toolkit.run(["turtle", "app-update", "hold", "--max-sec", "120", "--json"],
                                                      timeout: 90).out)
            engine = engine || h.engineWasRunning
            _ = await toolkit.run(["turtle", "app-update", "release", "--json"], timeout: 60)
        }
        config.lastAppBuild = build
        saveConfig()
        guard changed || rel.released else { return }
        if config.startAtLogin {
            let k = await service.kick(mode: config.serviceMode, toolkit: toolkit)
            NSLog("%@", "Coherent Turtle update: start the loop (\(config.serviceMode ?? "none")): exit \(k.code) \(k.message)")
            // launchd may refuse a login item whose app changed its signature (every ad-hoc build does): the app's
            // own fallback, the toolkit's launch agent, then starts the loop
            let up = await ensureLoopRuns(seconds: 30)
            NSLog("%@", "Coherent Turtle update: loop running \(up), mode \(config.serviceMode ?? "none")")
        }
        if engine {          // started in the background: the panel shows it loading as usual
            Task { _ = await self.toolkit.run(["model", "start"], timeout: 1800) }
        }
    }

    /// The live view reads the running task every 2 s while its window is open.
    func startLive() {
        liveTimer?.invalidate()
        liveTimer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in
            Task { @MainActor in await self?.refreshLive() }
        }
        Task { await refreshLive() }
    }

    func stopLive() {
        liveTimer?.invalidate()
        liveTimer = nil
    }

    func refreshLive() async {
        guard !preview, !liveBusy else { return }
        liveBusy = true
        defer { liveBusy = false }
        live = await toolkit.live()
    }

    /// The one sentence Settings shows about the background run.
    static func backgroundNote(_ mode: String?) -> String {
        switch mode {
        case "login-item", "launch-agent": return "Turtle runs in the background and starts when you log in."
        default: return ""
        }
    }

    /// Settings' "In use": the turtle's own model, or the other app an earlier install uses (Unsloth ...).
    var modelInUse: String {
        if state?.model?.model != nil { return Presenter.modelLine(state?.model, names: modelNames) }
        if let o = toolkit.organism, let own = Migration.ownServer(organism: o) {
            return Migration.appName(own.name) == "your model server" ? "Your own model server"
                : "\(Migration.appName(own.name)) (another app)"
        }
        return "No model chosen yet"
    }

    /// The feed: what you asked (newest first, at most 5), with the one just sent shown at once, before the next read.
    var feed: [AppState.Request] {
        var rows = Array((state?.requests ?? []).prefix(5))
        if let t = pendingTask, !rows.contains(where: { $0.asked == t }) {
            rows.insert(AppState.Request(id: "pending", asked: t, at: nil, state: "waiting"), at: 0)
        }
        return Array(rows.prefix(5))
    }

    /// Display names of the models this Mac knows (Settings shows "Qwen3.5 9B", not its id).
    var modelNames: [String: String] {
        var d: [String: String] = [:]
        for r in models { if let n = r.name, !n.isEmpty { d[r.id] = n } }
        if let r = recommendation, let n = r.model.name { d[r.model.id] = n }
        return d
    }

    func startPolling() {
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in
            Task { @MainActor in await self?.poll() }
        }
        Task { await poll() }
    }

    func poll() async {
        guard !polling, !preview, toolkit.organism != nil else { return }
        polling = true
        defer { polling = false }
        let (s, err) = await toolkit.appState()
        if let s = s {
            state = s
            if let t = pendingTask, s.now != nil || (s.requests ?? []).contains(where: { $0.asked == t }) { pendingTask = nil }
        }
        stateError = err ?? adoptProblem
        error = stateError
        // turtle mesh (opt-in): read new notes and answer pings about once a minute; a no-op while it is off
        meshTick += 1
        // 0.2 M3: every 2nd tick while an item is being sent or is arriving (never two syncs at once), and the
        // share list after the sync while that lasts or while Shared with me / a Share sheet is shown
        let shareActive = shares?.active == true || shareActiveHint
        if SharePoll.syncDue(tick: meshTick, active: shareActive, syncing: meshSyncing) {
            meshSyncing = true
            let full = meshTick % SharePoll.quietEvery == 1
            Task {
                if full {
                    if abilityOn == nil {
                        let (c, _) = await PlanCall.run(toolkit, AbilityCommands.show, as: AbilityCard.self, timeout: 60)
                        abilityOn = c?.on ?? false
                    }
                    if abilityOn == true {
                        _ = await PlanCall.run(toolkit, AbilityCommands.refresh, as: AbilityCard.self, timeout: 60)
                    }
                }
                // 0.2 M3: a sync that completes a shared item checks the whole file (up to ~60 s after a 40 s pull)
                _ = await Mesh.call(toolkit, ["sync"], as: MeshOK.self, timeout: 150)
                self.meshSyncing = false
                self.meshSyncedAt &+= 1
                if SharePoll.listAfterSync(active: shareActive, watching: self.sharesWatched)
                    || SharePoll.listDue(last: self.sharesReadAt) {
                    await self.loadShares()
                }
            }
        } else if !meshSyncing && SharePoll.listDue(last: sharesReadAt) {
            Task { await self.loadShares() }
        }
        // internet projects (0.1.6): fetch from the other members too (a no-op refusal while projects are off)
        if meshTick % 12 == 7 { Task { _ = await ProjectsModel.call(toolkit, ["sync"], timeout: 120) } }
        // frontier models (0.1.8-test.1, opt-in): asks waiting for a yes. Every tick (5 s) while something waits;
        // about once a minute otherwise
        if routerActive || meshTick % 12 == 3 { Task { await self.readRouter() } }
        // own browser (0.2 B, opt-in): every tick while it is on, so the indicator, Stop and asks stay current
        let ownBrowserOn = capabilities?.first(where: { $0.id == "own_browser" })?.on == true
        if ownBrowserOn || ownBrowser != nil || one?.paired == true || meshTick % 12 == 5 {
            Task { await self.readOwnBrowser() }
        }
        // Turtle x One: every tick while connected (hands the key to a restarted Turtle), about once a minute otherwise
        if one?.paired == true || meshTick % 12 == 9 { Task { await self.readOne() } }
        // an engine problem: look once per problem for Unsloth Studio's server (offered as a fix)
        if let i = Presenter.engineIssue(s) {
            if i.line != unslothCheckedFor {
                unslothCheckedFor = i.line
                Task { await self.loadUnsloth() }
            }
        } else if s != nil {
            unslothCheckedFor = nil
        }
        if config.artifactsSeen == nil, let t = s?.artifactsTotal {
            config.artifactsSeen = Presenter.seedArtifactsSeen(seen: config.artifactsSeen, total: t)     // review m9
        } else if panelShowing, tab == .artifacts, let t = s?.artifactsTotal, config.artifactsSeen != t {
            config.artifactsSeen = t          // added while the person is looking at the tab: not "new" later
            saveConfig(onlyIfChanged: true)
        }
        panelVisibilityChanged()
        if panelShowing && tab != .now && Date().timeIntervalSince(tabReadAt) >= Self.tabPollSeconds {
            await refreshTab()
        }
        var problems: [(cause: String, text: String)] = []
        if let s = s, s.mode == "turtle", s.loopRunning == false, s.paused != true, config.firstRunDone {
            problems.append(("loop", "\(turtleName) stopped. Click here, then choose Start \(turtleName)."))
        }
        if let s = s, let w = s.waitingOn, s.paused != true {
            problems.append(("waiting-" + (w.kind ?? ""), Presenter.waitingText(w, name: turtleName)))
        }
        if let free = freeDiskGB(), free < 3 {
            problems.append(("disk", "Your disk is almost full (\(Int(free)) GB free). \(turtleName) may stop."))
        }
        // 0.2 M4: one notice when the safety checks stop running (alerts themselves come through the notices)
        if safetyLateWatch.update(s == nil ? nil : safetyHealth), config.firstRunDone {
            Notifier.shared.postSafetyStopped()
        }
        // 0.2 M5: an automatic snapshot hourly, the first one 10 minutes after launch (never during an update's own
        // launch; silent; the toolkit takes one only when something changed)
        if Date().timeIntervalSince(appStarted) >= 600,
           DNARules.autoDue(lastTried: dnaAutoTried, setUp: config.firstRunDone, dna: s?.dna) {
            dnaAutoTried = Date()
            Task { await self.dnaAuto() }
        }
        if let s = s {
            var seen = config.seen
            let posts = NotificationPlanner.plan(s, seen: &seen, appProblems: problems)
            config.seen = seen
            for p in posts { Notifier.shared.post(p, name: turtleName) }
            saveConfig(onlyIfChanged: true)
        }
    }

    /// Read `router status` often only when it matters: before the first read, or while an ask waits (otherwise
    /// about once a minute, through the mesh tick).
    var routerActive: Bool {
        guard let s = router.status else { return true }
        return s.waiting > 0
    }

    func readRouter() async {
        guard !preview else { return }
        let s = await router.load(toolkit, quiet: true)
        let w = s?.waiting ?? 0
        if w != routerWaiting { routerWaiting = w }
    }

    private var lastSaved: AppConfig?
    func saveConfig(onlyIfChanged: Bool = false) {
        if onlyIfChanged && lastSaved == config { return }
        do {
            try config.save(to: places.config)
            lastSaved = config
            if let p = config.organismPath {        // the background agent reads this (agent/turtle-agent)
                try Data((p + "\n").utf8).write(to: places.support.appendingPathComponent("organism-path"),
                                               options: .atomic)
            }
        } catch {
            self.error = "Could not save settings: \(error.localizedDescription)"
        }
    }

    func freeDiskGB() -> Double? {
        let url = URL(fileURLWithPath: NSHomeDirectory())
        guard let v = try? url.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]),
              let c = v.volumeAvailableCapacityForImportantUsage else { return nil }
        return Double(c) / 1_073_741_824
    }

    // MARK: the panel's actions (each one is an existing toolkit command)

    /// Ask again for something that did not finish (the text box is left as it is).
    func tryAgain(_ text: String) async {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        let r = await toolkit.ask(t)
        if r.ok { error = nil; flash = "Asked again."; await poll() } else { error = "That didn't work: \(r.message)" }
        Task { try? await Task.sleep(nanoseconds: 5_000_000_000); self.flash = nil }
    }

    /// Abandon Task: the confirmation the panel or Watch shows (typed: the message that asked for it, if any).
    struct AbandonAsk: Identifiable, Equatable {
        let id: String
        let asked: String
        let typed: String?
        let from: String          // "panel" | "watch": only that window shows the question
    }
    @Published var abandonAsk: AbandonAsk?

    /// The task running now, as a feed row (to abandon it from the panel or Watch).
    var runningRequest: AppState.Request? { (state?.requests ?? []).first { $0.state == "working" && $0.id != "pending" } }

    func askAbandon(_ r: AppState.Request, from: String = "panel") {
        abandonAsk = AbandonAsk(id: r.id, asked: r.asked ?? "", typed: nil, from: from)
        if from == "panel" { windows.showPanel() }     // asked in the menu-bar window: the Turtle window asks it
    }

    func abandon(_ a: AbandonAsk) async {
        abandonAsk = nil
        let r = await toolkit.abandon(a.id, reason: a.typed ?? "you abandoned it")
        if r.ok {
            error = nil
            if a.typed != nil { taskText = "" }
            flash = "Abandoned. \(turtleName) will not go back to it."
        } else { error = "That didn't work: \(r.message)" }
        Task { try? await Task.sleep(nanoseconds: 5_000_000_000); self.flash = nil }
        await poll()
    }

    func resumeTask(_ r: AppState.Request) async {
        let res = await toolkit.resumeTask(r.id)
        if res.ok { error = nil; flash = "Resumed. \(turtleName) picks it up again." } else { error = "That didn't work: \(res.message)" }
        Task { try? await Task.sleep(nanoseconds: 5_000_000_000); self.flash = nil }
        await poll()
    }

    func send() async {
        let t = taskText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        // "stop working on X" / "don't finish X" naming one clear task: ask whether to abandon it (owner 2026-12-23)
        if Presenter.mayBeStop(t), let mm = await toolkit.matchAbandon(t), let hit = mm.match {
            abandonAsk = AbandonAsk(id: hit.id, asked: hit.asked ?? "", typed: t, from: "panel")
            windows.showPanel()                        // never asked in the menu-bar window (AbandonConfirm)
            return
        }
        await submit(t)
    }

    /// Send the task box's words as a task (also "Send as a New Task" when they looked like a stop).
    func submit(_ t: String) async {
        busy = "Sending..."
        sendFailed = false
        let r = await toolkit.ask(t)
        busy = nil
        if r.ok {
            error = nil
            taskText = ""
            if state?.now == nil {
                flash = "Sent."
                pendingTask = t
                Task { try? await Task.sleep(nanoseconds: 60_000_000_000); if self.pendingTask == t { self.pendingTask = nil } }
            } else {
                flash = "Added. \(turtleName) starts it when the current task is done."
            }
            Task { try? await Task.sleep(nanoseconds: 5_000_000_000); self.flash = nil }
            await poll()
        } else {
            error = "Your task wasn't sent. \(r.message) Try again in a moment."
            sendFailed = true
        }
    }

    /// Opened from the disk image or a temporary copy: copy the app into /Applications (an older copy there goes to
    /// the Trash, and a running older copy is asked to quit first), open the new copy, quit this one.
    func moveToApplications() {
        let src = Bundle.main.bundleURL
        let dest = URL(fileURLWithPath: "/Applications").appendingPathComponent(src.lastPathComponent)
        let fm = FileManager.default
        error = nil
        do {
            if let id = Bundle.main.bundleIdentifier {
                for a in NSRunningApplication.runningApplications(withBundleIdentifier: id)
                where a.processIdentifier != ProcessInfo.processInfo.processIdentifier {
                    a.terminate()
                }
            }
            if fm.fileExists(atPath: dest.path) && dest.resolvingSymlinksInPath().path != src.resolvingSymlinksInPath().path {
                var trashed: NSURL?
                try fm.trashItem(at: dest, resultingItemURL: &trashed)
            }
            try fm.copyItem(at: src, to: dest)
            // the copy keeps the download mark, so macOS would run it from a temporary place again and this screen
            // would come back (review B2); the person already allowed this exact app
            let x = Process()
            x.executableURL = URL(fileURLWithPath: "/usr/bin/xattr")
            x.arguments = ["-dr", "com.apple.quarantine", dest.path]
            try? x.run()
            x.waitUntilExit()
        } catch {
            self.error = "Turtle couldn't move itself (\(error.localizedDescription)). Drag \(Brand.name) into the "
                + "Applications folder in the Finder window instead, then open it from there."
            return
        }
        let cfg = NSWorkspace.OpenConfiguration()
        cfg.createsNewApplicationInstance = true
        NSWorkspace.shared.openApplication(at: dest, configuration: cfg) { _, err in
            Task { @MainActor in
                if let err = err {
                    self.error = "Turtle is now in Applications but couldn't open from there (\(err.localizedDescription)). "
                        + "Open it from the Applications folder."
                } else {
                    NSApp.terminate(nil)
                }
            }
        }
    }

    func togglePause() async {
        let r: CommandResult
        if state?.paused == true { r = await toolkit.resume() } else { r = await toolkit.pause() }
        if !r.ok { error = r.message }
        await poll()
    }

    func stopTask() async {
        let r = await toolkit.stopTurn()
        if !r.ok { error = r.message }
        flash = "Stopping this task..."
        await poll()
    }

    func decide(path: String, inputType: String?, optionId: String) async {
        let r = await toolkit.decide(path: path, inputType: inputType, optionId: optionId)
        if r.ok { flash = "Answer sent." } else { error = r.message }
        await poll()
    }

    /// macOS may accept the login item and still not start it (an unsigned helper refused in the background, a
    /// login item switched off): watch the loop answer for a while, and use the toolkit's own agent when it does not.
    @discardableResult
    func ensureLoopRuns(seconds: Int = 30) async -> Bool {
        for _ in 0..<(seconds / 3) {
            let (s, _) = await toolkit.appState()
            if s?.loopRunning == true { state = s; return true }
            try? await Task.sleep(nanoseconds: 3_000_000_000)
        }
        guard config.serviceMode == "login-item" else { return false }
        _ = await service.disable(toolkit: toolkit, mode: "login-item")
        apply(await service.enable(toolkit: toolkit, places: places, forcePlist: true))
        config.serviceDetail = (config.serviceDetail ?? "") + "; the login item did not start the loop within \(seconds) s"
        saveConfig()
        _ = await service.kick(mode: config.serviceMode, toolkit: toolkit)
        for _ in 0..<(seconds / 3) {
            let (s, _) = await toolkit.appState()
            if s?.loopRunning == true { state = s; return true }
            try? await Task.sleep(nanoseconds: 3_000_000_000)
        }
        return false
    }

    func startTurtle() async {
        busy = "Starting \(turtleName)..."
        let r = await service.kick(mode: config.serviceMode, toolkit: toolkit)
        busy = nil
        if !r.ok {
            let o = await service.enable(toolkit: toolkit, places: places)
            apply(o)
            _ = await service.kick(mode: config.serviceMode, toolkit: toolkit)
        }
        await poll()
    }

    // MARK: P2.6 loops, files, folders, capabilities (each one is a toolkit command of the frozen contract)

    /// A panel's window (from WindowReader): watched for being shown, hidden and closed.
    func watchPanel(_ w: NSWindow?) {
        guard let w = w else { return }
        panelWindows.removeAll { $0.window == nil }
        guard !panelWindows.contains(where: { $0.window === w }) else { panelVisibilityChanged(); return }
        panelWindows.append(WeakWindow(window: w))
        let names = [NSWindow.didChangeOcclusionStateNotification, NSWindow.didBecomeKeyNotification,
                     NSWindow.didResignKeyNotification, NSWindow.willCloseNotification]
        for n in names {
            NotificationCenter.default.addObserver(forName: n, object: w, queue: .main) { [weak self] _ in
                Task { @MainActor in self?.panelVisibilityChanged() }
            }
        }
        panelVisibilityChanged()
    }

    /// Some panel is on screen now (asked of the windows themselves, not counted from appear/disappear events).
    var panelShowing: Bool {
        panelWindows.contains { ref in
            guard let w = ref.window else { return false }
            return w.isVisible && w.occlusionState.contains(.visible)
        }
    }

    /// The window came on screen (none was showing before): read the tab shown. Since 0.2.0-test.9 the window keeps
    /// the tab it had, like any window (the old menu-bar popover started on Now each time; with one window that
    /// reset also undid "Shared with me" from a notice and the tab after an opened file covered the window).
    func panelVisibilityChanged() {
        let showing = panelShowing
        defer { panelWasShowing = showing }
        guard showing, !panelWasShowing, !preview else { return }
        meshSyncedAt &+= 1
        Task { await self.tabOpened() }
    }

    /// Artifacts added since the Artifacts tab was last opened (nil = nothing to say).
    var artifactsNew: Int? { Presenter.artifactsNew(total: state?.artifactsTotal, seen: config.artifactsSeen) }

    /// A tab was opened: read what it shows now, and remember the artifacts seen.
    func tabOpened() async {
        guard !preview else { return }
        if tab == .artifacts, let t = state?.artifactsTotal, config.artifactsSeen != t {
            config.artifactsSeen = t
            saveConfig(onlyIfChanged: true)
        }
        await refreshTab()
        if tab == .artifacts && (artifactFilter == .shared || refusedOpen) { await loadReceived() }
        if tab == .artifacts && artifactFilter == .shared { await loadShares() }
    }

    func refreshTab() async {
        guard !preview, toolkit.organism != nil else { return }
        guard !tabBusy else { tabAgain = true; return }      // not dropped: read again when this one ends
        tabBusy = true
        defer { tabBusy = false }
        repeat {
            tabAgain = false
            tabReadAt = Date()
            switch tab {
            case .now: break
            case .loops: await loadLoops()
            case .artifacts: await loadArtifacts()   // "seen" moves on only in tabOpened, never on a poll (M9)
            }
        } while tabAgain
    }

    func loadLoops() async {
        guard !preview else { return }
        let (l, e) = await toolkit.loops()
        if let l = l {
            if loops != l.loops { loops = l.loops }      // assigned only when changed: no redraw every read
            if loopsNote != nil { loopsNote = nil }
        } else if let e = e {
            loopsNote = "Loops couldn't be read: \(e)"
        } else {
            loopsNote = "Loops couldn't be read. \(turtleName) will try again in a moment."      // review m1
        }
    }

    /// Show a loop change at once, then read the list again (next run times come from the toolkit).
    private func applyLoop(_ reply: (LoopReply?, String?), ok: String?) async -> Bool {
        if let e = reply.1 { loopsNote = "That didn't work: \(e)"; return false }
        loopsNote = nil
        if let l = reply.0?.loop, var all = loops {
            if let i = all.firstIndex(where: { $0.id == l.id }) { all[i] = l } else { all.insert(l, at: 0) }
            loops = all
        }
        if let id = reply.0?.removed { loops?.removeAll { $0.id == id } }
        if let o = ok { flash = o; Task { try? await Task.sleep(nanoseconds: 5_000_000_000); if self.flash == o { self.flash = nil } } }
        await loadLoops()
        return true
    }

    /// Save the New Loop / Edit form.
    func saveLoopDraft() async {
        guard let d = loopDraft, !preview else { return }
        let task = d.task.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !task.isEmpty, let sched = d.schedule else { return }
        let name = d.name.trimmingCharacters(in: .whitespacesAndNewlines)
        if let id = d.editing, loops?.contains(where: { $0.id == id }) != true {
            await loadLoops()                // not in the list we have: read it again before deciding
        }
        if let id = d.editing, loops?.contains(where: { $0.id == id }) != true {
            // deleted elsewhere: never re-created by an add (review m3)
            loopDraft = nil
            loopsNote = nil
            showFlash("This loop was deleted.")
        } else if let id = d.editing, let old = loops?.first(where: { $0.id == id }) {
            let oldSched = LoopSchedule(old)
            let r = await toolkit.editLoop(id: id,
                                           name: name == (old.name ?? "") ? nil : name,
                                           every: sched == oldSched ? nil : sched.every,
                                           notify: d.notify == (old.notify != false) ? nil : d.notify,
                                           task: task == (old.task ?? "") ? nil : task)
            if await applyLoop(r, ok: "Loop saved.") { loopDraft = nil }
        } else {
            // one call, notify included (review m2)
            let r = await toolkit.addLoop(every: sched.every, name: name, task: task, notify: d.notify)
            guard await applyLoop(r, ok: Presenter.loopMade(Presenter.shownSchedule(sched.words), name: turtleName)) else { return }
            loopDraft = nil
        }
    }

    /// Cancel on the form: a task brought over by Repeat goes back into the task box (review m7).
    func cancelLoopDraft() {
        if let t = loopDraft?.fromTaskBox, taskText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            taskText = t
        }
        loopDraft = nil
        loopsNote = nil
    }

    private func showFlash(_ text: String, seconds: UInt64 = 5) {
        flash = text
        Task { try? await Task.sleep(nanoseconds: seconds * 1_000_000_000); if self.flash == text { self.flash = nil } }
    }

    /// A loop change: its buttons wait until the answer is in (review m6).
    private func loopChange(_ id: String, _ work: () async -> Void) async {
        guard !loopsBusy.contains(id) else { return }
        loopsBusy.insert(id)
        await work()
        loopsBusy.remove(id)
    }

    func setLoop(_ l: TurtleLoop, on: Bool) async {
        // shown at once (the switch does not snap back while the answer is on its way); the list read after it wins
        loops = loops?.map { var x = $0; if x.id == l.id { x.on = on }; return x }
        guard !preview else { return }
        await loopChange(l.id) {
            if !(await applyLoop(await toolkit.editLoop(id: l.id, on: on), ok: nil)) { await loadLoops() }
        }
    }

    func runLoopNow(_ l: TurtleLoop) async {
        guard !preview else { return }
        await loopChange(l.id) {
            let r = await toolkit.runLoopNow(l.id)
            _ = await applyLoop(r, ok: Presenter.runNowText(r.0, name: turtleName))      // review m4
        }
        await poll()
    }

    func removeLoop(_ l: TurtleLoop) async {
        guard !preview else { loops?.removeAll { $0.id == l.id }; return }
        await loopChange(l.id) {
            _ = await applyLoop(await toolkit.removeLoop(l.id), ok: "Loop deleted.")
        }
    }

    /// "Repeat..." next to Send: the typed task becomes a loop instead of running once. A daily or weekday choice
    /// opens the form in Loops so the time can be picked.
    func repeatTask(_ choice: LoopSchedule.Choice) async {
        let t = taskText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        if choice.needsTime {
            var d = LoopDraft()
            d.task = t
            d.choice = choice
            d.fromTaskBox = t
            loopDraft = d
            taskText = ""
            tab = .loops
            return
        }
        guard !preview else { return }
        busy = "Making the loop..."
        let s = choice.schedule()
        let r = await toolkit.addLoop(every: s.every, name: nil, task: t)
        busy = nil
        if let e = r.1 { error = "The loop wasn't made: \(e)"; return }
        error = nil
        taskText = ""
        flash = Presenter.loopMade(Presenter.shownSchedule(s.words), name: turtleName)
        Task { try? await Task.sleep(nanoseconds: 6_000_000_000); self.flash = nil }
        await poll()
    }

    func loadArtifacts() async {
        guard !preview else { return }
        let want = artifactsWanted, which = artifactFilter
        let (a, e) = await toolkit.artifacts(limit: want + 1, which: which)
        // the filter or the page size changed meanwhile: that change's own read follows (a stale read never shrinks it)
        guard which == artifactFilter, want == artifactsWanted else { return }
        if let a = a {
            let p = ArtifactList.page(a, want)
            if artifacts != p.items { artifacts = p.items }
            if artifactsMore != p.more { artifactsMore = p.more }
            if artifactsNote != nil { artifactsNote = nil }
        } else if let e = e {
            artifactsNote = "The list couldn't be read: \(e)"
        } else {
            artifactsNote = "The list couldn't be read. \(turtleName) will try again in a moment."      // review m1
        }
    }

    /// The next page, when the end of the grid scrolls into view.
    func moreArtifacts() async {
        guard artifactsMore, !loadingMoreArtifacts else { return }
        loadingMoreArtifacts = true
        defer { loadingMoreArtifacts = false }
        artifactsWanted += AppModel.artifactsPage
        await loadArtifacts()
    }
    private var loadingMoreArtifacts = false

    /// "Add a file...": the person picks one file (files only) and it joins Artifacts. A refusal (a program, a
    /// launcher, not a file) is the toolkit's sentence, shown as it is.
    func addArtifact() async {
        guard !preview, !artifactAdding else { return }
        let p = NSOpenPanel()
        p.title = "Add a file to Artifacts"
        p.prompt = "Add"
        p.canChooseFiles = true
        p.canChooseDirectories = false
        p.allowsMultipleSelection = false
        NSApp.activate(ignoringOtherApps: true)
        guard p.runModal() == .OK, let u = p.url else { return }
        artifactAdding = true
        defer { artifactAdding = false }
        let (_, e) = await toolkit.promoteArtifact(u.path)
        if let e = e { artifactsNote = "That file wasn't added: \(e)"; return }
        artifactsNote = nil
        if artifactFilter == .shared { artifactFilter = .all } else { await loadArtifacts() }
    }

    /// "Remove from Artifacts": off the list; the file stays where it is.
    func removeArtifact(_ a: Artifact) async {
        guard !preview else { artifacts?.removeAll { $0.id == a.id }; return }
        let (_, e) = await toolkit.demoteArtifact(a.id)
        if let e = e { artifactsNote = "That didn't work: \(e)"; return }
        artifactsNote = nil
        artifacts?.removeAll { $0.id == a.id }
        await loadArtifacts()
    }

    /// Open: an own app at its address (as the feed's "Open app"), an own file in its own app. Never a received
    /// item (those get Quick Look only; Presenter.artifactActs), never one made in safe mode (RC A-B1).
    func openArtifact(_ a: Artifact) {
        guard !a.keptApart, a.isThere else { return }
        if let u = a.appAddress { open(path: u) } else if let p = a.path, !p.isEmpty { open(path: p) }
    }

    /// Show in Finder: the file, else an own app's folder.
    func revealArtifact(_ a: Artifact) {
        guard !a.keptApart else { return }       // Finder would open it in its default app on a double-click
        if let p = a.path, !p.isEmpty { reveal(path: p) } else if let u = a.appAddress { reveal(path: u) }
    }

    // MARK: 0.2 M3: sharing (core/mesh/share.py; ShareViews.swift)

    /// Shared with me or a Share sheet is on screen: the list is read after every sync.
    var sharesWatched: Bool {
        shareSheetOpen || (panelShowing && tab == .artifacts && artifactFilter == .shared)
    }

    /// `mesh share list`; new incoming items are told about once (SharePlanner), and an item that just arrived is
    /// put on the grid.
    func loadShares() async {
        guard !preview, toolkit.organism != nil, !sharesLoading else { return }
        sharesLoading = true
        defer { sharesLoading = false }
        let (l, _) = await Mesh.call(toolkit, Share.listArgs, as: ShareList.self)
        sharesReadAt = Date()
        guard let l = l else { return }          // mesh off or unreadable: the lines just stay as they were
        let before = shares
        if shares != l { shares = l }
        shareActiveHint = false
        var seen = config.sharesSeen ?? ShareSeen()
        let posts = SharePlanner.plan(l, seen: &seen)
        config.sharesSeen = seen
        for p in posts { Notifier.shared.post(.shared(p), name: turtleName) }
        saveConfig(onlyIfChanged: true)
        func received(_ x: ShareList?) -> Set<String> {
            Set((x?.incoming ?? []).filter { $0.state == "received" }.map { $0.offer })
        }
        if before != nil, !received(l).subtracting(received(before)).isEmpty, tab == .artifacts {
            await loadArtifacts()
        }
    }

    /// Read the list now, after an action (waits for a read already running).
    func reloadShares() async {
        for _ in 0..<50 where sharesLoading { try? await Task.sleep(nanoseconds: 100_000_000) }
        await loadShares()
    }

    /// Accept or Decline an incoming item: nil when done, else the toolkit's sentence.
    func answerShare(_ r: ShareList.In, accept: Bool) async -> String? {
        guard !preview else { return nil }
        let (_, e) = await Mesh.call(toolkit, Share.answerArgs(r.offer, accept: accept), as: ShareOK.self)
        if let e = e { return MeshModel.plain(e) }
        if accept { shareActiveHint = true }
        await reloadShares()
        return nil
    }

    /// Withdraw an item not yet delivered, or ask for a delivered copy to be deleted.
    func withdrawShare(_ o: ShareList.Out, delete: Bool) async -> String? {
        guard !preview else { return nil }
        let (_, e) = await Mesh.call(toolkit, Share.withdrawArgs(o.offer, delete: delete), as: ShareOK.self)
        if let e = e { return MeshModel.plain(e) }
        await reloadShares()
        return nil
    }

    /// "Ask me before receiving shared items" for one linked turtle.
    func setAskFirst(_ link: String, on: Bool) async -> String? {
        guard !preview else { return nil }
        let (_, e) = await Mesh.call(toolkit, Share.askFirstArgs(link, on: on), as: ShareOK.self)
        if let e = e { return MeshModel.plain(e) }
        await reloadShares()
        return nil
    }

    /// A notice about a shared item was clicked: Shared with me in the Turtle window.
    func showSharedWithMe() {
        tab = .artifacts
        if artifactFilter != .shared { artifactFilter = .shared }
        windows.showPanel()
    }

    // MARK: 0.2 M2: received items (core/turtle/quarantine.py; ReceivedViews.swift, ReceivedAppJail.swift)

    func loadReceived() async {
        guard !preview else { return }
        let (r, _) = await toolkit.receivedList()
        if let r = r, received != r { received = r }      // unreadable: the lines just stay as they were
    }

    /// Quick Look or the jail showed a received item (oldest unopened items make room first).
    func receivedOpened(_ a: Artifact) {
        guard !preview, a.isShared else { return }
        let id = a.id
        Task { _ = await self.toolkit.receivedOpened(id) }
    }

    /// A received single-file app, in its jail only. The app reads the bytes itself (never through a symbolic link,
    /// only a regular file); if the rule list cannot be made, it is not opened.
    func openReceivedApp(_ a: Artifact) async {
        guard !preview, a.keptApart, a.isThere, Received.opener(a.shownKind) == .jail, let p = a.path, !p.isEmpty
        else { return }
        let cantOpen = "This app can't be opened safely on this Mac."
        let ext = (a.ext?.isEmpty == false ? a.ext : nil) ?? (p as NSString).pathExtension
        guard let mime = ReceivedJail.mimeType(ext: ext) else {
            artifactsNote = cantOpen
            return
        }
        let read = await Task.detached(priority: .userInitiated) { ReceivedJail.readFile(p) }.value
        guard let data = read.0 else { artifactsNote = read.1 ?? cantOpen; return }
        guard JailPrefs.mayOpen else { artifactsNote = cantOpen; return }       // WebRTC must be switchable off
        guard let rules = await JailRules.compile() else { artifactsNote = cantOpen; return }
        artifactsNote = nil
        let title = Presenter.artifactTitle(a)
        let from = a.isShared ? Presenter.sharedByName(a) : "a task in safe mode"     // RC A-B1: held own app
        windows.showJail(title: title, ReceivedAppJail(title: title, sender: from, data: data,
                                                      mime: mime, rules: rules))
        receivedOpened(a)
    }

    /// "Save a Copy...": the person picks where; the toolkit copies (never over a file; the extension is the
    /// content's own; tables made inert; the downloaded-file mark kept).
    func saveReceived(_ a: Artifact) async {
        guard !preview, a.isShared else { return }
        let p = NSSavePanel()
        p.title = "Save a Copy"
        p.prompt = "Save"
        p.message = "The copy keeps the downloaded-file mark: your Mac treats it as a file from the internet."
        p.nameFieldStringValue = Received.suggestedName(title: a.title, ext: a.ext)
        if let e = Received.cleanExt(a.ext), let t = UTType(filenameExtension: e) { p.allowedContentTypes = [t] }
        p.canCreateDirectories = true
        NSApp.activate(ignoringOtherApps: true)
        guard p.runModal() == .OK, let u = p.url else { return }
        let (r, e) = await toolkit.saveReceived(a.id, to: u.path)
        if let e = e { artifactsNote = "The copy wasn't saved: \(e)"; return }
        artifactsNote = nil
        artifactsFlash = "Saved to \(Presenter.tilde(r?.path ?? u.path))"
    }

    /// "Use in a Task...": nil when it was sent, else the toolkit's sentence (shown in the sheet).
    func useReceived(_ a: Artifact, message: String) async -> String? {
        let words = message.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty else { return "Say what \(turtleName) should do with it." }
        guard !preview else { return nil }
        let (_, e) = await toolkit.useReceived(a.id, message: words)
        if let e = e { return e }
        artifactsFlash = "Sent. \(turtleName) works on it in safe mode."
        await poll()
        return nil
    }

    /// "Delete": gone from this Mac.
    func deleteReceived(_ a: Artifact) async {
        guard !preview else { artifacts?.removeAll { $0.id == a.id }; return }
        let (_, e) = await toolkit.deleteReceived(a.id)
        if let e = e { artifactsNote = "That didn't work: \(e)"; return }
        artifactsNote = nil
        artifacts?.removeAll { $0.id == a.id }
        await loadArtifacts()
        if received != nil { await loadReceived() }
    }

    /// Stop accepting from / Accept again / Delete everything from a connection. Nil = done, else the sentence.
    func receivedLink(_ act: ReceivedLinkAct, _ link: String, name: String) async -> String? {
        guard !preview else { return nil }
        let (r, e) = await toolkit.receivedLink(act, link)
        if let e = e { return e }
        switch act {
        case .pause: artifactsFlash = "Not accepting anything from \(name) until you accept again."
        case .resume: artifactsFlash = "Accepting from \(name) again."
        case .purge:
            let n = r?.removed ?? 0
            artifactsFlash = "Deleted \(n) item\(n == 1 ? "" : "s") from \(name). Nothing more is accepted from them."
        }
        await loadReceived()
        if act == .purge { await loadArtifacts() }
        return nil
    }


    func loadAccess() async {
        guard !preview else { return }
        await reloadFolders()
        await loadApps()
        let (c, ce) = await toolkit.capabilities()
        if let c = c { capabilities = c.capabilities; capabilitiesNote = nil } else if let e = ce {
            capabilitiesNote = "This list couldn't be read: \(e)"
        }
    }

    /// Folders only (not the capabilities: those start the browser check and take seconds).
    func reloadFolders() async {
        guard !preview else { return }
        let (f, e) = await toolkit.folders()
        if let f = f {
            folders = f
            foldersNote = nil
            if f.checking { watchFolderCheck() }
        } else {
            foldersNote = "Folders couldn't be read: \(e ?? "\(turtleName) didn't answer. Try again in a moment.")"
        }
    }

    private func applyFolders(_ r: (FolderList?, String?)) async -> Bool {
        if let e = r.1 { foldersNote = e; return false }
        foldersNote = nil
        if let f = r.0 {
            folders = f
            if f.checking { watchFolderCheck() }
        } else {
            await reloadFolders()
        }
        return true
    }

    /// The background turtle has not answered yet (macOS may be asking the person): list again every few seconds
    /// until no folder is being checked (at most 10 minutes).
    func watchFolderCheck() {
        guard !folderWatch, !preview else { return }
        folderWatch = true
        Task {
            defer { self.folderWatch = false }
            for _ in 0..<200 {
                try? await Task.sleep(nanoseconds: 3_000_000_000)
                let (f, _) = await self.toolkit.folders()
                if let f = f { self.folders = f; if !f.checking { return } }
            }
        }
    }

    /// `folders add <path>` (it also has the background turtle open the folders). It can take ~20 s; when it fails
    /// (or took too long) the list is read again first: the folder may have been added all the same (review M5).
    /// Returns the sentence to show when it was not added.
    func grantFolder(_ path: String) async -> String? {
        let r = await toolkit.addFolder(path)
        if r.1 == nil {
            _ = await applyFolders(r)
            return nil
        }
        await reloadFolders()
        if folders?.folder(path) != nil { return nil }
        return r.1
    }

    /// System Settings > Privacy & Security > Files and Folders (a refused folder: macOS will not ask again).
    func openPrivacySettings() {
        if let u = URL(string: Presenter.privacySettingsURL) { NSWorkspace.shared.open(u) }
    }

    /// The macOS folder picker (folders only); the person picking it is their consent for the app.
    func chooseFolder(_ title: String, prompt: String = "Allow", message: String? = nil) -> URL? {
        let p = NSOpenPanel()
        p.title = title
        p.prompt = prompt
        if let msg = message { p.message = msg }
        p.canChooseFiles = false
        p.canChooseDirectories = true
        p.canCreateDirectories = true
        p.allowsMultipleSelection = false
        NSApp.activate(ignoringOtherApps: true)
        return p.runModal() == .OK ? p.url : nil
    }

    func addFolder() async {
        guard !preview else { return }
        guard let u = chooseFolder("Choose a folder \(turtleName) can use") else { return }
        checkingFolders = true
        // add already has the background turtle open it; no second check of every folder (review m12)
        if let e = await grantFolder(u.path) { foldersNote = e } else { foldersNote = nil }
        checkingFolders = false
    }

    func removeFolder(_ path: String) async {
        guard !preview else { return }
        _ = await applyFolders(await toolkit.removeFolder(path))
    }

    /// The background turtle opens each folder (macOS may ask once per protected folder; the rows say "checking"
    /// until it has answered, and are listed again until then).
    func checkFolders() async {
        guard !preview else { return }
        checkingFolders = true
        let r = await toolkit.checkFolders()
        if r.1 != nil {
            await reloadFolders()           // it may have finished after all
            if folders?.checking != true { foldersNote = r.1 }
        } else {
            _ = await applyFolders(r)
        }
        checkingFolders = false
    }

    // MARK: 0.1.2 apps Turtle built (DESIGN_APP_RUNTIME_0_1_2 §A)

    func loadApps() async {
        guard !preview else { return }
        let (l, e) = await toolkit.apps()
        if let l = l { apps = l.apps; appsNote = nil } else {
            appsNote = "This list couldn't be read: \(e ?? "\(turtleName) didn't answer. Try again in a moment.")"
        }
    }

    /// The answer of `app set|revoke|remove`: the changed row in place (or the list read again when it printed none).
    private func applyApp(_ id: String, _ r: (AppReply?, String?)) async {
        if let e = r.1 { appsNote = "That didn't work: \(e)"; return }
        appsNote = nil
        if let a = r.0?.app, let i = apps?.firstIndex(where: { $0.id == a.id }) {
            apps?[i] = a
        } else if let gone = r.0?.removed {
            apps?.removeAll { $0.id == gone }
        } else {
            await loadApps()
        }
    }

    func setAppUse(_ id: String, use: String, on: Bool) async {
        guard !preview else {
            apps = apps?.map { var a = $0; if a.id == id { a.granted = (a.granted ?? [:]).merging([use: on]) { $1 } }; return a }
            return
        }
        guard !appsBusy.contains(id) else { return }
        appsBusy.insert(id)
        defer { appsBusy.remove(id) }
        await applyApp(id, await toolkit.setAppUse(id: id, use: use, on: on))
    }

    /// Every use off and the app's key changed: it can't use Turtle until its uses are switched back on.
    func revokeApp(_ id: String) async {
        guard !preview else {
            apps = apps?.map { var a = $0; if a.id == id { a.revoked = true; a.granted = a.granted?.mapValues { _ in false } }; return a }
            return
        }
        guard !appsBusy.contains(id) else { return }
        appsBusy.insert(id)
        defer { appsBusy.remove(id) }
        await applyApp(id, await toolkit.revokeApp(id))
    }

    /// Takes the app off the list (its folder and files stay where they are).
    func removeApp(_ id: String) async {
        guard !preview else { apps?.removeAll { $0.id == id }; return }
        guard !appsBusy.contains(id) else { return }
        appsBusy.insert(id)
        defer { appsBusy.remove(id) }
        await applyApp(id, await toolkit.removeApp(id))
    }

    /// An app's address: Turtle's app server is started first (`app open <url> --json`), then the browser opens it.
    func openAppAddress(_ url: String) async {
        var target = url
        if !preview {
            let (r, e) = await toolkit.openApp(url)
            if let e = e {
                error = "The app couldn't be started: \(e)"
                return
            }
            if let u = r?.url, Presenter.isAppURL(u) { target = u }
        }
        if let u = URL(string: target) { NSWorkspace.shared.open(u) }
    }

    // MARK: own browser (0.2 milestone B)
    func readOwnBrowser() async {
        guard !preview else { return }
        let r = await toolkit.run(OwnBrowser.stateArgs, timeout: 30)
        let s = r.ok ? OwnBrowserState.decode(Data(r.out.utf8)) : nil
        // shown while the browser is on, and whenever something waits for an answer (One's asks come here too)
        let keep = s?.enabled == true || !(s?.asks ?? []).isEmpty || !(s?.batches ?? []).isEmpty
        if s != ownBrowser { ownBrowser = keep ? s : nil }
    }

    func answerOwnBrowser(_ id: String, _ choice: String) async {
        guard !preview else { return }
        // a yes that reaches One carries the approval key (this app's Keychain item, if it has one), on stdin only
        let app = KeyStore.get(OneLink.appAccount, service: KeyStore.oneService)
        let input = OneLink.answerInput(app: app)
        let r = await toolkit.run(OneLink.answerArgs(id, choice, withKey: input != nil), timeout: 30, input: input)
        ownBrowserNote = r.ok ? nil : "That answer didn't reach \(turtleName): \(r.message)"
        await readOwnBrowser()
    }

    func stopOwnBrowser() async {
        guard !preview else { return }
        let r = await toolkit.run(OwnBrowser.stopArgs, timeout: 30)
        ownBrowserNote = r.ok ? nil : "Stop didn't reach \(turtleName): \(r.message)"
        await readOwnBrowser()
    }

    func resumeOwnBrowser() async {
        guard !preview else { return }
        let r = await toolkit.run(OwnBrowser.resumeArgs, timeout: 30)
        ownBrowserNote = r.ok ? nil : "That didn't reach \(turtleName): \(r.message)"
        await readOwnBrowser()
    }

    func setCapability(_ id: String, on: Bool) async {
        guard !preview else { capabilities = capabilities?.map { var c = $0; if c.id == id { c.on = on }; return c }; return }
        let (c, e) = await toolkit.setCapability(id, on: on)
        if let e = e { capabilitiesNote = "That didn't work: \(e)" } else { capabilitiesNote = nil }
        if let c = c { capabilities = c.capabilities } else { await loadAccess() }
    }

    /// A task needed a folder Turtle may not use: let Turtle use it, then ask again (again nil: a task that finished
    /// anyway, or a loop; nothing is sent again). One at a time; the button waits (review M6).
    func allowFolder(_ path: String, again: String?) async {
        guard !preview, allowingFolder == nil, busy == nil else { return }
        let fname = Presenter.folderName(path)
        allowingFolder = path
        busy = "Letting \(turtleName) use \(fname)..."
        defer { allowingFolder = nil; busy = nil }
        if let e = await grantFolder(path) { allowProblem("\(fname) wasn't added: \(e)"); return }
        error = nil
        if let f = folders?.folder(path), Presenter.folderNeedsPrivacySettings(f) {
            // macOS refused the background turtle and will not ask again: trying the task again would fail the same way
            allowProblem("macOS doesn't let \(turtleName) open \(fname), and won't ask again. Open Settings, find "
                         + "\(fname) under Folders \(turtleName) can use, and click Open Privacy Settings.")
            return
        }
        if let a = again, !a.isEmpty {
            busy = nil
            await tryAgain(a)
        } else {
            showFlash("\(turtleName) can now use \(fname).")
        }
    }

    /// Why Allow did not work, where the person is looking (the task box's line, or the Loops view's).
    private func allowProblem(_ text: String) {
        if tab == .loops { loopsNote = text } else { error = text }
    }

    /// A file or folder opens in its own app; an app's address (http://127.0.0.1 or localhost) opens in the browser
    /// once Turtle's app server runs.
    func open(path: String) {
        if Presenter.isAppURL(path) {
            Task { await openAppAddress(path) }
            return
        }
        // a file that would run something (a script, an installer, any executable file) is shown, never opened
        // checked on the file the path leads to now (a later task may have replaced it with a link)
        let real = URL(fileURLWithPath: path).resolvingSymlinksInPath().path
        var isDir: ObjCBool = false
        let exists = FileManager.default.fileExists(atPath: real, isDirectory: &isDir)
        let bundle = isDir.boolValue && Presenter.isLauncher(real)          // an .app, .pkg or .workflow folder
        let runs = !isDir.boolValue && (Presenter.isLauncher(real) || Presenter.isLauncher(path)
                                        || FileManager.default.isExecutableFile(atPath: real))
        if exists && (bundle || runs) {
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
            return
        }
        NSWorkspace.shared.open(URL(fileURLWithPath: path))
    }

    /// Shows a file in the Finder. For an app's address: the app's folder when Turtle knows it (else `near`, a file of
    /// the same result), else nothing.
    func reveal(path: String, near: String? = nil) {
        if Presenter.isAppURL(path) {
            Task {
                if apps == nil { await loadApps() }
                if let d = apps?.first(where: { Presenter.sameApp($0.url, path) })?.dir, !d.isEmpty {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: d)])
                } else if let n = near, !n.isEmpty, !Presenter.isAppURL(n) {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: n)])
                }
            }
            return
        }
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
    }

    /// Shows several files in the Finder at once (selected together; one window per folder).
    func revealAll(_ paths: [String]) {
        let urls = paths.filter { !$0.isEmpty && !Presenter.isAppURL($0) }.map { URL(fileURLWithPath: $0) }
        if !urls.isEmpty { NSWorkspace.shared.activateFileViewerSelecting(urls) }
    }

    func openFolder() {
        if let p = config.organismPath { NSWorkspace.shared.open(URL(fileURLWithPath: p)) }
    }

    /// The existing web console: started on this Mac only, signed in with a fresh owner code copied for the person.
    func openAdvanced() async {
        guard !preview else { return }
        let port = 7420
        // the sign-in code first: the console refuses to start while no code exists
        _ = await toolkit.run(["serve", "token", "revoke", "--name", "mac-app"], timeout: 30)
        let r = await toolkit.run(["serve", "token", "create", "--name", "mac-app", "--scope", "owner"], timeout: 30)
        guard r.ok, let code = r.out.split(separator: "\n").first.map(String.init), !code.isEmpty else {
            error = "The advanced console did not start: \(r.message)"
            return
        }
        if console == nil || console?.isRunning != true {
            try? FileManager.default.createDirectory(at: places.logs, withIntermediateDirectories: true)
            console = toolkit.spawn(["serve", "--port", "\(port)"], log: places.logs.appendingPathComponent("console.log"))
        }
        // wait until it answers (a first start can take several seconds), so the browser never opens on an error page
        for _ in 0..<40 {
            if let u = URL(string: "http://127.0.0.1:\(port)/"),
               let (_, resp) = try? await URLSession.shared.data(from: u), (resp as? HTTPURLResponse) != nil { break }
            try? await Task.sleep(nanoseconds: 500_000_000)
        }
        // signed in on open: the code rides in the URL fragment, which the browser never sends to the server; the
        // console takes it off the address bar at once (core/serve/console/console.js boot). A new one replaces it
        // (and the old one stops working) every time Advanced is opened.
        let enc = code.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? code
        guard let url = URL(string: "http://127.0.0.1:\(port)/#key=\(enc)") else { return }
        NSWorkspace.shared.open(url)
        flash = "Advanced opened in your browser."
    }

    func quit() {
        console?.terminate()
        NSApp.terminate(nil)
    }

    // MARK: settings

    func setStartAtLogin(_ on: Bool) async {
        if on {
            apply(await service.enable(toolkit: toolkit, places: places))
        } else {
            config.serviceDetail = await service.disable(toolkit: toolkit, mode: config.serviceMode)
            config.serviceMode = nil
            serviceNote = "Turtle no longer starts when you log in. It starts when you open the app."
        }
        config.startAtLogin = on
        saveConfig()
    }

    func apply(_ o: BackgroundService.Outcome) {
        config.serviceMode = o.mode
        config.serviceNote = o.note
        config.serviceDetail = o.detail
        serviceNote = o.note
        needsApproval = o.needsApproval
        saveConfig()
    }

    func refreshBackgroundIfNeeded() async {
        if config.startAtLogin, config.serviceMode == nil {
            apply(await service.enable(toolkit: toolkit, places: places))
            if config.serviceMode != nil && !needsApproval { _ = await ensureLoopRuns(seconds: 30) }
        }
        if !config.startAtLogin {      // no background service: the loop runs while the app is open
            _ = await service.kick(mode: nil, toolkit: toolkit)
        }
        if config.serviceMode == "login-item" {
            needsApproval = service.loginItemStatus == "requiresApproval"
        }
    }

    /// Name the turtle (`organism turtle set name`; empty = back to Turtle). False when the name can't be used.
    @discardableResult
    func setTurtleName(_ text: String) async -> Bool {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let clean = Presenter.cleanName(t)
        guard t.isEmpty || clean != nil else {
            nameError = Presenter.nameRule
            return false
        }
        guard !preview else { savedName = clean; nameError = nil; return true }
        let r = await toolkit.run(["turtle", "set", "name", clean ?? "none"], timeout: 30)
        guard r.ok else { nameError = "The name wasn't saved: \(r.message)"; return false }
        nameError = nil
        savedName = clean ?? Presenter.defaultName
        state?.turtleName = savedName       // shown now; the next state read confirms it
        nameDraft = clean ?? ""
        if config.firstRunDone {
            flash = "Name saved."
            Task { try? await Task.sleep(nanoseconds: 5_000_000_000); self.flash = nil }
            await poll()
        }
        return true
    }

    /// The name already set for this folder (an earlier install's folder may have one), for the name field.
    /// reset: the field shows the saved name (Settings opening); otherwise a name being typed is kept (setup).
    func loadName(reset: Bool = false) async {
        if state == nil, !preview, toolkit.organism != nil, let s = await toolkit.appState().0,
           let n = Presenter.cleanName(s.turtleName) {
            savedName = n
        }
        if reset || nameDraft.isEmpty { nameDraft = turtleName == Presenter.defaultName ? "" : turtleName }
        if reset { nameError = nil }
    }

    func setSpendCap(_ text: String) async {
        let v = text.trimmingCharacters(in: .whitespaces)
        let r = await toolkit.run(["turtle", "set", "spend_cap_usd", v.isEmpty ? "none" : v], timeout: 30)
        if !r.ok { error = r.message } else { flash = "Spend limit saved." }
        await poll()
    }

    // MARK: models

    func loadModels() async {
        guard !preview else { return }
        if foundModels.isEmpty { Task { await self.loadFound() } }
        let r = await toolkit.run(["model", "list", "--json"], timeout: 60)
        if r.ok, let rows = try? JSONDecoder().decode([ModelRow].self, from: Data(r.out.utf8)) { models = rows }
        let rec = await toolkit.run(["model", "recommend", "--json"], timeout: 60)
        if rec.ok { recommendation = try? JSONDecoder().decode(Recommendation.self, from: Data(rec.out.utf8)) }
        await loadFinder()
        await loadRoster()
    }

    // MARK: Settings > Model (0.1.7 M2: model finder, unload, delete; core/model/finder.py)

    func loadFinder() async {
        guard !preview else { return }
        let (f, err) = await toolkit.json(ModelCommands.finder, as: ModelFinder.self, timeout: 120)
        if let f { finder = f } else if let err { finderNote = "Models couldn't be listed: \(err)" }
    }

    /// Open Settings with the model picker showing (the panel's Choose a Model... and the engine fixes).
    func chooseModel() {
        showPicker = true
        windows.showSettings()
    }

    /// Ask Hugging Face again for the trusted accounts' models, then read the list. At most every 10 minutes;
    /// when it fails (offline) the kept list is shown as it is.
    func refreshHub() async {
        guard !preview, !hubLooking else { return }
        if let t = hubLookedAt, Date().timeIntervalSince(t) < 600 { return }
        hubLooking = true
        _ = await toolkit.run(["model", "hub", "--refresh", "--json"], timeout: 60)
        hubLookedAt = Date()
        hubLooking = false
        await loadModels()
    }

    /// Stop the model now; the next task loads it again.
    func unloadModel() async {
        guard !preview else { return }
        let r = await toolkit.run(ModelCommands.unload, timeout: 120)
        let u = Toolkit.jsonCandidates(r.out).lazy.compactMap { try? JSONDecoder().decode(UnloadReply.self, from: Data($0.utf8)) }.first
        modelsNote = u?.sentence ?? (r.ok ? "Unloaded." : "Not unloaded: \(r.message)")
        await loadFinder()
    }

    /// Settings > Model > Reset to normal: undo the memory guard's smaller context (refused while memory is tight).
    func resetContext() async {
        guard !preview else { return }
        let r = await toolkit.run(ModelCommands.contextReset, timeout: 60)
        let u = Toolkit.jsonCandidates(r.out).lazy.compactMap { try? JSONDecoder().decode(ContextResetReply.self, from: Data($0.utf8)) }.first
        modelsNote = u?.sentence ?? "Not reset: \(r.message)"
        await loadFinder()
    }

    /// What deleting would do (size freed, or why not), for the confirm sheet. Nothing changes.
    func deletePlan(_ id: String) async -> DeletePlan? {
        guard !preview else { return previewDeletePlan }
        let r = await toolkit.run(ModelCommands.deletePlan(id), timeout: 60)
        if let p = Toolkit.jsonCandidates(r.out).lazy.compactMap({ try? JSONDecoder().decode(DeletePlan.self, from: Data($0.utf8)) }).first {
            return p
        }
        error = "Turtle couldn't check that model: \(r.message)"
        return nil
    }

    func deleteModel(_ id: String) async {
        guard !preview else { return }
        error = nil
        let r = await toolkit.run(ModelCommands.delete(id), timeout: 300)
        let p = Toolkit.jsonCandidates(r.out).lazy.compactMap { try? JSONDecoder().decode(DeletePlan.self, from: Data($0.utf8)) }.first
        if let p, p.done == true {
            modelsNote = p.action == "forget" ? "Forgotten. Your file was not touched."
                : String(format: "Deleted. %.1f GB freed.", Double(p.freedBytes ?? p.bytes ?? 0) / 1_073_741_824)
        } else {
            error = p.map { $0.sentence } ?? "That model was not deleted: \(r.message)"
        }
        await loadModels()
    }

    // MARK: models Turtle can use (organism model roster / organism image models)

    func loadRoster() async {
        guard !preview else { return }
        let r = await toolkit.run(["model", "roster", "--json"], timeout: 60)
        if r.ok { roster = try? JSONDecoder().decode(Roster.self, from: Data(r.out.utf8)) }
        let i = await toolkit.run(["image", "models", "--json"], timeout: 120)
        if i.ok, let rows = try? JSONDecoder().decode(ImageModels.self, from: Data(i.out.utf8)) {
            imageModels = rows.models
            imageModelsCannotRun = rows.cannotRun
            imageModelsNote = rows.models.isEmpty ? "No picture models are listed in this version." : nil
        } else {
            imageModelsNote = "Picture models couldn't be listed: \(i.message)"
        }
    }

    func rosterChange(_ args: [String]) async {
        guard !preview else { return }
        error = nil
        let r = await toolkit.run(["model", "roster"] + args, timeout: 60)
        if !r.ok { error = "That change didn't work: \(r.message)" }
        await loadRoster()
    }

    /// Let Turtle use another model on this Mac too (it switches between them per step).
    func addToRoster(_ id: String, role: String = "general") async { await rosterChange(["add", id, role]) }

    /// The picture model Turtle uses: exactly one (or none) of the image models in the roster.
    var imageModelInUse: String? { roster?.models.first { $0.role == "image" }?.id }

    /// Make pictures with this model (nil = no pictures): the other picture models leave the roster.
    func useImageModel(_ id: String?) async {
        guard !preview else { return }
        error = nil
        let current = roster?.models.filter { $0.role == "image" }.map { $0.id } ?? []
        for c in current where c != id {
            let r = await toolkit.run(["model", "roster", "remove", c], timeout: 60)
            if !r.ok { error = "That change didn't work: \(r.message)" }
        }
        if let id, !current.contains(id) { await rosterChange(["add", id, "image"]) } else { await loadRoster() }
    }

    /// Get the missing parts of an image model (downloaded pinned; parts already here are used in place), then
    /// let Turtle use it.
    func getImageModel(_ id: String) async {
        guard !preview else { return }
        error = nil
        picturesNote = nil
        let (r, cancelled) = await runDownload(["image", "get", id])
        if cancelled {
            picturesNote = Self.stoppedWords
            await loadRoster()
        } else if r.ok { await useImageModel(id) } else {
            error = "The picture model could not be set up: \(r.message)"
            await loadRoster()
        }
    }

    /// Download (when needed) and use a model: `organism model use <id>`, progress read from its JSON lines.
    func useModel(_ id: String, context: Int? = nil) async -> Bool {
        guard !preview else { return false }
        modelsNote = nil
        let (r, cancelled) = await runDownload(ModelCommands.use(id, context: context))
        if cancelled { modelsNote = Self.stoppedWords } else if !r.ok { error = "The model could not be set up: \(r.message)" }
        await loadModels()
        return r.ok && !cancelled
    }

    static let stoppedWords = "Download stopped. What was downloaded is kept; it continues from there next time."

    /// A toolkit command that downloads, with progress, time left and Cancel (the partial file is kept and resumed).
    private func runDownload(_ args: [String]) async -> (CommandResult, cancelled: Bool) {
        guard downloadCancel == nil else {          // one download at a time, so Cancel always reaches it (review M4)
            return (CommandResult(code: 1, out: "", err: "Another download is still running. Wait for it or cancel it first.",
                                  timedOut: false), false)
        }
        download = nil
        downloadGeneration += 1
        let gen = downloadGeneration
        let token = CancelToken()
        downloadCancel = token
        downloadFor = args.first
        downloadItem = args.last
        downloadClock = DownloadClock()
        let r = await toolkit.run(args, timeout: 6 * 3600, env: ["SEEDLING_PROGRESS": "json"], cancel: token,
                                  onLine: { line in
                                      if let p = DownloadProgress.parse(line: line) {
                                          Task { @MainActor in
                                              guard self.downloadGeneration == gen else { return }
                                              var q = p
                                              q.secondsLeft = self.downloadClock.secondsLeft(p)
                                              self.download = q
                                          }
                                      }
                                  })
        downloadGeneration += 1      // late progress lines from this download are dropped
        download = nil
        downloadCancel = nil
        downloadFor = nil
        downloadItem = nil
        return (r, token.isCancelled && !r.ok)       // finished just as Cancel was pressed: it is done (review m1)
    }

    func cancelDownload() { downloadCancel?.cancel() }

    /// A model file the person already has: GGUF file or a safetensors folder (never copied).
    /// Models other apps keep on this Mac; a folder you chose is looked in too.
    func loadFound(in folder: URL? = nil) async {
        guard !preview else { return }
        foundGeneration += 1
        let gen = foundGeneration
        lookingForModels = true
        var args = ["model", "found", "--json"]
        if let f = folder { args += ["--in", f.path] }
        let r = await toolkit.run(args, timeout: 120)
        guard gen == foundGeneration else { return }      // a newer search (a folder you chose) wins
        lookingForModels = false
        if r.ok, let rows = try? JSONDecoder().decode([FoundModel].self, from: Data(r.out.utf8)) {
            foundModels = rows
        }
    }

    func lookInFolder() async {
        let p = NSOpenPanel()
        p.title = "Look for models in a folder"
        p.canChooseFiles = false
        p.canChooseDirectories = true
        p.allowsMultipleSelection = false
        NSApp.activate(ignoringOtherApps: true)
        guard p.runModal() == .OK, let u = p.url else { return }
        await loadFound(in: u)
        if !foundModels.contains(where: { $0.source == "Folder you chose" }) {
            error = "No model Turtle can run was found in \(Migration.tilde(u))."
        }
    }

    /// Use a model where it is (linked, never copied; the other app's folder is not changed).
    func useFound(_ f: FoundModel) async -> Bool {
        error = nil
        if let id = f.useId, !id.isEmpty { return await useModel(id) }      // a server already running (Unsloth Studio's)
        if let id = f.importedAs { return await useModel(id) }
        return await importModel(URL(fileURLWithPath: f.path), name: f.name)
    }

    func setupFound(_ f: FoundModel) async {
        step = .working("Setting up \(f.displayName)...")
        if await useFound(f) { step = .background } else { step = .model }
    }

    func importModel(_ url: URL, name: String? = nil) async -> Bool {
        guard let mid = await importedId(url, name: name) else { return false }
        return await useModel(mid)
    }

    /// `organism model import`: the id Turtle gave the file (nil with the reason in error).
    private func importedId(_ url: URL, name: String? = nil) async -> String? {
        guard !preview else { return nil }
        var args = ["model", "import", url.path]
        if let n = name, !n.isEmpty { args += ["--name", n] }
        let r = await toolkit.run(args, timeout: 120)
        guard r.ok else { error = "This model cannot be used: \(r.message)"; return nil }
        await loadModels()
        let id = models.first { $0.path == url.path || $0.path == url.resolvingSymlinksInPath().path }?.id
            ?? r.out.range(of: "Use it: organism model use ").map {
                String(r.out[$0.upperBound...].prefix { !$0.isNewline }).trimmingCharacters(in: .whitespaces)
            }
        guard let mid = id, !mid.isEmpty else { error = "The model was added but could not be selected."; return nil }
        return mid
    }

    /// The picker opened from "Models for each step": a model other apps keep is added (linked, never copied).
    func addFoundToRoster(_ f: FoundModel) async -> Bool {
        error = nil
        if f.isServer {
            error = "A model another app is serving can't be added to the steps. Use it as the main model instead."
            return false
        }
        if let id = f.importedAs, !id.isEmpty { await addToRoster(id); return error == nil }
        guard let mid = await importedId(URL(fileURLWithPath: f.path), name: f.name) else { return false }
        await addToRoster(mid)
        return error == nil
    }

    /// Choose a File... in the picker for "Models for each step": add the file, don't switch to it.
    func addFileToRoster() async -> Bool {
        guard let u = chooseModelFile() else { return false }
        error = nil
        guard let mid = await importedId(u) else { return false }
        await addToRoster(mid)
        return error == nil
    }

    func chooseModelFile() -> URL? {
        let p = NSOpenPanel()
        p.title = "Choose a model"
        p.message = "A .gguf file, or a folder with a safetensors model"
        p.canChooseFiles = true
        p.canChooseDirectories = true
        p.allowsMultipleSelection = false
        NSApp.activate(ignoringOtherApps: true)
        return p.runModal() == .OK ? p.url : nil
    }

    // MARK: setup (first run)

    func beginSetup() async {
        step = .welcome
        windows.showSetup()
        let py = toolkit.kit.appendingPathComponent(".tools/bin/python3")
        let r = await Toolkit.exec(py, ["-B", toolkit.kit.appendingPathComponent("lib/organism_common.py").path, "known"],
                                   env: toolkit.environment(), cwd: URL(fileURLWithPath: NSHomeDirectory()), timeout: 30)
        let found = Migration.parseKnown(r.out)
        if !found.isEmpty { step = .existing(found) }
        Task { await self.loadModels() }
    }

    /// Keep an earlier install's organism: its old background agents stop, this app runs it from now on.
    func adopt(_ org: URL) async {
        step = .working("Connecting Turtle to \(Migration.tilde(org))...")
        toolkit.organism = org
        let un = await toolkit.run(["turtle", "uninstall"], timeout: 300)
        let ad = await toolkit.run(["turtle", "adopt"], timeout: 300)
        guard ad.ok else { step = .failed("Turtle couldn't use this folder: \(ad.message)"); return }
        config.organismPath = org.path
        config.createdByApp = false
        config.migratedFrom = org.path
        config.serviceDetail = "earlier agent: \(un.ok ? "removed" : un.message)"
        saveConfig()
        if let own = Migration.ownServer(organism: org) {
            step = .ownServer(own.name, own.url)
        } else {
            let none = await hasNoModel()
            step = none ? .model : .background
        }
    }

    func hasNoModel() async -> Bool {
        let r = await toolkit.run(["model", "status", "--json"], timeout: 60)
        return !(r.out.contains("\"model\""))
    }

    /// A new organism in ~/Turtle, in turtle mode on the local model. carryOn: a setup this app began and left before
    /// a model was chosen continues with that folder (Continue on the welcome step only; never after Start Fresh,
    /// where the saved folder is the one being left behind).
    func createFresh(carryOn: Bool = true) async {
        if carryOn, !config.firstRunDone, config.createdByApp, let p = config.organismPath,
           FileManager.default.fileExists(atPath: p + "/.organism/organism.json") {
            toolkit.organism = URL(fileURLWithPath: p)
            step = .model
            return
        }
        let dir = places.freshOrganism()
        step = .working("Creating your Turtle folder at \(Migration.tilde(dir))...")
        let i = await toolkit.run(["init", dir.path, "--name", "Turtle", "--binder",
                                   "Do what the owner asks, one task at a time, and keep the work in this folder."],
                                  timeout: 300)
        guard i.ok else { step = .failed("The Turtle folder could not be created: \(i.message)"); return }
        toolkit.organism = dir
        let on = await toolkit.run(["turtle", "on", "--local"], timeout: 120)
        guard on.ok else { step = .failed("Turtle could not be switched on: \(on.message)"); return }
        let oc = toolkit.kit.appendingPathComponent(".tools/opencode/opencode")
        if FileManager.default.isExecutableFile(atPath: oc.path) {
            let py = toolkit.kit.appendingPathComponent(".tools/bin/python3")
            _ = await Toolkit.exec(py, ["-B", toolkit.kit.appendingPathComponent("lib/install/local_model.py").path,
                                        "setenv", dir.path, "OPENCODE_BIN", oc.path],
                                   env: toolkit.environment(), cwd: dir, timeout: 60)
        }
        config.organismPath = dir.path
        config.createdByApp = true
        saveConfig()
        step = .model
    }

    func setupModel(_ id: String) async {
        step = .working("Getting the model ready...")
        if await useModel(id) { step = .background } else { step = .model }
    }

    func setupImport() async {
        guard let u = chooseModelFile() else { return }
        step = .working("Setting up your model...")
        if await importModel(u) { step = .background } else { step = .model }
    }

    func finishSetup(notifications: Bool) async {
        let want = nameDraft.trimmingCharacters(in: .whitespacesAndNewlines)     // empty: keep (or go back to) Turtle
        if want.isEmpty ? turtleName != Presenter.defaultName : Presenter.cleanName(want) != turtleName {
            guard await setTurtleName(want) else { return }       // the step says what is wrong; nothing started yet
        }
        step = .working("Starting \(turtleName)...")
        if notifications {
            await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
                Notifier.shared.requestPermission { _ in c.resume() }
            }
        }
        setupItems = [
            SetupItem(id: "folder", text: "Turtle folder ready", state: .done,
                      detail: config.organismPath.map { Migration.tilde(URL(fileURLWithPath: $0)) }),
            SetupItem(id: "load", text: "Loading the model into memory"),
            SetupItem(id: "test", text: "First test answer from the model"),
            SetupItem(id: "service", text: "Starting \(turtleName) in the background"),
            SetupItem(id: "loop", text: "Checking \(turtleName) is running"),
        ]
        await loadModelForSetup()
        setItem("service", .doing)
        if config.startAtLogin {
            apply(await service.enable(toolkit: toolkit, places: places))
        }
        _ = await service.kick(mode: config.serviceMode, toolkit: toolkit)
        setItem("service", .done, detail: config.serviceDetail)
        config.firstRunDone = true
        saveConfig()
        setItem("loop", .doing)
        let runs = await ensureLoopRuns()
        var notRunning: String? = nil            // why, when the toolkit knows (never a bare 'stopped')
        if !runs { notRunning = await toolkit.appState().0?.loopWhy }
        setItem("loop", runs ? .done : .failed,
                detail: runs ? nil : (notRunning.map { "Not running: \($0). Use Start in the menu." }
                                      ?? "It did not answer yet; it is tried again when your Mac next starts, or use Start in the menu."))
        try? await Task.sleep(nanoseconds: 600_000_000)       // the last row is seen ticked before the step changes
        step = .done
        setupItems = []
        startPolling()
    }

    private func setItem(_ id: String, _ st: SetupItem.State, text: String? = nil, progress: Double?? = nil,
                         detail: String?? = nil) {
        guard let i = setupItems.firstIndex(where: { $0.id == id }) else { return }
        setupItems[i].state = st
        if let t = text { setupItems[i].text = t }
        if let p = progress { setupItems[i].progress = p }
        if let d = detail { setupItems[i].detail = d }
    }

    /// Start the chosen model now (`organism model start`: load, then a real 1-token answer), showing the engine's
    /// own progress from `organism turtle loading --json` once a second, so the wait is never a bare spinner.
    func loadModelForSetup() async {
        setItem("load", .doing)
        let clock = Date()
        let watcher = Task { @MainActor in
            while !Task.isCancelled {
                let r = await toolkit.run(["turtle", "loading", "--json"], timeout: 20)
                if Task.isCancelled { break }         // model start has finished: its outcome sets the rows
                let secs = Int(Date().timeIntervalSince(clock))
                if let l = LoadingState.parse(r.out)?.load {
                    let line = Presenter.setupLoadLine(l, seconds: secs)
                    if l.phase == "ready" {
                        setItem("load", .done, text: line.text, progress: .some(nil), detail: .some(nil))
                        setItem("test", .doing)
                    } else if setupItems.first(where: { $0.id == "load" })?.state == .doing {
                        setItem("load", .doing, text: line.text, progress: .some(line.progress), detail: .some(l.detail))
                    }
                } else if setupItems.first(where: { $0.id == "load" })?.state == .doing {
                    setItem("load", .doing, text: "Starting the model · " + Presenter.clock(secs))
                }
                try? await Task.sleep(nanoseconds: 1_000_000_000)
            }
        }
        let r = await toolkit.run(["model", "start"], timeout: 1800)
        watcher.cancel()
        _ = await watcher.value
        if !r.ok && r.message.contains("has no model of its own") {
            // the organism uses a model server of its own (not Turtle's engine): Turtle checks it before each task
            setItem("load", .done, text: "The model server you set up is used (Turtle does not start one)",
                    progress: .some(nil), detail: .some("Turtle checks it answers before each task."))
            setItem("test", .done, text: "First test answer: before the first task", detail: .some(nil))
            return
        }
        if r.ok {
            let loadText = setupItems.first(where: { $0.id == "load" })?.text ?? ""
            setItem("load", .done, text: loadText.contains(" loaded") ? nil : "Model loaded into memory",
                    progress: .some(nil), detail: .some(nil))
            setItem("test", .done, text: "First test answer from the model · " + Presenter.clock(Int(Date().timeIntervalSince(clock))))
        } else {
            let why = r.message.components(separatedBy: "\n").first ?? r.message
            let loaded = setupItems.first(where: { $0.id == "load" })?.state == .done
            setItem(loaded ? "test" : "load", .failed, detail: .some(why))
            if !loaded { setItem("test", .failed, detail: .some("Not tried: the model did not load.")) }
        }
    }

    // MARK: engine problem (DESIGN_ENGINE_FIT_2 C1/C3/C5)

    /// Unsloth Studio's model servers answering on this Mac (`organism model unsloth --json`).
    func loadUnsloth() async {
        guard !preview else { return }
        let r = await toolkit.run(["model", "unsloth", "--json"], timeout: 30)
        unslothServers = r.ok ? UnslothServer.parse(r.out) : []
        // Unsloth Studio itself (its folder or its app), not only the llama.cpp the Unsloth library also installs
        unslothInstalled = !unslothServers.isEmpty || AppModel.unslothApp() != nil
            || FileManager.default.fileExists(atPath: NSHomeDirectory() + "/.unsloth/studio")
    }

    /// Unsloth's app in Applications, if there is one (Unsloth Studio / Unsloth Desktop).
    static func unslothApp() -> URL? {
        for dir in ["/Applications", NSHomeDirectory() + "/Applications"] {
            let names = (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []
            if let n = names.first(where: { $0.lowercased().hasPrefix("unsloth") && $0.hasSuffix(".app") }) {
                return URL(fileURLWithPath: dir).appendingPathComponent(n)
            }
        }
        return nil
    }

    /// Start Unsloth Studio First (F5): open Unsloth's app when it is in Applications, then look again; once its server
    /// answers, Turtle switches to it as Use My Unsloth Server does.
    func startUnslothFirst() async {
        guard !preview else { return }
        if let app = AppModel.unslothApp() { NSWorkspace.shared.open(app) }
        await loadUnsloth()
        if !unslothServers.isEmpty { await useUnsloth(); return }
        showFlash("Unsloth Studio isn't serving a model yet. Open Unsloth Studio, load a model there, then click again.", seconds: 8)
    }

    func engineFix(_ f: EngineFix) async {
        switch f {
        case .chooseModel: chooseModel()
        case .useUnsloth: await useUnsloth()
        case .startUnsloth: await startUnslothFirst()
        case .freeMemory: await retryEngine()
        }
    }

    /// Turtle uses the model Unsloth Studio is serving now (it starts no engine of its own).
    func useUnsloth() async {
        guard !preview, busy == nil else { return }
        busy = "Switching to your Unsloth server..."
        let r = await toolkit.run(["model", "use", "unsloth"], timeout: 120)
        busy = nil
        if r.ok {
            error = nil
            showFlash("\(turtleName) now uses the model in Unsloth Studio. Keep Unsloth Studio open.")
        } else {
            error = "That didn't work: \(r.message)"
        }
        await poll()
        Task { await self.loadModels() }
    }

    /// Show Details for "the model isn't answering": state and why, the current engine log, what Turtle tried.
    func loadModelDetails() async {
        let r = await toolkit.run(["model", "why"], timeout: 60)
        modelDetails = r.ok ? r.out : "Turtle couldn't read the model's state: \(r.message)"
    }

    /// Restart the Model: stop the engine (and a leftover copy of it), start it, wait for a real answer; then the
    /// waiting tasks run at once (not after the 10-minute wait).
    func restartModel() async {
        guard !preview, busy == nil else { return }
        busy = "Restarting the model..."
        let r = await toolkit.run(["model", "restart"], timeout: 1800)
        _ = await toolkit.run(["turtle", "retry-pipe"], timeout: 30)
        busy = nil
        if r.ok { error = nil; modelDetails = nil; showFlash("The model answers again.") } else {
            error = "The model didn't start: \(r.message)"
        }
        await poll()
    }

    /// Try Now: the turtle checks the model again now instead of after its wait (after you fixed something).
    func tryModelNow() async {
        guard !preview else { return }
        let r = await toolkit.run(["turtle", "retry-pipe"], timeout: 30)
        if r.ok { showFlash("\(turtleName) checks the model again now.") } else { error = "That didn't work: \(r.message)" }
        await poll()
    }

    /// Memory was freed: forget the engine problem so Turtle tries the model again now (not after its wait).
    func retryEngine() async {
        guard !preview else { return }
        let r = await toolkit.run(["model", "problem", "clear"], timeout: 30)
        if r.ok { showFlash("\(turtleName) tries the model again.") } else { error = "That didn't work: \(r.message)" }
        await poll()
    }

    // MARK: start fresh (core/turtle/fresh.py: moves, never deletes, into ~/turtle-reset-<UTC>/)

    var homeURL: URL { URL(fileURLWithPath: NSHomeDirectory()) }

    /// What Start Fresh would move, for the confirm sheet.
    func prepareFresh(includeModels: Bool) async {
        guard !preview else { return }
        freshGeneration += 1
        let gen = freshGeneration
        freshPlan = nil
        freshNote = nil
        let r = await toolkit.run(FreshPlan.arguments(go: false, includeModels: includeModels), timeout: 120, cwd: homeURL)
        guard gen == freshGeneration else { return }       // the models box was changed again meanwhile
        if r.ok, let p = FreshPlan.parse(r.out) { freshPlan = p } else {
            freshNote = "Turtle couldn't list what would move: \(r.message.isEmpty ? "no answer" : r.message)"
        }
    }

    /// Stop everything and move it into one backup folder, then show first-run setup. The app's own login item is
    /// unregistered first (the toolkit cannot do that); the toolkit then boots out its agents, stops the loop, the
    /// turn and the engines, and moves the folders. True when the move ran (even if some item could not be moved).
    func startFresh(includeModels: Bool, resetPermissions: Bool) async -> Bool {
        guard !preview, !freshBusy else { return false }
        freshBusy = true
        freshNote = nil
        defer { freshBusy = false }
        timer?.invalidate()
        timer = nil
        stopLive()
        console?.terminate()
        console = nil
        let li = await service.unregisterLoginItem()
        let r = await toolkit.run(FreshPlan.arguments(go: true, includeModels: includeModels), timeout: 900, cwd: homeURL)
        guard let out = FreshPlan.parse(r.out), out.moved != nil || out.ok != nil else {
            freshNote = "Start Fresh didn't work: \(r.timedOut ? "it took too long" : r.message.isEmpty ? "no answer" : r.message)"
            // nothing was moved: put the background run back as it was
            if config.firstRunDone {
                if config.startAtLogin { apply(await service.enable(toolkit: toolkit, places: places)) }
                startPolling()
            }
            config.serviceDetail = "start fresh failed; login item: \(li)"
            saveConfig()
            return false
        }
        if resetPermissions, let id = Bundle.main.bundleIdentifier {
            _ = await Toolkit.exec(URL(fileURLWithPath: "/usr/bin/tccutil"), FreshPlan.permissionsResetArguments(bundleId: id),
                                   env: [:], cwd: homeURL, timeout: 30)
        }
        // app.json moved with the app's folder; the saved organism is forgotten so first-run setup shows (and
        // createFresh does not carry on with the folder just moved away)
        config = AppConfig()
        lastSaved = nil
        toolkit.organism = nil
        state = nil
        stateError = nil
        adoptProblem = nil
        error = nil
        flash = nil
        pendingTask = nil
        models = []
        foundModels = []
        roster = nil
        recommendation = nil
        loops = nil
        artifacts = nil
        artifactsWanted = AppModel.artifactsPage; artifactsMore = false
        folders = nil
        capabilities = nil
        apps = nil
        appsNote = nil
        unslothServers = []
        unslothCheckedFor = nil
        savedName = nil
        nameDraft = ""
        needsApproval = false
        serviceNote = ""
        tab = .now
        snapshotsShown = false
        dnaNote = nil
        dnaHighlight = nil
        dnaAutoTried = nil         // the next turtle gets its first snapshot when it is set up
        saveConfig()
        freshDone = out.outcome(home: homeURL)
        freshPlan = nil
        return true
    }

    /// After the confirm sheet has closed: close Settings and show first-run setup.
    func showSetupAfterFresh() async {
        try? await Task.sleep(nanoseconds: 300_000_000)
        windows.closeSettings()
        await beginSetup()
    }

    // MARK: remove

    func remove(deleteModels: Bool, deleteOrganism: Bool) async {
        busy = "Removing..."
        _ = await service.disable(toolkit: toolkit, mode: config.serviceMode)
        _ = await toolkit.run(["model", "stop"], timeout: 120)
        if deleteModels {
            let d = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent(".local/share/seedling/models")
            try? FileManager.default.trashItem(at: d, resultingItemURL: nil)
        }
        if deleteOrganism, config.createdByApp, let p = config.organismPath {
            try? FileManager.default.trashItem(at: URL(fileURLWithPath: p), resultingItemURL: nil)
        }
        try? FileManager.default.trashItem(at: places.support, resultingItemURL: nil)
        busy = nil
        quit()
    }
}

enum Brand {
    static var name: String { Bundle.main.object(forInfoDictionaryKey: "CFBundleName") as? String ?? "Coherent Turtle" }
}

/// A panel window the model watches without keeping it alive.
struct WeakWindow {
    weak var window: NSWindow?
}
