import AppKit
import Foundation
import TurtleCore

enum SetupStep: Equatable {
    case welcome
    case existing([URL])            // an earlier install runs these organisms
    case model                      // recommended model / use one I have
    case ownServer(String, String)  // migrated organism uses its own model server (name, url)
    case working(String)            // something is being set up (text)
    case background                 // notifications + background
    case done
    case failed(String)
}

@MainActor
final class AppModel: ObservableObject {
    static let shared = AppModel()

    // what the views show
    @Published var state: AppState?
    @Published var error: String?
    @Published var busy: String?
    @Published var flash: String?           // a short confirmation under the task box
    @Published var config = AppConfig()
    @Published var step: SetupStep = .welcome
    @Published var download: DownloadProgress?
    @Published var recommendation: Recommendation?
    @Published var models: [ModelRow] = []
    @Published var serviceNote: String = ""
    @Published var needsApproval = false
    @Published var taskText = ""
    @Published var focusTask = false
    var downloadGeneration = 0

    let places: Places
    let toolkit: Toolkit
    let service = BackgroundService()
    lazy var windows = Windows(model: self)
    private var timer: Timer?
    private var polling = false
    private var console: Process?
    let preview: Bool

    var mood: Mood { Presenter.mood(state, error: error) }

    init(preview: Bool = false, state: AppState? = nil) {
        self.preview = preview
        self.places = Places(appName: Brand.name)
        let env = ProcessInfo.processInfo.environment
        let kit = env["COHERENT_TURTLE_KIT"].map { URL(fileURLWithPath: $0) }
            ?? Bundle.main.resourceURL!.appendingPathComponent("toolkit")
        self.toolkit = Toolkit(kit: kit)
        self.state = state
        if !preview {
            config = AppConfig.load(from: places.config)
            if let p = config.organismPath { toolkit.organism = URL(fileURLWithPath: p) }
        }
    }

    // MARK: start

    func start() {
        Notifier.shared.model = self
        Notifier.shared.setUp()
        if config.firstRunDone, let p = config.organismPath,
           FileManager.default.fileExists(atPath: p + "/.organism/organism.json") {
            serviceNote = config.serviceNote ?? ""
            startPolling()
            Task { await self.refreshBackgroundIfNeeded() }
        } else {
            config.firstRunDone = false
            Task { await self.beginSetup() }
        }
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
        if let s = s { state = s }
        error = err
        var problems: [(cause: String, text: String)] = []
        if let s = s, s.mode == "turtle", s.loopRunning == false, s.paused != true, config.firstRunDone {
            problems.append(("loop", "Turtle stopped running. Open the menu and choose Start Turtle."))
        }
        if let free = freeDiskGB(), free < 3 {
            problems.append(("disk", "Your disk is almost full (\(Int(free)) GB free). Turtle may stop."))
        }
        if let s = s {
            var seen = config.seen
            let posts = NotificationPlanner.plan(s, seen: &seen, appProblems: problems)
            config.seen = seen
            for p in posts { Notifier.shared.post(p) }
            saveConfig(onlyIfChanged: true)
        }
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

    func send() async {
        let t = taskText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        busy = "Sending..."
        let r = await toolkit.ask(t)
        busy = nil
        if r.ok {
            taskText = ""
            flash = state?.now == nil ? "Turtle starts on it now." : "Turtle does this next."
            Task { try? await Task.sleep(nanoseconds: 4_000_000_000); self.flash = nil }
            await poll()
        } else {
            error = "Not sent: \(r.message)"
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
        config.serviceNote = (config.serviceNote ?? "") + "; the login item did not start the loop within \(seconds) s"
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
        busy = "Starting Turtle..."
        let r = await service.kick(mode: config.serviceMode, toolkit: toolkit)
        busy = nil
        if !r.ok {
            let o = await service.enable(toolkit: toolkit, places: places)
            apply(o)
            _ = await service.kick(mode: config.serviceMode, toolkit: toolkit)
        }
        await poll()
    }

    func open(path: String) {
        NSWorkspace.shared.open(URL(fileURLWithPath: path))
    }

    func reveal(path: String) {
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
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
            try? await Task.sleep(nanoseconds: 1_500_000_000)
        }
        let pb = NSPasteboard.general
        pb.clearContents()
        pb.setString(code, forType: .string)
        NSWorkspace.shared.open(URL(string: "http://127.0.0.1:\(port)/")!)
        flash = "Advanced opened in your browser. Paste the sign-in code (copied for you)."
        let count = pb.changeCount
        Task {      // the code does not stay on the clipboard
            try? await Task.sleep(nanoseconds: 90_000_000_000)
            if NSPasteboard.general.changeCount == count { NSPasteboard.general.clearContents() }
        }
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
            serviceNote = await service.disable(toolkit: toolkit, mode: config.serviceMode)
            config.serviceMode = nil
            serviceNote = "Turtle no longer starts when you log in. It starts when you open the app."
        }
        config.startAtLogin = on
        saveConfig()
    }

    func apply(_ o: BackgroundService.Outcome) {
        config.serviceMode = o.mode
        config.serviceNote = o.detail
        serviceNote = o.note
        needsApproval = o.needsApproval
        saveConfig()
    }

    func refreshBackgroundIfNeeded() async {
        if config.startAtLogin, config.serviceMode == nil {
            apply(await service.enable(toolkit: toolkit, places: places))
        }
        if !config.startAtLogin {      // no background service: the loop runs while the app is open
            _ = await service.kick(mode: nil, toolkit: toolkit)
        }
        if config.serviceMode == "login-item" {
            needsApproval = service.loginItemStatus == "requiresApproval"
        }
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
        let r = await toolkit.run(["model", "list", "--json"], timeout: 60)
        if r.ok, let rows = try? JSONDecoder().decode([ModelRow].self, from: Data(r.out.utf8)) { models = rows }
        let rec = await toolkit.run(["model", "recommend", "--json"], timeout: 60)
        if rec.ok { recommendation = try? JSONDecoder().decode(Recommendation.self, from: Data(rec.out.utf8)) }
    }

    /// Download (when needed) and use a model: `organism model use <id>`, progress read from its JSON lines.
    func useModel(_ id: String) async -> Bool {
        guard !preview else { return false }
        download = nil
        downloadGeneration += 1
        let gen = downloadGeneration
        let r = await toolkit.run(["model", "use", id], timeout: 6 * 3600, env: ["SEEDLING_PROGRESS": "json"],
                                  onLine: { line in
                                      if let p = DownloadProgress.parse(line: line) {
                                          Task { @MainActor in if self.downloadGeneration == gen { self.download = p } }
                                      }
                                  })
        downloadGeneration += 1      // late progress lines from this download are dropped
        download = nil
        if !r.ok { error = "The model could not be set up: \(r.message)" }
        await loadModels()
        return r.ok
    }

    /// A model file the person already has: GGUF file or a safetensors folder (never copied).
    func importModel(_ url: URL) async -> Bool {
        guard !preview else { return false }
        let r = await toolkit.run(["model", "import", url.path], timeout: 120)
        guard r.ok else { error = "This model cannot be used: \(r.message)"; return false }
        await loadModels()
        let id = models.first { $0.path == url.path || $0.path == url.resolvingSymlinksInPath().path }?.id
            ?? r.out.range(of: "Use it: organism model use ").map {
                String(r.out[$0.upperBound...].prefix { !$0.isNewline }).trimmingCharacters(in: .whitespaces)
            }
        guard let mid = id, !mid.isEmpty else { error = "The model was added but could not be selected."; return false }
        return await useModel(mid)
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
        step = .working("Moving your Turtle to this app...")
        toolkit.organism = org
        let un = await toolkit.run(["turtle", "uninstall"], timeout: 300)
        let ad = await toolkit.run(["turtle", "adopt"], timeout: 300)
        guard ad.ok else { step = .failed("Your Turtle could not be moved: \(ad.message)"); return }
        config.organismPath = org.path
        config.createdByApp = false
        config.migratedFrom = org.path
        config.serviceNote = "earlier agent: \(un.ok ? "removed" : un.message)"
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

    /// A new organism in ~/Turtle, in turtle mode on the local model.
    func createFresh() async {
        // set up by this app before and left before a model was chosen: carry on with that folder
        if config.createdByApp, let p = config.organismPath,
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
        step = .working("Starting Turtle...")
        if notifications {
            await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
                Notifier.shared.requestPermission { _ in c.resume() }
            }
        }
        if config.startAtLogin {
            apply(await service.enable(toolkit: toolkit, places: places))
        }
        _ = await service.kick(mode: config.serviceMode, toolkit: toolkit)
        config.firstRunDone = true
        saveConfig()
        await ensureLoopRuns()
        step = .done
        startPolling()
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
