import XCTest
@testable import TurtleCore
final class OwnBrowserTypedTests: XCTestCase {
    func testTyped() throws {
        let j = #"{"asks":[{"id":"a","kind":"risky","site":"s.example","what":"the field \"Search\"","typed":"It will type: \"ACCOUNT 1\"."},{"id":"b","kind":"site","site":"x.example","typed":"x"},{"id":"c","kind":"risky","site":"s.example"}]}"#
        let s = try XCTUnwrap(OwnBrowserState.decode(Data(j.utf8)))
        XCTAssertEqual(OwnBrowser.typedLine(s.asks![0]), "It will type: \"ACCOUNT 1\".")
        XCTAssertNil(OwnBrowser.typedLine(s.asks![1]))
        XCTAssertNil(OwnBrowser.typedLine(s.asks![2]))
    }
}
