// Renders every PII Masker icon from one source, the "theatermasks" symbol used in the Mac menu bar,
// so the app, plugin, web page and Windows tray all show the same mask.
// Run from the repo root:  swift macos/make_icons.swift
import AppKit

let blue1 = NSColor(calibratedRed: 0.20, green: 0.45, blue: 0.95, alpha: 1)
let blue2 = NSColor(calibratedRed: 0.10, green: 0.25, blue: 0.70, alpha: 1)

func symbol(_ name: String, _ size: CGFloat, _ color: NSColor) -> NSImage {
    let cfg = NSImage.SymbolConfiguration(pointSize: size, weight: .semibold)
        .applying(NSImage.SymbolConfiguration(paletteColors: [color]))
    return NSImage(systemSymbolName: name, accessibilityDescription: nil)!.withSymbolConfiguration(cfg)!
}

func png(_ px: Int, _ draw: (CGRect) -> Void) -> Data {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                               samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                               bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    draw(CGRect(x: 0, y: 0, width: px, height: px))
    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])!
}

func centered(_ img: NSImage, in r: CGRect, scale: CGFloat) {
    let s = img.size, k = min(r.width * scale / s.width, r.height * scale / s.height)
    let w = s.width * k, h = s.height * k
    img.draw(in: CGRect(x: r.midX - w / 2, y: r.midY - h / 2, width: w, height: h))
}

/// App icon: white mask on a blue rounded square.
func appIcon(_ px: Int) -> Data {
    png(px) { r in
        let inset = r.width * 0.06, box = r.insetBy(dx: inset, dy: inset)
        let path = NSBezierPath(roundedRect: box, xRadius: box.width * 0.22, yRadius: box.width * 0.22)
        NSGradient(starting: blue1, ending: blue2)!.draw(in: path, angle: -90)
        centered(symbol("theatermasks.fill", 512, .white), in: box, scale: 0.68)
    }
}

/// Plain mask for small places (tray, favicon): filled blue = running, grey outline = stopped.
func plain(_ px: Int, _ name: String, _ color: NSColor) -> Data {
    png(px) { r in centered(symbol(name, 256, color), in: r, scale: 0.96) }
}

func write(_ data: Data, _ path: String) {
    try! data.write(to: URL(fileURLWithPath: path)); print("wrote \(path)")
}

/// .ico with PNG entries (Windows Vista and later read these).
func ico(_ sizes: [Int], _ make: (Int) -> Data, _ path: String) {
    let images = sizes.map(make)
    var d = Data([0, 0, 1, 0, UInt8(sizes.count), 0])
    var offset = 6 + 16 * sizes.count
    for (n, img) in zip(sizes, images) {
        var e = Data([UInt8(n % 256), UInt8(n % 256), 0, 0, 1, 0, 32, 0])
        withUnsafeBytes(of: UInt32(img.count).littleEndian) { e.append(contentsOf: $0) }
        withUnsafeBytes(of: UInt32(offset).littleEndian) { e.append(contentsOf: $0) }
        d.append(e); offset += img.count
    }
    images.forEach { d.append($0) }
    write(d, path)
}

let grey = NSColor(calibratedWhite: 0.45, alpha: 1)
write(appIcon(1024), "claude-plugin/plugins/pii-masker/.claude-plugin/icon.png")   // plugin + Mac app icon (build_dmg.sh)
write(appIcon(256), "pii_masker/web/icon.png")                                     // web page logo + browser tab
ico([16, 24, 32, 48, 64, 128, 256], appIcon, "windows/app.ico")                    // Windows exe + installer
write(plain(32, "theatermasks.fill", blue2), "windows/tray-running.png")           // Windows tray: running
write(plain(32, "theatermasks", grey), "windows/tray-stopped.png")                 // Windows tray: stopped
