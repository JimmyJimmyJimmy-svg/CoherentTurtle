import AppKit
import SwiftUI

/// The app icon's turtle inside the windows (Resources/Turtle, drawn by build/make_icons.py): each picture is
/// <name>.png at 1x and <name>-2x.png at 2x pixels, joined into one NSImage so macOS draws the sharp one on every
/// screen. A picture that is missing from the bundle is simply absent; TurtleMark then shows the system symbol.
enum TurtleArt {
    static let crawlFrames = 4
    static let names = ["turtle", "turtle-small"] + (0..<crawlFrames).map { "crawl-\($0)" }

    static let images: [String: NSImage] = {
        var d: [String: NSImage] = [:]
        for n in names {
            var reps: [NSBitmapImageRep] = []
            var points: NSSize?
            for (suffix, scale) in [("", 1), ("-2x", 2)] as [(String, CGFloat)] {
                guard let u = Bundle.main.url(forResource: n + suffix, withExtension: "png", subdirectory: "Turtle"),
                      let data = try? Data(contentsOf: u), let r = NSBitmapImageRep(data: data),
                      r.pixelsWide > 0, r.pixelsHigh > 0 else { continue }
                let s = NSSize(width: CGFloat(r.pixelsWide) / scale, height: CGFloat(r.pixelsHigh) / scale)
                r.size = s
                if points == nil { points = s }
                reps.append(r)
            }
            guard let size = points else { continue }
            let img = NSImage(size: size)
            reps.forEach { img.addRepresentation($0) }
            d[n] = img
        }
        return d
    }()
}

/// The turtle at a given size in points: the app icon's turtle, or the system turtle symbol if the picture is not
/// in the bundle (a development run outside the .app).
struct TurtleMark: View {
    var name = "turtle"
    let size: CGFloat
    var fallbackColor: Color = Brand.teal

    var body: some View {
        if let i = TurtleArt.images[name] {
            Image(nsImage: i).resizable().interpolation(.high).aspectRatio(contentMode: .fit)
                .frame(width: size, height: size)
        } else {
            Image(systemName: "tortoise.fill").font(.system(size: size * 0.62)).foregroundColor(fallbackColor)
                .frame(width: size, height: size)
        }
    }
}
