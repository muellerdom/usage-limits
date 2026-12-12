import SwiftUI
import AppKit

if CommandLine.arguments.contains("--claude-status") {
    try? Providers.capture(Providers.boundedRead(.standardInput))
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
    let source: NSImage
    if case .custom(let name) = service {
        source = NSImage(size: NSSize(width: 18, height: 18), flipped: false) { rect in
            let letter = NSAttributedString(string: String(name.prefix(1)).uppercased(),
                attributes: [.font: NSFont.systemFont(ofSize: 13, weight: .heavy)])
            letter.draw(at: NSPoint(x: rect.midX - letter.size().width / 2, y: 1))
            return true
        }
    } else if let url = Bundle.main.url(forResource: service.logo, withExtension: "svg"),
              let image = NSImage(contentsOf: url) {
        source = image
    } else {
        return NSImage(systemSymbolName: "questionmark.circle", accessibilityDescription: service.rawValue) ?? NSImage()
    }
    let color = quotaColor(percent)
    return NSImage(size: NSSize(width: 18, height: 18), flipped: false) { rect in
        source.draw(in: rect)
        NSColor.systemGray.setFill()
        rect.fill(using: .sourceAtop)
        if let percent {
            color.setFill()
            var fill = rect
            fill.size.width *= percent / 100
            fill.fill(using: .sourceAtop)
        }
        return true
    }
}

struct MenuReading {
    let service: Service
    let percent: Double?
    var group: QuotaGroup = .main

    var item: ProviderItem { group == .agyClaude ? .agyClaude : .service(service) }

    var title: String {
        if group == .agyClaude { return "AGY + Claude" }
        return service == .antigravity ? "Antigravity (Gemini)" : service.rawValue
    }

    var image: NSImage {
        guard group == .agyClaude else { return logo(service, percent) }
        let agy = logo(.antigravity, percent)
        let size = NSSize(width: agy.size.width + 3, height: agy.size.height)
        return NSImage(size: size, flipped: false) { rect in
            agy.draw(at: .zero, from: .zero, operation: .sourceOver, fraction: 1)
            let x = rect.maxX - 3.5
            let y = rect.maxY - 3.5
            let plus = NSBezierPath()
            plus.move(to: NSPoint(x: x - 2.5, y: y))
            plus.line(to: NSPoint(x: x + 2.5, y: y))
            plus.move(to: NSPoint(x: x, y: y - 2.5))
            plus.line(to: NSPoint(x: x, y: y + 2.5))
            plus.lineWidth = 1.75
            plus.lineCapStyle = .round
            NSColor.labelColor.setStroke()
            plus.stroke()
            return true
        }
    }
}

func menuIcon(_ reading: MenuReading, _ mode: PercentageMode, threshold: Int) -> NSImage {
    let image = reading.image
    guard mode.shows(reading.percent, threshold: threshold) else { return image }
    let label = NSAttributedString(string: percentageText(reading.percent), attributes: [
        .font: NSFont.monospacedDigitSystemFont(ofSize: 11, weight: .medium),
        .foregroundColor: NSColor.labelColor
    ])
    let size = label.size()
    let labelX = image.size.width + 3
    return NSImage(size: NSSize(width: labelX + ceil(size.width), height: 18), flipped: false) { rect in
        image.draw(at: .zero, from: .zero, operation: .sourceOver, fraction: 1)
        label.draw(at: NSPoint(x: labelX, y: floor(rect.midY - size.height / 2)))
        return true
    }
}

final class Monitor: ObservableObject {
    @Published var data = [Service: Snapshot]()
    @Published var busy = Set<Service>()
    @Published var failed = Set<Service>()
    @Published var now = Date()
    @Published private(set) var feeds: [String: String]
    @Published private(set) var windows: [String: Int]

    func window(_ item: ProviderItem) -> QuotaWindow {
        QuotaWindow(rawValue: windows[item.name] ?? 0) ?? .weekly
    }

    func select(_ window: QuotaWindow, for item: ProviderItem) {
        windows[item.name] = window.rawValue
        save(windows, forKey: "quotaWindows")
        updateIcons()
    }

    func addFeed(name: String, url: URL) {
        feeds[name] = url.absoluteString
        save(feeds, forKey: "usageFeeds")
        order.append(.service(.custom(name)))
        save(order.map(\.name), forKey: "providerOrder")
        setEnabled(.custom(name), true)
    }

    func removeFeed(_ name: String) {
        let service = Service.custom(name)
        setEnabled(service, false)
        feeds.removeValue(forKey: name)
        order.removeAll { $0 == .service(service) }
        windows.removeValue(forKey: name)
        save(feeds, forKey: "usageFeeds")
        save(order.map(\.name), forKey: "providerOrder")
        save(windows, forKey: "quotaWindows")
    }

    var updateIcons: () -> Void = {}

    private let defaults: UserDefaults
    @Published private(set) var saved = false
    private var resetMessage: DispatchWorkItem?
    private var lastCheck = [Service: Date]()

    private func save(_ value: Any, forKey key: String) {
        defaults.set(value, forKey: key)
        saved = true
        resetMessage?.cancel()
        let reset = DispatchWorkItem { [weak self] in self?.saved = false }
        resetMessage = reset
        DispatchQueue.main.asyncAfter(deadline: .now() + 2, execute: reset)
    }

    func refreshDue(opening: Bool = false) {
        let date = Date()
        refresh(enabled.filter { service in
            let age = date.timeIntervalSince(lastCheck[service] ?? .distantPast)
            return age < 0 || age >= (opening ? 15 : service == .claude ? 30 : 60) - 0.5
        })
    }
    @Published private(set) var enabled: [Service]

    @Published var showAgyClaude: Bool {
        didSet {
            save(showAgyClaude, forKey: "showAgyClaude")
            updateIcons()
        }
    }

    @Published private(set) var order: [ProviderItem]

    var visibleItems: [ProviderItem] {
        order.filter { $0 != .agyClaude || enabled.contains(.antigravity) }
    }

    func move(_ item: ProviderItem, by step: Int) {
        let visible = visibleItems
        guard let current = visible.firstIndex(of: item), visible.indices.contains(current + step),
              let from = order.firstIndex(of: item),
              let to = order.firstIndex(of: visible[current + step]) else { return }
        order.swapAt(from, to)
        save(order.map(\.name), forKey: "providerOrder")
        updateIcons()
    }

    var readings: [MenuReading] {
        visibleItems.compactMap { item in
            switch item {
            case .service(let service):
                return enabled.contains(service) ? MenuReading(service: service, percent: value(service)) : nil
            case .agyClaude:
                return showAgyClaude ? agyClaudeReading : nil
            }
        }
    }

    var agyClaudeReading: MenuReading {
        MenuReading(service: .antigravity, percent: data[.antigravity]?.remaining(window(.agyClaude), at: now, group: .agyClaude),
                    group: .agyClaude)
    }

    @Published var threshold: Int {
        didSet {
            save(threshold, forKey: "threshold")
            updateIcons()
        }
    }

    @Published var percentagePosition: PercentageMode {
        didSet {
            save(percentagePosition.rawValue, forKey: "percentagePosition")
            updateIcons()
        }
    }

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        let sources = defaults.dictionary(forKey: "usageFeeds") as? [String: String] ?? [:]
        feeds = sources
        windows = defaults.dictionary(forKey: "quotaWindows") as? [String: Int] ?? [:]
        order = ProviderItem.ordered(defaults.stringArray(forKey: "providerOrder") ?? [], custom: Array(sources.keys))
        showAgyClaude = defaults.bool(forKey: "showAgyClaude")
        threshold = min(100, max(0, defaults.object(forKey: "threshold") as? Int ?? 20))
        let mode = defaults.string(forKey: "percentagePosition") ?? ""
        percentagePosition = PercentageMode(rawValue: mode) ?? .threshold
        let saved = defaults.stringArray(forKey: "enabledProviders")
        enabled = (Service.allCases + sources.keys.map(Service.custom)).filter { saved?.contains($0.rawValue) ?? true }
    }

    func setEnabled(_ service: Service, _ on: Bool) {
        guard enabled.contains(service) != on else { return }
        if on { enabled.append(service) } else { enabled.removeAll { $0 == service } }
        save(enabled.map(\.rawValue), forKey: "enabledProviders")
        data[service] = nil
        failed.remove(service)
        updateIcons()
        if on { refresh([service]) }
    }

    func refresh(_ services: [Service]? = nil) {
        now = Date()
        for service in services ?? enabled where enabled.contains(service) && !busy.contains(service) {
            lastCheck[service] = now
            busy.insert(service)
            let source = feeds[service.rawValue]
            Task.detached(priority: .utility) {
                let snapshot: Snapshot?
                if case .custom = service, let source, let url = URL(string: source) {
                    snapshot = try? await UsageFeed.read(url)
                } else {
                    snapshot = try? Providers.read(service)
                }
                await MainActor.run {
                    self.busy.remove(service)
                    guard self.enabled.contains(service) else { return }
                    guard self.feeds[service.rawValue] == source else {
                        self.refresh([service])
                        return
                    }
                    self.data[service] = snapshot
                    if snapshot == nil { self.failed.insert(service) } else { self.failed.remove(service) }
                    self.now = Date()
                    self.updateIcons()
                }
            }
        }
    }

    func value(_ service: Service) -> Double? {
        data[service]?.remaining(window(.service(service)), at: now)
    }
}

struct QuotaRow: View {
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

struct ProviderOverview: View {
    let service: Service
    @ObservedObject var monitor: Monitor
    var snapshot: Snapshot? { monitor.data[service] }
    var now: Date { monitor.now }

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 6) {
                Image(nsImage: logo(service, monitor.value(service)))
                    .resizable().frame(width: 14, height: 14)
                Text(service.rawValue).font(.system(size: 12, weight: .semibold)).foregroundStyle(Color.primary).lineLimit(1)
                Spacer(minLength: 4)
                if monitor.busy.contains(service) {
                    Text("Refreshing…")
                } else if let snapshot {
                    Text(snapshot.date, style: .time).font(.system(size: 10)).help(snapshot.date.formatted())
                } else {
                    if case .custom = service {
                        Text("Can’t read JSON")
                    } else {
                        Text("Unavailable")
                    }
                }
            }.font(.system(size: 11)).foregroundStyle(.secondary)
            if let snapshot {
                ForEach(snapshot.pools.indices, id: \.self) { i in
                    let pool = snapshot.pools[i]
                    if !pool.name.isEmpty && (snapshot.pools.count > 1 || pool.name != service.rawValue) {
                        Text(pool.name).font(.system(size: 11, weight: .medium)).foregroundStyle(.secondary).padding(.top, 3)
                    }
                    let limits = pool.limits.sorted { $0.minutes > $1.minutes }
                    ForEach(limits.indices, id: \.self) { j in
                        QuotaRow(limit: limits[j], now: now)
                    }
                }
            }
        }.padding(.horizontal, 12).padding(.vertical, 5)
            .frame(width: 268).fixedSize(horizontal: false, vertical: true)
    }
}

struct ProviderSettings: View {
    @ObservedObject var monitor: Monitor
    let addProvider: () -> Void

    var body: some View {
        VStack(spacing: 12) {
            ScrollView {
                VStack(spacing: 0) {
                    ForEach(monitor.visibleItems, id: \.self) { item in
                        providerRow(item)
                        Divider()
                    }
                }
            }
            HStack {
                Button("Add Provider…", action: addProvider)
                Spacer()
                Picker("Percentage", selection: $monitor.percentagePosition) {
                    Text("Off").tag(PercentageMode.off)
                    Text("Always").tag(PercentageMode.right)
                    Text("At or below").tag(PercentageMode.threshold)
                }.fixedSize()
                if monitor.percentagePosition == .threshold {
                    Stepper("\(monitor.threshold)%", value: $monitor.threshold, in: 0...100)
                        .monospacedDigit().fixedSize()
                }
            }
        }.padding(16).frame(width: 560, height: 340)
        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 0) {
                Divider()
                HStack {
                    Spacer()
                    if monitor.saved {
                        Label("Saved", systemImage: "checkmark.circle.fill").foregroundStyle(.green)
                    } else {
                        Text("Changes are saved automatically").foregroundStyle(.secondary)
                    }
                }.font(.system(size: 12, weight: .medium)).frame(height: 34).padding(.horizontal, 16)
            }
        }
    }

    func providerRow(_ item: ProviderItem) -> some View {
        HStack(spacing: 8) {
            switch item {
            case .service(let service):
                Image(nsImage: logo(service, monitor.value(service))).frame(width: 23, alignment: .leading)
            case .agyClaude:
                Image(nsImage: monitor.agyClaudeReading.image).frame(width: 23, alignment: .leading)
            }
            Text(item.name).fontWeight(.medium).lineLimit(1).help(item.name)
            Spacer()
            if case .service(let service) = item {
                if case .custom(let name) = service {
                    Button("Remove…") { remove(name) }.help(monitor.feeds[name] ?? "")
                } else {
                    Button("Set up…") { setup(service) }
                }
            }
            Picker("Menu bar limit for " + item.name, selection: Binding(
                get: { monitor.window(item) }, set: { monitor.select($0, for: item) }
            )) {
                ForEach(QuotaWindow.allCases, id: \.self) { Text($0.title).tag($0) }
            }.labelsHidden().frame(width: 94)
            switch item {
            case .service(let service):
                Toggle(item.name, isOn: Binding(get: { monitor.enabled.contains(service) },
                    set: { monitor.setEnabled(service, $0) }))
            case .agyClaude:
                Toggle(item.name, isOn: $monitor.showAgyClaude)
            }
            HStack(spacing: 2) {
                Button { monitor.move(item, by: -1) } label: {
                    Image(systemName: "chevron.up").frame(width: 20, height: 20)
                }.disabled(item == monitor.visibleItems.first).help("Move \(item.name) up")
                Button { monitor.move(item, by: 1) } label: {
                    Image(systemName: "chevron.down").frame(width: 20, height: 20)
                }.disabled(item == monitor.visibleItems.last).help("Move \(item.name) down")
            }.buttonStyle(.borderless)
        }.labelsHidden().toggleStyle(.switch).controlSize(.small).padding(.vertical, 11)
    }

    private func remove(_ name: String) {
        let alert = NSAlert()
        alert.messageText = "Remove " + name + "?"
        alert.informativeText = "The source file or feed will be left untouched."
        alert.addButton(withTitle: "Remove")
        alert.addButton(withTitle: "Cancel")
        if alert.runModal() == .alertFirstButtonReturn { monitor.removeFeed(name) }
    }

    private func setup(_ service: Service) {
        let alert = NSAlert()
        alert.messageText = "Connect " + service.rawValue
        let command: String
        switch service {
        case .custom: return
        case .antigravity:
            alert.informativeText = "Install the Antigravity CLI and sign in with Google. Run agy usage --json in Terminal to check for usage groups, then refresh Usage Limits."
            command = "agy usage --json"
        case .codex:
            alert.informativeText = "Install the Codex CLI. Run codex login in Terminal, choose ChatGPT and complete sign-in. Then refresh Usage Limits. API keys may have no weekly allowance."
            command = "codex login"
        case .claude:
            alert.informativeText = "Merge the statusLine entry into ~/.claude/settings.json. Keep any existing settings, then restart Claude Code and use it to receive your first reading."
            command = claudeSettings()
        }
        alert.addButton(withTitle: service == .claude ? "Copy settings" : "Copy command")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(command, forType: .string)
    }

    private func claudeSettings() -> String {
        let path = Bundle.main.executableURL!.path.replacingOccurrences(of: "'", with: "'\\''")
        let settings = ["statusLine": ["type": "command", "command": "'\(path)' --claude-status"]]
        let json = try! JSONSerialization.data(withJSONObject: settings, options: [.prettyPrinted, .withoutEscapingSlashes])
        return String(decoding: json, as: UTF8.self)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let monitor = Monitor()
    private var settings: NSWindow?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        menu.delegate = self
        item.menu = menu
        // Accessory apps need an Edit menu for standard shortcuts in the feed form.
        let main = NSMenu()
        let edit = NSMenu(title: "Edit")
        main.addItem(withTitle: "Usage Limits", action: nil, keyEquivalent: "").submenu = NSMenu()
        main.addItem(withTitle: "Edit", action: nil, keyEquivalent: "").submenu = edit
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApp.mainMenu = main
        monitor.updateIcons = { [weak self] in self?.drawIcons() }
        drawIcons()
        monitor.refresh()
        let timer = Timer(timeInterval: 5, repeats: true) { [weak self] _ in
            self?.monitor.refreshDue()
            self?.drawIcons()
        }
        RunLoop.main.add(timer, forMode: .common)
        NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(wake),
            name: NSWorkspace.didWakeNotification, object: nil)
    }

    @objc func wake() { monitor.refresh() }

    func drawIcons() {
        guard !monitor.enabled.isEmpty else {
            item.button?.image = NSImage(systemSymbolName: "gearshape", accessibilityDescription: "Providers")
            item.button?.toolTip = "Choose providers"
            item.button?.setAccessibilityLabel("Usage Limits, choose providers")
            return
        }
        let readings = monitor.readings
        let icons = readings.map { menuIcon($0, monitor.percentagePosition, threshold: monitor.threshold) }
        let width = icons.reduce(CGFloat.zero) { $0 + $1.size.width + 6 } - 6
        item.button?.image = NSImage(size: NSSize(width: width, height: 18), flipped: false) { _ in
            var x: CGFloat = 0
            for image in icons {
                image.draw(at: NSPoint(x: x, y: 0), from: .zero, operation: .sourceOver, fraction: 1)
                x += image.size.width + 6
            }
            return true
        }
        let summary = readings.map { reading in
            reading.title + " · " + monitor.window(reading.item).title + " · " + (reading.percent.map { percentageText($0) + " left" } ?? "Unavailable")
        }.joined(separator: "\n")
        item.button?.toolTip = summary
        item.button?.setAccessibilityLabel("Usage Limits\n" + summary)
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        monitor.refreshDue(opening: true)
        populate(menu)
    }

    func populate(_ menu: NSMenu) {
        menu.removeAllItems()
        if monitor.enabled.isEmpty {
            menu.addItem(withTitle: "No providers enabled", action: nil, keyEquivalent: "")
            menu.addItem(.separator())
        }
        // Both Antigravity pools share one section, even with separate status icons.
        for item in monitor.order {
            guard case .service(let service) = item, monitor.enabled.contains(service) else { continue }
            let overview = ProviderOverview(service: service, monitor: monitor)
            let view = NSHostingView(rootView: overview)
            view.setFrameSize(view.fittingSize)
            let section = NSMenuItem(title: service.rawValue, action: nil, keyEquivalent: "")
            section.view = view
            menu.addItem(section)
            menu.addItem(.separator())
        }
        menu.addItem(withTitle: "Refresh Usage", action: #selector(refreshNow), keyEquivalent: "r").target = self
        menu.addItem(withTitle: "Add Provider…", action: #selector(addProvider), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Providers…", action: #selector(openSettings), keyEquivalent: ",").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit Usage Limits", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    }

    @objc private func refreshNow() { monitor.refresh() }

    @objc private func openSettings() {
        if settings == nil {
            let view = ProviderSettings(monitor: monitor) { [weak self] in self?.addProvider() }
            let window = NSWindow(contentViewController: NSHostingController(rootView: view))
            window.title = "Usage Limits — Providers"
            window.styleMask = [.titled, .closable, .miniaturizable]
            window.isReleasedWhenClosed = false
            window.center()
            settings = window
        }
        NSApp.activate()
        settings?.makeKeyAndOrderFront(nil)
    }

    @objc private func browse(_ sender: NSButton) {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json]
        panel.allowsMultipleSelection = false
        if panel.runModal() == .OK, let url = panel.url,
           let field = sender.superview?.viewWithTag(10) as? NSTextField {
            field.stringValue = url.path
        }
    }

    @objc private func addProvider() {
        NSApp.activate()
        let alert = NSAlert()
        alert.messageText = "Add Provider"
        let instructions = """
        Choose a JSON file or a direct HTTPS feed without credentials or query parameters. Use remaining percentages from 0 to 100. Either window can be omitted.

        {"weekly": 72, "fiveHour": 41}
        """
        alert.informativeText = instructions
        let form = NSView(frame: NSRect(x: 0, y: 0, width: 380, height: 66))
        let name = NSTextField(frame: NSRect(x: 0, y: 38, width: 380, height: 24))
        name.placeholderString = "Provider name"
        let source = NSTextField(frame: NSRect(x: 0, y: 2, width: 286, height: 24))
        source.placeholderString = "File path or https://…"
        source.tag = 10
        let button = NSButton(title: "Browse…", target: self, action: #selector(browse(_:)))
        button.frame = NSRect(x: 290, y: 0, width: 90, height: 28)
        for field in [name, source] {
            field.isEditable = true
            field.cell?.isScrollable = true
            form.addSubview(field)
        }
        form.addSubview(button)
        alert.accessoryView = form
        alert.window.initialFirstResponder = name
        alert.addButton(withTitle: "Add")
        alert.addButton(withTitle: "Cancel")
        while alert.runModal() == .alertFirstButtonReturn {
            let title = name.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            let path = source.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !title.isEmpty, title.count <= 32, title.rangeOfCharacter(from: .controlCharacters) == nil,
                  !monitor.order.contains(where: { $0.name.caseInsensitiveCompare(title) == .orderedSame }) else {
                alert.informativeText = "Choose a unique name of 1–32 characters.\n\n" + instructions
                continue
            }
            let location = path.hasPrefix("/") ? URL(fileURLWithPath: path) : URL(string: path)
            guard let url = location, UsageFeed.valid(url),
                  !url.isFileURL || FileManager.default.isReadableFile(atPath: url.path) else {
                alert.informativeText = "Check the file path or feed address.\n\n" + instructions
                continue
            }
            monitor.addFeed(name: title, url: url)
            return
        }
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
