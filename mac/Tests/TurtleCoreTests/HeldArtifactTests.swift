import XCTest
@testable import TurtleCore

final class HeldArtifactTests: XCTestCase {
    func testHeldOwnPage() throws {
        let j = #"{"id":"a_1","kind":"app","path":"/x/org/s.html","origin":"own","exists":true,"safe_mode":true,"safe_mode_why":"made in safe mode"}"#
        let a = try JSONDecoder().decode(Artifact.self, from: Data(j.utf8))
        XCTAssertTrue(a.isHeld)
        XCTAssertEqual(Presenter.artifactActs(a, window: true), [.jail, .remove])
        XCTAssertEqual(Presenter.artifactActs(a, window: false), [.remove])
        XCTAssertEqual(Presenter.artifactPrimary(a, window: true), .jail)
        XCTAssertNil(a.appAddress)
        XCTAssertNotNil(Presenter.artifactHeldLine(a))
    }
    func testHeldImageNoThumb() throws {
        let j = #"{"id":"a_2","kind":"image","path":"/own/p.png","origin":"own","exists":true,"safe_mode":true}"#
        let a = try JSONDecoder().decode(Artifact.self, from: Data(j.utf8))
        XCTAssertFalse(Presenter.artifactThumbnail(a, ownFolder: "/own"))
        XCTAssertEqual(Presenter.artifactActs(a, window: true), [.preview, .remove])
        var b = a; b.safeMode = nil
        XCTAssertTrue(Presenter.artifactThumbnail(b, ownFolder: "/own"))
        XCTAssertEqual(Presenter.artifactActs(b, window: true).first, .open)
    }
    func testHeldAppAddressOnly() throws {
        let j = #"{"id":"a_3","kind":"app","app_id":"x","url":"http://127.0.0.1:47001/","origin":"own","exists":true,"safe_mode":true}"#
        let a = try JSONDecoder().decode(Artifact.self, from: Data(j.utf8))
        XCTAssertEqual(Presenter.artifactActs(a, window: true), [.remove])
        XCTAssertNil(a.appAddress)
    }

    func testHeldLineSaysNotShared() throws {
        let page = try JSONDecoder().decode(Artifact.self, from: Data(
            #"{"id":"a_1","kind":"app","path":"/x/org/s.html","origin":"own","exists":true,"safe_mode":true}"#.utf8))
        XCTAssertTrue(Presenter.artifactHeldLine(page)!.contains("not shared"))
    }
}
