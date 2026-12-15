import AppKit
import Foundation
import Sparkle
import TurtleCore

/// Updates through Sparkle 2: "Check for Updates..." in the panel's ... menu and in Settings, an automatic check once a
/// day, Sparkle's own window with the release notes and Install and Relaunch. Off when the app's Info.plist has no feed
/// URL or EdDSA public key (mac/brand.env).
///
/// Sparkle checks every update against the EdDSA key built into this app before it replaces anything, so updates work
/// for an ad-hoc signed app (Sparkle 2.10.1 SUUpdateValidator: same EdDSA key = valid even when the Apple code
/// signature changes, which it does for every ad-hoc build), and its installer removes the download mark from the new
/// copy, so macOS does not ask "Open Anyway" again.
///
/// The toolkit, its Python, OpenCode and the model engine run from inside the app, so before Sparkle swaps the app
/// folder the loop, the running task and the engine are stopped and kept stopped (`organism turtle app-update hold`);
/// the new version releases them when it opens (AppModel.afterUpdate). The Turtle folder, the models and the settings
/// live outside the app and are not touched.
@MainActor
final class Updater: NSObject, ObservableObject, SPUUpdaterDelegate {
    static let shared = Updater()
    private var controller: SPUStandardUpdaterController?
    private let driverDelegate = UserDriverDelegate()

    /// a newer version Sparkle found ("0.1.2"); the ... menu then says Update Available
    @Published var available: String?
    /// one line for Settings when something went wrong (no answer from the update server, a refused download)
    @Published var problem: String?

    /// an update is downloaded and unpacked: if the app quits now, Sparkle installs it on the way out
    private var ready = false
    private var held = false

    // GitHub's Mac runner (mac-app.yml, job update-test): check at once, install a downloaded update at once
    private let checkNow = CommandLine.arguments.contains("--update-check-now")
    private let installNow = CommandLine.arguments.contains("--update-install-now")

    var enabled: Bool {
        let feed = Bundle.main.object(forInfoDictionaryKey: "SUFeedURL") as? String ?? ""
        let key = Bundle.main.object(forInfoDictionaryKey: "SUPublicEDKey") as? String ?? ""
        return !feed.isEmpty && !key.isEmpty
    }

    /// "0.1.1 (52)"
    static var versionLine: String {
        let v = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
        let b = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?"
        return "\(v) (\(b))"
    }

    static var build: String { Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "" }

    var automaticallyChecks: Bool {
        get { controller?.updater.automaticallyChecksForUpdates
                ?? (Bundle.main.object(forInfoDictionaryKey: "SUEnableAutomaticChecks") as? Bool ?? false) }
        set {
            objectWillChange.send()
            controller?.updater.automaticallyChecksForUpdates = newValue
        }
    }

    var lastCheck: Date? { controller?.updater.lastUpdateCheckDate }

    func start() {
        guard enabled, controller == nil else { return }
        driverDelegate.owner = self
        controller = SPUStandardUpdaterController(startingUpdater: true, updaterDelegate: self,
                                                  userDriverDelegate: driverDelegate)
        if checkNow { controller?.updater.checkForUpdatesInBackground() }
    }

    func check() {
        guard let c = controller else { return }
        problem = nil
        NSApp.activate(ignoringOtherApps: true)        // a menu-bar app: bring Sparkle's window to the front
        c.checkForUpdates(nil)
    }

    /// Stop everything running from inside the app and keep it stopped while the app is replaced. Done once per
    /// update; `maxSec` bounds how long the loop stays off if the update never finishes.
    func holdForUpdate(maxSec: Int) async {
        guard !held else { return }
        held = true
        let m = AppModel.shared
        m.stopLive()
        m.console?.terminate()
        m.console = nil
        let r = await m.toolkit.run(["turtle", "app-update", "hold", "--max-sec", String(maxSec), "--json"], timeout: 90)
        let h = UpdateHold.parse(r.out)
        let out = String(r.out.replacingOccurrences(of: "\n", with: " ").prefix(1500))
        let err = String(r.err.prefix(300))
        NSLog("%@", "Coherent Turtle update: hold exit \(r.code) ok \(h.ok) engine_was_running \(h.engineWasRunning) \(out) \(err)")
    }

    /// The update did not happen after the hold (the person cancelled the password prompt, Sparkle or macOS refused
    /// the new copy): lift the hold at once and start the loop (and the engine) again, instead of leaving Turtle off
    /// until the hold expires. A later Install holds again.
    func resumeAfterFailedUpdate() async {
        guard held else { return }
        held = false
        ready = false
        let m = AppModel.shared
        let rel = UpdateHold.parse(await m.toolkit.run(["turtle", "app-update", "release", "--json"], timeout: 60).out)
        _ = await m.service.kick(mode: m.config.serviceMode, toolkit: m.toolkit)
        if rel.engineWasRunning { _ = await m.toolkit.run(["model", "start"], timeout: 1800) }
        NSLog("%@", "Coherent Turtle update: did not install; hold released (\(rel.released)), loop started again")
    }

    /// The app is quitting with an update ready: Sparkle installs it on the way out, so stop what runs from the app
    /// first. The hold is short: nothing relaunches the app, and launchd starts the loop from the new copy after it.
    var needsHoldOnQuit: Bool { ready && !held }

    // MARK: SPUUpdaterDelegate (Sparkle calls these on the main thread)

    func updater(_ updater: SPUUpdater, didFindValidUpdate item: SUAppcastItem) {
        available = item.displayVersionString
        problem = nil
    }

    func updaterDidNotFindUpdate(_ updater: SPUUpdater) {
        available = nil
        problem = nil
    }

    func updater(_ updater: SPUUpdater, didExtractUpdate item: SUAppcastItem) {
        ready = true
    }

    func updater(_ updater: SPUUpdater, didAbortWithError error: Error) {
        let e = error as NSError
        if held { Task { @MainActor in await self.resumeAfterFailedUpdate() } }
        // SUNoUpdateError 1001 (nothing newer) and SUInstallationCanceledError 4007 (the person cancelled) are no problem
        if e.domain == SUSparkleErrorDomain && (e.code == 1001 || e.code == 4007) { return }
        problem = "The last update didn't work: \(e.localizedDescription)"
    }

    func userDidCancelDownload(_ updater: SPUUpdater) {
        if held { Task { @MainActor in await self.resumeAfterFailedUpdate() } }
    }

    /// Install and Relaunch: Sparkle waits for the hold before it quits the app and replaces it.
    func updater(_ updater: SPUUpdater, shouldPostponeRelaunchForUpdate item: SUAppcastItem,
                 untilInvokingBlock installHandler: @escaping () -> Void) -> Bool {
        guard !held else { return false }
        Task { @MainActor in
            await self.holdForUpdate(maxSec: 900)
            installHandler()
        }
        return true
    }

    /// An update downloaded in the background (when "Automatically download and install updates" is on): Sparkle
    /// installs it when the app quits (AppDelegate holds first). On the CI runner (--update-install-now) it is
    /// installed at once, through the same hold.
    func updater(_ updater: SPUUpdater, willInstallUpdateOnQuit item: SUAppcastItem,
                 immediateInstallationBlock immediateInstallHandler: @escaping () -> Void) -> Bool {
        ready = true
        available = item.displayVersionString
        guard installNow else { return false }
        Task { @MainActor in
            await self.holdForUpdate(maxSec: 900)
            immediateInstallHandler()
        }
        return true
    }

    // MARK: the standard window's gentle reminders (a menu-bar app has no Dock icon to badge)

    fileprivate func willShow(_ item: SUAppcastItem) {
        available = item.displayVersionString
    }

    /// Sparkle's window closed (installed, skipped, Remind Me Later): the ... menu says Check for Updates again until
    /// the next check finds the version again.
    fileprivate func sessionEnded() {
        if !ready { available = nil }
    }
}

/// Sparkle's standard window for a menu-bar app: scheduled checks show the window without taking focus from what the
/// person is doing, and the ... menu says Update Available until it is dealt with.
final class UserDriverDelegate: NSObject, SPUStandardUserDriverDelegate {
    weak var owner: Updater?

    var supportsGentleScheduledUpdateReminders: Bool { true }

    func standardUserDriverShouldHandleShowingScheduledUpdate(_ update: SUAppcastItem,
                                                             andInImmediateFocus immediateFocus: Bool) -> Bool {
        true
    }

    func standardUserDriverWillHandleShowingUpdate(_ handleShowingUpdate: Bool, forUpdate update: SUAppcastItem,
                                                   state: SPUUserUpdateState) {
        let o = owner
        Task { @MainActor in o?.willShow(update) }
    }

    func standardUserDriverWillFinishUpdateSession() {
        let o = owner
        Task { @MainActor in o?.sessionEnded() }
    }
}
