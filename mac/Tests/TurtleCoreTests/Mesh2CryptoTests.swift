// turtle-mesh-2 cross-vectors: the pure-Python crypto core (core/mesh/crypto2.py, used by the Mac's system Python)
// must agree with Apple's CryptoKit. The vectors are written by tests/runtime/test_mesh2.py --write-vectors.
// CryptoKit exists on macOS only; on Linux this file compiles to nothing.
#if canImport(CryptoKit)
import CryptoKit
import Foundation
import XCTest

final class Mesh2CryptoTests: XCTestCase {
    private func hex(_ s: String) -> Data {
        var d = Data(capacity: s.count / 2)
        var i = s.startIndex
        while i < s.endIndex {
            let j = s.index(i, offsetBy: 2)
            d.append(UInt8(s[i..<j], radix: 16)!)
            i = j
        }
        return d
    }

    private func toHex(_ d: Data) -> String { d.map { String(format: "%02x", $0) }.joined() }

    private func vectors() throws -> [String: [String: String]] {
        // Tests/TurtleCoreTests/<this file> -> mac/ -> repository root
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
        let data = try Data(contentsOf: root.appendingPathComponent("tests/runtime/fixtures/mesh2_vectors.json"))
        let obj = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        var out: [String: [String: String]] = [:]
        for (k, v) in obj { if let m = v as? [String: String] { out[k] = m } }
        return out
    }

    func testX25519() throws {
        let x = try vectors()["x25519"]!
        let priv = try Curve25519.KeyAgreement.PrivateKey(rawRepresentation: hex(x["priv"]!))
        XCTAssertEqual(toHex(priv.publicKey.rawRepresentation), x["pub"]!)
        let peer = try Curve25519.KeyAgreement.PublicKey(rawRepresentation: hex(x["peer_pub"]!))
        let shared = try priv.sharedSecretFromKeyAgreement(with: peer)
        XCTAssertEqual(shared.withUnsafeBytes { toHex(Data($0)) }, x["shared"]!)
    }

    func testHKDF() throws {
        let h = try vectors()["hkdf"]!
        let k = HKDF<SHA256>.deriveKey(inputKeyMaterial: SymmetricKey(data: hex(h["ikm"]!)), salt: hex(h["salt"]!),
                                       info: hex(h["info"]!), outputByteCount: 32)
        XCTAssertEqual(k.withUnsafeBytes { toHex(Data($0)) }, h["okm"]!)
    }

    func testChaChaPoly() throws {
        let a = try vectors()["aead"]!
        let box = try ChaChaPoly.SealedBox(combined: hex(a["nonce"]!) + hex(a["sealed"]!))
        let plain = try ChaChaPoly.open(box, using: SymmetricKey(data: hex(a["k32"]!)), authenticating: hex(a["aad"]!))
        XCTAssertEqual(toHex(plain), a["plain"]!)
        // and CryptoKit's own sealing opens the same way (same nonce -> same bytes)
        let again = try ChaChaPoly.seal(hex(a["plain"]!), using: SymmetricKey(data: hex(a["k32"]!)),
                                        nonce: ChaChaPoly.Nonce(data: hex(a["nonce"]!)), authenticating: hex(a["aad"]!))
        XCTAssertEqual(toHex(again.ciphertext + again.tag), a["sealed"]!)
    }

    func testEd25519() throws {
        let e = try vectors()["ed25519"]!
        let key = try Curve25519.Signing.PrivateKey(rawRepresentation: hex(e["seed"]!))
        XCTAssertEqual(toHex(key.publicKey.rawRepresentation), e["pub"]!)
        let pub = try Curve25519.Signing.PublicKey(rawRepresentation: hex(e["pub"]!))
        XCTAssertTrue(pub.isValidSignature(hex(e["sig"]!), for: hex(e["msg"]!)))
    }

    func testSealManyOpens() throws {
        // crypto2.open_many: wrap key = HKDF(X25519(me, eph), salt, eph || me_pub || SHA256(context)); zero nonce
        let s = try vectors()["seal_many"]!
        let me = try Curve25519.KeyAgreement.PrivateKey(rawRepresentation: hex(s["recip_priv"]!))
        let eph = try Curve25519.KeyAgreement.PublicKey(rawRepresentation: hex(s["eph_pub"]!))
        let ctx = hex(s["context"]!)
        let info = hex(s["eph_pub"]!) + me.publicKey.rawRepresentation + Data(SHA256.hash(data: ctx))
        let wrapKey = try me.sharedSecretFromKeyAgreement(with: eph)
            .hkdfDerivedSymmetricKey(using: SHA256.self, salt: Data("turtle-mesh-2 wrap v1".utf8), sharedInfo: info,
                                     outputByteCount: 32)
        let zero = Data(count: 12)
        let cek = try ChaChaPoly.open(ChaChaPoly.SealedBox(combined: zero + hex(s["wrapped"]!)), using: wrapKey,
                                      authenticating: ctx)
        let plain = try ChaChaPoly.open(ChaChaPoly.SealedBox(combined: zero + hex(s["ct"]!)),
                                        using: SymmetricKey(data: cek), authenticating: ctx)
        XCTAssertEqual(toHex(plain), s["plain"]!)
    }
}
#endif
