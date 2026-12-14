import Foundation
import ServiceManagement
import TurtleCore

/// How the turtle keeps running when the app's window is closed and after a log-in: a login item (SMAppService
/// agents shipped inside the app), or, when macOS refuses that, the toolkit's own LaunchAgent plist
/// (`organism turtle install`, the path proven on the owner's Mac). The loop itself is the toolkit's.
@MainActor
final class BackgroundService {
    static let loopPlist = "to.organism.turtle.app.loop.plist"
    static let ensurePlist = "to.organism.turtle.app.ensure.plist"
    static let loopLabel = "to.organism.turtle.app.loop"

    struct Outcome {
        var mode: String?          // "login-item" | "launch-agent" | nil (not running in the background)
        var note: String           // one sentence for the person
        var needsApproval = false
        var detail: String = ""    // what was tried (the smoke report and "Send report" read it)
    }

    private var loop: SMAppService { SMAppService.agent(plistName: Self.loopPlist) }
    private var ensure: SMAppService { SMAppService.agent(plistName: Self.ensurePlist) }

    static func describe(_ s: SMAppService.Status) -> String {
        switch s {
        case .notRegistered: return "notRegistered"
        case .enabled: return "enabled"
        case .requiresApproval: return "requiresApproval"
        case .notFound: return "notFound"
        @unknown default: return "unknown(\(s.rawValue))"
        }
    }

    var loginItemStatus: String { Self.describe(loop.status) }

    /// Turn background running on for this organism. Tries the login item first, then the plist.
    func enable(toolkit: Toolkit, places: Places, forcePlist: Bool = false) async -> Outcome {
        var detail: [String] = []
        if !forcePlist && ProcessInfo.processInfo.environment["COHERENT_TURTLE_FORCE_PLIST"] != "1" {
            do {
                try loop.register()
                try ensure.register()
                let st = loop.status
                detail.append("SMAppService register ok, status \(Self.describe(st))")
                if st == .enabled {
                    return Outcome(mode: "login-item", note: "Turtle runs in the background and starts when you log in.",
                                   detail: detail.joined(separator: "; "))
                }
                if st == .requiresApproval {
                    return Outcome(mode: "login-item",
                                   note: "One more step: macOS needs your OK to let Turtle run in the background. "
                                       + "Click Open Login Items, then switch on Coherent Turtle.",
                                   needsApproval: true, detail: detail.joined(separator: "; "))
                }
            } catch {
                detail.append("SMAppService register failed: \(error.localizedDescription)")
            }
            try? await loop.unregister()
            try? await ensure.unregister()
        } else {
            detail.append("login item skipped (launch agent asked for)")
        }
        // fallback: the toolkit's own agent (~/Library/LaunchAgents/to.organism.turtle.<id>.plist), toolkit in the app
        let r = await toolkit.run(["turtle", "install"], timeout: 300)
        detail.append("organism turtle install: exit \(r.code) \(r.message)")
        if r.ok {
            return Outcome(mode: "launch-agent", note: "Turtle runs in the background and starts when you log in.",
                           detail: detail.joined(separator: "; "))
        }
        return Outcome(mode: nil, note: "Turtle could not start in the background: \(r.message)",
                       detail: detail.joined(separator: "; "))
    }

    func disable(toolkit: Toolkit, mode: String?) async -> String {
        var out: [String] = []
        if mode == "login-item" || mode == nil {
            do { try await loop.unregister(); out.append("login item removed") } catch {
                out.append("login item: \(error.localizedDescription)")
            }
            try? await ensure.unregister()
        }
        if mode == "launch-agent" || mode == nil {
            let r = await toolkit.run(["turtle", "uninstall"], timeout: 300)
            out.append("launch agent: \(r.ok ? "removed" : r.message)")
        }
        return out.joined(separator: "; ")
    }

    /// Start Fresh: the app's own login item (both SMAppService agents) goes first, whatever the saved mode says;
    /// the toolkit's own agents are booted out by `turtle start-fresh --go`.
    func unregisterLoginItem() async -> String {
        var out: [String] = []
        for (name, s) in [("loop", loop), ("ensure", ensure)] where s.status != .notRegistered {
            do { try await s.unregister(); out.append("\(name) login item removed") } catch {
                out.append("\(name) login item: \(error.localizedDescription)")
            }
        }
        return out.isEmpty ? "no login item" : out.joined(separator: "; ")
    }

    /// Start the loop now (after setup, or from "Start Turtle").
    func kick(mode: String?, toolkit: Toolkit) async -> CommandResult {
        if mode == "login-item" {
            let lc = URL(fileURLWithPath: "/bin/launchctl")
            return await Toolkit.exec(lc, ["kickstart", "gui/\(getuid())/\(Self.loopLabel)"], env: [:],
                                      cwd: URL(fileURLWithPath: "/"), timeout: 30)
        }
        return await toolkit.run(["turtle", "ensure"], timeout: 120)
    }

    func openLoginItemsSettings() {
        SMAppService.openSystemSettingsLoginItems()
    }
}
