import Foundation

enum Providers {
    static let cache = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Caches/UsageLimits/claude.json")

    // Claude supplies this on stdin. Persist only the two numeric quota fields per window.
    static func capture(_ data: Data, to file: URL = cache) throws {
        let limits = try Parse.object(data)["rate_limits"] as? Parse.Object ?? [:]
        var clean = [String: [String: Double]]()
        for key in ["seven_day", "five_hour"] {
            guard let row = limits[key] as? Parse.Object,
                  let used = row["used_percentage"] as? Double else { continue }
            clean[key] = ["used_percentage": used]
            clean[key]?["resets_at"] = row["resets_at"] as? Double
        }
        guard !clean.isEmpty else { return }
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(),
                                                withIntermediateDirectories: true)
        try JSONSerialization.data(withJSONObject: clean).write(to: file, options: .atomic)
    }

    static func read(_ service: Service) throws -> Snapshot {
        if service == .claude {
            var result = try Parse.claude(Parse.object(Data(contentsOf: cache)))
            result.date = try cache.resourceValues(forKeys: [.contentModificationDateKey])
                .contentModificationDate ?? .distantPast
            return result
        }
        let home = FileManager.default.homeDirectoryForCurrentUser
        let paths = [home.path + "/.local/bin", "/opt/homebrew/bin", "/usr/local/bin"]
            + (ProcessInfo.processInfo.environment["PATH"] ?? "").components(separatedBy: ":")
        let name = service == .codex ? "codex" : "agy"
        guard let path = paths.filter({ $0.hasPrefix("/") }).map({ $0 + "/" + name })
            .first(where: FileManager.default.isExecutableFile) else { throw QuotaError.unavailable }
        return try run(service, executable: URL(fileURLWithPath: path), paths: paths)
    }

    static func run(_ service: Service, executable: URL, paths: [String]) throws -> Snapshot {
        let process = Process()
        process.executableURL = executable
        process.currentDirectoryURL = FileManager.default.temporaryDirectory
        process.arguments = service == .codex ? ["app-server"] : ["usage", "--json"]
        var environment = ProcessInfo.processInfo.environment
        environment["PATH"] = paths.joined(separator: ":")
        process.environment = environment
        let input = Pipe(), output = Pipe()
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        try process.run()
        let timeout = DispatchWorkItem {
            if process.isRunning { process.terminate() }
        }
        DispatchQueue.global().asyncAfter(deadline: .now() + 25, execute: timeout)
        defer {
            timeout.cancel()
            try? input.fileHandleForWriting.close()
            if process.isRunning { process.terminate() }
        }
        let reader = output.fileHandleForReading
        if service == .antigravity {
            return try Parse.agy(reader.readDataToEndOfFile())
        }

        func send(_ line: String) throws {
            try input.fileHandleForWriting.write(contentsOf: Data((line + "\n").utf8))
        }
        try send(#"{"method":"initialize","id":1,"params":{"clientInfo":{"name":"usage_limits","version":"1.0"}}}"#)
        var pending = Data()
        while true {
            let bytes = reader.availableData
            guard !bytes.isEmpty else { throw QuotaError.unavailable }
            pending.append(bytes)
            while let end = pending.firstIndex(of: 10) {
                let message = try Parse.object(pending.prefix(upTo: end))
                pending.removeSubrange(...end)
                guard let id = message["id"] as? Int else { continue }
                guard let result = message["result"] as? Parse.Object else { throw QuotaError.unavailable }
                if id == 1 {
                    try send(#"{"method":"initialized"}"#)
                    try send(#"{"method":"account/rateLimits/read","id":2,"params":{"excludeResetCreditDetails":true}}"#)
                } else if id == 2 {
                    return try Parse.codex(result)
                }
            }
        }
    }
}
