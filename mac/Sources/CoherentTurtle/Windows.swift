import AppKit
import SwiftUI

/// The app's few windows, made by hand (the menu-bar panel is SwiftUI's MenuBarExtra): first run, settings, and a
/// "Turtle" window with the same panel for notification clicks.
@MainActor
final class Windows {
    unowned let model: AppModel
    private var setup: NSWindow?
    private var settings: NSWindow?
    private var panel: NSWindow?
    private var live: NSWindow?

    init(model: AppModel) { self.model = model }

    private func make<V: View>(_ title: String, _ view: V) -> NSWindow {
        let host = NSHostingController(rootView: view.environmentObject(model))
        let w = NSWindow(contentViewController: host)
        w.title = title
        w.styleMask = [.titled, .closable, .miniaturizable]
        w.isReleasedWhenClosed = false
        w.center()
        return w
    }

    private func show(_ w: NSWindow) {
        if !w.isVisible { w.layoutIfNeeded(); w.center() }   // centre after SwiftUI has sized the content
        NSApp.activate(ignoringOtherApps: true)
        w.makeKeyAndOrderFront(nil)
    }

    func showSetup() {
        if setup == nil { setup = make("Welcome to \(Brand.name)", SetupView()) }
        show(setup!)
    }

    func closeSetup() { setup?.close() }

    func showSettings() {
        if settings == nil { settings = make("Turtle Settings", SettingsView()) }
        show(settings!)
    }

    /// The running task as it happens (opened from the panel or the feed).
    func showLive() {
        if live == nil { live = make("Turtle at Work", LiveView()) }
        model.startLive()
        show(live!)
    }

    func showPanel(focusTask: Bool = false) {
        if !model.config.firstRunDone { showSetup(); return }
        if panel == nil { panel = make("Turtle", PanelView()) }
        model.focusTask = focusTask
        show(panel!)
    }
}

/// Draws a view into a PNG without the screen (CI screenshots of every window state; no screen-recording grant).
@MainActor
enum Snapshot {
    /// PNG bytes and how many distinct colours a coarse sample of the image has (a blank drawing has one or two).
    static func png<V: View>(_ view: V, model: AppModel, dark: Bool, size: CGSize? = nil) async -> (Data?, Int) {
        let host = NSHostingView(rootView: view.environmentObject(model))
        let fit = size ?? host.fittingSize
        host.frame = NSRect(origin: .zero, size: fit)
        // on screen but nearly transparent: a window far off screen may never be drawn
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: fit.width, height: fit.height),
                         styleMask: [.borderless], backing: .buffered, defer: false)
        w.alphaValue = 0.01
        w.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        w.backgroundColor = dark ? NSColor(white: 0.16, alpha: 1) : NSColor(white: 0.97, alpha: 1)
        w.contentView = host
        w.orderFrontRegardless()
        host.layoutSubtreeIfNeeded()
        try? await Task.sleep(nanoseconds: 400_000_000)       // one layout and draw pass
        host.layoutSubtreeIfNeeded()
        guard let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { w.orderOut(nil); return (nil, 0) }
        host.cacheDisplay(in: host.bounds, to: rep)
        w.orderOut(nil)
        var colours = Set<UInt32>()
        for y in stride(from: 0, to: rep.pixelsHigh, by: 6) {
            for x in stride(from: 0, to: rep.pixelsWide, by: 6) {
                guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) else { continue }
                let r = UInt32(c.redComponent * 255), g = UInt32(c.greenComponent * 255)
                let b = UInt32(c.blueComponent * 255)
                colours.insert((r << 16) | (g << 8) | b)
            }
        }
        return (rep.representation(using: .png, properties: [:]), colours.count)
    }
}
