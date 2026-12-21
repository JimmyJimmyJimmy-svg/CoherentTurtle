import XCTest
@testable import TurtleCore

/// 0.1.7 M2: Settings > Model reads `organism model finder --json`; each control runs one toolkit verb.
final class ModelFinderTests: XCTestCase {
    // trimmed from real output of core/model/finder.py (16 GB Mac, the 4B in use and loaded, 9B downloaded)
    static let json = """
    {
     "machine": {"total_mb": 16384, "budget_mb": 9830, "apple_silicon": true},
     "current": {"id": "qwen3.5-4b", "name": "Qwen3.5 4B (Q4_K_M)",
      "badge": {"key": "qwen", "label": "Qwen", "initial": "Q", "tone": 0, "logo": null},
      "format": "gguf", "quant": "Q4_K_M", "size_gb": 2.6, "context_max": 32768,
      "fit": {"state": "fits", "context": 32768, "why": "fits this Mac at 32K of context"},
      "here": true, "in_use": true, "source": "catalog", "experimental": false, "tested": true,
      "licence": "Apache-2.0", "for": "8-15 GB machines", "tags": ["small"], "context": 16384, "loaded": true},
     "rows": [
      {"id": "qwen3.5-4b", "name": "Qwen3.5 4B (Q4_K_M)",
       "badge": {"key": "qwen", "label": "Qwen", "initial": "Q", "tone": 0, "logo": null},
       "format": "gguf", "quant": "Q4_K_M", "size_gb": 2.6, "context_max": 32768,
       "fit": {"state": "fits", "context": 32768, "why": "fits this Mac at 32K of context"},
       "here": true, "in_use": true, "source": "catalog", "experimental": false, "tested": true,
       "licence": "Apache-2.0", "for": "8-15 GB machines", "tags": ["small"]},
      {"id": "qwen3.5-9b", "name": "Qwen3.5 9B (Q4_K_M)",
       "badge": {"key": "qwen", "label": "Qwen", "initial": "Q", "tone": 0, "logo": null},
       "format": "gguf", "quant": "Q4_K_M", "size_gb": 5.3, "context_max": 65536,
       "fit": {"state": "fits", "context": 65536, "why": "fits this Mac at 64K of context"},
       "here": true, "in_use": false, "source": "catalog", "experimental": false, "tested": true,
       "licence": "Apache-2.0", "for": "16-47 GB machines", "tags": []},
      {"id": "qwen3.5-35b-a3b", "name": "Qwen3.5 35B-A3B (Q4_K_M)",
       "badge": {"key": "qwen", "label": "Qwen", "initial": "Q", "tone": 0, "logo": null},
       "format": "gguf", "quant": "Q4_K_M", "size_gb": 20.5, "context_max": 65536,
       "fit": {"state": "wont_fit", "context": null, "why": "needs about 22.5 GB of memory and this Mac has about 9.6 GB for models"},
       "here": false, "in_use": false, "source": "catalog", "experimental": false, "tested": true,
       "licence": "Apache-2.0", "for": "48 GB and more", "tags": []},
      {"id": "mine", "name": "Devstral-Small-Q4_K_M",
       "badge": {"key": "mistral", "label": "Mistral", "initial": "M", "tone": 3, "logo": null},
       "format": "gguf", "quant": "Q4_K_M", "size_gb": 13.3, "context_max": null,
       "fit": {"state": "tight", "context": 8192, "why": "fits only at 8K of context here: Turtle works in smaller steps (slower)"},
       "here": true, "in_use": false, "source": "imported", "experimental": false, "tested": false,
       "licence": null, "for": null, "tags": ["coding"]}
     ],
     "count_all": 4,
     "advice": {"advice": "none", "text": null, "options": [], "facts": ["Qwen3.5 9B (Q4_K_M) fits 64K of context on this machine"], "current": {"model": "qwen3.5-4b", "context": 16384}},
     "suggestion": null
    }
    """

    func finder() -> ModelFinder { try! ModelFinder.decode(Data(Self.json.utf8)) }

    func testDecodesCurrentRowsAdvice() {
        let f = finder()
        XCTAssertEqual(f.current?.id, "qwen3.5-4b")
        XCTAssertEqual(f.current?.loaded, true)
        XCTAssertEqual(f.current?.detail, "2.6 GB · Q4_K_M · 16K")       // the context it runs at, not its maximum
        XCTAssertEqual(f.rows.count, 4)
        XCTAssertNil(f.suggestion)                                     // a fitting model in use: no download offered
        XCTAssertEqual(f.advice?.facts?.count, 1)
        XCTAssertEqual(f.rows[2].fit.label, "Won't fit")
        XCTAssertFalse(f.rows[2].fit.runs)
        XCTAssertEqual(f.rows[3].fit.label, "Tight fit")
    }

    func testDownloadedAndActions() {
        let f = finder()
        XCTAssertEqual(f.downloaded.map { $0.id }, ["qwen3.5-4b", "qwen3.5-9b", "mine"])
        XCTAssertNil(f.rows[0].actionLabel)                            // in use
        XCTAssertEqual(f.rows[1].actionLabel, "Use")
        XCTAssertEqual(f.rows[2].actionLabel, "Download and Use")
        XCTAssertFalse(f.rows[0].deletable)
        XCTAssertTrue(f.rows[1].deletable)
        XCTAssertFalse(f.rows[3].isTested)                             // shown as "not tested by Turtle"
    }

    func testFilterAndGroups() {
        let r = finder().rows
        XCTAssertEqual(ModelFinder.filter(r, search: "mistral", fitsOnly: false, tag: nil).map { $0.id }, ["mine"])
        XCTAssertEqual(ModelFinder.filter(r, search: "", fitsOnly: true, tag: nil).count, 3)
        XCTAssertEqual(ModelFinder.filter(r, search: "", fitsOnly: false, tag: "coding").map { $0.id }, ["mine"])
        XCTAssertEqual(ModelFinder.filter(r, search: "  ", fitsOnly: false, tag: "small").map { $0.id }, ["qwen3.5-4b"])
        let g = ModelFinder.groups(r)
        XCTAssertEqual(g.map { $0.label }, ["Qwen", "Mistral"])
        XCTAssertEqual(g[0].rows.count, 3)
    }

    func testSuggestionContextAndLabel() {
        let s = try! JSONDecoder().decode(ModelFinder.Suggestion.self, from: Data("""
        {"why": "advisor", "text": "This coding job will work better with Qwen3.5 9B at 64K ...",
         "command": "organism model use qwen3.5-9b --context 65536", "id": "qwen3.5-9b"}
        """.utf8))
        XCTAssertEqual(s.startContext, 65536)
        XCTAssertEqual(s.buttonLabel, "Download and Use")
        let n = ModelFinder.Suggestion(why: "no_model", id: "qwen3.5-4b", context: 16384, here: true)
        XCTAssertEqual(n.startContext, 16384)
        XCTAssertEqual(n.buttonLabel, "Use It")
    }

    /// Each control runs exactly one toolkit verb (plan M2 settings acceptance).
    func testControlsCallTheRightVerb() {
        XCTAssertEqual(ModelCommands.unload, ["model", "unload", "--json"])
        XCTAssertEqual(ModelCommands.finder, ["model", "finder", "--json"])
        XCTAssertEqual(ModelCommands.deletePlan("qwen3.5-9b"), ["model", "delete", "qwen3.5-9b", "--json"])
        XCTAssertEqual(ModelCommands.delete("qwen3.5-9b"), ["model", "delete", "qwen3.5-9b", "--yes", "--json"])
        XCTAssertEqual(ModelCommands.use("qwen3.5-4b"), ["model", "use", "qwen3.5-4b"])
        XCTAssertEqual(ModelCommands.use("qwen3.5-9b", context: 65536),
                       ["model", "use", "qwen3.5-9b", "--context", "65536"])
    }

    func testDeleteAndUnloadSentences() {
        let d = try! JSONDecoder().decode(DeletePlan.self, from: Data("""
        {"ok": true, "id": "qwen3.5-9b", "name": "Qwen3.5 9B (Q4_K_M)", "path": "/x", "bytes": 5680522464,
         "action": "delete", "why": "frees 5.3 GB"}
        """.utf8))
        XCTAssertEqual(d.sentence, "Delete Qwen3.5 9B (Q4_K_M) from this Mac? This frees 5.3 GB. You can download it again later.")
        XCTAssertEqual(d.confirmLabel, "Delete")
        let r = DeletePlan(ok: false, action: nil, id: "qwen3.5-4b", name: "Qwen3.5 4B",
                           why: "this is the model your turtle uses: choose another model first")
        XCTAssertTrue(r.sentence.hasPrefix("Qwen3.5 4B can't be deleted: this is the model your turtle uses"))
        let f = DeletePlan(ok: true, action: "forget", id: "mine", name: "Mine")
        XCTAssertEqual(f.confirmLabel, "Forget")
        XCTAssertTrue(f.sentence.contains("Your file stays where it is"))
        let u = try! JSONDecoder().decode(UnloadReply.self, from: Data("""
        {"ok": true, "stopped": [4242], "freed_mb": 2048, "why": ""}
        """.utf8))
        XCTAssertTrue(u.sentence.hasPrefix("Unloaded. 2048 MB"))
        let none = try! JSONDecoder().decode(UnloadReply.self, from: Data("""
        {"ok": true, "stopped": [], "freed_mb": 0, "why": "no model loaded"}
        """.utf8))
        XCTAssertEqual(none.sentence, "No model is loaded right now.")
    }
}
