// Legge il testo delle schermate (Vision di macOS): una riga per riga riconosciuta, scritta in <immagine>.txt.
// Usato da lingue/italiano_rimasto.py per trovare i testi non tradotti nelle schermate in un'altra lingua.
//     swiftc -O -o leggi_testo leggi_testo.swift && ./leggi_testo schermata.png ...
import AppKit
import Vision

for p in CommandLine.arguments.dropFirst() {
    guard let im = NSImage(contentsOfFile: p), let cg = im.cgImage(forProposedRect: nil, context: nil, hints: nil) else { continue }
    let r = VNRecognizeTextRequest()
    r.recognitionLanguages = ["it-IT", "en-US"]
    r.recognitionLevel = .accurate
    try? VNImageRequestHandler(cgImage: cg).perform([r])
    let t = (r.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
    try? t.write(toFile: p + ".txt", atomically: true, encoding: .utf8)
}
