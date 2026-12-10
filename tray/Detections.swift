// Rilevamenti in diretta nella Live view (a pieno riquadro): riquadri del modello D-FINE-X sopra il video, con le aree
// «dentro» / «fuori» della telecamera (26/11, revisione UX: per vedere se una persona e' dentro la proprieta').
// Il servizio li condivide solo mentre la Live view li chiede (anteprima.py, HTTP su 127.0.0.1:47811).
// Camera non sotto analisi: conferma dell'utente, poi analisi SOLO per l'anteprima, fermata alla chiusura.
import AppKit
import SwiftUI

let detectionPort = 47811

struct DetBox: Decodable, Hashable {
    let tipo: String     // persona | persona_piccola | persona_sfocata | oggetto
    let nome: String
    let p: Double
    let x: Double, y: Double, w: Double, h: Double
}

struct DetFrame: Decodable {
    let fonte: String    // analisi | anteprima
    let evento: Bool?
    let oggetti: [DetBox]
    let eta: Double
}

struct DetStatus: Decodable {
    // assenti nelle risposte d'errore del servizio (solo {"errore": ...}): analisi mancante vale «no»
    let camera: String?
    let analisi: String?  // attiva | anteprima | no
    let modello: String?
    let rilevamenti: DetFrame?
    let errore: String?
}

func detectionRequest(_ path: String, camera: String, post: Bool = false,
                      _ done: @escaping (DetStatus?) -> Void) {
    var c = URLComponents()
    c.scheme = "http"; c.host = "127.0.0.1"; c.port = detectionPort; c.path = path
    let parts = path.split(separator: "?", maxSplits: 1)
    c.path = String(parts[0])
    var items = [URLQueryItem(name: "camera", value: camera)]
    if parts.count > 1 { items.append(URLQueryItem(name: "azione", value: String(parts[1]))) }
    c.queryItems = items
    var r = URLRequest(url: c.url!, timeoutInterval: 3)
    r.httpMethod = post ? "POST" : "GET"
    URLSession.shared.dataTask(with: r) { data, _, _ in
        let s = data.flatMap { try? JSONDecoder().decode(DetStatus.self, from: $0) }
        DispatchQueue.main.async { done(s) }
    }.resume()
}

extension LiveModel {
    /// Pulsante "Rilevamenti" (solo a pieno riquadro).
    func toggleDetections(_ c: LiveCamera) {
        if detCam == c.name { stopDetections(); return }
        stopDetections()
        detectionRequest("/stato", camera: c.name) { [weak self] s in
            guard let self = self, self.focused == c.name else { return }
            guard let s = s else {
                let a = NSAlert()
                a.messageText = "Il programma di sorveglianza non risponde"
                a.informativeText = "Il riconoscimento gira dentro il programma di sorveglianza, che ora si sta accendendo o sta ripartendo: riprova tra qualche secondo. Se il problema resta, guarda la prima riga del menu SentiaVMS nella barra."
                a.addButton(withTitle: "OK")
                a.runModal()
                return
            }
            if let e = s.errore, s.analisi == nil {
                self.showToast("Rilevamenti non disponibili: \(e)")
                return
            }
            if (s.analisi ?? "no") == "no" {
                let a = NSAlert()
                a.messageText = "«\(c.name)» non è sotto analisi in questo momento"
                a.informativeText = "Vuoi avviare il riconoscimento solo per questa anteprima?\n\nIl sistema guarderà la telecamera finché l'anteprima resta aperta, usando la scheda grafica del Mac. Non registra eventi, non manda notifiche e non attiva allarme o automazioni. Si ferma da solo quando chiudi l'anteprima o spegni i rilevamenti."
                a.addButton(withTitle: "Avvia per l'anteprima")
                a.addButton(withTitle: "Annulla")
                let autoYes = CommandLine.arguments.contains("--conferma-automatica")  // solo per le prove
                guard autoYes || a.runModal() == .alertFirstButtonReturn, self.focused == c.name else { return }
                detectionRequest("/anteprima?avvia", camera: c.name, post: true) { [weak self] r in
                    guard let self = self else { return }
                    if let e = r?.errore {
                        self.showToast("Riconoscimento non avviato: \(e)")
                        return
                    }
                    guard r != nil else { self.showToast("Il programma di sorveglianza non risponde"); return }
                    self.detOwnPreview = true
                    self.beginPolling(c.name)
                }
            } else {
                self.detOwnPreview = false
                self.beginPolling(c.name)
            }
        }
    }

    private func beginPolling(_ name: String) {
        detCam = name
        detStatus = nil
        detFailures = 0
        detTimer?.invalidate()
        detTimer = Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { [weak self] _ in
            guard let self = self, self.detCam == name, !self.detInFlight else { return }
            self.detInFlight = true
            detectionRequest("/rilevamenti", camera: name) { [weak self] s in
                guard let self = self else { return }
                self.detInFlight = false
                guard self.detCam == name else { return }
                guard let s = s else {
                    self.detFailures += 1
                    if self.detFailures >= 10 {
                        self.stopDetections()
                        self.showToast("Collegamento con il programma di sorveglianza perso: rilevamenti spenti")
                    }
                    return
                }
                self.detFailures = 0
                if (s.analisi ?? "no") == "no" {
                    // l'analisi della sorveglianza si e' fermata (es. "solo su evento") o l'anteprima e' finita
                    let own = self.detOwnPreview
                    self.stopDetections()
                    self.showToast(own ? "Riconoscimento per l'anteprima fermato" :
                        "L'analisi della sorveglianza su «\(name)» si è fermata: premi di nuovo il pulsante per avviarla solo per l'anteprima")
                    return
                }
                self.detStatus = s
            }
        }
    }

    /// Spegne i rilevamenti; se l'analisi era stata avviata per l'anteprima, il servizio la ferma.
    func stopDetections() {
        detTimer?.invalidate()
        detTimer = nil
        if let name = detCam, detOwnPreview {
            detectionRequest("/anteprima?ferma", camera: name, post: true) { _ in }
        }
        detCam = nil
        detStatus = nil
        detOwnPreview = false
        detInFlight = false
    }
}

/// Riquadri sopra il video (immagine adattata 16:9 dentro il riquadro, come il layer del video).
/// Con le aree della proprieta' della telecamera (sola visualizzazione: verde dentro, arancione fuori come nell'editor;
/// prima inquadratura e contorni fissi, come li usa l'avviso «Estraneo nella proprietà»).
struct DetectionOverlay: View {
    let status: DetStatus?
    var areas: [LiveArea] = []

    static func color(_ b: DetBox) -> Color {
        switch b.tipo {
        case "persona": return .red
        case "persona_piccola", "persona_sfocata": return .yellow
        case "persona_zona", "persona_scena": return .gray
        default: return .cyan
        }
    }

    static func label(_ b: DetBox) -> String {
        let pct = "\(Int((b.p * 100).rounded()))%"
        switch b.tipo {
        case "persona_piccola": return "persona \(pct) · troppo piccola, non conta"
        case "persona_sfocata": return "persona \(pct) · sfocata (insetto?), non conta"
        case "persona_zona": return "persona \(pct) · zona ignorata, non conta"
        case "persona_scena": return "persona \(pct) · oggetto fermo della scena, non conta"
        default: return "\(b.nome) \(pct)"
        }
    }

    var legend: String {
        guard let s = status else { return "Rilevamenti: collegamento…" }
        if s.analisi == "anteprima", let m = s.modello, m != "pronto" {
            return "Rilevamenti solo per l'anteprima: \(m)…"
        }
        var t = s.analisi == "attiva" ? "Rilevamenti dell'analisi della sorveglianza" : "Rilevamenti solo per l'anteprima"
        if s.rilevamenti?.evento == true { t += " · evento in corso" }
        return t
    }

    var body: some View {
        GeometryReader { geo in
            let aspect: CGFloat = 16.0 / 9.0
            let w = min(geo.size.width, geo.size.height * aspect)
            let h = w / aspect
            let ox = (geo.size.width - w) / 2, oy = (geo.size.height - h) / 2
            let fresh = (status?.rilevamenti?.eta ?? 99) < 1.5
            ZStack(alignment: .topLeading) {
                // aree sotto i riquadri, visibili anche mentre i rilevamenti si collegano
                ForEach(areas, id: \.self) { a in
                    let col: Color = a.inside ? .green : .orange
                    let pts = a.points.map { CGPoint(x: ox + $0[0] * w, y: oy + $0[1] * h) }
                    let shape = Path { p in p.addLines(pts); p.closeSubpath() }
                    shape.fill(col.opacity(0.12))
                    shape.stroke(col, style: StrokeStyle(lineWidth: 2, dash: a.inside ? [] : [8, 5]))
                    if let first = pts.min(by: { $0.y < $1.y }) {
                        Text(a.name).font(.system(size: 11, weight: .semibold)).foregroundStyle(.black)
                            .padding(.horizontal, 4).padding(.vertical, 1).background(col.opacity(0.85))
                            .fixedSize()
                            .offset(x: first.x, y: max(oy, first.y - 16))
                    }
                }
                if fresh, let boxes = status?.rilevamenti?.oggetti {
                    ForEach(boxes, id: \.self) { b in
                        let col = DetectionOverlay.color(b)
                        let rect = CGRect(x: ox + b.x * w, y: oy + b.y * h, width: b.w * w, height: b.h * h)
                        Rectangle()
                            .stroke(col, style: StrokeStyle(lineWidth: b.tipo == "persona" ? 2.5 : 1.5,
                                                            dash: b.tipo == "oggetto" || b.tipo == "persona" ? [] : [6, 4]))
                            .frame(width: rect.width, height: rect.height)
                            .offset(x: rect.minX, y: rect.minY)
                        Text(DetectionOverlay.label(b))
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(b.tipo == "persona" ? Color.white : Color.black)
                            .padding(.horizontal, 4).padding(.vertical, 1)
                            .background(col.opacity(0.85))
                            .fixedSize()
                            .offset(x: rect.minX, y: max(oy, rect.minY - 16))
                    }
                }
                HStack(spacing: 6) {
                    Circle().fill(status?.analisi == "attiva" ? Color.green : Color.orange).frame(width: 8, height: 8)
                    Text(legend).font(.caption.weight(.medium)).foregroundStyle(.white)
                    if fresh {
                        Text("persona").font(.caption2).padding(.horizontal, 4).background(Color.red.opacity(0.85))
                        Text("non conta").font(.caption2).foregroundStyle(.black).padding(.horizontal, 4)
                            .background(Color.yellow.opacity(0.85))
                        Text("ignorata (zona o oggetto fermo)").font(.caption2).foregroundStyle(.black).padding(.horizontal, 4)
                            .background(Color.gray.opacity(0.85))
                        Text("altro oggetto").font(.caption2).foregroundStyle(.black).padding(.horizontal, 4)
                            .background(Color.cyan.opacity(0.85))
                    }
                    if areas.contains(where: \.inside) {
                        Text("area dentro").font(.caption2).foregroundStyle(.black).padding(.horizontal, 4)
                            .background(Color.green.opacity(0.85))
                    }
                    if areas.contains(where: { !$0.inside }) {
                        Text("area fuori").font(.caption2).foregroundStyle(.black).padding(.horizontal, 4)
                            .background(Color.orange.opacity(0.85))
                    }
                }
                .foregroundStyle(.white)
                .padding(.horizontal, 8).padding(.vertical, 4)
                .background(.black.opacity(0.6), in: RoundedRectangle(cornerRadius: 6))
                .frame(width: geo.size.width)   // in alto al centro: a sinistra c'e' l'orologio della camera
                .offset(y: oy + 8)
            }
            .frame(width: geo.size.width, height: geo.size.height, alignment: .topLeading)
        }
        .allowsHitTesting(false)
    }
}
