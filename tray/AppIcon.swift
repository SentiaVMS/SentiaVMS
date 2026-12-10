import AppKit

/// Icona dell'app (Dock quando si aprono Impostazioni o Live view, Finder): disegnata qui, senza file di immagine.
/// Riquadro arrotondato in stile macOS nero (sfumatura leggera), telecamera bianca e pallino arancione "in registrazione".
/// installa.sh la esporta anche come AppIcon.icns nel pacchetto (SentiaVMS --esporta-icona <cartella.iconset>).
/// L'icona ufficiale (icona/SentiaVMS.png, copiata nel pacchetto come Resources/icona.png); senza quel file (copie di
/// prova) resta l'icona disegnata qui sotto.
private let bundledIcon: NSImage? = Bundle.main.url(forResource: "icona", withExtension: "png").flatMap { NSImage(contentsOf: $0) }

func makeAppIcon(_ side: CGFloat) -> NSImage {
    if let b = bundledIcon {
        let img = NSImage(size: NSSize(width: side, height: side))
        img.lockFocus()
        NSGraphicsContext.current?.imageInterpolation = .high
        b.draw(in: NSRect(x: 0, y: 0, width: side, height: side), from: .zero, operation: .sourceOver, fraction: 1)
        img.unlockFocus()
        return img
    }
    return NSImage(size: NSSize(width: side, height: side), flipped: false) { _ in
        let s = side
        // margine come le icone di sistema (il riquadro occupa ~80% del lato)
        let inset = s * 0.1
        let rect = NSRect(x: inset, y: inset, width: s - 2 * inset, height: s - 2 * inset)
        let radius = rect.width * 0.225
        let shape = NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius)

        // ombra leggera sotto il riquadro
        NSGraphicsContext.saveGraphicsState()
        let shadow = NSShadow()
        shadow.shadowColor = NSColor.black.withAlphaComponent(0.28)
        shadow.shadowBlurRadius = s * 0.025
        shadow.shadowOffset = NSSize(width: 0, height: -s * 0.012)
        shadow.set()
        NSColor(calibratedWhite: 0.05, alpha: 1).setFill()
        shape.fill()
        NSGraphicsContext.restoreGraphicsState()

        // sfumatura: nero in basso, grigio molto scuro in alto
        NSGraphicsContext.saveGraphicsState()
        shape.addClip()
        NSGradient(colors: [NSColor(calibratedWhite: 0.02, alpha: 1),
                            NSColor(calibratedWhite: 0.08, alpha: 1),
                            NSColor(calibratedWhite: 0.16, alpha: 1)])?
            .draw(in: rect, angle: 90)
        // luce morbida in alto (sfumatura, senza bordi netti)
        NSGradient(colors: [NSColor.white.withAlphaComponent(0.0), NSColor.white.withAlphaComponent(0.10)])?
            .draw(in: NSRect(x: rect.minX, y: rect.midY, width: rect.width, height: rect.height / 2), angle: 90)
        NSGraphicsContext.restoreGraphicsState()

        // bordo chiaro sottile: il riquadro nero resta visibile anche sul Dock scuro
        let edge = NSBezierPath(roundedRect: rect.insetBy(dx: s * 0.003, dy: s * 0.003), xRadius: radius, yRadius: radius)
        edge.lineWidth = max(1, s * 0.006)
        NSColor.white.withAlphaComponent(0.16).setStroke()
        edge.stroke()

        // telecamera bianca al centro
        let cfg = NSImage.SymbolConfiguration(pointSize: s * 0.40, weight: .semibold)
        if let sym = NSImage(systemSymbolName: "video.fill", accessibilityDescription: nil)?.withSymbolConfiguration(cfg) {
            let tinted = NSImage(size: sym.size, flipped: false) { r in
                sym.draw(in: r)
                NSColor.white.set()
                r.fill(using: .sourceAtop)
                return true
            }
            let w = tinted.size.width, h = tinted.size.height
            tinted.draw(in: NSRect(x: rect.midX - w / 2, y: rect.midY - h / 2 - s * 0.01, width: w, height: h))
        }

        // pallino arancione "in registrazione" con bagliore morbido e bordo chiaro sottile
        let d = s * 0.12
        let dot = NSRect(x: rect.maxX - d - s * 0.11, y: rect.maxY - d - s * 0.11, width: d, height: d)
        NSGraphicsContext.saveGraphicsState()
        let glow = NSShadow()
        glow.shadowColor = NSColor(calibratedRed: 1.0, green: 0.55, blue: 0.15, alpha: 0.9)
        glow.shadowBlurRadius = s * 0.035
        glow.shadowOffset = .zero
        glow.set()
        NSColor(calibratedRed: 1.0, green: 0.50, blue: 0.08, alpha: 1).setFill()
        NSBezierPath(ovalIn: dot).fill()
        NSGraphicsContext.restoreGraphicsState()
        let ring = NSBezierPath(ovalIn: dot.insetBy(dx: s * 0.004, dy: s * 0.004))
        ring.lineWidth = s * 0.008
        NSColor.white.withAlphaComponent(0.55).setStroke()
        ring.stroke()
        return true
    }
}

/// Scrive le immagini di un .iconset (per iconutil): icon_16x16.png ... icon_512x512@2x.png.
func exportIconset(to dir: URL) -> Int32 {
    try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    for base in [16, 32, 128, 256, 512] {
        for scale in [1, 2] {
            let px = base * scale
            let img = makeAppIcon(CGFloat(px))
            guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                                             samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                             colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { return 1 }
            rep.size = NSSize(width: px, height: px)
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
            img.draw(in: NSRect(x: 0, y: 0, width: px, height: px))
            NSGraphicsContext.restoreGraphicsState()
            let name = "icon_\(base)x\(base)" + (scale == 2 ? "@2x" : "") + ".png"
            do { try rep.representation(using: .png, properties: [:])?.write(to: dir.appendingPathComponent(name)) }
            catch { return 1 }
        }
    }
    return 0
}
