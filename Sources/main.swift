import SwiftUI
import AppKit

if CommandLine.arguments.contains("--claude-status") {
    try? Providers.capture(FileHandle.standardInput.readDataToEndOfFile())
    exit(0)
}

if CommandLine.arguments.contains("--check") {
    for service in Service.allCases {
        do {
            let snapshot = try Providers.read(service)
            print(service.rawValue, snapshot.pools.count, "pools, weekly data:", snapshot.weekly(at: Date()) != nil)
        } catch { print(service.rawValue, "unavailable") }
    }
    exit(0)
}

func quotaColor(_ percent: Double?) -> NSColor {
    guard let percent else { return .systemGray }
    return NSColor(srgbRed: 0.97, green: 0.28, blue: 0.26, alpha: 1)
        .blended(withFraction: min(1, percent / 35), of: .systemYellow)!
        .blended(withFraction: max(0, (percent - 35) / 65), of: .systemGreen)!
}

func logo(_ service: Service, _ percent: Double?) -> NSImage {
    guard let url = Bundle.main.url(forResource: service.logo, withExtension: "svg"),
          let source = NSImage(contentsOf: url) else {
        return NSImage(systemSymbolName: "questionmark.circle", accessibilityDescription: service.rawValue) ?? NSImage()
    }
    let color = quotaColor(percent)
    return NSImage(size: NSSize(width: 18, height: 18), flipped: false) { rect in
        source.draw(in: rect)
        color.setFill()
        rect.fill(using: .sourceAtop)
        return true
    }
}

final class Monitor: ObservableObject {
    @Published var data = [Service: Snapshot]()
    @Published var busy = Set<Service>()
    @Published var failed = Set<Service>()
    @Published var now = Date()
    var updateIcons: () -> Void = {}

    func refresh(_ services: [Service] = Service.allCases) {
        now = Date()
        for service in services where !busy.contains(service) {
            busy.insert(service)
            DispatchQueue.global(qos: .utility).async {
                let snapshot = try? Providers.read(service)
                DispatchQueue.main.async {
                    self.busy.remove(service)
                    if let snapshot {
                        self.data[service] = snapshot
                        self.failed.remove(service)
                    } else {
                        self.data[service] = nil
                        self.failed.insert(service)
                    }
                    self.now = Date()
                    self.updateIcons()
                }
            }
        }
    }

    func weekly(_ service: Service) -> Double? {
        data[service]?.weekly(at: now)
    }
}

struct Row: View {
    let limit: Limit
    let now: Date
    var body: some View {
        let value = limit.value(at: now)
        let color = Color(nsColor: quotaColor(value))
        HStack(spacing: 6) {
            Text(limit.label).frame(width: 50, alignment: .leading)
            if let time = limit.countdown(at: now) {
                Text(time).font(.system(size: 10)).foregroundStyle(.secondary)
                    .help(limit.reset?.formatted() ?? "")
            }
            Spacer(minLength: 0)
            Text(limit.percentage(at: now))
                .fontWeight(.medium)
                .foregroundStyle(value.map { $0 <= 10 } == true ? color : Color.primary)
            ZStack {
                Circle().stroke(value == 0 ? color.opacity(0.55) : Color.secondary.opacity(0.2), lineWidth: 2)
                Circle().trim(from: 0, to: (value ?? 0) / 100)
                    .stroke(color, style: StrokeStyle(lineWidth: 2, lineCap: .round))
                    .rotationEffect(.degrees(-90))
            }.frame(width: 11, height: 11)
        }.font(.system(size: 11)).monospacedDigit().frame(height: 17)
    }
}

struct Panel: View {
    @ObservedObject var monitor: Monitor

    var body: some View {
        VStack(spacing: 0) {
            ForEach(Service.allCases, id: \.self) { service in
                if service != .antigravity { Divider() }
                section(service).padding(.horizontal, 12).padding(.vertical, 9)
            }
        }.frame(width: 268).fixedSize(horizontal: false, vertical: true)
    }

    func section(_ service: Service) -> some View {
        let snapshot = monitor.data[service]
        return VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 6) {
                Image(nsImage: logo(service, monitor.weekly(service)))
                    .resizable().frame(width: 14, height: 14)
                Text(service.rawValue).font(.system(size: 12, weight: .semibold))
                    .help(snapshot.map { "Updated \($0.date.formatted())" } ?? "No reading")
                Spacer()
                if monitor.busy.contains(service) {
                    ProgressView().controlSize(.mini)
                } else if monitor.failed.contains(service) {
                    if service == .claude {
                        Button("Set up…", action: setupClaude).foregroundStyle(Color.accentColor)
                    } else {
                        Text("Unavailable").foregroundStyle(.secondary)
                            .help(service == .codex ? "Run codex login" : "Check agy usage --json")
                    }
                }
                if service == .antigravity {
                    Button { monitor.refresh() } label: {
                        Image(systemName: "arrow.clockwise")
                    }.disabled(!monitor.busy.isEmpty).help("Refresh usage")
                    Button { NSApp.terminate(nil) } label: {
                        Image(systemName: "power")
                    }.help("Quit Usage Limits").padding(.leading, 3)
                }
            }.font(.system(size: 11)).buttonStyle(.plain)
            if let snapshot {
                ForEach(snapshot.pools.indices, id: \.self) { i in
                    let pool = snapshot.pools[i]
                    if !pool.name.isEmpty && (snapshot.pools.count > 1 || pool.name != service.rawValue) {
                        Text(pool.name).font(.system(size: 11, weight: .medium)).foregroundStyle(.secondary).padding(.top, 3)
                    }
                    let limits = pool.limits.sorted { $0.minutes > $1.minutes }
                    ForEach(limits.indices, id: \.self) { j in
                        Row(limit: limits[j], now: monitor.now)
                    }
                }
            }
        }
    }

    private func setupClaude() {
        let alert = NSAlert()
        alert.messageText = "Connect Claude Code"
        alert.informativeText = "Merge the statusLine entry into ~/.claude/settings.json. Keep any existing settings, then restart Claude Code and use it to receive your first reading."
        alert.addButton(withTitle: "Copy settings")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        let path = Bundle.main.executableURL!.path.replacingOccurrences(of: "'", with: "'\\''")
        let settings = ["statusLine": ["type": "command", "command": "'\(path)' --claude-status"]]
        let json = try! JSONSerialization.data(withJSONObject: settings, options: [.prettyPrinted, .withoutEscapingSlashes])
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(String(decoding: json, as: UTF8.self), forType: .string)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let monitor = Monitor()
    let popup = NSPopover()

    func applicationDidFinishLaunching(_ notification: Notification) {
        item.button?.target = self
        item.button?.action = #selector(toggle)
        popup.behavior = .transient
        let controller = NSHostingController(rootView: Panel(monitor: monitor))
        controller.sizingOptions = [.preferredContentSize, .intrinsicContentSize]
        popup.contentViewController = controller
        monitor.updateIcons = { [weak self] in self?.drawIcons() }
        drawIcons()
        monitor.refresh()
        Timer.scheduledTimer(withTimeInterval: 300, repeats: true) { [weak self] _ in
            self?.monitor.refresh()
        }
        Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in
            self?.monitor.refresh([.claude])
        }
        NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(wake),
            name: NSWorkspace.didWakeNotification, object: nil)
    }

    @objc func wake() { monitor.refresh() }

    func drawIcons() {
        let icons = Service.allCases.map { logo($0, monitor.weekly($0)) }
        item.button?.image = NSImage(size: NSSize(width: 66, height: 18), flipped: false) { _ in
            for (index, image) in icons.enumerated() {
                image.draw(at: NSPoint(x: index * 24, y: 0), from: .zero, operation: .sourceOver, fraction: 1)
            }
            return true
        }
        let summary = Service.allCases.map { service in
            service.rawValue + " · " + (monitor.weekly(service).map { "\(Int($0.rounded()))% left" } ?? "Unavailable")
        }.joined(separator: "\n")
        item.button?.toolTip = summary
        item.button?.setAccessibilityLabel("Weekly usage\n" + summary)
    }

    @objc func toggle() {
        guard let button = item.button else { return }
        if popup.isShown { popup.performClose(nil); return }
        monitor.now = Date()
        popup.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
    }
}

if CommandLine.arguments.contains("--verify-icons") {
    for service in Service.allCases {
        guard let url = Bundle.main.url(forResource: service.logo, withExtension: "svg"),
              let image = NSImage(contentsOf: url), image.isValid else {
            print("Cannot load", service.rawValue)
            exit(1)
        }
        print(service.rawValue, image.size)
    }
    exit(0)
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
