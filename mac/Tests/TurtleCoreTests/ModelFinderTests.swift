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

    /// 0.1.8-test.4: hub rows (trusted Hugging Face accounts) with other sizes, hub_notes and work_context
    /// (trimmed from reports/SAMPLE_finder_018_test4.json, a 32 GB Mac with no model yet).
    func testDecodesHubRowsAndOtherSizes() {
        let json = """
        {"machine": {"total_mb": 32768, "budget_mb": 27852, "apple_silicon": true}, "current": null,
         "rows": [
          {"id": "inkling-2-mini--unsloth--ud-q4_k_xl", "name": "Inkling 2 Mini (UD-Q4_K_XL)", "family": "inkling-2-mini",
           "badge": {"key": "inkling", "label": "Inkling", "initial": "I", "tone": 5, "logo": null},
           "format": "gguf", "quant": "UD-Q4_K_XL", "size_gb": 16.4, "context_max": 262144,
           "fit": {"state": "fits", "context": 262144, "why": "fits this Mac at 256K of context"},
           "here": false, "in_use": false, "source": "hub", "experimental": false, "tested": false,
           "licence": "Apache-2.0", "for": "a strong mixture-of-experts model for 16-32 GB Macs", "tags": [],
           "account": "unsloth", "repo": "unsloth/Inkling-2-Mini-GGUF", "catalog_id": null,
           "other_sizes": [
            {"id": "inkling-2-mini--unsloth--ud-q8_k_xl", "quant": "UD-Q8_K_XL", "size_gb": 21.3,
             "fit": {"state": "fits", "context": 131072, "why": "fits this Mac at 128K of context"}},
            {"id": "inkling-2-mini--unsloth--q8_0", "quant": "Q8_0", "size_gb": 27.6,
             "fit": {"state": "wont_fit", "context": null, "why": "needs about 28.9 GB of memory and this Mac has about 27.2 GB for models"}}
           ]},
          {"id": "qwen3.5-9b", "name": "Qwen3.5 9B (Q4_K_M)",
           "badge": {"key": "qwen", "label": "Qwen", "initial": "Q", "tone": 0, "logo": null},
           "format": "gguf", "quant": "Q4_K_M", "size_gb": 5.3, "context_max": 65536,
           "fit": {"state": "fits", "context": 65536, "why": "fits this Mac at 64K of context"},
           "here": true, "in_use": false, "source": "catalog", "experimental": false, "tested": true, "tags": []},
          {"id": "tiny--unsloth--q4_k_m", "name": "Tiny (Q4_K_M)",
           "badge": {"key": "other", "label": "Model", "initial": "·", "tone": -1, "logo": null},
           "quant": "Q4_K_M", "size_gb": 1.1, "context_max": 16384,
           "fit": {"state": "wont_fit", "context": 16384, "why": "runs only at 16K of context here; Turtle needs 32K"},
           "here": false, "in_use": false, "source": "hub", "account": "unsloth"}
         ],
         "count_all": 16, "advice": null, "suggestion": null, "hub_notes": [], "work_context": 32768}
        """
        let f = try! ModelFinder.decode(Data(json.utf8))
        XCTAssertEqual(f.workContext, 32768)
        XCTAssertEqual(f.hubNotes, [])
        let hub = f.rows[0]
        XCTAssertEqual(hub.source, "hub")
        XCTAssertEqual(hub.account, "unsloth")
        XCTAssertEqual(hub.repo, "unsloth/Inkling-2-Mini-GGUF")
        XCTAssertEqual(hub.family, "inkling-2-mini")
        XCTAssertNil(hub.catalogId)
        XCTAssertEqual(hub.fit.context, 262144)
        XCTAssertEqual(ModelFinder.contextLine(hub.fit), "Runs at 256K context")
        XCTAssertEqual(hub.sourceLine, "from unsloth · 16.4 GB download")
        XCTAssertEqual(hub.otherSizes?.count, 2)
        XCTAssertEqual(hub.otherSizes?[0].fit?.context, 131072)
        XCTAssertEqual(hub.otherSizes?[0].label, "UD-Q8_K_XL · 21.3 GB · 128K")
        XCTAssertEqual(hub.otherSizes?[1].runs, false)
        XCTAssertTrue(hub.otherSizes?[1].label.hasPrefix("Q8_0 · 27.6 GB: needs about 28.9 GB") ?? false)
        // a model that fails only the 32K floor still says the context it would get
        XCTAssertEqual(ModelFinder.contextLine(f.rows[2].fit), "Would run at only 16K context")
        let get = ModelFinder.toGet(f.rows)
        XCTAssertEqual(get.runs.map { $0.id }, [hub.id])
        XCTAssertEqual(get.wontRun.map { $0.id }, ["tiny--unsloth--q4_k_m"])
        XCTAssertEqual(f.downloaded.map { $0.id }, ["qwen3.5-9b"])
        XCTAssertEqual(ModelFinder.filter(f.rows, search: "unsloth", fitsOnly: false, tag: nil).count, 2)
        XCTAssertEqual(ModelFinder.contextLine(f.rows[1].fit, inUse: 16384), "Runs at 16K context")
    }

    /// The older finder JSON (no hub fields) still decodes.
    func testOldJsonHasNoHubFields() {
        let f = finder()
        XCTAssertNil(f.hubNotes)
        XCTAssertNil(f.workContext)
        XCTAssertNil(f.rows[0].otherSizes)
        XCTAssertNil(f.rows[0].sourceLine)
        XCTAssertEqual(f.rows[2].sourceLine, "20.5 GB download")
        XCTAssertNil(ModelFinder.contextLine(f.rows[2].fit))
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

    /// Owner 2026-12-31: the memory guard's smaller context is shown with the normal one and can be reset.
    func testContextGuardLineAndReset() {
        XCTAssertEqual(ModelCommands.contextReset, ["model", "context", "reset", "--json"])
        let g = try! JSONDecoder().decode(ModelFinder.ContextGuard.self, from: Data("""
        {"context": 49152, "normal": 262144, "why": "macOS memory pressure was critical", "calm_for_sec": 3}
        """.utf8))
        XCTAssertEqual(g, ModelFinder.ContextGuard(context: 49152, normal: 262144))
        XCTAssertTrue(ModelFinder.guardLine(g).hasPrefix("Running at 48K context for now (normal on this Mac: 256K)"))
        let ok = try! JSONDecoder().decode(ContextResetReply.self, from: Data("""
        {"ok": true, "changed": true, "context": 49152, "normal": 262144, "why": "x"}
        """.utf8))
        XCTAssertTrue(ok.sentence.hasPrefix("Reset. The model goes back to 256K"))
        let no = try! JSONDecoder().decode(ContextResetReply.self, from: Data("""
        {"ok": false, "context": 49152, "normal": 262144, "pressure": "critical", "why": "macOS says memory is still tight"}
        """.utf8))
        XCTAssertEqual(no.sentence, "Not reset: macOS says memory is still tight.")
    }
}
