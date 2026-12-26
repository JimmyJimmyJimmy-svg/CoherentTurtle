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
