import Foundation

/// What the background agent (turtle-agent, started by launchd through the app's login item) runs: the toolkit's own
/// loop, `organism turtle run`, or its five-minute check, `organism turtle ensure`, for the organism the app set up.
/// Pure (tested on Linux); TurtleAgent/main.swift only carries it out.
public struct AgentPlan: Equatable {
    public var program: String
    public var arguments: [String]
    public var environment: [String: String]
    public var directory: String
    public var log: String

    public static let loopLabel = "to.organism.turtle.app.loop"

    public enum Refusal: Error, Equatable {
        case badMode(String)
        case noOrganism(String)      // nothing set up yet: wait quietly (launchd starts the agent again)
    }

    /// kit = <app>/Contents/Resources/toolkit; organismPathFile = the one line the app writes.
    public static func make(mode: String, kit: String, home: String, organismPathFile: String?,
                            inherited: [String: String], fileExists: (String) -> Bool) -> Result<AgentPlan, Refusal> {
        guard mode == "run" || mode == "ensure" else { return .failure(.badMode(mode)) }
        let org = (organismPathFile ?? "").split(separator: "\n").first.map {
            String($0).trimmingCharacters(in: .whitespaces)
        } ?? ""
        guard org.hasPrefix("/"), fileExists(org + "/.organism/organism.json") else {
            return .failure(.noOrganism(org.isEmpty ? "no Turtle folder chosen yet" : "\(org) is not a Turtle folder"))
        }
        var env: [String: String] = [:]
        for k in ["USER", "LOGNAME", "TMPDIR", "SHELL", "LANG", "LC_ALL", "XPC_SERVICE_NAME"] {
            if let v = inherited[k], !v.isEmpty { env[k] = v }
        }
        env["HOME"] = home
        if env["LANG"] == nil { env["LANG"] = "en_US.UTF-8" }
        env["PATH"] = "\(kit)/.tools/bin:\(kit)/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["ORGANISM_ROOT"] = org
        env["ORGANISM_TURTLE_SERVICE"] = "1"
        env["ORGANISM_TURTLE_APP_LABEL"] = loopLabel
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return .success(AgentPlan(program: kit + "/bin/organism", arguments: ["organism", "turtle", mode],
                                  environment: env, directory: org, log: org + "/logs/turtle.log"))
    }
}
