import AppKit
import SwiftUI
import TurtleCore

@main
struct CoherentTurtleApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @StateObject private var model = AppModel.shared

    /// owner 2026-12-25 ("The menu-bar app and the expanded window need to be identical... I don't know why we have
    /// them as separate"): one surface. The menu-bar turtle is an AppKit status item (StatusItemController) whose
    /// click shows the Turtle window under it: an ordinary window, so sheets, pickers and questions stay up (the old
    /// MenuBarExtra popover closed whenever one of them took the keyboard, which is why the two surfaces existed).
    /// SwiftUI needs a scene: an empty Settings scene, never shown (no app menu: LSUIElement).
    var body: some Scene {
        Settings { EmptyView() }
            .commands {
                // Cmd-, opens the real Settings window (never the empty scene)
                CommandGroup(replacing: .appSettings) {
                    Button("Settings...") { model.windows.showSettings() }.keyboardShortcut(",", modifiers: .command)
                }
            }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    /// the menu-bar turtle (made after the CI-only modes, which quit before it)
    @MainActor static var statusItem: StatusItemController?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let args = CommandLine.arguments
        Task { @MainActor in
            // CI only: draw every window state to PNGs, or run the launch check, then quit
            if let i = args.firstIndex(of: "--render-states"), i + 1 < args.count {
                // --scale 2: Retina pixels (the site's screenshots); --picture FILE: a real picture for the
                // picture states instead of the drawn stand-in
                if let s = args.firstIndex(of: "--scale"), s + 1 < args.count, let v = Double(args[s + 1]), v >= 1, v <= 4 {
                    Snapshot.scale = CGFloat(v)
                }
                var picture: URL? = nil
                if let p = args.firstIndex(of: "--picture"), p + 1 < args.count { picture = URL(fileURLWithPath: args[p + 1]) }
                await Checks.renderStates(into: URL(fileURLWithPath: args[i + 1]), picture: picture)
                exit(0)
            }
            // 0.2 M2: the received-app jail: no WebRTC (page, frame element, window[0]) and no network
            if let i = args.firstIndex(of: "--jail-check"), i + 1 < args.count {
                let ok = await Checks.jailCheck(report: URL(fileURLWithPath: args[i + 1]))
                exit(ok ? 0 : 1)
            }
            // 0.2.0-test.9: one surface, visible Share, Settings > Password, pressed as a person and VoiceOver would
            if let i = args.firstIndex(of: "--ui-check"), i + 1 < args.count {
                let ok = await Checks.uiCheck(report: URL(fileURLWithPath: args[i + 1]))
                exit(ok ? 0 : 1)
            }
            if let i = args.firstIndex(of: "--smoke"), i + 1 < args.count {
                let ok = await Checks.smoke(report: URL(fileURLWithPath: args[i + 1]))
                exit(ok ? 0 : 1)
            }
            AppDelegate.statusItem = StatusItemController(model: AppModel.shared)
            // notifications draw the icon Launch Services has on record: refresh it after an update changed it
            DispatchQueue.global(qos: .utility).async { NSLog("%@", "Coherent Turtle: " + IconRegistration.refreshIfChanged()) }
            Updater.shared.start()
            AppModel.shared.start()
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    /// Opening the app again while it runs (Finder, Launchpad, Spotlight) shows the Turtle window under the
    /// menu-bar turtle, or setup when it is not set up yet.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        Task { @MainActor in AppModel.shared.windows.showPanel() }      // showPanel shows setup before first run
        return false                                                     // nothing else for macOS to do
    }

    /// Quitting with a downloaded update: Sparkle installs it as the app quits, so first stop what runs from inside
    /// the app (the loop, the task, the engine) for a short while; launchd starts the loop from the new copy after.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        AppModel.shared.stopNetworkHelper()
        guard Updater.shared.needsHoldOnQuit else { return .terminateNow }
        Task { @MainActor in
            await Updater.shared.holdForUpdate(maxSec: 180)
            NSApp.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }
}
