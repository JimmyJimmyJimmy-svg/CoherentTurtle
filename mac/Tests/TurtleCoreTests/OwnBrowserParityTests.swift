import Foundation
import XCTest
@testable import TurtleCore

/// The shared "Use your own browser" parity cases (tests/parity/own_browser.json): the Windows app's C# core
/// (win/TurtleCore.Tests/OwnBrowserParity.cs) runs the same file. Both must give each case's `expect`, so the two apps
/// run the same toolkit arguments and say the same question, typed/scope line, batch lines and driving line.
/// browser_word cases say "your Chrome" here and "your browser" on Windows (Chrome or Edge).
final class OwnBrowserParityTests: XCTestCase {
    static let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("tests/parity/own_browser.json")

    func data(_ v: Any?) -> Data? {
        guard let v = v, !(v is NSNull) else { return nil }
        return try? JSONSerialization.data(withJSONObject: v, options: [.fragmentsAllowed])
    }
    func str(_ i: [String: Any], _ k: String) -> String? { i[k] as? String }
    func state(_ i: [String: Any]) -> OwnBrowserState? { data(i["state"]).flatMap { OwnBrowserState.decode($0) } }
    func ask(_ i: [String: Any]) -> OwnBrowserState.Ask {
        OwnBrowserState.decode(data(["asks": [i["ask"]!]])!)!.asks![0]
    }

    func run(_ fn: String, _ i: [String: Any]) throws -> Any? {
        switch fn {
        case "ownBrowserArgs":
            switch str(i, "verb")! {
            case "state": return OwnBrowser.stateArgs
            case "stop": return OwnBrowser.stopArgs
            case "resume": return OwnBrowser.resumeArgs
            case "install": return OwnBrowser.installArgs
            case "answer": return OwnBrowser.answerArgs(str(i, "id")!, str(i, "choice")!)
            case "forget": return OwnBrowser.forgetArgs(str(i, "site")!)
            default: throw NSError(domain: "parity", code: 2)
            }
        case "capabilityArgs":
            return Toolkit.capabilitiesArguments(str(i, "id"), on: (i["on"] as? Bool) ?? true)
        case "ownBrowserQuestion": return OwnBrowser.question(ask(i), turtle: str(i, "turtle")!)
        case "ownBrowserTypedLine": return OwnBrowser.typedLine(ask(i))
        case "ownBrowserBatchLines": return OwnBrowser.batchLines(state(i))
        case "ownBrowserDrivingLine": return OwnBrowser.drivingLine(state(i), turtle: str(i, "turtle")!)
        case "ownBrowserDecode":
            let s = state(i)!
            return [s.enabled == true, s.stopped == true, s.connected == true, s.driving ?? 0,
                    (s.asks ?? []).map { $0.id }, (s.sites ?? [:]).keys.sorted(), (s.activity ?? []).count,
                    (s.batches ?? []).count, s.extensionFolder ?? ""] as [Any]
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
        if let x = a as? Int, let y = b as? NSNumber { return NSNumber(value: x) == y }
        if let x = a as? Double, let y = b as? NSNumber { return NSNumber(value: x) == y }
        return false
    }

    func testEveryOwnBrowserParityCase() throws {
        let raw = try Data(contentsOf: Self.file)
        let doc = try XCTUnwrap(JSONSerialization.jsonObject(with: raw, options: [.fragmentsAllowed]) as? [String: Any])
        let cases = try XCTUnwrap(doc["cases"] as? [[String: Any]])
        XCTAssertGreaterThanOrEqual(cases.count, 50)
        for (n, c) in cases.enumerated() {
            let fn = c["fn"] as! String
            let i = c["in"] as! [String: Any]
            let got = try run(fn, i)
            XCTAssertTrue(same(got, c["expect"]), "own-browser parity #\(n + 1) \(fn) \(i): expect \(c["expect"] ?? "null"), got \(got ?? "null")")
        }
    }
}
