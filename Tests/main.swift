import Foundation

let now = Date(timeIntervalSince1970: 1000)
let sample = Data(#"""
{"command":{"data":{"groups":[
  {"name":"Gemini","buckets":[
    {"window":"weekly","remaining_fraction":0.07,"reset_time":"2030-01-02T03:04:05.001Z"},
    {"window":"5h","remaining_fraction":0.79}]},
  {"name":"Claude and GPT models","buckets":[{"window":"weekly","remaining_fraction":0}]}
]}}}
"""#.utf8)
let agy = try Parse.agy(sample)
assert(agy.weekly(at: now)?.rounded() == 7)
assert(agy.weekly(at: now, group: .agyClaude) == 0)
assert(agy.weekly(at: .distantFuture) == nil)
assert(Snapshot(pools: [agy.pools[1]]).weekly(at: now) == nil)
assert(Snapshot(pools: [agy.pools[0]]).weekly(at: now, group: .agyClaude) == nil)
assert(agy.pools[1].name == "Claude")
let current = try Parse.agy(Data(#"""
{"command":{"data":{"groups":[
  {"name":"Claude","buckets":[{"window":"weekly","remaining_fraction":0}]},
  {"name":"Gemini Models","buckets":[{"window":"weekly","remaining_fraction":0.04}]}
]}}}
"""#.utf8))
assert(current.weekly(at: now) == 4)
assert(current.weekly(at: now, group: .agyClaude) == 0)
assert(agy.pools[0].limits[0].remaining?.rounded() == 7)
assert(agy.pools[0].limits[0].reset != nil)
assert(agy.pools[0].limits[1].remaining == 79)
let short: Parse.Object = ["windowDurationMins": 300, "usedPercent": 90.0]
let week: Parse.Object = ["windowDurationMins": 10080, "usedPercent": 20.0, "resetsAt": 116200.0]
let codex = try Parse.codex(["rateLimits": ["primary": short, "secondary": week]])
assert(codex.weekly(at: now) == 80)
assert(codex.pools[0].limits[1].countdown(at: now) == "Resets in 1d 8h")
assert(codex.weekly(at: Date(timeIntervalSince1970: 116200)) == nil)
let multi = try Parse.codex(["rateLimitsByLimitId": ["first": ["primary": week], "second": ["primary": short]]])
assert(multi.pools.count == 2 && multi.weekly(at: now) == 80)
let temporary = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
defer { try? FileManager.default.removeItem(at: temporary) }
let status = Data(#"{"extra":"private","rate_limits":{"seven_day":{"used_percentage":93,"resets_at":9000,"extra":"private"},"five_hour":{"used_percentage":0}}}"#.utf8)
try Providers.capture(status, to: temporary)
let saved = try Data(contentsOf: temporary)
assert(!String(decoding: saved, as: UTF8.self).contains("private"))
let claude = try Parse.claude(Parse.object(saved))
assert(claude.weekly(at: now) == 7)
assert(claude.pools[0].limits[1].remaining == 100)
assert((try? Parse.agy(Data("{}".utf8))) == nil)
assert((try? Parse.codex([:])) == nil)
print("Quota tests passed")

let cli = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
defer { try? FileManager.default.removeItem(at: cli) }
let fixture = #"""
#!/bin/bash
set -eu
if [[ "$1" == "app-server" ]]; then
    read -r init
    [[ "$init" == *initialize* ]]
    echo '{"id":1,"result":{}}'
    read -r ready
    [[ "$ready" == *initialized* ]]
    read -r request
    [[ "$request" == *account/rateLimits/read* ]]
    echo '{"method":"notification"}'
    echo '{"id":2,"result":{"rateLimits":{"secondary":{"windowDurationMins":10080,"usedPercent":29}}}}'
else
    [[ "$*" == "usage --json" ]]
    echo '{"command":{"data":{"groups":[{"name":"Sample","buckets":[{"window":"weekly","remaining_fraction":0.5}]}]}}}'
fi
"""#
try fixture.write(to: cli, atomically: true, encoding: .utf8)
try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: cli.path)
let rpc = try Providers.run(.codex, executable: cli, paths: ["/bin"])
assert(rpc.weekly(at: now) == 71)
let command = try Providers.run(.antigravity, executable: cli, paths: ["/bin"])
assert(command.weekly(at: now) == 50)
print("CLI integration tests passed")

for (amount, label) in [(0.0, "0% left"), (0.25, "<1% left"), (99.8, ">99% left"), (100, "100% left")] {
    assert(Limit(minutes: 300, remaining: amount, reset: nil).percentage(at: now) == label)
}

assert(percentageText(nil) == "—")
assert(percentageText(48.7) == "49%")

assert(ProviderItem.ordered([]) == [.service(.antigravity), .agyClaude, .service(.codex), .service(.claude)])
assert(ProviderItem.ordered(["Codex", "Codex", "unknown", "AGY + Claude"]) ==
       [.service(.codex), .agyClaude, .service(.antigravity), .service(.claude)])

assert(agy.remaining(.fiveHours, at: now) == 79)
assert(agy.remaining(.fiveHours, at: now, group: .agyClaude) == nil)
assert(codex.remaining(.fiveHours, at: now)?.rounded() == 10)
assert(claude.remaining(.fiveHours, at: now) == 100)

let feed = try UsageFeed.parse(Data(#"{"weekly":23,"fiveHour":97,"weeklyReset":"2030-01-01T00:00:00Z"}"#.utf8))
assert(feed.weekly(at: now) == 23 && feed.weekly(at: .distantFuture) == nil)
assert(feed.remaining(.fiveHours, at: now) == 97)
for invalid in ["{}", #"{"weekly":101}"#, #"{"fiveHour":true}"#, #"{"weekly":-1}"#] {
    assert((try? UsageFeed.parse(Data(invalid.utf8))) == nil)
}
assert(UsageFeed.valid(URL(string: "https://example.org/usage")!))
assert(!UsageFeed.valid(URL(string: "http://example.org/usage")!))
assert(!UsageFeed.valid(URL(string: "https://example.org/usage?key=abc")!))
assert(ProviderItem.ordered(["Sample"], custom: ["Sample"]).first == .service(.custom("Sample")))
print("Feed and quota window tests passed")
assert(Limit(minutes: 300, remaining: 1, reset: Date(timeIntervalSince1970: 1e99)).countdown(at: now) == nil)
let oversized = try FileHandle(forReadingFrom: temporary)
assert((try? Providers.boundedRead(oversized, limit: 1)) == nil)
try oversized.close()
assert(PercentageMode.threshold.shows(20, threshold: 20))
assert(PercentageMode.threshold.shows(0, threshold: 0))
assert(!PercentageMode.threshold.shows(20.1, threshold: 20))
assert(!PercentageMode.threshold.shows(nil, threshold: 20))
assert(PercentageMode.right.shows(100, threshold: 20))
assert(!PercentageMode.off.shows(1, threshold: 20))
