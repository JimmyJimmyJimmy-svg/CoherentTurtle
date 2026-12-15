import Foundation

/// What `organism turtle app-update hold|release --json` said (core/turtle/app_update.py): the app stops what runs from
/// inside it before Sparkle replaces it, and the new version starts the loop and the engine again.
public struct UpdateHold: Equatable {
    /// release: a hold set by the version before this one was lifted (so this launch follows an update)
    public var released = false
    /// the engine was running when the hold was set (the new version starts it again)
    public var engineWasRunning = false
    /// hold: nothing from the app is still running
    public var ok = true

    public init(released: Bool = false, engineWasRunning: Bool = false, ok: Bool = true) {
        self.released = released; self.engineWasRunning = engineWasRunning; self.ok = ok
    }

    public static func parse(_ out: String) -> UpdateHold {
        guard let start = out.firstIndex(of: "{"),
              let j = try? JSONSerialization.jsonObject(with: Data(out[start...].utf8)) as? [String: Any] else {
            return UpdateHold(ok: false)
        }
        let was = j["was"] as? [String: Any]
        return UpdateHold(released: j["released"] as? Bool ?? false,
                          engineWasRunning: (j["engine_was_running"] as? Bool ?? false)
                              || (was?["engine_was_running"] as? Bool ?? false),
                          ok: j["ok"] as? Bool ?? false)
    }
}
