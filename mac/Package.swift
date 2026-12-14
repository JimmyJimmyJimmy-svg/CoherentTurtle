// swift-tools-version:5.9
// Coherent Turtle for Mac: a thin app over the toolkit's own commands (bin/organism). TurtleCore is Foundation only
// (state, commands, what to show, which notices to raise) and is tested on Linux too; the app target is macOS only.
import PackageDescription

var targets: [Target] = [
    .target(name: "TurtleCore", path: "Sources/TurtleCore"),
    .executableTarget(name: "turtle-agent", dependencies: ["TurtleCore"], path: "Sources/TurtleAgent"),
    .testTarget(name: "TurtleCoreTests", dependencies: ["TurtleCore"], path: "Tests/TurtleCoreTests"),
]
var dependencies: [Package.Dependency] = []

#if os(macOS)
dependencies.append(.package(url: "https://github.com/sparkle-project/Sparkle", exact: "2.10.1"))
targets.append(.executableTarget(
    name: "CoherentTurtle",
    dependencies: ["TurtleCore", .product(name: "Sparkle", package: "Sparkle")],
    path: "Sources/CoherentTurtle",
    linkerSettings: [.unsafeFlags(["-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks"])]
))
#endif

let package = Package(
    name: "CoherentTurtle",
    platforms: [.macOS(.v13)],
    dependencies: dependencies,
    targets: targets
)
