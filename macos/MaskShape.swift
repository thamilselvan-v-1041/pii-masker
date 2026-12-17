// The PII Masker icon: one smiling mask. Shared by the menu bar app (PIIMasker.swift) and the icon renderer
// (make_icons.swift), so the menu bar, app, web page and Windows tray all show the same shape.
import AppKit

enum MaskShape {
    /// Width / height of the mask (a face, a little taller than wide).
    static let aspect: CGFloat = 1 / 1.12

    /// The mask fitted and centred in `rect` (y up). Eyes and smile are cut out with the even-odd rule.
    static func path(in rect: CGRect) -> NSBezierPath {
        let w = min(rect.width, rect.height * aspect), h = w / aspect
        let ox = rect.midX - w / 2, oy = rect.midY - h / 2
        func p(_ x: CGFloat, _ y: CGFloat) -> NSPoint { NSPoint(x: ox + x * w, y: oy + y / 1.12 * h) }

        let b = NSBezierPath()
        // Face: slightly domed brow, full cheeks, rounded chin.
        b.move(to: p(0.04, 0.96))
        b.curve(to: p(0.96, 0.96), controlPoint1: p(0.34, 1.12), controlPoint2: p(0.66, 1.12))
        b.curve(to: p(0.50, 0.00), controlPoint1: p(1.02, 0.50), controlPoint2: p(0.82, 0.02))
        b.curve(to: p(0.04, 0.96), controlPoint1: p(0.18, 0.02), controlPoint2: p(-0.02, 0.50))
        b.close()
        // Happy eyes: arches, curved upward.
        for cx: CGFloat in [0.29, 0.71] {
            let eye = NSBezierPath()
            eye.move(to: p(cx - 0.14, 0.66))
            eye.curve(to: p(cx + 0.14, 0.66), controlPoint1: p(cx - 0.08, 0.84), controlPoint2: p(cx + 0.08, 0.84))
            eye.curve(to: p(cx - 0.14, 0.66), controlPoint1: p(cx + 0.07, 0.74), controlPoint2: p(cx - 0.07, 0.74))
            eye.close()
            b.append(eye)
        }
        // Smile: a wide crescent.
        let smile = NSBezierPath()
        smile.move(to: p(0.22, 0.42))
        smile.curve(to: p(0.78, 0.42), controlPoint1: p(0.36, 0.10), controlPoint2: p(0.64, 0.10))
        smile.curve(to: p(0.22, 0.42), controlPoint1: p(0.62, 0.28), controlPoint2: p(0.38, 0.28))
        smile.close()
        b.append(smile)
        b.windingRule = .evenOdd
        return b
    }

    /// Menu bar image (template): filled while the server runs, outline when stopped.
    /// 18 pt high, below the 22-24 pt menu bar, so nothing is cut off at the top or bottom.
    static func menuBarImage(filled: Bool, pt: CGFloat = 18) -> NSImage {
        let size = NSSize(width: (pt * aspect).rounded() + 2, height: pt)
        let img = NSImage(size: size, flipped: false) { r in
            NSColor.black.set()
            let path = path(in: r.insetBy(dx: 1, dy: 1))
            if filled { path.fill() } else { path.lineWidth = 1.3; path.stroke() }
            return true
        }
        img.isTemplate = true
        return img
    }
}
