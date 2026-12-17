import XCTest
@testable import TurtleCore

/// 8 GB Macs (owner 2026-12-17): LookAtMyQuant builds offered by memory tier, one plain line each.
final class SmallMacTests: XCTestCase {
    func rows() throws -> [ModelRow] {
        let j = """
        [{"id": "qwen3.5-4b", "name": "Qwen3.5 4B (Q4_K_M)", "format": "gguf", "size_gb": 2.6, "here": true, "kind": "chat"},
         {"id": "lamq-qwen4-35b-a3b-3.5gb", "name": "Qwen4 35B-A3B (LookAtMyQuant, 3.5 GB in memory)", "format": "lamq",
          "size_gb": 18.6, "here": false, "kind": "chat", "runs_here": true, "why": "", "experimental": true,
          "note": "reads part of the model from the disk as it works, so it is slower than a model that fits in memory",
          "memory_gb": 3.3, "disk_free_gb": 40.0},
         {"id": "lamq-qwen4-35b-a3b-18.6gb", "name": "Qwen4 35B-A3B (LookAtMyQuant, 18.6 GB)", "format": "lamq",
          "size_gb": 24.7, "here": false, "kind": "chat", "runs_here": false, "why": "needs about 18.1 GB",
          "note": "", "memory_gb": 17.7, "disk_free_gb": 40.0},
         {"id": "lamq-inkling-2-mini-3.9gb-split", "name": "Inkling 2 Mini", "format": "lamq", "size_gb": 8.7,
          "here": false, "kind": "chat", "runs_here": true, "note": "", "memory_gb": 3.6, "disk_free_gb": 9.0}]
        """
        return try JSONDecoder().decode([ModelRow].self, from: Data(j.utf8))
    }

    func testOffersOnlyLamqThatFitAndAreNotHere() throws {
        let ids = ModelRow.memoryTierOffers(try rows()).map { $0.id }
        XCTAssertEqual(ids, ["lamq-qwen4-35b-a3b-3.5gb", "lamq-inkling-2-mini-3.9gb-split"])
    }

    func testLineSaysMemoryDownloadAndDiskNote() throws {
        let r = try rows()[1]
        XCTAssertTrue(r.tierLine.hasPrefix("about 3.3 GB of memory, 18.6 GB download; reads part of the model from the disk"))
        XCTAssertTrue(r.diskEnough)
    }

    func testShortDiskIsSaidAndBlocksDownload() throws {
        let r = try rows()[3]
        XCTAssertFalse(r.diskEnough)
        XCTAssertTrue(r.tierLine.hasSuffix("Not enough free disk (9 GB free)"))
    }
}
