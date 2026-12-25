import AppKit
import Combine
import SwiftUI

/// The app's few windows, made by hand: first run, settings, and the Turtle window (named after the turtle), which is
/// what a click on the menu-bar turtle shows (StatusItemController; one surface since 0.2.0-test.9).
@MainActor
final class Windows {
    unowned let model: AppModel
    private var setup: NSWindow?
    private var settings: NSWindow?
    private var panel: NSWindow?
    private var live: NSWindow?
    private var asks: NSWindow?
    /// 0.2 M2: the window a received single-file app runs in (one at a time; a new open is a fresh window and view)
    private var jail: NSWindow?
    private let jailCloser = JailWindowCloser()

    init(model: AppModel) { self.model = model }

    private func make<V: View>(_ title: String, _ view: V) -> NSWindow {
        let host = NSHostingController(rootView: view.environmentObject(model))
        let w = NSWindow(contentViewController: host)
        w.title = title
        w.styleMask = [.titled, .closable, .miniaturizable]
        w.isReleasedWhenClosed = false
        Windows.place(w)
        return w
    }

    /// Size the window to its SwiftUI content first, then centre it on the screen it will show on: centring before
    /// the content had a size put the window's left edge at the middle of the screen (UX round 3 M2).
    static func place(_ w: NSWindow) {
        if let v = w.contentViewController?.view {
            let fit = v.fittingSize
            if fit.width > 0 && fit.height > 0 { w.setContentSize(fit) }
        }
        w.center()
        if let vis = (w.screen ?? NSScreen.main)?.visibleFrame, !vis.contains(w.frame) {
            var f = w.frame
            f.origin.x = max(vis.minX, min(f.origin.x, vis.maxX - f.width))
            f.origin.y = max(vis.minY, min(f.origin.y, vis.maxY - f.height))
            w.setFrame(f, display: false)
        }
    }

    private func show(_ w: NSWindow, place: Bool = true) {
        if !w.isVisible && place { Windows.place(w) }
        NSApp.activate(ignoringOtherApps: true)
        w.makeKeyAndOrderFront(nil)
    }

    func showSetup() {
        if setup == nil { setup = make(Brand.name, SetupView()) }
        show(setup!)
    }

    func closeSetup() { setup?.close() }

    func closeSettings() { settings?.close() }

    func showSettings() {
        if settings == nil { settings = make("Settings", SettingsView()) }
        show(settings!)
    }

    /// 0.1.8-test.1: what one send to a frontier model would take out of this Mac, and the yes (Frontier.swift).
    func showAsks() {
        if asks == nil { asks = make("Waiting for Your Yes", RouterAsksWindow()) }
        show(asks!)
    }

    func closeAsks() { asks?.close() }

    /// The running task as it happens (opened from the panel or the feed).
    func showLive() {
        if live == nil { live = make("", LiveView()) }
        live?.title = "\(model.turtleName) at Work"        // the name the person gave their turtle (owner 2026-12)
        model.startLive()
        show(live!)
    }

    /// A received app in its jail (ReceivedAppJail.swift). The previous one is closed first: its page stops.
    func showJail<V: View>(title: String, _ view: V) {
        jail?.close()
        let w = make(title, view)
        w.styleMask.insert(.resizable)
        w.delegate = jailCloser                     // on close the content (and its web view) is dropped
        jail = w
        show(w)
    }

    func closeJail() {
        jail?.close()
        jail = nil
    }

    /// safety: open on the Safety place (0.2 M4); any other opening shows Now / Loops / Artifacts.
    /// snapshots: open on Snapshots (0.2 M5).
    func showPanel(focusTask: Bool = false, safety: Bool = false, snapshots: Bool = false) {
        if !model.config.firstRunDone { showSetup(); return }
        model.safetyShown = safety
        model.snapshotsShown = snapshots && !safety
        // an ordinary window: Quick Look may take the keyboard here without closing it (review M9)
        if panel == nil {
            panel = make("", PanelView().environment(\.inPanelWindow, true))
            // shown on the desktop (Space) where the menu-bar turtle was clicked, also over a full-screen app
            panel?.collectionBehavior = [.moveToActiveSpace, .fullScreenAuxiliary]
        }
        panel?.title = model.turtleName
        model.focusTask = focusTask
        let away = panel!.isVisible && !panel!.isOnActiveSpace
        let under = (!panel!.isVisible || away) && placeUnderStatusItem(panel!)
        show(panel!, place: !under)
    }

    /// The menu-bar turtle's button (StatusItemController): the Turtle window opens just under it.
    weak var statusButton: NSStatusBarButton?

    /// A click on the menu-bar turtle: show the Turtle window under it; a second click while it is in front hides it
    /// (it never hides by itself: a sheet, picker or question taking the keyboard leaves it where it is).
    func togglePanelFromStatusItem() {
        if let p = panel, p.isVisible, NSApp.isActive, p.isKeyWindow || p.attachedSheet?.isKeyWindow == true {
            p.orderOut(nil)
            return
        }
        showPanel()
    }

    /// Whether the Turtle window is on screen (CI ui-check).
    var panelShown: NSWindow? { panel?.isVisible == true ? panel : nil }

    /// Size the window to its content, then put its top edge under the status item, centred on it, inside the screen.
    func placeUnderStatusItem(_ w: NSWindow) -> Bool {
        guard let b = statusButton, let bw = b.window else { return false }
        if let v = w.contentViewController?.view {
            let fit = v.fittingSize
            if fit.width > 0 && fit.height > 0 { w.setContentSize(fit) }
        }
        let r = bw.convertToScreen(b.convert(b.bounds, to: nil))
        var f = w.frame
        f.origin.x = r.midX - f.width / 2
        f.origin.y = r.minY - f.height - 4
        if let vis = (bw.screen ?? NSScreen.main)?.visibleFrame {
            f.origin.x = max(vis.minX + 4, min(f.origin.x, vis.maxX - f.width - 4))
            // the top (title bar, tabs) always on screen; only a window taller than the screen runs off the bottom
            f.origin.y = min(vis.maxY - f.height, max(vis.minY, f.origin.y))
        }
        w.setFrame(f, display: false)
        return true
    }
}

/// The menu-bar turtle (AppKit status item): its picture follows the turtle's mood (MoodIcon's images); a click
/// shows or hides the Turtle window under it.
@MainActor
final class StatusItemController: NSObject {
    let item: NSStatusItem
    unowned let model: AppModel
    private var watch: AnyCancellable?

    init(model: AppModel) {
        self.model = model
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        super.init()
        item.button?.target = self
        item.button?.action = #selector(click)
        item.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
        item.button?.setAccessibilityLabel(Brand.name)
        model.windows.statusButton = item.button
        refresh()
        watch = model.objectWillChange.sink { [weak self] _ in
            Task { @MainActor in self?.refresh() }        // after the change (objectWillChange fires before it)
        }
    }

    func refresh() {
        let icon = MoodIcon(mood: model.mood, paused: model.state?.paused == true)
        item.button?.image = MoodIcon.images[icon.key]
            ?? NSImage(systemSymbolName: icon.fallback, accessibilityDescription: Brand.name)
        item.button?.toolTip = model.turtleName
    }

    /// A click shows or hides the window; a right-click (or Control-click) offers the window and Quit, also before
    /// setup is done (setup has no Quit of its own until something fails).
    @objc func click() {
        let e = NSApp.currentEvent
        if e?.type == .rightMouseUp || e?.modifierFlags.contains(.control) == true {
            let menu = NSMenu()
            let open = NSMenuItem(title: "Open \(model.turtleName)", action: #selector(openWindow), keyEquivalent: "")
            open.target = self
            menu.addItem(open)
            menu.addItem(.separator())
            let quit = NSMenuItem(title: "Quit \(Brand.name)", action: #selector(quit), keyEquivalent: "q")
            quit.target = self
            menu.addItem(quit)
            item.menu = menu
            item.button?.performClick(nil)       // shows the menu under the turtle
            item.menu = nil                       // a left click shows the window again
            return
        }
        model.windows.togglePanelFromStatusItem()
    }

    @objc func openWindow() { model.windows.showPanel() }

    @objc func quit() { model.quit() }
}

/// Draws a view into a PNG without the screen (CI screenshots of every window state; no screen-recording grant).
@MainActor
enum Snapshot {
    /// pixels per point of the PNGs (1 = what a CI runner's screen gives; 2 = Retina, set by --scale 2)
    static var scale: CGFloat = 1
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
        // the bitmap is sized in pixels (points x scale) and told its size in points, so the view draws at that scale
        // whatever the runner's screen is
        guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int((host.bounds.width * scale).rounded()),
                                         pixelsHigh: Int((host.bounds.height * scale).rounded()), bitsPerSample: 8,
                                         samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                                         bytesPerRow: 0, bitsPerPixel: 0)
        else { w.orderOut(nil); return (nil, 0) }
        rep.size = host.bounds.size
        host.cacheDisplay(in: host.bounds, to: rep)
        w.orderOut(nil)
        var colours = Set<UInt32>()
        let stepPx = max(1, Int(6 * scale))
        for y in stride(from: 0, to: rep.pixelsHigh, by: stepPx) {
            for x in stride(from: 0, to: rep.pixelsWide, by: stepPx) {
                guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) else { continue }
                let r = UInt32(c.redComponent * 255), g = UInt32(c.greenComponent * 255)
                let b = UInt32(c.blueComponent * 255)
                colours.insert((r << 16) | (g << 8) | b)
            }
        }
        return (rep.representation(using: .png, properties: [:]), colours.count)
    }
}
