import AppKit
import SwiftUI
import TurtleCore

@main
struct CoherentTurtleApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @StateObject private var model = AppModel.shared

    var body: some Scene {
        MenuBarExtra {
            PanelView().environmentObject(model)
        } label: {
            MoodIcon(mood: model.mood, paused: model.state?.paused == true)
        }
        .menuBarExtraStyle(.window)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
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
            if let i = args.firstIndex(of: "--smoke"), i + 1 < args.count {
                let ok = await Checks.smoke(report: URL(fileURLWithPath: args[i + 1]))
                exit(ok ? 0 : 1)
            }
            // notifications draw the icon Launch Services has on record: refresh it after an update changed it
            DispatchQueue.global(qos: .utility).async { NSLog("%@", "Coherent Turtle: " + IconRegistration.refreshIfChanged()) }
            Updater.shared.start()
            AppModel.shared.start()
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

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
