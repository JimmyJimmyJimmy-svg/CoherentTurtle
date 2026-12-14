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
                await Checks.renderStates(into: URL(fileURLWithPath: args[i + 1]))
                exit(0)
            }
            if let i = args.firstIndex(of: "--smoke"), i + 1 < args.count {
                let ok = await Checks.smoke(report: URL(fileURLWithPath: args[i + 1]))
                exit(ok ? 0 : 1)
            }
            Updater.shared.start()
            AppModel.shared.start()
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
}
