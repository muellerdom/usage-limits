import Foundation

enum Providers {
    static func boundedRead(_ input: FileHandle, limit: Int = 1_048_576) throws -> Data {
        var result = Data()
        while let chunk = try input.read(upToCount: min(16384, limit + 1 - result.count)), !chunk.isEmpty {
            result.append(chunk)
            guard result.count <= limit else { throw QuotaError.unavailable }
        }
        return result
    }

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
                                                withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        try JSONSerialization.data(withJSONObject: clean).write(to: file, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
    }

    static func read(_ service: Service) throws -> Snapshot {
        if case .custom = service { throw QuotaError.unavailable }
        if service == .claude {
            let handle = try FileHandle(forReadingFrom: cache)
            defer { try? handle.close() }
            var result = try Parse.claude(Parse.object(boundedRead(handle, limit: 65536)))
            result.date = try cache.resourceValues(forKeys: [.contentModificationDateKey])
                .contentModificationDate ?? .distantPast
            return result
        }
        let home = FileManager.default.homeDirectoryForCurrentUser
        let paths = [home.path + "/.local/bin", "/opt/homebrew/bin", "/usr/local/bin"]
            + (ProcessInfo.processInfo.environment["PATH"] ?? "").components(separatedBy: ":")
        let safePaths = paths.filter { $0.hasPrefix("/") && !$0.contains(":") }
        let name = service == .codex ? "codex" : "agy"
        guard let path = safePaths.map({ $0 + "/" + name })
            .first(where: FileManager.default.isExecutableFile) else { throw QuotaError.unavailable }
        return try run(service, executable: URL(fileURLWithPath: path), paths: safePaths)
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
            return try Parse.agy(boundedRead(reader))
        }

        func send(_ line: String) throws {
            try input.fileHandleForWriting.write(contentsOf: Data((line + "\n").utf8))
        }
        try send(#"{"method":"initialize","id":1,"params":{"clientInfo":{"name":"usage_limits","version":"1.0"}}}"#)
        var pending = Data()
        var budget = 1_048_576
        while true {
            let bytes = reader.availableData
            budget -= bytes.count
            guard budget >= 0, !bytes.isEmpty else { throw QuotaError.unavailable }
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

struct UsageFeed: Decodable {
    let weekly: Double?
    let fiveHour: Double?
    let weeklyReset: Date?
    let fiveHourReset: Date?

    static func parse(_ data: Data) throws -> Snapshot {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        let feed = try decoder.decode(Self.self, from: data)
        var limits = [Limit]()
        for (window, value, reset) in [(QuotaWindow.weekly, feed.weekly, feed.weeklyReset),
                                        (.fiveHours, feed.fiveHour, feed.fiveHourReset)] {
            guard let value else { continue }
            guard (0...100).contains(value) else { throw QuotaError.unavailable }
            limits.append(Limit(minutes: window.rawValue, remaining: value, reset: reset))
        }
        return try Parse.snapshot([Pool(name: "", limits: limits)])
    }

    static func valid(_ url: URL) -> Bool {
        if url.isFileURL { return url.host == nil || url.host == "" }
        return url.scheme?.lowercased() == "https" && url.host?.isEmpty == false &&
            url.user == nil && url.password == nil && url.query == nil && url.fragment == nil
    }

    static func read(_ url: URL) async throws -> Snapshot {
        guard valid(url) else { throw QuotaError.unavailable }
        let maxBytes = 65536
        if url.isFileURL {
            guard try url.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile == true else {
                throw QuotaError.unavailable
            }
            let file = try FileHandle(forReadingFrom: url)
            defer { try? file.close() }
            guard let data = try file.read(upToCount: maxBytes + 1), data.count <= maxBytes else {
                throw QuotaError.unavailable
            }
            return try parse(data)
        }
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForResource = 20
        config.urlCredentialStorage = nil
        config.httpShouldSetCookies = false
        let session = URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        let (bytes, response) = try await session.bytes(from: url)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw QuotaError.unavailable }
        var data = Data()
        for try await byte in bytes {
            guard data.count < maxBytes else { throw QuotaError.unavailable }
            data.append(byte)
        }
        return try parse(data)
    }

    private final class NoRedirect: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask,
                        willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
            completionHandler(nil)
        }
    }
}
