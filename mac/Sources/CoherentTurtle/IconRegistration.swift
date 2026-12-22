import AppKit
import CoreServices
import Foundation

/// Notifications, the Dock and Finder draw the app's icon from what Launch Services has on record for the bundle.
/// An update installed in place (Sparkle, or a newer copy dragged over the old one) can leave the FIRST version's
/// icon on record, so notifications kept the old icon after the icon changed (owner 2026-12-22). When this copy of
/// the app (version + icon files) differs from the one registered last time, register it again with Launch Services.
/// A plain enum (Xcode 16: View types are main-actor; this runs on a background queue).
enum IconRegistration {
    static let key = "iconRegisteredFor"

    /// version + build + size and date of the icon files: changes whenever a new icon ships
    static func fingerprint(bundle: Bundle = .main) -> String {
        let info = bundle.infoDictionary ?? [:]
        var parts = [info["CFBundleShortVersionString"] as? String ?? "?", info["CFBundleVersion"] as? String ?? "?"]
        let res = bundle.bundleURL.appendingPathComponent("Contents/Resources")
        for name in ["AppIcon.icns", "Assets.car"] {
            let a = try? FileManager.default.attributesOfItem(atPath: res.appendingPathComponent(name).path)
            let size = (a?[.size] as? NSNumber)?.int64Value ?? -1
            let date = (a?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
            parts.append("\(name):\(size):\(Int(date))")
        }
        return parts.joined(separator: "|")
    }

    /// Called once at launch (not in the CI render/smoke modes' screenshots). Returns what it did, for the log.
    @discardableResult
    static func refreshIfChanged(defaults: UserDefaults = .standard, bundle: Bundle = .main) -> String {
        let fp = fingerprint(bundle: bundle)
        if defaults.string(forKey: key) == fp { return "icon registration current" }
        let url = bundle.bundleURL
        // registering again is the documented step; the bundle itself is never modified (macOS 13+ App Management
        // may refuse or ask when an app changes an app bundle; check round test.2)
        let status = LSRegisterURL(url as CFURL, true)       // true = register again even if already known
        if status == noErr { defaults.set(fp, forKey: key) }
        return "icon registered again (status \(status))"
    }

    /// What the system shows as this app's icon (the picture notifications use), as PNG data. For the CI check.
    static func systemIconPNG(bundle: Bundle = .main, px: Int = 256) -> Data? {
        let img = NSWorkspace.shared.icon(forFile: bundle.bundleURL.path)
        guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                                         samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                         colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { return nil }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        img.draw(in: NSRect(x: 0, y: 0, width: px, height: px))
        NSGraphicsContext.restoreGraphicsState()
        return rep.representation(using: .png, properties: [:])
    }
}
