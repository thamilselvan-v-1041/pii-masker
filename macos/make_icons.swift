// Renders every PII Masker icon from one shape, MaskShape (macos/MaskShape.swift), which the Mac menu bar
// also draws, so the app, plugin, web page and Windows tray all show the same single mask.
// Run from the repo root:
//   macos/make_icons.sh
import AppKit


let blue1 = NSColor(calibratedRed: 0.20, green: 0.45, blue: 0.95, alpha: 1)
let blue2 = NSColor(calibratedRed: 0.10, green: 0.25, blue: 0.70, alpha: 1)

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

/// App icon: white mask on a blue rounded square.
func appIcon(_ px: Int) -> Data {
    png(px) { r in
        let inset = r.width * 0.06, box = r.insetBy(dx: inset, dy: inset)
        let path = NSBezierPath(roundedRect: box, xRadius: box.width * 0.22, yRadius: box.width * 0.22)
        NSGradient(starting: blue1, ending: blue2)!.draw(in: path, angle: -90)
        NSColor.white.setFill()
        MaskShape.path(in: box.insetBy(dx: box.width * 0.15, dy: box.width * 0.15)).fill()
    }
}

/// Plain mask for the Windows tray: filled blue = running, grey outline = stopped.
func plain(_ px: Int, filled: Bool, _ color: NSColor) -> Data {
    png(px) { r in
        let path = MaskShape.path(in: r.insetBy(dx: 1, dy: 1))
        if filled { color.setFill(); path.fill() } else { color.setStroke(); path.lineWidth = CGFloat(px) / 14; path.stroke() }
    }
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
write(plain(32, filled: true, blue2), "windows/tray-running.png")           // Windows tray: running
write(plain(32, filled: false, grey), "windows/tray-stopped.png")                 // Windows tray: stopped
