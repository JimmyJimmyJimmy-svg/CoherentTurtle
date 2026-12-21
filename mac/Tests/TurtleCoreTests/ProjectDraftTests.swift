import XCTest
@testable import TurtleCore

/// 0.1.7 M4: the plan draft and ability card JSON decode (real `organism mesh plan show --json` output), each screen
/// follows its status, and the edits file carries only what the person changed (draft.apply_edits rules).
final class ProjectDraftTests: XCTestCase {
    static let ready = #"""
    {"id":"d3f9a1b2c4","status":"ready","describe":"A browser snake game with high scores","carrier":"internet",
     "folder":null,"errors":[],"tries":0,"created_at":"2026-12-21T22:01:00Z","project":null,"invites":null,
     "say":"Check the plan, change anything you like, then Confirm.",
     "draft":{"name":"Snake game","purpose":"A browser snake game with a high-score list.","core":["docs/API.md"],
      "parts":[{"name":"ui","folders":["web/"],"task":"the page and the game loop","check":"node --check web/game.js",
        "needs":["browser"],"size":{"tokens":2000,"single_file":false},
        "suggested":{"to":"t1a2b3c4","name":"Jimmy","why":"it has a browser, it can read more at once than yours"},
        "choices":[{"to":"you","name":"You","fits":true,"has_tools":false,"room":3295,"busy":false,"marked_down":false,"why":"no browser"},
                   {"to":"t1a2b3c4","name":"Jimmy","fits":true,"has_tools":true,"room":18040,"busy":false,"marked_down":false,"why":""}],
        "to":"t1a2b3c4","to_name":"Jimmy",
        "leaves":["the project's name, purpose and plan, and the descriptions of its parts","a one-time invitation code for this part"],
        "leaves_note":"No files. Shared files go only when you add them yourself."}]}}
    """#

    func decode<T: Decodable>(_ s: String, _ t: T.Type) -> T? { try? JSONDecoder().decode(T.self, from: Data(s.utf8)) }

    func testDecodesRealDraft() throws {
        let d = try XCTUnwrap(decode(Self.ready, ProjectDraft.self))
        XCTAssertEqual(d.id, "d3f9a1b2c4")
        XCTAssertEqual(d.screen, .ready)
        XCTAssertNil(d.folder)
        XCTAssertTrue(d.invites.isEmpty)
        let b = try XCTUnwrap(d.draft)
        XCTAssertEqual(b.name, "Snake game")
        XCTAssertEqual(b.core, ["docs/API.md"])
        let p = try XCTUnwrap(b.parts.first)
        XCTAssertEqual(p.folders, ["web/"])
        XCTAssertEqual(p.needs, ["browser"])
        XCTAssertEqual(p.to, "t1a2b3c4")
        XCTAssertEqual(p.toName, "Jimmy")
        XCTAssertEqual(p.suggested?.name, "Jimmy")
        XCTAssertEqual(p.choices.count, 2)
        XCTAssertEqual(p.choices[0].room, 3295)
        XCTAssertTrue(p.choices[0].showsWhy)              // "You": no browser, shown as a caption
        XCTAssertTrue(p.choices[0].selectable)
        XCTAssertFalse(p.choices[1].showsWhy)
        XCTAssertEqual(p.leaves.count, 2)
    }

    func testPartialAndConfirmedDrafts() throws {
        let fix = try XCTUnwrap(decode(#"""
        {"id":"d1","status":"needs_fix","describe":"x","errors":["part 'ui': no check"],"tries":1,"draft":null,"say":"s"}
        """#, ProjectDraft.self))
        XCTAssertEqual(fix.screen, .needsFix)
        XCTAssertNil(fix.draft)
        XCTAssertEqual(fix.errors, ["part 'ui': no check"])
        let done = try XCTUnwrap(decode(#"""
        {"id":"d2","status":"confirmed","describe":"x","project":"p9","invites":[
          {"part":"ui","to":"t1","name":"Jimmy","sent":true,"expires_in_minutes":10},
          {"part":"api","to":"t2","name":"Bob","sent":false,"code":"472-amber","say":"Send this code"},
          {"part":"db","to":"t3","name":"Ann","sent":false,"error":"no link"}]}
        """#, ProjectDraft.self))
        XCTAssertEqual(done.screen, .confirmed)
        XCTAssertEqual(done.project, "p9")
        XCTAssertEqual(done.invites.map(\.sent), [true, false, false])
        XCTAssertEqual(done.invites[0].expiresInMinutes, 10)
        XCTAssertEqual(done.invites[1].code, "472-amber")
        XCTAssertEqual(done.invites[2].error, "no link")
    }

    func testStatusToScreen() {
        XCTAssertEqual(DraftFlow.screen(nil), .describe)
        XCTAssertEqual(DraftFlow.screen("planning"), .planning)
        XCTAssertEqual(DraftFlow.screen("ready"), .ready)
        XCTAssertEqual(DraftFlow.screen("needs_fix"), .needsFix)
        XCTAssertEqual(DraftFlow.screen("confirmed"), .confirmed)
        XCTAssertEqual(DraftFlow.screen("confirming"), .ready)
        XCTAssertTrue(DraftFlow.unfinished("confirming"))
        XCTAssertEqual(DraftFlow.screen("dropped"), .dropped)
        XCTAssertEqual(DraftFlow.screen("something new"), .describe)
        XCTAssertTrue(DraftFlow.unfinished("planning"))
        XCTAssertFalse(DraftFlow.unfinished("confirmed"))
    }

    func testNoChangesNoEdits() throws {
        let b = try XCTUnwrap(decode(Self.ready, ProjectDraft.self)?.draft)
        let e = DraftFlow.edits(original: b, name: " Snake game ", purpose: b.purpose, parts: DraftFlow.editable(b))
        XCTAssertTrue(e.isEmpty)
    }

    func testRenameAndGiveToYouSendsFullParts() throws {
        let b = try XCTUnwrap(decode(Self.ready, ProjectDraft.self)?.draft)
        var parts = DraftFlow.editable(b)
        parts[0].name = "web"
        parts[0].to = "you"
        parts[0].folders = "web/, assets/"
        let e = DraftFlow.edits(original: b, name: "Snake", purpose: b.purpose, parts: parts)
        XCTAssertEqual(e.name, "Snake")
        XCTAssertNil(e.purpose)
        let p = try XCTUnwrap(e.parts?.first)
        XCTAssertEqual(p.name, "web")
        XCTAssertEqual(p.was, "ui")
        XCTAssertEqual(p.folders, ["web/", "assets/"])
        XCTAssertEqual(p.task, "the page and the game loop")
        XCTAssertEqual(p.check, "node --check web/game.js")
        XCTAssertEqual(p.needs, ["browser"])
        XCTAssertEqual(p.to, "you")
        let json = try XCTUnwrap(e.json().flatMap { String(data: $0, encoding: .utf8) })
        XCTAssertFalse(json.contains("purpose"))          // omitted = keep
        XCTAssertTrue(json.contains("\"was\":\"ui\""))
    }

    func testRemovedPartIsLeftOut() throws {
        let b = try XCTUnwrap(decode(Self.ready, ProjectDraft.self)?.draft)
        let e = DraftFlow.edits(original: b, name: b.name, purpose: b.purpose, parts: [])
        XCTAssertEqual(e.parts, [])
        let unchangedName = DraftFlow.edits(original: b, name: b.name, purpose: b.purpose, parts: DraftFlow.editable(b))
        XCTAssertNil(unchangedName.parts)
        // an unrenamed part carries no "was"
        var parts = DraftFlow.editable(b)
        parts[0].task = "the page"
        XCTAssertNil(DraftFlow.edits(original: b, name: b.name, purpose: b.purpose, parts: parts).parts?.first?.was)
    }

    func testLeavesShownOnlyForAnotherTurtle() throws {
        let b = try XCTUnwrap(decode(Self.ready, ProjectDraft.self)?.draft)
        let p = b.parts[0]
        XCTAssertTrue(DraftFlow.showsLeaves(to: "t1a2b3c4"))
        XCTAssertFalse(DraftFlow.showsLeaves(to: "you"))
        XCTAssertEqual(DraftFlow.leaves(p, to: "you", in: b).lines, [])
        let l = DraftFlow.leaves(p, to: "t9", in: b)
        XCTAssertEqual(l.lines, p.leaves)
        XCTAssertEqual(l.note, "No files. Shared files go only when you add them yourself.")
        XCTAssertEqual(DraftFlow.leaves(nil, to: "t9", in: nil).lines, DraftFlow.fallbackLeaves)
    }

    func testCommands() {
        XCTAssertEqual(DraftCommands.new(describe: "a game"), ["mesh", "plan", "new", "--describe", "a game", "--internet", "--json"])
        XCTAssertEqual(DraftCommands.new(describe: "a game", folder: "/f"),
                       ["mesh", "plan", "new", "--describe", "a game", "--folder", "/f", "--json"])
        XCTAssertEqual(DraftCommands.confirm("d1", editsFile: "/t/e.json"),
                       ["mesh", "plan", "confirm", "d1", "--edits", "/t/e.json", "--json"])
        XCTAssertEqual(DraftCommands.confirm("d1"), ["mesh", "plan", "confirm", "d1", "--json"])
        XCTAssertEqual(AbilityCommands.on(agree: "8cda6556d671"), ["mesh", "ability", "on", "--agree", "8cda6556d671", "--json"])
        XCTAssertEqual(AbilityCommands.presence(true), ["mesh", "ability", "presence", "on", "--json"])
        XCTAssertEqual(DraftFlow.plain("plan: the plan is not ready yet"), "The plan is not ready yet")
        XCTAssertEqual(DraftFlow.plain("mesh: x"), "X")
    }

    func testAbilityCard() throws {
        // real `organism mesh ability show --json` with the mesh off (temp MESH_HOME, 2026-12-21)
        let c = try XCTUnwrap(decode(#"""
        {"on": false, "version": "8cda6556d671", "lines": ["a", "b", "c"], "presence_line": "Also show them whether your turtle is free or busy right now (only \"free\" or \"busy\").",
         "presence": false, "card": null, "would_send": null, "shared_with": [], "mesh_off": true,
         "words": "Nothing yet (Turtle has not read this Mac's model and tools)."}
        """#, AbilityCard.self))
        XCTAssertFalse(c.on)
        XCTAssertEqual(c.version, "8cda6556d671")
        XCTAssertEqual(c.lines.count, 3)
        XCTAssertNil(c.wouldSend)
        XCTAssertTrue(c.meshOff)
        let on = try XCTUnwrap(decode(#"""
        {"on": true, "presence": true, "version": "v", "lines": [], "presence_line": "p",
         "would_send": {"model": "small", "ctx": 8192, "tools": ["browser"], "avail": "free"},
         "words": "small model, reads about 8K at once, can use a browser, free", "shared_with": ["Bob"]}
        """#, AbilityCard.self))
        XCTAssertEqual(on.wouldSend?.ctx, 8192)
        XCTAssertEqual(on.sharedWith, ["Bob"])
    }

    func testContactWordsFollowToolkitOrder() {
        // the same words as ability.card_words: "small model, reads about 8K at once, can use a browser"
        XCTAssertEqual(AbilityFacts(model: "small", ctx: 8192, tools: ["browser"], avail: "").contactWords,
                       "small model, reads about 8K at once, can use a browser")
        XCTAssertEqual(AbilityFacts(model: "large", ctx: 65536, tools: ["browser", "image"], avail: "free").contactWords,
                       "large model, reads about 64K at once, can use a browser and pictures, free")
        XCTAssertEqual(AbilityFacts(model: "unknown", ctx: 0, tools: [], avail: nil).contactWords,
                       "model size unknown, how much it reads at once is not known, no browser or pictures")
    }
}
