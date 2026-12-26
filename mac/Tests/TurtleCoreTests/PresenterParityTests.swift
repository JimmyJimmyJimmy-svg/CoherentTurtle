import Foundation
import XCTest
@testable import TurtleCore

/// The shared parity cases (tests/parity/presenter.json): the Windows app's C# core (win/TurtleCore.Tests/Parity.cs)
/// runs the same file. Both must give each case's `expect`, so the two apps decide and say the same things.
/// machine_word cases say "this Mac" here and "this PC" on Windows.
final class PresenterParityTests: XCTestCase {
    static let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("tests/parity/presenter.json")

    func data(_ v: Any?) -> Data? {
        guard let v = v, !(v is NSNull) else { return nil }
        return try? JSONSerialization.data(withJSONObject: v, options: [.fragmentsAllowed])
    }
    func dec<T: Decodable>(_ t: T.Type, _ v: Any?) -> T? { data(v).flatMap { try? JSONDecoder().decode(T.self, from: $0) } }
    func str(_ i: [String: Any], _ k: String) -> String? { i[k] as? String }
    func num(_ i: [String: Any], _ k: String) -> Double? { (i[k] as? NSNumber)?.doubleValue }

    func moodWord(_ m: Mood) -> String { m.rawValue }

    func actWord(_ x: ArtifactAct) -> String {
        switch x {
        case .open: return "open"
        case .preview: return "preview"
        case .reveal: return "reveal"
        case .remove: return "remove"
        case .jail: return "jail"
        case .details: return "details"
        case .save: return "save"
        case .use: return "use"
        case .delete: return "delete"
        case .share: return "share"
        case .shareStatus: return "shareStatus"
        }
    }
    func loop(_ i: [String: Any]) -> TurtleLoop { dec(TurtleLoop.self, i["loop"])! }
    /// The case's clock: a fixed offset from UTC in minutes and whether times are 12-hour (en_US) or 24-hour (en_GB).
    func cal(_ i: [String: Any]) -> Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(secondsFromGMT: Int(num(i, "tz_minutes") ?? 0) * 60)!
        c.locale = Locale(identifier: (i["twelve"] as? Bool) == true ? "en_US" : "en_GB")
        return c
    }
    func run(_ fn: String, _ i: [String: Any]) throws -> Any? {
        let name = str(i, "name") ?? Presenter.defaultName
        let now = Presenter.date(str(i, "now")) ?? Date()
        let state: AppState? = (i["state"] is NSNull || i["state"] == nil) ? nil
            : try AppState.decode(data(i["state"])!)
        switch fn {
        case "headline": return Presenter.headline(state, error: str(i, "error"))
        case "mood": return moodWord(Presenter.mood(state, error: str(i, "error")))
        case "pill": return Presenter.pill(Mood(rawValue: str(i, "mood")!)!, paused: (i["paused"] as? Bool)!)
        case "waitingText": return Presenter.waitingText(dec(AppState.WaitingOn.self, i["waiting_on"])!, name: name)
        case "requestMeta":
            return Presenter.requestMeta(dec(AppState.Request.self, i["request"])!,
                                         waitingOn: dec(AppState.WaitingOn.self, i["waiting_on"]), now: now, name: name)
        case "activityItems": return Presenter.activityItems(state)
        case "cleanName": return Presenter.cleanName(str(i, "raw"))
        case "oneLine": return Presenter.oneLine(str(i, "s")!, max: Int(num(i, "max")!))
        case "duration": return Presenter.duration(seconds: num(i, "seconds"))
        case "outcomeText": return Presenter.outcomeText(str(i, "outcome"))
        case "friendlyName": return Presenter.friendlyName(str(i, "raw")!)
        case "ago": return Presenter.ago(str(i, "iso"), now: now)
        case "openLabel": return Presenter.openLabel(dec(AppState.TurnResult.self, i["result"])!)
        case "choices": return Presenter.choices(dec(AppState.Decision.self, i["decision"])!).map { [$0.id, $0.label, $0.suggested] }
        case "mayBeStop": return Presenter.mayBeStop(str(i, "text")!)
        case "canAbandon": return Presenter.canAbandon(dec(AppState.Request.self, i["request"])!)
        case "sentence": return Presenter.sentence(str(i, "s")!)
        case "clock": return Presenter.clock(num(i, "seconds").map { Int($0) })
        case "timeLeft": return Presenter.timeLeft(num(i, "seconds")!)
        case "spendLine": return Presenter.spendLine(state!)
        case "shownFiles": return Presenter.shownFiles(dec(AppState.TurnResult.self, i["result"])!)
        case "safetyBadge": return SafetyRules.badge(state?.safety).map { [$0.count, $0.critical] as [Any] }
        case "loopEvery": return LoopSchedule.minutes(Int(num(i, "minutes")!)).every
        case "loopWords": return LoopSchedule.minutes(Int(num(i, "minutes")!)).words
        case "loopMade": return Presenter.loopMade(str(i, "words")!, name: name)
        case "loopAddArguments":
            return Toolkit.loopAddArguments(every: str(i, "every")!, name: str(i, "name"), task: str(i, "task")!,
                                            notify: (i["notify"] as? Bool) ?? true)
        case "decideArguments":
            return Toolkit.decideArguments(path: str(i, "path")!, inputType: str(i, "input_type"), optionId: str(i, "option")!)
        case "abandonArguments": return Toolkit.abandonArguments(id: str(i, "id")!, reason: str(i, "reason"))
        case "jsonCandidates": return Toolkit.jsonCandidates(str(i, "out")!)
        case "loopNext": return Presenter.loopNext(loop(i), now: now, calendar: cal(i))
        case "loopLast": return Presenter.loopLast(loop(i), now: now, calendar: cal(i))
        case "loopTitle": return loop(i).title
        case "loopScheduleWords": return loop(i).scheduleWords
        case "loopScheduleEvery": return LoopSchedule(loop(i))?.every
        case "shownSchedule": return Presenter.shownSchedule(str(i, "words")!, calendar: cal(i))
        case "parseClock": return Presenter.parseClock(str(i, "s")!).map { [$0.hour, $0.minute] }
        case "size": return Presenter.size(Int64(num(i, "bytes")!))
        case "runNowText": return Presenter.runNowText(dec(LoopReply.self, i["reply"]), name: name)
        case "loopEditArguments":
            return Toolkit.loopEditArguments(id: str(i, "id")!, name: str(i, "name"), every: str(i, "every"),
                                             on: i["on"] as? Bool, notify: i["notify"] as? Bool, task: str(i, "task"))
        case "liveTitle": return Presenter.liveTitle(dec(LiveState.self, i["live"])!)
        case "liveMeta": return Presenter.liveMeta(dec(LiveState.self, i["live"])!)
        case "contextLine": return Presenter.contextLine(dec(LiveState.self, i["live"])!)
        case "liveActivity":
            let a = Presenter.activity(dec(LiveState.self, i["live"])!, name: name)
            return [a.text, a.stalled] as [Any]
        case "modelLine":
            return Presenter.modelLine(dec(LiveState.ModelActivity.self, i["model"])!).map { [$0.text, $0.progress as Any? ?? NSNull()] as [Any] }
        case "artifactTitle": return Presenter.artifactTitle(dec(Artifact.self, i["artifact"])!)
        case "artifactMeta": return Presenter.artifactMeta(dec(Artifact.self, i["artifact"])!, now: now)
        case "artifactHeldLine": return Presenter.artifactHeldLine(dec(Artifact.self, i["artifact"])!)
        case "artifactWarning": return Presenter.artifactWarning(dec(Artifact.self, i["artifact"])!)
        case "shownText": return Presenter.shownText(str(i, "raw"), max: Int(num(i, "max") ?? 80))
        case "sharedByLine": return Presenter.sharedByLine(dec(Artifact.self, i["artifact"])!)
        case "artifactActs":
            return Presenter.artifactActs(dec(Artifact.self, i["artifact"])!, window: (i["window"] as? Bool) ?? false).map(actWord)
        case "artifactPrimary":
            return Presenter.artifactPrimary(dec(Artifact.self, i["artifact"])!, window: (i["window"] as? Bool) ?? false).map(actWord)
        case "artifactThumbnail": return Presenter.artifactThumbnail(dec(Artifact.self, i["artifact"])!, ownFolder: str(i, "own"))
        case "artifactsEmpty": return Presenter.artifactsEmpty(ArtifactFilter(rawValue: str(i, "filter") ?? "all")!, name: name)
        case "artifactsArguments":
            return Toolkit.artifactsArguments(limit: num(i, "limit").map { Int($0) }, which: ArtifactFilter(rawValue: str(i, "which") ?? "all")!)
        case "artifactsPage":
            let p = ArtifactList.page(dec(ArtifactList.self, i["list"])!, Int(num(i, "n")!))
            return [p.items.map { $0.id }, p.more] as [Any]
        case "cardShare":
            switch Share.cardShare(dec(Artifact.self, i["artifact"])!) {
            case .on: return "on"
            case .off(let why): return why
            }
        case "message":
            return CommandResult(code: Int32(num(i, "code")!), out: str(i, "out")!, err: str(i, "err")!, timedOut: false).message
        default: throw NSError(domain: "parity", code: 1, userInfo: [NSLocalizedDescriptionKey: "unknown function \(fn)"])
        }
    }

    /// Compares as JSON values (nil and NSNull are the same "null"; numbers by value; Bool apart from numbers).
    func same(_ a: Any?, _ b: Any?) -> Bool {
        let na = a == nil || a is NSNull, nb = b == nil || b is NSNull
        if na || nb { return na && nb }
        if let x = a as? Bool, let y = b as? Bool, !(a is Int), !(b is Int) { return x == y }
        if let x = a as? String, let y = b as? String { return x == y }
        if let x = a as? [Any], let y = b as? [Any] {
            return x.count == y.count && zip(x, y).allSatisfy { same($0, $1) }
        }
        if let x = a as? NSNumber, let y = b as? NSNumber { return x == y }
        return false
    }

    func testEveryParityCase() throws {
        let raw = try Data(contentsOf: Self.file)
        let doc = try XCTUnwrap(JSONSerialization.jsonObject(with: raw, options: [.fragmentsAllowed]) as? [String: Any])
        let cases = try XCTUnwrap(doc["cases"] as? [[String: Any]])
        XCTAssertGreaterThanOrEqual(cases.count, 150)
        for (n, c) in cases.enumerated() {
            let fn = c["fn"] as! String
            let i = c["in"] as! [String: Any]
            let got = try run(fn, i)
            XCTAssertTrue(same(got, c["expect"]), "parity #\(n + 1) \(fn) \(i): expect \(c["expect"] ?? "null"), got \(got ?? "null")")
        }
    }
}
