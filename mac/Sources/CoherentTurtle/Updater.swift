import Foundation
import Sparkle

/// Sparkle 2 updates. Off until the app's Info.plist carries a feed URL and an EdDSA public key (mac/brand.env; set
/// when the repository is public). Sparkle checks its own signature on each update, so it works with ad-hoc signing.
@MainActor
final class Updater {
    static let shared = Updater()
    private var controller: SPUStandardUpdaterController?

    var enabled: Bool {
        let feed = Bundle.main.object(forInfoDictionaryKey: "SUFeedURL") as? String ?? ""
        let key = Bundle.main.object(forInfoDictionaryKey: "SUPublicEDKey") as? String ?? ""
        return !feed.isEmpty && !key.isEmpty
    }

    func start() {
        guard enabled, controller == nil else { return }
        controller = SPUStandardUpdaterController(startingUpdater: true, updaterDelegate: nil, userDriverDelegate: nil)
    }

    func check() {
        controller?.checkForUpdates(nil)
    }
}
