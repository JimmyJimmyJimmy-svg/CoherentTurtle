import Foundation
import XCTest
@testable import TurtleCore

/// The shared mesh/share parity cases (tests/parity/mesh.json): the Windows app's C# core
/// (win/TurtleCore.Tests/MeshParity.cs) runs the same file. Both must give each case's `expect`, so the two apps
/// offer the same actions on a connection, run the same toolkit arguments and say the same things about sharing.
/// machine_word cases say "this Mac" here and "this PC" on Windows.
final class MeshParityTests: XCTestCase {
    static let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("tests/parity/mesh.json")

    func data(_ v: Any?) -> Data? {
        guard let v = v, !(v is NSNull) else { return nil }
        return try? JSONSerialization.data(withJSONObject: v, options: [.fragmentsAllowed])
    }
    func dec<T: Decodable>(_ t: T.Type, _ v: Any?) -> T? { data(v).flatMap { try? JSONDecoder().decode(T.self, from: $0) } }
    func str(_ i: [String: Any], _ k: String) -> String? { i[k] as? String }
    func bool(_ i: [String: Any], _ k: String) -> Bool { (i[k] as? Bool) ?? false }
    func prep(_ i: [String: Any]) -> SharePrepare { dec(SharePrepare.self, i["prepare"])! }
    func list(_ i: [String: Any]) -> ShareList { dec(ShareList.self, i["list"])! }
    func out(_ i: [String: Any]) -> ShareList.Out { dec(ShareList.self, ["out": [i["out"]!]])!.out[0] }
    func inc(_ i: [String: Any]) -> ShareList.In { dec(ShareList.self, ["in": [i["in"]!]])!.incoming[0] }

    func run(_ fn: String, _ i: [String: Any]) throws -> Any? {
        let now = Presenter.date(str(i, "now")) ?? Date()
        switch fn {
        case "meshContactItems":
            return MeshContactMenu.items(state: str(i, "state")!, readsMessages: bool(i, "reads_messages")).map { $0.title }
        case "meshContactArgs":
            return MeshContactMenu.args(MeshContactAction(rawValue: str(i, "action")!)!, link: str(i, "link")!,
                                        text: str(i, "text") ?? "", project: str(i, "project") ?? "", part: str(i, "part") ?? "")
        case "meshBytesLeft": return MeshContactMenu.bytesLeft(str(i, "text")!)
        case "shareBytesLeft": return Share.bytesLeft(str(i, "note")!)
        case "sharePrepareArgs": return Share.prepareArgs(str(i, "artifact")!, keepDetails: bool(i, "keep"))
        case "shareSendArgs":
            return Share.sendArgs(str(i, "artifact")!, to: str(i, "link")!, note: str(i, "note")!, keepDetails: bool(i, "keep"),
                                  seen: str(i, "seen") ?? "")
        case "shareAnswerArgs": return Share.answerArgs(str(i, "offer")!, accept: bool(i, "accept"))
        case "shareWithdrawArgs": return Share.withdrawArgs(str(i, "offer")!, delete: bool(i, "delete"))
        case "shareAskFirstArgs": return Share.askFirstArgs(str(i, "link")!, on: bool(i, "on"))
        case "shareDefaultRecipient": return Share.defaultRecipient(prep(i), current: str(i, "current"))
        case "shareSendProblem": return Share.sendProblem(prep(i), recipient: str(i, "recipient"), note: str(i, "note") ?? "")
        case "shareNoRecipientHint": return Share.noRecipientHint(prep(i))
        case "shareRecipientLines": return prep(i).recipients.map { Share.recipientLine($0) }
        case "shareFileLine": return Share.fileLine(prep(i))
        case "shareRemovedLine": return Share.removedLine(prep(i))
        case "shareKeptLine": return Share.keptLine(prep(i))
        case "shareRealPathNote": return Share.realPathNote(prep(i), cardPath: str(i, "card_path"))
        case "shareSentLine": return Share.sentLine(dec(ShareSendReply.self, i["reply"])!, fallback: str(i, "fallback")!)
        case "shareOutLine": return Share.outLine(out(i))
        case "shareOutFlags": let o = out(i); return [Share.canWithdraw(o), Share.canAskDelete(o)]
        case "shareOutgoing": return Share.outgoing(list(i), artifact: str(i, "artifact")!).map { $0.offer }
        case "shareIncomingCards": return Share.incomingCards(list(i)).map { $0.offer }
        case "shareIncomingEnded": return Share.incomingEnded(list(i), now: now).map { $0.offer }
        case "shareCardLine": return Share.cardLine(inc(i))
        case "shareEndedLine": return Share.endedLine(inc(i), now: now)
        case "shareProgress": return Share.progress(inc(i))
        case "sharePollSyncDue":
            return SharePoll.syncDue(tick: (i["tick"] as! NSNumber).intValue, active: bool(i, "active"), syncing: bool(i, "syncing"))
        case "shareWaitsForAccept": return Share.waitsForAccept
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

    func testEveryMeshParityCase() throws {
        let raw = try Data(contentsOf: Self.file)
        let doc = try XCTUnwrap(JSONSerialization.jsonObject(with: raw, options: [.fragmentsAllowed]) as? [String: Any])
        let cases = try XCTUnwrap(doc["cases"] as? [[String: Any]])
        XCTAssertGreaterThanOrEqual(cases.count, 100)
        for (n, c) in cases.enumerated() {
            let fn = c["fn"] as! String
            let i = c["in"] as! [String: Any]
            let got = try run(fn, i)
            XCTAssertTrue(same(got, c["expect"]), "mesh parity #\(n + 1) \(fn) \(i): expect \(c["expect"] ?? "null"), got \(got ?? "null")")
        }
    }
}
