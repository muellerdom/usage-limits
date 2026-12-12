import Foundation

enum Service: String, CaseIterable {
    case antigravity = "Antigravity", codex = "Codex", claude = "Claude Code"

    var logo: String {
        switch self {
        case .antigravity: "antigravity"
        case .codex: "openai"
        case .claude: "claude"
        }
    }
}

struct Limit {
    let minutes: Int
    let remaining: Double?
    let reset: Date?

    var label: String {
        switch minutes {
        case 10080: "Weekly"
        case 300: "5 hours"
        case 1440: "Daily"
        default: "\(minutes) min"
        }
    }

    func value(at now: Date) -> Double? {
        if let reset, reset <= now { return nil }
        guard let remaining, remaining.isFinite else { return nil }
        return max(0, min(100, remaining))
    }

    func percentage(at now: Date) -> String {
        guard let value = value(at: now) else { return "—" }
        if value > 0 && value < 1 { return "<1% left" }
        if value > 99 && value < 100 { return ">99% left" }
        return "\(Int(value.rounded()))% left"
    }

    func countdown(at now: Date) -> String? {
        guard let reset else { return nil }
        let m = Int(ceil(reset.timeIntervalSince(now) / 60))
        if m <= 0 { return "Awaiting update" }
        return m >= 1440 ? "Resets in \(m / 1440)d \(m / 60 % 24)h"
            : m >= 60 ? "Resets in \(m / 60)h \(m % 60)m" : "Resets in \(m)m"
    }
}

struct Pool {
    let name: String
    let limits: [Limit]
}

struct Snapshot {
    let pools: [Pool]
    var date = Date()

    func weekly(at now: Date) -> Double? {
        pools.flatMap(\.limits).filter { $0.minutes == 10080 }.compactMap { $0.value(at: now) }.min()
    }
}

enum QuotaError: Error { case unavailable }

enum Parse {
    typealias Object = [String: Any]

    static func object(_ data: Data) throws -> Object {
        guard let json = try JSONSerialization.jsonObject(with: data) as? Object else {
            throw QuotaError.unavailable
        }
        return json
    }

    static func snapshot(_ pools: [Pool]) throws -> Snapshot {
        let valid = pools.filter { !$0.limits.isEmpty }
        guard !valid.isEmpty else { throw QuotaError.unavailable }
        return Snapshot(pools: valid)
    }

    static func agy(_ data: Data) throws -> Snapshot {
        let command = try object(data)["command"] as? Object
        let payload = command?["data"] as? Object
        let groups = payload?["groups"] as? [Object] ?? []
        let iso = ISO8601DateFormatter()
        let precise = ISO8601DateFormatter()
        precise.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return try snapshot(groups.map { group in
            let buckets = group["buckets"] as? [Object] ?? []
            let limits = buckets.compactMap { bucket -> Limit? in
                guard let window = bucket["window"] as? String,
                      let duration = ["weekly": 10080, "5h": 300, "daily": 1440][window] else { return nil }
                let reset = bucket["reset_time"] as? String ?? ""
                return Limit(minutes: duration,
                             remaining: (bucket["remaining_fraction"] as? Double).map { $0 * 100 },
                             reset: iso.date(from: reset) ?? precise.date(from: reset))
            }
            return Pool(name: group["name"] as? String ?? "", limits: limits)
        })
    }

    static func codex(_ result: Object) throws -> Snapshot {
        var pools = result["rateLimitsByLimitId"] as? [String: Object] ?? [:]
        if pools.isEmpty, let main = result["rateLimits"] as? Object { pools["codex"] = main }
        return try snapshot(pools.keys.sorted().map { key in
            let pool = pools[key]!
            let limits = ["primary", "secondary"].compactMap { field -> Limit? in
                guard let window = pool[field] as? Object,
                      let minutes = window["windowDurationMins"] as? Int else { return nil }
                return used(window, minutes, "usedPercent", "resetsAt")
            }
            let name = pool["limitName"] as? String ?? (key == "codex" ? "Codex" : key)
            return Pool(name: name, limits: limits)
        })
    }

    static func used(_ row: Object, _ minutes: Int, _ usage: String, _ reset: String) -> Limit {
        Limit(minutes: minutes, remaining: (row[usage] as? Double).map { 100 - $0 },
              reset: (row[reset] as? Double).map(Date.init(timeIntervalSince1970:)))
    }

    static func claude(_ rows: Object) throws -> Snapshot {
        let limits = [("seven_day", 10080), ("five_hour", 300)].compactMap { key, minutes -> Limit? in
            guard let row = rows[key] as? Object else { return nil }
            return used(row, minutes, "used_percentage", "resets_at")
        }
        return try snapshot([Pool(name: "", limits: limits)])
    }
}
