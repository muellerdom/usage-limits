import Foundation

enum Service: Hashable {
    case antigravity, codex, claude, custom(String)
    static let allCases: [Service] = [.antigravity, .codex, .claude]

    var rawValue: String {
        switch self {
        case .antigravity: "Antigravity"
        case .codex: "Codex"
        case .claude: "Claude Code"
        case .custom(let name): name
        }
    }

    var logo: String {
        switch self {
        case .antigravity: "antigravity"
        case .codex: "openai"
        case .claude: "claude"
        case .custom: ""
        }
    }
}

enum ProviderItem: Hashable {
    case service(Service)
    case agyClaude

    var name: String {
        switch self {
        case .service(let service): service.rawValue
        case .agyClaude: "AGY + Claude"
        }
    }

    static func ordered(_ saved: [String], custom: [String] = []) -> [ProviderItem] {
        var items = (Service.allCases + custom.sorted().map(Service.custom)).map(ProviderItem.service)
        items.insert(.agyClaude, at: 1)
        var result = [ProviderItem]()
        for name in saved {
            if let index = items.firstIndex(where: { $0.name == name }) {
                result.append(items.remove(at: index))
            }
        }
        return result + items
    }
}

func percentageText(_ value: Double?) -> String {
    guard let value else { return "—" }
    if value > 0 && value < 1 { return "<1%" }
    if value > 99 && value < 100 { return ">99%" }
    return "\(Int(value.rounded()))%"
}

enum QuotaWindow: Int, CaseIterable {
    case weekly = 10080, fiveHours = 300

    var title: String { self == .weekly ? "Weekly" : "5 hours" }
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
        value(at: now).map { percentageText($0) + " left" } ?? "—"
    }

    func countdown(at now: Date) -> String? {
        guard let reset else { return nil }
        let minutes = ceil(reset.timeIntervalSince(now) / 60)
        guard let m = Int(exactly: minutes) else { return nil }
        if m <= 0 { return "Awaiting update" }
        return m >= 1440 ? "Resets in \(m / 1440)d \(m / 60 % 24)h"
            : m >= 60 ? "Resets in \(m / 60)h \(m % 60)m" : "Resets in \(m)m"
    }
}

enum QuotaGroup {
    case main, agyClaude, other
}

struct Pool {
    let name: String
    let limits: [Limit]
    var group: QuotaGroup = .main
}

struct Snapshot {
    let pools: [Pool]
    var date = Date()

    func weekly(at now: Date, group: QuotaGroup = .main) -> Double? {
        remaining(.weekly, at: now, group: group)
    }

    func remaining(_ window: QuotaWindow, at now: Date, group: QuotaGroup = .main) -> Double? {
        pools.filter { $0.group == group }
            .flatMap(\.limits)
            .filter { $0.minutes == window.rawValue }
            .compactMap { $0.value(at: now) }
            .min()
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
        let hasGemini = groups.contains {
            ($0["name"] as? String)?.localizedCaseInsensitiveContains("gemini") == true
        }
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
            let name = group["name"] as? String ?? ""
            let key = name.lowercased()
            let kind: QuotaGroup
            if key.contains("gemini") {
                kind = .main
            } else if key.contains("claude") {
                kind = .agyClaude
            } else {
                kind = hasGemini || key.contains("gpt") ? .other : .main
            }
            return Pool(name: kind == .agyClaude ? "Claude" : name, limits: limits, group: kind)
        })
    }

    static func codex(_ result: Object) throws -> Snapshot {
        var pools = result["rateLimitsByLimitId"] as? [String: Object] ?? [:]
        if pools.isEmpty, let main = result["rateLimits"] as? Object { pools["codex"] = main }
        let sorted = pools.sorted { $0.key < $1.key }
        return try snapshot(sorted.map { key, pool in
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

enum PercentageMode: String {
    case off, right, threshold

    func shows(_ value: Double?, threshold: Int) -> Bool {
        switch self {
        case .off: false
        case .right: true
        case .threshold: value.map { $0 <= Double(threshold) + 1e-9 } ?? false
        }
    }
}
