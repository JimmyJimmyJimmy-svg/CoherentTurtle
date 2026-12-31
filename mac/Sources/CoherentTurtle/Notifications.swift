import Foundation
import UserNotifications
import TurtleCore

/// Notifications with their actions on the notice itself: a finished task (Show result / New task), a decision
/// (up to three choice buttons + Open), a problem (Open). Decided by TurtleCore.NotificationPlanner.
final class Notifier: NSObject, UNUserNotificationCenterDelegate {
    static let shared = Notifier()
    weak var model: AppModel?
    private var decisionCategories: [String: UNNotificationCategory] = [:]
    private var categoryOrder: [String] = []
    private(set) var authorized: Bool?

    private var center: UNUserNotificationCenter { UNUserNotificationCenter.current() }

    func setUp() {
        center.delegate = self
        registerCategories()
        center.getNotificationSettings { s in
            self.authorized = s.authorizationStatus == .authorized || s.authorizationStatus == .provisional
        }
    }

    func requestPermission(_ done: @escaping (Bool) -> Void) {
        center.requestAuthorization(options: [.alert, .sound, .badge]) { ok, _ in
            self.authorized = ok
            DispatchQueue.main.async { done(ok) }
        }
    }

    private func baseCategories() -> [UNNotificationCategory] {
        let show = UNNotificationAction(identifier: "show", title: "Show result", options: [.foreground])
        let new = UNNotificationAction(identifier: "new", title: "New task", options: [.foreground])
        let open = UNNotificationAction(identifier: "open", title: "Open", options: [.foreground])
        // owner bug test.5: a task that did not finish, and a problem about a task, open What happened in the window
        let story = UNNotificationAction(identifier: "story", title: StoryWords.title, options: [.foreground])
        return [UNNotificationCategory(identifier: "result", actions: [show, new], intentIdentifiers: [], options: []),
                UNNotificationCategory(identifier: "result-failed", actions: [story, new], intentIdentifiers: [],
                                       options: []),
                UNNotificationCategory(identifier: "problem", actions: [open], intentIdentifiers: [], options: []),
                UNNotificationCategory(identifier: "problem-task", actions: [story], intentIdentifiers: [],
                                       options: [])]
    }

    private func registerCategories() {
        center.setNotificationCategories(Set(baseCategories() + Array(decisionCategories.values)))
    }

    func post(_ p: Post, name: String = Presenter.defaultName) {
        let w = NotificationPlanner.words(p, name: name)
        let c = UNMutableNotificationContent()
        c.title = w.title
        c.body = String(w.body.prefix(240))
        c.sound = .default
        var id = UUID().uuidString
        switch p {
        case .finished(let r):
            let bad = NotificationPlanner.opensStory(r)
            c.categoryIdentifier = bad ? "result-failed" : "result"
            c.userInfo = ["kind": "result", "turn": r.turnId, "open": r.open ?? "", "story": bad]
            id = "result-" + r.turnId
            if let img = r.image {        // the picture in the notification (macOS moves the file it is given: a copy)
                let tmp = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".png")
                if (try? FileManager.default.copyItem(at: URL(fileURLWithPath: img), to: tmp)) != nil,
                   let a = try? UNNotificationAttachment(identifier: "picture", url: tmp, options: nil) {
                    c.attachments = [a]
                }
            }
        case .decision(let d):
            let choices = Presenter.choices(d).prefix(3)
            let cat = "decision-" + Notifier.stableId(d.path ?? "")
            var actions = choices.map { UNNotificationAction(identifier: "opt:" + $0.id, title: String($0.label.prefix($0.suggested ? 28 : 40)) + ($0.suggested ? " — suggested" : ""),
                                                             options: []) }
            actions.append(UNNotificationAction(identifier: "open", title: "Open", options: [.foreground]))
            decisionCategories[cat] = UNNotificationCategory(identifier: cat, actions: actions, intentIdentifiers: [],
                                                             options: [])
            categoryOrder.removeAll { $0 == cat }
            categoryOrder.append(cat)
            while categoryOrder.count > 20 { decisionCategories[categoryOrder.removeFirst()] = nil }
            registerCategories()
            c.categoryIdentifier = cat
            c.userInfo = ["kind": "decision", "path": d.path ?? "", "input": d.inputType ?? ""]
            id = "decision-" + (d.path ?? id)
        case .problem(let cause, _, let turn):
            c.categoryIdentifier = turn == nil ? "problem" : "problem-task"
            c.userInfo = ["kind": "problem", "cause": cause, "turn": turn ?? ""]
        case .shared(let s):          // 0.2 M3: Open shows Shared with me in the Turtle window
            c.categoryIdentifier = "problem"
            c.userInfo = ["kind": "shared", "offer": s.offer]
            id = "shared-" + Notifier.stableId(s.offer + "|" + s.phase.rawValue)
        }
        let req = UNNotificationRequest(identifier: id, content: c, trigger: nil)
        // a round trip to the notification service first, so a new category is known before the notice that uses it
        center.getNotificationCategories { _ in
            self.center.add(req) { err in
                if let e = err { NSLog("%@", "Coherent Turtle: notification not shown: \(e.localizedDescription)") }
            }
        }
    }

    /// 0.2 M4: the safety checks stopped running (SafetyLateWatch decides when). Open shows the Safety place.
    func postSafetyStopped() {
        let c = UNMutableNotificationContent()
        c.title = SafetyWords.notifyTitle
        c.body = SafetyWords.help
        c.sound = .default
        c.categoryIdentifier = "problem"
        c.userInfo = ["kind": "safety"]
        let req = UNNotificationRequest(identifier: "safety-stopped", content: c, trigger: nil)
        center.add(req) { err in
            if let e = err { NSLog("%@", "Coherent Turtle: notification not shown: \(e.localizedDescription)") }
        }
    }

    /// The same id for the same decision in every launch (hashValue changes per launch).
    static func stableId(_ s: String) -> String {
        var h: UInt64 = 1469598103934665603
        for b in s.utf8 { h = (h ^ UInt64(b)) &* 1099511628211 }
        return String(h, radix: 16)
    }

    // shown even while the app is in front (it usually is not: it lives in the menu bar)
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound, .list])
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        let info = response.notification.request.content.userInfo
        let kind = info["kind"] as? String ?? ""
        let action = response.actionIdentifier
        Task { @MainActor in
            guard let m = self.model else { completionHandler(); return }
            switch (kind, action) {
            case ("result", "new"):
                m.windows.showPanel(focusTask: true)
            case ("result", _) where action == "story" || info["story"] as? Bool == true:
                if let t = info["turn"] as? String, !t.isEmpty { m.showStory(t) } else { m.windows.showPanel() }
            case ("problem", _) where !(info["turn"] as? String ?? "").isEmpty:
                m.showStory(info["turn"] as? String ?? "")
            case ("result", _):
                if let o = info["open"] as? String, !o.isEmpty { m.open(path: o) } else { m.windows.showPanel() }
            case ("shared", _):
                m.showSharedWithMe()
            case ("safety", _):
                m.showSafety()
            case ("problem", _) where (info["cause"] as? String ?? "").hasPrefix("alert:"):
                m.showSafety()            // 0.2 M4: a safety alert's notice opens the Safety place
            case ("decision", let a) where a.hasPrefix("opt:"):
                let path = info["path"] as? String ?? ""
                let input = info["input"] as? String
                Task { await m.decide(path: path, inputType: input, optionId: String(a.dropFirst(4))) }
            default:
                m.windows.showPanel()
            }
            completionHandler()
        }
    }
}
