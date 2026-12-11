import SwiftUI
import AppKit
import AVKit
import ImageIO

// Classificazione unica (docs/CLASSIFICAZIONE.md, 25/11): pagina «Da classificare» e pagine Persone / Veicoli
// (Animali e Oggetti: scheda «Imparati», tray/Learned.swift, dal 26/11). Dati da elementi.py (archivio FORENSE/elementi): ogni rilevazione ha un ID R-…, le
// associazioni A-…; gruppo e nome vivono sulla radice.

let elementGroups = ["familiari", "vicini", "sconosciuti", "animali", "oggetti", "disturbi"]

func elementGroupTitle(_ g: String?) -> String {
    switch g {
    case "familiari": return L("Familiari")
    case "vicini": return L("Vicini")
    case "sconosciuti": return L("Sconosciuti")
    case "animali": return L("Animali")
    case "oggetti": return L("Oggetti")
    case "disturbi": return L("Disturbo")
    default: return L("Non classificato")
    }
}

/// Numeri stabili delle identita' senza nome (id -> numero), da elementi.py (`numeri_senza_nome`, salvati
/// nell'archivio: non cambiano quando un'altra identita' prende un nome o viene tolta). Solo per mostrare.
var elementNumbers: [String: Int] = [:]

/// Aggiorna i numeri da una risposta di elementi.py (prima di pubblicare i dati nelle viste).
func absorbElementNumbers(_ o: Any?) {
    guard let m = (o as? [String: Any])?["numeri_senza_nome"] as? [String: Any] else { return }
    for (k, v) in m { if let n = (v as? NSNumber)?.intValue { elementNumbers[k] = n } }
}

/// Nome mostrato di un'identita': il suo nome o, senza nome, il gruppo e il numero stabile («Vicino senza nome 3»,
/// veicoli «Veicolo di un vicino n. 2»: «senza nome» direbbe che il vicino non ha nome). Stesse parole di
/// elementi.display_name. Il codice A-…/R-… solo nel dettaglio dell'identita'. Mai da salvare come nome.
func elementName(_ nome: String?, _ gruppo: String?, _ id: String, vehicle: Bool = false) -> String {
    if let nome, !nome.isEmpty { return nome }
    let num = elementNumbers[id]
    if vehicle {      // veicoli (26/11): stesse parole ovunque, il gruppo dice di chi e' il veicolo
        guard gruppo != nil, id.hasPrefix("A-") || id.hasPrefix("R-") else { return groupTitle(gruppo, vehicle: true) }
        // (multilingua) una frase intera per gruppo, con e senza numero: «Veicolo di casa n. 3»
        let one: [String: (String, (Int) -> String)] = [
            "familiari": (L("Veicolo di casa"), { L("Veicolo di casa n. %lld", $0) }),
            "vicini": (L("Veicolo di un vicino"), { L("Veicolo di un vicino n. %lld", $0) }),
            "sconosciuti": (L("Veicolo sconosciuto"), { L("Veicolo sconosciuto n. %lld", $0) })]
        if let w = one[gruppo ?? ""] { return num.map(w.1) ?? w.0 }
        // animali / oggetti: come le altre identita' qui sotto
    }
    // senza gruppo o proposta di solo gruppo: il nome del gruppo; altrimenti ogni identita' col suo numero, anche
    // quella di una sola immagine (R-…), cosi' due vicini diversi non sembrano la stessa proposta
    guard gruppo != nil, id.hasPrefix("A-") || id.hasPrefix("R-") else { return elementGroupTitle(gruppo) }
    // (multilingua) una frase intera per gruppo, con e senza numero: «Vicino senza nome 3»
    let one: [String: (String, (Int) -> String)] = [
        "familiari": (L("Familiare senza nome"), { L("Familiare senza nome %lld", $0) }),
        "vicini": (L("Vicino senza nome"), { L("Vicino senza nome %lld", $0) }),
        "sconosciuti": (L("Sconosciuto senza nome"), { L("Sconosciuto senza nome %lld", $0) }),
        "animali": (L("Animale senza nome"), { L("Animale senza nome %lld", $0) }),
        "oggetti": (L("Oggetto senza nome"), { L("Oggetto senza nome %lld", $0) })]
    guard let w = one[gruppo ?? ""] else { return elementGroupTitle(gruppo) }
    return num.map(w.1) ?? w.0
}

func elementGroupColor(_ g: String?) -> Color {
    switch g {
    case "familiari": return .green
    case "vicini": return .blue
    case "sconosciuti": return .orange
    case "animali": return .brown
    case "oggetti": return .gray
    default: return .secondary
    }
}

func elementTime(_ s: String?) -> String {
    guard let s, s.count >= 16 else { return s ?? "" }
    let d = s.prefix(10), h = s.dropFirst(11).prefix(5)
    return "\(d.suffix(2))/\(d.dropFirst(5).prefix(2)) \(h)"
}

/// Istante di una rilevazione («AAAA-MM-GGTHH:MM:SS», con o senza fuso: si usano i primi 19 caratteri, ora locale).
func elementDate(_ s: String?) -> Date? {
    guard let s, s.count >= 19 else { return nil }
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
    return f.date(from: String(s.prefix(19)))
}

struct EProp: Identifiable {
    let id: String; let nome: String?; let gruppo: String?; let p: Double; let automatica: Bool
    var vehicle = false
    /// Proposta di solo gruppo senza una misura («Oggetto fermo», «Animale» dall'esame): niente percentuale
    var stimata = false
    var title: String { elementName(nome, gruppo, id, vehicle: vehicle) }
}

struct EDet: Identifiable {
    let id: String; let specie: String; let camera: String; let inizio: String?; let foto: String?; let video: String?
    let secondo: Double?; let box: [Double]?; let radice: String; let gruppo: String?; let nome: String?
    let automatico: Bool; let proposte: [EProp]; let tipoVeicolo: String?; let targa: String?; let colore: String?
    let gia: Bool; let responso: String?; let descrizione: String?; let padre: String?; let animale: String?
    let numero: Int?; let daSeparare: Bool; let insieme: [String]; let nelDataset: Bool?
    let fonte: String?
    /// Prove tolte (oggetti e animali imparati): resta la miniatura (`soloMiniatura`) o niente (`senzaImmagine`).
    let soloMiniatura: Bool; let senzaImmagine: Bool
    /// Messa qui dal sistema (assegnazione automatica) e non ancora verificata; `verificata`: «giusta» / «sbagliata».
    let daVerificare: Bool; let verificata: String?
    /// Somiglia poco alle altre immagini della stessa identita' (in fondo all'elenco: forse non e' lei).
    let pocoSimile: Bool
    /// Il riquadro si riferisce alla foto. Falso per le figure separate da una scena: il loro riquadro e' quello del
    /// fotogramma all'istante «secondo» dello spezzone, non della foto dell'evento (scattata in un altro momento).
    let boxOnPhoto: Bool

    init(_ d: [String: Any]) {
        id = d["id"] as? String ?? ""; specie = d["specie"] as? String ?? "persona"
        camera = d["camera"] as? String ?? ""; inizio = d["inizio"] as? String
        foto = d["foto"] as? String; video = d["video"] as? String
        let sec = (d["secondo"] as? NSNumber)?.doubleValue, num = (d["numero"] as? NSNumber)?.intValue
        fonte = d["fonte"] as? String
        soloMiniatura = d["solo_miniatura"] as? Bool ?? false; senzaImmagine = d["senza_immagine"] as? Bool ?? false
        daVerificare = d["da_verificare"] as? Bool ?? false; verificata = d["verificata"] as? String
        pocoSimile = d["poco_simile"] as? Bool ?? false
        if let b = d["riquadro_su_foto"] as? Bool { boxOnPhoto = b }
        else if let f = d["figura_separata"] as? Bool { boxOnPhoto = !f }
        else { boxOnPhoto = !(num != nil && sec != nil) }    // archivio senza l'indicazione: come prima
        secondo = sec
        box = (d["riquadro"] as? [NSNumber])?.map(\.doubleValue)
        radice = d["radice"] as? String ?? ""; gruppo = d["gruppo"] as? String; nome = d["nome"] as? String
        automatico = d["automatico"] as? Bool ?? false
        proposte = (d["proposte"] as? [[String: Any]] ?? []).map {
            EProp(id: $0["radice"] as? String ?? "", nome: $0["nome"] as? String, gruppo: $0["gruppo"] as? String,
                  p: ($0["p"] as? NSNumber)?.doubleValue ?? 0, automatica: $0["automatica"] as? Bool ?? false,
                  vehicle: (d["specie"] as? String ?? "persona") == "veicolo",
                  stimata: ($0["stimata"] as? Bool) == true)
        }
        tipoVeicolo = d["tipo_veicolo"] as? String; targa = d["targa"] as? String; colore = d["colore"] as? String
        animale = d["animale"] as? String
        gia = d["gia_classificata"] as? Bool ?? false
        responso = d["responso"] as? String; descrizione = d["descrizione"] as? String; padre = d["padre"] as? String
        numero = num; daSeparare = d["da_separare"] as? Bool ?? false
        insieme = d["insieme"] as? [String] ?? []
        nelDataset = d["nel_dataset"] as? Bool
    }

    /// Figura da ritagliare dal filmato (il riquadro non e' della foto).
    var cropFromVideo: Bool { !boxOnPhoto && secondo != nil && video != nil }

    var kindLabel: String {
        switch specie {
        case "veicolo": return [tipoVeicolo, colore, targa].compactMap { $0 }.joined(separator: " · ").ifEmpty(L("Veicolo"))
        case "animale":
            let it = ["dog": L("cane"), "cat": L("gatto"), "bird": L("uccello"), "horse": L("cavallo"), "sheep": L("pecora"), "cow": L("mucca")]
            return animale.map { L("Animale (sembra: %@)", it[$0] ?? $0) } ?? L("Animale")
        case "oggetto": return L("Oggetto")
        default: return L("Figura")
        }
    }
}

extension String { func ifEmpty(_ s: String) -> String { isEmpty ? s : self } }

struct ECard: Identifiable {
    let id: String; let evento: String?; let camera: String; let inizio: String?; let foto: String?; let video: String?
    var dets: [EDet]
    var todo: [EDet] { dets.filter { !$0.gia } }
    /// Da dove viene: «sorveglianza» (eventi), «indagine» (presenze), «veicoli»...
    var fonte: String {
        return todo.first?.fonte ?? dets.first?.fonte ?? (evento == nil ? "indagine" : "sorveglianza")
    }
    /// Si puo' classificare insieme ad altre schede: una sola figura da classificare, nessuna scena da separare.
    var single: Bool { todo.count == 1 && !dets.contains { $0.daSeparare } }
}

/// Sovrapposizione di due riquadri [x0, y0, x1, y1] (intersezione / unione).
func elementIoU(_ a: [Double], _ b: [Double]) -> Double {
    guard a.count == 4, b.count == 4 else { return 0 }
    let w = max(0, min(a[2], b[2]) - max(a[0], b[0])), h = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    let i = w * h, u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return u > 0 ? i / u : 0
}

/// Errore di lettura dell'archivio da mostrare al posto di un elenco vuoto (con la coda dell'errore dello script).
func elementsReadError(_ script: String = "elementi.py") -> String {
    L("Non riesco a leggere l'archivio degli elementi.") + (scriptErrorText(script).map { " \($0)" } ?? "")
}

/// Messaggio di un'operazione non riuscita: errore restituito dallo script o coda del suo errore.
func elementsFailure(_ o: Any?, _ script: String = "elementi.py") -> String {
    (o as? [String: Any])?["errore"] as? String ?? scriptErrorText(script) ?? L("Operazione non riuscita.")
}

/// Messaggio da mostrare in rosso: in italiano gli errori cominciano con «Non»; nelle altre lingue con la traduzione
/// dell'inizio di «Non sono riuscito…» (multilingua: prima bastava guardare «Non»).
func elementsIsFailure(_ m: String) -> Bool {
    m.hasPrefix("Non") || m.hasPrefix(L("Non sono riuscito", contesto: "inizio dei messaggi di errore"))
}

// ---------------------------------------------------------------- ritagli e fotogrammi dal filmato

/// Ritagli (--ritaglio) e fotogrammi (--fotogramma) dello spezzone: Python + ffmpeg, al massimo due alla volta;
/// il file di ogni rilevazione resta ricordato finche' esiste (cartella temporanea sentiavms-elementi).
/// Una richiesta che nessuno vuole piu' (scheda cambiata, tessera uscita dalla vista) si salta quando tocca a lei.
final class ElementFrames {
    static let shared = ElementFrames()
    private let queue: OperationQueue = {
        let q = OperationQueue(); q.maxConcurrentOperationCount = 2; q.qualityOfService = .userInitiated; return q
    }()
    private var known: [String: String] = [:]                    // solo sul thread principale
    private var waiting: [String: [(wanted: () -> Bool, done: (String?) -> Void)]] = [:]

    /// kind: "--ritaglio" o "--fotogramma"; done sul thread principale con il percorso del file (nil se non riuscito
    /// o saltato). stillWanted (sul thread principale): falso = il richiedente non lo aspetta piu'.
    func get(_ kind: String, _ id: String, stillWanted: @escaping () -> Bool = { true }, _ done: @escaping (String?) -> Void) {
        let k = kind + " " + id
        if let p = known[k], FileManager.default.fileExists(atPath: p) { done(p); return }
        if waiting[k] != nil { waiting[k]!.append((stillWanted, done)); return }
        waiting[k] = [(stillWanted, done)]
        let field = kind == "--ritaglio" ? "ritaglio" : "immagine"
        queue.addOperation {
            let sem = DispatchSemaphore(value: 0)
            DispatchQueue.main.async {
                // nessuno la vuole piu': saltata, senza ricordare niente (si richiede se torna utile)
                guard self.waiting[k]?.contains(where: { $0.wanted() }) == true else {
                    let cbs = self.waiting.removeValue(forKey: k) ?? []
                    cbs.forEach { $0.done(nil) }
                    sem.signal()
                    return
                }
                runAppScript("elementi.py", [kind, id], timeout: 60) { o in
                    let p = (o as? [String: Any])?[field] as? String
                    if let p { self.known[k] = p }
                    let cbs = self.waiting.removeValue(forKey: k) ?? []
                    cbs.forEach { $0.done(p) }
                    sem.signal()
                }
            }
            sem.wait()
        }
    }
}

// ---------------------------------------------------------------- filmato dall'istante della figura

struct EClip: Identifiable { let path: String; let at: Double; var id: String { path + "@\(at)" } }

/// Immagine intera di una rilevazione, col riquadro, in un foglio grande.
struct EPhotoSheet: View {
    let det: EDet
    @Environment(\.dismiss) private var dismiss
    @State private var frame: String?          // figura separata: fotogramma dello spezzone all'istante del riquadro
    @State private var shown = EVisible()
    var body: some View {
        VStack(spacing: 8) {
            ElementImage(path: frame ?? det.foto).aspectRatio(16 / 9, contentMode: .fit)
                .overlay(GeometryReader { g in
                    // il riquadro solo sull'immagine a cui si riferisce (per le figure separate: il fotogramma)
                    if let b = det.box, b.count == 4, det.boxOnPhoto || frame != nil {
                        RoundedRectangle(cornerRadius: 3).stroke(Color.yellow, lineWidth: 3)
                            .frame(width: (b[2] - b[0]) * g.size.width, height: (b[3] - b[1]) * g.size.height)
                            .position(x: (b[0] + b[2]) / 2 * g.size.width, y: (b[1] + b[3]) / 2 * g.size.height)
                    }
                })
            HStack {
                Text("\(elementTime(det.inizio)) · \(det.camera)").font(.caption).foregroundStyle(.secondary)
                Spacer()
                if let v = det.video { Button("Guarda il filmato") { NSWorkspace.shared.open(URL(fileURLWithPath: v)) } }
                Button("Chiudi") { dismiss() }.keyboardShortcut(.cancelAction)
            }
        }
        .padding(12).frame(minWidth: 960, minHeight: 600)
        .onAppear {
            // se il fotogramma non si ottiene resta la foto dell'evento, senza riquadro
            shown.on = true
            guard !det.boxOnPhoto, det.secondo != nil, det.video != nil else { return }
            let o = shown
            ElementFrames.shared.get("--fotogramma", det.id, stillWanted: { o.on }) { p in if let p { frame = p } }
        }
        .onDisappear { shown.on = false }     // foglio chiuso prima del suo turno: la richiesta si salta
    }
}

/// Segno «ancora in vista» per le richieste in coda (riferimento: si legge fuori dal disegno).
final class EVisible { var on = false }

/// Ritaglio della singola figura (dal fotogramma nativo), caricato quando la tessera appare.
struct EFigureCrop: View {
    let det: EDet
    var maxPixel: CGFloat? = 600
    @State private var path: String?
    @State private var visible = EVisible()
    var body: some View {
        ElementImage(path: path, maxPixel: maxPixel).background(Color.black.opacity(0.85))
            .onAppear {
                visible.on = true
                guard path == nil else { return }
                let v = visible
                ElementFrames.shared.get("--ritaglio", det.id, stillWanted: { v.on }) { p in if let p { path = p } }
            }
            .onDisappear { visible.on = false }   // uscita dalla vista prima del suo turno: la richiesta si salta
    }
}

struct EClipSheet: View {
    let clip: EClip
    @Environment(\.dismiss) private var dismiss
    @State private var player: AVPlayer?
    var body: some View {
        VStack(spacing: 8) {
            if let player { PlayerView(player: player) } else { ProgressView() }
            HStack {
                Text(clip.at > 0 ? L("Il filmato parte poco prima dell'istante della figura.") : L("Il filmato parte dall'inizio."))
                    .font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button("Apri in un'altra app") { player?.pause(); NSWorkspace.shared.open(URL(fileURLWithPath: clip.path)) }
                Button("Chiudi") { player?.pause(); dismiss() }.keyboardShortcut(.cancelAction)
            }
        }
        .padding(12).frame(minWidth: 900, minHeight: 560)
        .onAppear {
            let p = AVPlayer(url: URL(fileURLWithPath: clip.path))
            p.seek(to: CMTime(seconds: max(0, clip.at - 2), preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
            player = p; p.play()
        }
        .onDisappear { player?.pause() }
    }
}

// ---------------------------------------------------------------- immagini

/// Immagini gia' pronte per come si mostrano: ritaglio e riduzione fatti una volta sola, fuori dal disegno; in memoria
/// solo il risultato (miniature piccole), con un tetto complessivo.
final class ElementImages {
    static let shared = ElementImages()
    private let cache: NSCache<NSString, NSImage> = {
        let c = NSCache<NSString, NSImage>(); c.totalCostLimit = 200 << 20; return c   // ~200 MB di immagini decodificate
    }()

    static func key(_ path: String, _ box: [Double]?, _ maxPixel: CGFloat?) -> String {
        path + "|" + (box?.map { String(format: "%.4f", $0) }.joined(separator: ",") ?? "-") + "|" + (maxPixel.map { "\(Int($0))" } ?? "piena")
    }

    // decodifiche in parallelo limitate (un ritaglio decodifica per un momento la foto intera)
    private let queue: OperationQueue = {
        let q = OperationQueue(); q.maxConcurrentOperationCount = 4; q.qualityOfService = .userInitiated; return q
    }()
    private var waiting: [String: [(NSImage?) -> Void]] = [:]     // solo sul thread principale

    /// box: ritaglio attorno al riquadro (frazioni); maxPixel: lato massimo del risultato (nil = risoluzione piena).
    func load(_ path: String, box: [Double]? = nil, maxPixel: CGFloat? = nil, _ done: @escaping (NSImage?) -> Void) {
        let key = Self.key(path, box, maxPixel)
        let k = key as NSString
        if let i = cache.object(forKey: k) { done(i); return }
        if waiting[key] != nil { waiting[key]!.append(done); return }
        waiting[key] = [done]
        queue.addOperation {
            let cg = Self.render(path, box: box, maxPixel: maxPixel)
            let i = cg.map { NSImage(cgImage: $0, size: NSSize(width: $0.width, height: $0.height)) }
            if let i, let cg { self.cache.setObject(i, forKey: k, cost: cg.width * cg.height * 4) }
            DispatchQueue.main.async { (self.waiting.removeValue(forKey: key) ?? []).forEach { $0(i) } }
        }
    }

    static func render(_ path: String, box: [Double]?, maxPixel: CGFloat?) -> CGImage? {
        guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil) else { return nil }
        if box == nil, let mp = maxPixel {
            // miniatura senza ritaglio: decodificata gia' ridotta
            let o: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                                      kCGImageSourceCreateThumbnailWithTransform: true,
                                      kCGImageSourceThumbnailMaxPixelSize: Int(mp)]
            return CGImageSourceCreateThumbnailAtIndex(src, 0, o as CFDictionary)
        }
        guard let full = CGImageSourceCreateImageAtIndex(src, 0, nil) else { return nil }
        guard let b = box, b.count == 4 else { return full }
        // ritaglio attorno al riquadro, con margine
        let W = Double(full.width), H = Double(full.height)
        let w = (b[2] - b[0]) * W, h = (b[3] - b[1]) * H
        let m = max(w, h) * 0.35
        let r = CGRect(x: max(0, b[0] * W - m), y: max(0, b[1] * H - m),
                       width: min(W, w + 2 * m), height: min(H, h + 2 * m)).integral
        guard let c = full.cropping(to: r) else { return full }
        guard let mp = maxPixel, CGFloat(max(c.width, c.height)) > mp else { return c }
        return scaled(c, mp) ?? c
    }

    static func scaled(_ im: CGImage, _ mp: CGFloat) -> CGImage? {
        let s = mp / CGFloat(max(im.width, im.height))
        let w = max(1, Int(CGFloat(im.width) * s)), h = max(1, Int(CGFloat(im.height) * s))
        guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        ctx.interpolationQuality = .high
        ctx.draw(im, in: CGRect(x: 0, y: 0, width: w, height: h))
        return ctx.makeImage()
    }
}

/// Immagine (intera o ritagliata attorno al riquadro, con margine). maxPixel: lato massimo da caricare (miniature).
struct ElementImage: View {
    let path: String?
    var box: [Double]? = nil
    var crop = false
    var maxPixel: CGFloat? = nil
    @State private var image: NSImage?
    @State private var wanted: String?

    var cropBox: [Double]? { crop ? box.flatMap { $0.count == 4 ? $0 : nil } : nil }
    var key: String { path.map { ElementImages.key($0, cropBox, maxPixel) } ?? "" }

    var body: some View {
        Group {
            if let image {
                Image(nsImage: image).resizable().scaledToFill()
            } else {
                Rectangle().fill(Color.secondary.opacity(0.12))
                    .overlay(Image(systemName: "photo").foregroundStyle(.secondary))
            }
        }
        .clipped()
        .onAppear { reload() }
        .onChange(of: key) { _, _ in image = nil; reload() }
    }

    func reload() {
        let k = key
        wanted = k
        guard let path else { image = nil; return }
        ElementImages.shared.load(path, box: cropBox, maxPixel: maxPixel) { i in if wanted == k { image = i } }
    }
}

// ---------------------------------------------------------------- Da classificare

/// radiceGruppo: gruppo dell'identita' scelta con «Scegli fra…» (cambiando gruppo la scelta si scioglie, altrimenti
/// il salvataggio sposterebbe tutta l'identita' nel gruppo nuovo).
struct EChoice { var gruppo: String?; var nome = ""; var radice: String?; var radiceTitolo: String?; var radiceGruppo: String? = nil }

/// Esito di un salvataggio (o di una separazione finita su un'altra scheda) che resta visibile cambiando scheda,
/// con «Annulla» (numeri delle modifiche da annullare) o «Apri».
struct ESavedNotice {
    let id = UUID()
    let text: String
    var audits: [Int] = []
    var card: String? = nil          // scheda da riaprire dopo «Annulla»
    var openCard: String? = nil      // «Apri»: scheda da mostrare
    var error = false
}

final class ElementsClassifyModel: ObservableObject {
    @Published var cards: [ECard] = []
    static var testOpened = false            // solo per le prove: --elementi-scheda una volta sola
    @Published var total = 0
    @Published var selected: String?
    @Published var picked: Set<String> = []          // schede selezionate nell'elenco (⌘-clic / ⇧-clic: piu' d'una)
    @Published var choices: [String: EChoice] = [:]
    @Published var focus: String? {
        didSet {   // scena con figure in momenti diversi: l'immagine grande mostra il momento della figura scelta
            guard let f = focus, let d = card?.dets.first(where: { $0.id == f }), d.cropFromVideo,
                  let t = d.secondo, t != frameAt, let im = detFrames[d.id] else { return }
            frame = im; frameAt = t
        }
    }
    @Published var loading = false
    @Published var saving = false
    @Published var message: String?
    @Published var loadError: String?                // lettura dell'archivio non riuscita: i dati di prima restano
    @Published var older = 0                         // da classificare piu' vecchie del periodo mostrato
    @Published var noFiles = 0                       // da classificare con foto e filmato eliminati
    @Published var days = 30                         // periodo mostrato (elementi.TODO_DAYS)
    @Published var frame: String?
    @Published var frameAt: Double?                 // istante del fotogramma grande
    @Published var detFrames: [String: String] = [:] // fotogramma di ogni figura (istanti diversi)
    @Published var frameFailed: Set<String> = []     // figure il cui fotogramma non si e' ottenuto (niente attesa infinita)
    @Published var crops: [String: String] = [:]     // ritaglio nativo di ogni persona (scene con piu' persone)
    @Published var playing: EClip?                   // filmato aperto dall'istante della figura
    @Published var comparing: ECompare?              // «Visualizza»: la figura accanto alle immagini della proposta
    @Published var separatingCard: String?           // scena in separazione (le altre schede restano classificabili)
    var separating: Bool { separatingCard != nil }
    @Published var saved: ESavedNotice?              // «Classificata come … · Annulla»
    @Published var undoing = false
    @Published var names: [(id: String, specie: String, gruppo: String?, nome: String)] = []
    /// Scheda da aprire alla prossima lettura (collegamenti da altre finestre: openForensicForEvent, resoconto), con
    /// il testo da mostrare se non c'e' fra quelle da classificare.
    var pendingCard: (id: String, missing: String)?
    // filtri dell'elenco
    @Published var sourceFilter = "tutte" { didSet { filtersChanged() } }   // tutte / sorveglianza / indagine / veicoli / scena
    @Published var cameraFilter = "" { didSet { filtersChanged() } }         // "" = tutte le telecamere
    @Published var kindFilter = "" { didSet { filtersChanged() } }           // "" = tutti / persona / animale / veicolo / oggetto
    private var filtersSet = false

    var card: ECard? { cards.first { $0.id == selected } }

    /// Nessun filtro, anche alla prima lettura (es. immagini tornate in coda da «Non ignorarlo più»: tipo e telecamera
    /// scelti prima le nasconderebbero).
    func showAllSources() { filtersSet = true; sourceFilter = "tutte"; kindFilter = ""; cameraFilter = "" }

    var shownCards: [ECard] {
        cards.filter { c in
            (sourceFilter == "tutte" || c.fonte == sourceFilter)
                && (cameraFilter.isEmpty || c.camera == cameraFilter)
                && (kindFilter.isEmpty || c.todo.contains { $0.specie == kindFilter })
        }
    }
    var pickedCards: [ECard] { shownCards.filter { picked.contains($0.id) } }

    private func filtersChanged() {
        let shown = shownCards
        picked = picked.filter { id in shown.contains { $0.id == id } }
        if !shown.contains(where: { $0.id == selected }) { select(shown.first?.id) }
    }

    /// «Correggi» su una figura gia' classificata: torna da classificare, la scheda resta aperta.
    func correct(_ d: EDet) {
        let keep = selected
        runAppScriptInput("elementi.py", ["--correggi", d.id], input: [:]) { [weak self] o in
            guard let self else { return }
            if o?["audit"] == nil {
                self.message = L("Non sono riuscito a correggere: %@", (o?["errore"] as? String) ?? scriptErrorText("elementi.py") ?? L("errore"))
                return
            }
            // le scelte non ancora salvate delle altre figure restano (la riapertura della scheda le azzerava)
            let kept = self.choices.filter { $0.key != d.id }
            self.load {
                if let k = keep { self.select(k) }
                for (k, v) in kept where self.card?.todo.contains(where: { $0.id == k }) == true { self.choices[k] = v }
                self.focus = d.id
            }
        }
    }

    /// then: dopo la lettura (riuscita o no), sul thread principale.
    /// «Classifica in automatico» (11/12): un nuovo tentativo del sistema su cio' che e' ancora qui, chiesto dall'utente.
    @Published var autoRunning = false
    func classifyAutomatically() {
        guard !autoRunning else { return }
        autoRunning = true; message = nil
        runAppScript("elementi.py", ["--classifica-automatica"], timeout: 600) { [weak self] o in
            guard let self else { return }
            self.autoRunning = false
            guard let d = o as? [String: Any], d["errore"] == nil else { self.message = elementsFailure(o); return }
            let n = (d["classificate"] as? NSNumber)?.intValue ?? 0
            self.load { [weak self] in
                self?.message = n == 0 ? L("Il sistema non ha riconosciuto con sicurezza nessuna di queste immagini: restano da classificare.")
                    : n == 1 ? L("1 immagine classificata dal sistema. Le altre restano da classificare.")
                    : L("%lld immagini classificate dal sistema. Le altre restano da classificare.", n)
            }
        }
    }

    func load(then: (() -> Void)? = nil) {
        loading = true
        runAppScript("elementi.py", ["--da-classificare"], timeout: 120) { [weak self] o in   // lettura: mai una rotella infinita
            absorbElementNumbers(o)
            guard let self else { return }
            self.loading = false
            defer { then?() }
            guard let d = o as? [String: Any], let sc = d["schede"] as? [[String: Any]] else {
                self.loadError = elementsReadError()           // niente «Tutto classificato» su un errore
                return
            }
            self.loadError = nil
            self.cards = sc.map { c in
                ECard(id: c["scheda"] as? String ?? "", evento: c["evento"] as? String, camera: c["camera"] as? String ?? "",
                      inizio: c["inizio"] as? String, foto: c["foto"] as? String, video: c["video"] as? String,
                      // doppioni gia' classificati rimasti senza immagine (es. lo stesso gatto visto come «cane» e
                      // come «gatto»): non sono figure da guardare
                      dets: (c["rilevazioni"] as? [[String: Any]] ?? []).map(EDet.init)
                        .filter { !($0.gia && $0.foto == nil && $0.video == nil) })
            }
            self.total = d["totale"] as? Int ?? 0
            self.older = (d["piu_vecchie"] as? NSNumber)?.intValue ?? 0
            self.noFiles = (d["senza_file"] as? NSNumber)?.intValue ?? 0
            self.days = (d["giorni"] as? NSNumber)?.intValue ?? 30
            if !self.filtersSet {
                // la prima volta: prima gli eventi della sorveglianza (le presenze dubbie dell'indagine sono a un clic)
                self.filtersSet = true
                if self.cards.contains(where: { $0.fonte == "sorveglianza" }) { self.sourceFilter = "sorveglianza" }
            }
            self.picked = self.picked.filter { id in self.shownCards.contains { $0.id == id } }
            // solo per le prove: --elementi-scheda "evento" apre quella scheda
            if let i = CommandLine.arguments.firstIndex(of: "--elementi-scheda"), i + 1 < CommandLine.arguments.count,
               !Self.testOpened, self.cards.contains(where: { $0.id == CommandLine.arguments[i + 1] }) {
                Self.testOpened = true
                self.sourceFilter = "tutte"
                self.select(CommandLine.arguments[i + 1])
                // ...e con --prova-simili anche le schede simili (come il pulsante «Seleziona anche…»)
                if CommandLine.arguments.contains("--prova-simili"), let c = self.card {
                    let same = self.similar(to: c)
                    if !same.isEmpty { self.pick(Set([c.id] + same.map(\.id))) }
                }
            }
            if let p = self.pendingCard {
                self.pendingCard = nil
                if self.cards.contains(where: { $0.id == p.id }) { self.show(p.id) }
                else { self.notify(ESavedNotice(text: p.missing, error: true)) }
            }
            if self.card == nil || !self.shownCards.contains(where: { $0.id == self.selected }) { self.select(self.shownCards.first?.id) }
            (NSApp.delegate as? App)?.updateTodo(force: true)
            // solo per le prove: --prova-confronto apre «Visualizza» sulla prima proposta con un'identita' (o, con
            // --prova-confronto-id ID, sulla prima figura a cui e' proposta quell'identita')
            let want = CommandLine.arguments.firstIndex(of: "--prova-confronto-id").flatMap { i in
                i + 1 < CommandLine.arguments.count ? CommandLine.arguments[i + 1] : nil }
            if CommandLine.arguments.contains("--prova-confronto") || want != nil, self.comparing == nil,
               let (d, p) = self.cards.lazy.flatMap({ $0.dets }).compactMap({ d in
                   d.proposte.first(where: { !$0.id.hasPrefix("gruppo:") && (want == nil || $0.id == want) }).map { (d, $0) } }).first {
                self.sourceFilter = "tutte"; self.select(self.cards.first { $0.dets.contains { $0.id == d.id } }?.id)
                self.comparing = ECompare(det: d, prop: p)
            }
        }
        runAppScript("elementi.py", ["--nomi"]) { [weak self] o in
            guard let l = (o as? [String: Any])?["nomi"] as? [[String: Any]] else { return }   // errore: restano i nomi di prima
            self?.names = l.compactMap { n in
                guard let id = n["id"] as? String, let nm = n["nome"] as? String else { return nil }
                return (id, n["specie"] as? String ?? "persona", n["gruppo"] as? String, nm)
            }
        }
    }

    /// Selezione dall'elenco: una scheda si apre; con piu' schede compaiono le azioni di gruppo.
    func pick(_ s: Set<String>) {
        picked = s
        if s.count == 1, let id = s.first, id != selected { open(id) }
    }

    func select(_ id: String?) {
        picked = id.map { [$0] } ?? []
        open(id)
    }

    private func open(_ id: String?) {
        selected = id; choices = [:]; frame = nil; frameAt = nil; detFrames = [:]; frameFailed = []; crops = [:]; message = nil
        guard let c = card else { return }
        focus = c.todo.first?.id
        // piu' figure con l'istante nello spezzone: il fotogramma giusto per i riquadri numerati (quello dell'istante
        // piu' comune) e, per ogni figura, il proprio fotogramma (persone e animali possono avere istanti diversi).
        // Solo le figure il cui riquadro e' del fotogramma: quelle con il riquadro della foto (es. piu' veicoli di un
        // evento) restano sulla foto, altrimenti col fotogramma arrivato i loro riquadri sparirebbero
        let timed = c.dets.filter(\.cropFromVideo)
        if c.dets.count == 1, let d = timed.first, let t = d.secondo {
            // figura sola presa dal filmato: l'immagine grande e' il fotogramma del suo istante, col riquadro
            let wanted: () -> Bool = { [weak self] in self?.selected == id }
            ElementFrames.shared.get("--fotogramma", d.id, stillWanted: wanted) { [weak self] im in
                guard let self, self.selected == id, let im else { return }
                self.detFrames[d.id] = im
                if self.frame == nil { self.frame = im; self.frameAt = t }
            }
            return
        }
        guard c.dets.count > 1, !timed.isEmpty else { return }
        let counts = Dictionary(grouping: timed, by: { $0.secondo! }).mapValues(\.count)
        let main = counts.max { $0.value < $1.value }!.key
        // richieste di una scheda lasciata prima del loro turno: saltate
        let wanted: () -> Bool = { [weak self] in self?.selected == id }
        for d in timed {
            // ogni persona si classifica guardando lei sola: ritaglio dal fotogramma nativo dello spezzone
            ElementFrames.shared.get("--ritaglio", d.id, stillWanted: wanted) { [weak self] im in
                guard let self, self.selected == id, let im else { return }
                self.crops[d.id] = im
            }
            ElementFrames.shared.get("--fotogramma", d.id, stillWanted: wanted) { [weak self] im in
                guard let self, self.selected == id else { return }
                guard let im else { self.frameFailed.insert(d.id); return }
                self.detFrames[d.id] = im
                if d.secondo == main && self.frame == nil { self.frame = im; self.frameAt = main }
            }
        }
    }

    /// Schede simili a questa (stessa provenienza e telecamera, una figura, riquadro nello stesso punto: IoU >= 0,5),
    /// fra quelle mostrate: per classificarle insieme (es. lo stesso oggetto fermo visto molte volte).
    func similar(to c: ECard) -> [ECard] {
        guard c.single, let d = c.todo.first, let b = d.box, d.boxOnPhoto else { return [] }
        return shownCards.filter { o in
            guard o.id != c.id, o.single, o.camera == c.camera, o.fonte == c.fonte, let x = o.todo.first,
                  x.specie == d.specie, x.boxOnPhoto, let ob = x.box else { return false }
            return elementIoU(b, ob) >= 0.5
        }
    }

    /// Prima proposta con un'identita' (persona, veicolo, animale) di una scheda con una figura sola.
    func topIdentity(_ c: ECard) -> EProp? {
        guard c.single else { return nil }
        return c.todo.first?.proposte.first { !$0.id.hasPrefix("gruppo:") && $0.gruppo != nil }
    }

    /// Schede che somigliano alla stessa identita' (stessa prima proposta), fra quelle mostrate (30/11, l'autore: il
    /// pulsante per posizione non serve a chi si muove: persone, veicoli, animali).
    func alike(to c: ECard) -> (prop: EProp, cards: [ECard])? {
        guard let p = topIdentity(c) else { return nil }
        let l = shownCards.filter { $0.id != c.id && topIdentity($0)?.id == p.id }
        return l.isEmpty ? nil : (p, l)
    }

    /// Schede che mostrano la stessa cosa: stessa prima proposta (persone, veicoli, animali) piu' stesso punto della
    /// stessa telecamera (oggetti fermi), senza doppioni, nell'ordine dell'elenco.
    func sameThing(as c: ECard) -> [ECard] {
        let ids = Set(similar(to: c).map(\.id)).union(alike(to: c)?.cards.map(\.id) ?? [])
        return shownCards.filter { ids.contains($0.id) }
    }

    /// Scena con piu' persone non ancora separate: separa le persone (modello di riconoscimento, qualche secondo).
    func separate(_ c: ECard) {
        guard let ev = c.evento, !separating else { return }
        separatingCard = c.id; message = nil
        runAppScript("elementi_figure.py", ["--evento", ev]) { [weak self] o in
            guard let self else { return }
            self.separatingCard = nil
            let r = o as? [String: Any] ?? [:]
            var m: String?
            var failed = false      // (multilingua: prima si guardava se il testo cominciava con «Non»)
            if (r["errori"] as? Int ?? 0) > 0 || r.isEmpty {
                failed = true
                m = L("Non sono riuscito a separare le persone di questa scena.")
                    + (scriptErrorText("elementi_figure.py").map { " \($0)" } ?? "")
            } else if (r["eventi"] as? Int ?? 0) == 0 {
                // evento saltato (spezzone non piu' sul disco, gia' separato...): non si sa quante persone ci sono
                m = L("Evento non esaminato: spezzone non più disponibile o persone già separate.")
            } else if (r["rilevazioni"] as? Int ?? 0) == 0 {
                m = L("Nel filmato si vede una sola persona: resta una figura sola.")
            }
            let keep = c.id
            guard self.selected == keep, self.picked.count <= 1 else {
                // nel frattempo si classifica un'altra scheda: resta aperta con le sue scelte (load non la riapre);
                // l'esito in alto, con «Apri»
                let when = L("Scena delle %@ (%@)", elementTime(c.inizio), c.camera)
                let esito = m.map { "\(when): \($0)" } ?? L("%@: persone separate, ora si classificano una per una.", when)
                if let old = self.saved, !old.audits.isEmpty, !self.undoing {
                    // un salvataggio ancora annullabile: si accoda l'esito e restano «Annulla» e il suo minuto
                    self.notify(ESavedNotice(text: old.text + "\n" + esito, audits: old.audits, card: old.card,
                                             openCard: keep, error: old.error))
                } else {
                    self.notify(ESavedNotice(text: esito, openCard: keep, error: failed))
                }
                self.load()
                return
            }
            // la stessa scheda: si riapre (ritagli e fotogrammi delle figure nuove); restano messaggio e scelte
            let kept = self.choices
            self.load {
                guard self.cards.contains(where: { $0.id == keep }) else { return }
                self.select(keep)
                for (k, v) in kept where self.card?.todo.contains(where: { $0.id == k }) == true { self.choices[k] = v }
                self.message = m
            }
        }
    }

    /// Apre una scheda arrivando da un'altra finestra o scheda: subito se l'elenco e' gia' letto, altrimenti alla
    /// lettura che parte quando la scheda compare (o a quella in corso).
    func reveal(_ id: String, missing: String) {
        if !loading, cards.contains(where: { $0.id == id }) { pendingCard = nil; show(id); return }
        pendingCard = (id, missing)
    }

    /// Mostra una scheda dell'elenco (anche se i filtri la nascondono).
    func show(_ id: String) {
        guard cards.contains(where: { $0.id == id }) else { return }
        if !shownCards.contains(where: { $0.id == id }) { showAllSources() }
        select(id)
    }

    /// Esito in alto per un minuto (poi l'archivio puo' gia' aver usato la classificazione: si corregge dalle pagine).
    func notify(_ n: ESavedNotice) {
        saved = n
        let id = n.id
        DispatchQueue.main.asyncAfter(deadline: .now() + 60) { [weak self] in
            if self?.saved?.id == id && self?.undoing == false { self?.saved = nil }
        }
    }

    /// «Annulla» dell'ultimo salvataggio: le modifiche dal piu' recente, in una sola chiamata (tutte o nessuna);
    /// le figure tornano da classificare e la scheda si riapre.
    func undoSaved() {
        guard let s = saved, !s.audits.isEmpty, !undoing else { return }
        undoing = true
        runAppScript("elementi.py", ["--annulla"] + s.audits.reversed().map(String.init)) { [weak self] o in
            guard let self else { return }
            self.undoing = false
            if o == nil || (o as? [String: Any])?["errore"] != nil {
                self.saved = ESavedNotice(text: L("Non sono riuscito ad annullare: %@", elementsFailure(o)), error: true)
                return
            }
            // scelte non salvate sulla scheda aperta: non si salta altrove (le perderebbe), resta «Apri»
            let busy = !self.choices.isEmpty
            self.notify(ESavedNotice(text: L("Annullato: torna da classificare."), openCard: busy ? s.card : nil))
            self.load { if let k = s.card, !busy { self.show(k) } }
        }
    }

    func choose(_ d: EDet, gruppo: String) {
        var c = choices[d.id] ?? EChoice()
        c.gruppo = gruppo
        if gruppo == "disturbi" { c.nome = ""; c.radice = nil; c.radiceTitolo = nil; c.radiceGruppo = nil }
        if c.radice != nil, let p = d.proposte.first(where: { $0.id == c.radice }), p.gruppo != gruppo { c.radice = nil; c.radiceTitolo = nil }
        if c.radice != nil, let rg = c.radiceGruppo, rg != gruppo { c.radice = nil; c.radiceTitolo = nil; c.radiceGruppo = nil }
        choices[d.id] = c
    }

    func accept(_ d: EDet, _ p: EProp) {
        // proposta di solo gruppo («Animale», «Oggetto fermo»): nessun nome (altrimenti diventerebbe un'identita')
        let soloGruppo = p.id.hasPrefix("gruppo:")
        choices[d.id] = EChoice(gruppo: p.gruppo, nome: soloGruppo ? "" : (p.nome ?? ""), radice: p.id, radiceTitolo: p.title)
    }

    /// Specie usata per i nomi gia' usati (come elementi.classify: animali e oggetti dal gruppo, altrimenti la figura).
    /// Specie in cui cercare i nomi e le identita', decisa dal GRUPPO scelto (30/11, l'autore: una figura che il rilevatore
    /// ha preso per un animale, messa fra i Vicini, offriva i nomi degli animali e nessun vicino). Come elementi.classify.
    func nameSpecies(_ d: EDet, _ gruppo: String?) -> String {
        switch gruppo {
        case "animali": return "animale"
        case "oggetti": return "oggetto"
        case "familiari", "vicini", "sconosciuti": return d.specie == "veicolo" ? "veicolo" : "persona"
        default: return d.specie
        }
    }

    /// Identita' gia' esistente con questo nome (stessa specie): il salvataggio la mette nel suo gruppo.
    func existingName(_ d: EDet, _ c: EChoice) -> (nome: String, gruppo: String?)? {
        let nm = c.nome.trimmingCharacters(in: .whitespaces)
        guard !nm.isEmpty, c.radice == nil else { return nil }
        let sp = nameSpecies(d, c.gruppo)
        return names.first { $0.specie == sp && $0.nome.lowercased() == nm.lowercased() }.map { ($0.nome, $0.gruppo) }
    }

    /// Si salva appena almeno una figura ha il gruppo (26/11, l'autore: in una scena le altre possono restare per dopo).
    var ready: Bool { guard let c = card else { return false }; return c.todo.contains { choices[$0.id]?.gruppo != nil } }
    /// Numeri (nella scheda) delle figure ancora senza gruppo.
    var missing: [Int] {
        guard let c = card else { return [] }
        return c.dets.enumerated().compactMap { i, d in !d.gia && choices[d.id]?.gruppo == nil ? i + 1 : nil }
    }

    func save() {
        guard let c = card, ready else { return }
        saving = true
        let chosen = c.todo.filter { choices[$0.id]?.gruppo != nil }
        let all = chosen.count == c.todo.count
        let items: [[String: Any]] = chosen.map { d in
            let ch = choices[d.id]!
            var x: [String: Any] = ["id": d.id, "gruppo": ch.gruppo!]
            let nm = ch.nome.trimmingCharacters(in: .whitespaces)
            if !nm.isEmpty { x["nome"] = nm }
            if let r = ch.radice { x["radice"] = r }
            return x
        }
        runAppScriptInput("elementi.py", ["--classifica"], input: ["assegnazioni": items]) { [weak self] o in
            guard let self else { return }
            self.saving = false
            if o?["classificate"] == nil {
                self.message = L("Non sono riuscito a salvare: %@", elementsFailure(o))
                return
            }
            let audits = (o?["audit"] as? [NSNumber])?.map(\.intValue) ?? []
            let titles = chosen.map { d in groupTitle(self.choices[d.id]?.gruppo, vehicle: d.specie == "veicolo") }
            let names = titles.reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
            let list = names.joined(separator: ", ")
            let what = all ? L("Classificata come %@", list)
                           : chosen.count == 1 ? L("1 figura classificata come %@", list) : L("%lld figure classificate come %@", chosen.count, list)
            self.notify(ESavedNotice(text: "\(what) · \(elementTime(c.inizio)), \(c.camera)." + discardedNote(o), audits: audits, card: c.id))
            if !all {       // restano figure da classificare: la scheda resta aperta
                self.total -= items.count
                let kept = self.choices.filter { k, _ in !chosen.contains { $0.id == k } }
                self.load {
                    self.select(c.id)
                    for (k, v) in kept where self.card?.todo.contains(where: { $0.id == k }) == true { self.choices[k] = v }
                    self.focus = self.card?.todo.first { self.choices[$0.id]?.gruppo == nil }?.id
                }
                return
            }
            let shown = self.shownCards
            let i = shown.firstIndex { $0.id == c.id } ?? 0
            self.cards.removeAll { $0.id == c.id }
            self.total -= items.count
            let rest = self.shownCards
            self.select(rest.indices.contains(i) ? rest[i].id : rest.last?.id)
            self.load()
        }
    }

    // ---------------------------------------------------------------- piu' schede insieme

    /// Schede selezionate che si possono classificare insieme (una figura sola) e le altre.
    var bulkCards: [ECard] { pickedCards.filter(\.single) }

    /// La stessa prima proposta per tutte le schede selezionate (da accettare in una volta).
    var commonProposal: EProp? {
        let ps = bulkCards.map { $0.todo.first?.proposte.first }
        guard let p = ps.first ?? nil, p.gruppo != nil, ps.allSatisfy({ $0?.id == p.id }) else { return nil }
        return p
    }

    /// Identita' proposte per le schede selezionate (non le proposte di solo gruppo): quante schede la propongono e la
    /// probabilita' piu' alta; prima le piu' proposte (30/11, l'autore: con piu' schede selezionate i suggerimenti sparivano).
    var bulkProposals: [(prop: EProp, count: Int)] {
        var acc: [String: (EProp, Int)] = [:]
        for c in bulkCards {
            var seen = Set<String>()
            for p in c.todo.first?.proposte ?? [] where p.gruppo != nil && !p.id.hasPrefix("gruppo:") && !seen.contains(p.id) {
                seen.insert(p.id)
                if let (q, n) = acc[p.id] { acc[p.id] = (p.p > q.p ? p : q, n + 1) } else { acc[p.id] = (p, 1) }
            }
        }
        return acc.values.sorted { ($0.1, $0.0.p) > ($1.1, $1.0.p) }.map { (prop: $0.0, count: $0.1) }
    }

    /// Schede selezionate che hanno fra le proposte questa identita'.
    func bulkCount(proposing id: String) -> Int {
        bulkCards.filter { c in c.todo.first?.proposte.contains { $0.id == id } == true }.count
    }

    /// Nomi gia' usati assegnabili a tutte le schede selezionate: della stessa specie delle figure (o animali e oggetti,
    /// che si possono dare a qualsiasi figura), con il gruppo della loro identita'.
    var bulkNameOptions: [(nome: String, gruppo: String, specie: String)] {
        let sps = Set(bulkCards.compactMap { $0.todo.first?.specie })
        guard sps.count == 1, let sp = sps.first else { return [] }
        var out: [(nome: String, gruppo: String, specie: String)] = []
        for n in names where n.specie == sp || n.specie == "animale" || n.specie == "oggetto" || (sp != "veicolo" && n.specie == "persona") {
            let g = n.gruppo ?? (n.specie == "animale" ? "animali" : n.specie == "oggetto" ? "oggetti" : nil)
            guard let g, !out.contains(where: { $0.nome.lowercased() == n.nome.lowercased() && $0.specie == n.specie }) else { continue }
            out.append((n.nome, g, n.specie))
        }
        return out.sorted { $0.nome.localizedCaseInsensitiveCompare($1.nome) == .orderedAscending }
    }

    /// Classifica in una sola chiamata le schede selezionate: con un gruppo, accettando una proposta (anche per le
    /// schede che non la avevano: l'utente ha guardato le immagini) o con un nome gia' usato.
    func saveMany(gruppo: String? = nil, proposal: EProp? = nil, nome: String? = nil) {
        let cs = bulkCards
        guard !cs.isEmpty, !saving, let g = proposal?.gruppo ?? gruppo else { return }
        let items: [[String: Any]] = cs.compactMap { c in
            guard let d = c.todo.first else { return nil }
            var x: [String: Any] = ["id": d.id, "gruppo": g]
            if let p = proposal {
                x["radice"] = p.id
                if !p.id.hasPrefix("gruppo:"), let n = p.nome, !n.isEmpty { x["nome"] = n }
            } else if let n = nome, !n.isEmpty {
                x["nome"] = n
            }
            return x
        }
        saving = true; message = nil
        runAppScriptInput("elementi.py", ["--classifica"], input: ["assegnazioni": items]) { [weak self] o in
            guard let self else { return }
            self.saving = false
            if o?["classificate"] == nil {
                self.message = L("Non sono riuscito a salvare: %@", elementsFailure(o))
                return
            }
            let ids = Set(cs.map(\.id))
            self.cards.removeAll { ids.contains($0.id) }
            self.total -= items.count
            self.select(self.shownCards.first?.id)
            let audits = (o?["audit"] as? [NSNumber])?.map(\.intValue) ?? []
            let t = proposal.map { $0.id.hasPrefix("gruppo:") ? groupTitle(g, vehicle: cs.allSatisfy { $0.todo.first?.specie == "veicolo" }) : $0.title }
                ?? nome ?? groupTitle(g, vehicle: cs.allSatisfy { $0.todo.first?.specie == "veicolo" })
            self.notify(ESavedNotice(text: (items.count == 1 ? L("1 scheda classificata come %@.", t) : L("%lld schede classificate come %@.", items.count, t)) + discardedNote(o),
                                     audits: audits, card: cs.first?.id))
            self.load()
        }
    }
}

/// Effetti di un gruppo oltre l'archivio: avviso prima di classificare insieme piu' schede e riga sotto la scelta del
/// gruppo di una figura. vehicles: quante delle schede sono veicoli. Testi validi per una o piu' schede.
/// Estraneo: si esclude SOLO il familiare riconosciuto con sicurezza (events.judge_familiar); i veicoli non notificano.
func elementsGroupWarning(_ g: String?, vehicles: Int = 0, of total: Int = 0) -> String {
    switch g {
    case "oggetti":
        return L("Ogni immagine viene insegnata alla memoria della scena: in quel punto quell'aspetto non aprirà più eventi. Si può togliere dalla scheda «Elementi che non generano eventi».")
    case "familiari", "vicini":
        let car = L("I veicoli con la targa vengono riconosciuti e i loro passaggi riuniti da soli. I veicoli non inviano notifiche.")
        let people = g == "familiari"
            ? L("Le immagini servono a riconoscere i familiari: se il riconoscimento è sicuro, un familiare che entra in un'area «dentro» non viene segnalato come estraneo.")
            : L("Le immagini servono a riconoscere i vicini nell'analisi forense. Un vicino che entra in un'area «dentro» fa partire comunque l'avviso «Estraneo nella proprietà».")
        if vehicles > 0 && vehicles >= total { return car }
        return vehicles > 0 ? people + " " + car : people
    case "animali":
        return L("Le immagini entrano fra gli animali conosciuti: in seguito eventi simili potranno essere scartati come animali.")
    case "disturbi":
        return L("Nebbia, pioggia, insetti, riflessi: si scarta e basta. Non viene imparato (né fra gli oggetti né altrove) e le prove dell'indagine si tolgono; la foto e il filmato di un evento restano fino alla normale pulizia.")
    default:
        return L("Si può correggere in seguito dalla pagina della persona o dell'elemento.")
    }
}

struct ElementsClassifyView: View {
    @ObservedObject var model: ElementsClassifyModel

    // solo i testi in parole semplici: le chiavi restano quelle di elementi.py
    static let sources: [(String, String)] = [("tutte", L("Tutte le provenienze")),
                                              ("sorveglianza", L("Eventi registrati (spezzoni e foto)")),
                                              ("indagine", L("Figure dubbie (indagine)")), ("veicoli", L("Veicoli")),
                                              ("scena", L("Oggetti fermi da confermare"))]
    static let kinds: [(String, String)] = [("", L("Tutti i tipi")), ("persona", L("Persone")), ("animale", L("Animali")),
                                            ("veicolo", L("Veicoli")), ("oggetto", L("Oggetti"))]

    var body: some View {
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 0) {
                HStack {
                    Text(headerTitle)
                        .font(.headline)
                        .help("Rilevazioni degli ultimi \(model.days) giorni ancora da classificare, in tutte le provenienze (una scheda può averne più d'una)")
                    Spacer()
                    if model.loading { ProgressView().controlSize(.small) }
                    Button { model.load() } label: { Image(systemName: "arrow.clockwise") }.buttonStyle(.borderless)
                        .help("Aggiorna")
                }
                .padding(.horizontal, 10).padding(.top, 10).padding(.bottom, 4)
                filters.padding(.horizontal, 10).padding(.bottom, 6)
                if let e = model.loadError {
                    HStack(alignment: .top, spacing: 6) {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(warningColor)
                        Text(e).font(.caption).fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                        Button("Riprova") { model.load() }.controlSize(.small)
                    }
                    .padding(8).background(RoundedRectangle(cornerRadius: 6).fill(warningColor.opacity(0.12)))
                    .padding(.horizontal, 10).padding(.bottom, 6)
                }
                List(selection: Binding(get: { model.picked }, set: { model.pick($0) })) {
                    ForEach(model.shownCards) { c in
                        HStack(spacing: 8) {
                            ElementImage(path: c.foto, maxPixel: 200).frame(width: 72, height: 42).clipShape(RoundedRectangle(cornerRadius: 4))
                            VStack(alignment: .leading, spacing: 2) {
                                Text(elementTime(c.inizio)).font(.callout.weight(.medium))
                                Text(c.camera).font(.caption).foregroundStyle(.secondary)
                                Text(cardSummary(c)).font(.caption2).foregroundStyle(.secondary)
                            }
                        }
                        .tag(c.id)
                    }
                }
                .listStyle(.sidebar)
                if !firstLoading { VStack(alignment: .leading, spacing: 2) {
                    Text(model.shownCards.count == 1 ? L("1 scheda · ⌘-clic o ⇧-clic per sceglierne più d'una")
                                                     : L("%lld schede · ⌘-clic o ⇧-clic per sceglierne più d'una", model.shownCards.count))
                    if model.older > 0 {
                        Label(model.older == 1 ? L("1 rilevazione più vecchia di %lld giorni non è mostrata.", model.days)
                                              : L("%lld rilevazioni più vecchie di %lld giorni non sono mostrate.", model.older, model.days),
                              systemImage: "exclamationmark.triangle.fill").foregroundStyle(warningColor)
                    }
                    if model.noFiles > 0 {
                        Label(model.noFiles == 1 ? L("1 rilevazione non più classificabile: i file sono stati eliminati.")
                                                : L("%lld rilevazioni non più classificabili: i file sono stati eliminati.", model.noFiles),
                              systemImage: "exclamationmark.triangle.fill").foregroundStyle(warningColor)
                    }
                }
                .font(.caption2).foregroundStyle(.secondary).padding(8) }
            }
            .frame(width: 320)
            Divider()
            VStack(spacing: 0) {
                if let n = model.saved { savedBar(n) }
                if model.picked.count > 1 {
                    ElementsBulkView(model: model)
                } else if let c = model.card {
                    ElementsCardView(model: model, card: c)
                } else if let e = model.loadError {
                    VStack(spacing: 8) {
                        Image(systemName: "exclamationmark.triangle").font(.system(size: 40)).foregroundStyle(warningColor)
                        Text(e).multilineTextAlignment(.center).frame(maxWidth: 420)
                        Button("Riprova") { model.load() }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if model.loading && model.cards.isEmpty {
                    // mentre carica niente spunta verde: sembrerebbe «tutto fatto»
                    ProgressView("Cerco cosa c'è da classificare…").frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if !model.cards.isEmpty {
                    VStack(spacing: 8) {
                        Image(systemName: "line.3.horizontal.decrease.circle").font(.system(size: 40)).foregroundStyle(.secondary)
                        Text("Nessuna scheda con questi filtri.").foregroundStyle(.secondary)
                        Button("Mostra tutte") { model.showAllSources() }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    VStack(spacing: 8) {
                        Image(systemName: "checkmark.circle").font(.system(size: 40)).foregroundStyle(.green)
                        Text("Tutto classificato.").foregroundStyle(.secondary)
                        Text("Le rilevazioni che il sistema riconosce con sicurezza vengono classificate da sole e non compaiono qui.")
                            .font(.caption).foregroundStyle(.secondary).multilineTextAlignment(.center).frame(maxWidth: 360)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
        }
        .onAppear { model.load() }
    }

    /// Esito dell'ultimo salvataggio, con «Annulla» (resta anche cambiando scheda, per un minuto).
    func savedBar(_ n: ESavedNotice) -> some View {
        HStack(spacing: 8) {
            Image(systemName: n.error ? "exclamationmark.triangle.fill" : "checkmark.circle").foregroundStyle(n.error ? warningColor : .blue)
            Text(n.text).font(.callout).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            if model.undoing { ProgressView().controlSize(.small) }
            if let k = n.openCard, model.cards.contains(where: { $0.id == k }) {
                Button("Apri") { model.saved = nil; model.show(k) }.controlSize(.small)
            }
            if !n.audits.isEmpty {
                Button(L("Annulla", contesto: "annulla una modifica")) { model.undoSaved() }.controlSize(.small).disabled(model.undoing)
                    .help("Le figure tornano da classificare, come prima del salvataggio")
            }
            Button { model.saved = nil } label: { Image(systemName: "xmark") }.buttonStyle(.borderless).help("Chiudi")
        }
        .padding(10).background(Color.blue.opacity(0.08))
    }

    /// Prima lettura in corso: niente numeri (sarebbero 0) ne' piede.
    var firstLoading: Bool { model.loading && model.cards.isEmpty }
    var filtered: Bool { model.sourceFilter != "tutte" || !model.kindFilter.isEmpty || !model.cameraFilter.isEmpty }

    /// Titolo: il totale (tutte le provenienze) e, con un filtro attivo, quante schede si vedono.
    var headerTitle: String {
        if firstLoading { return L("Cerco cosa c'è da classificare…") }
        if model.total == 0 { return L("Niente da classificare") }
        guard filtered else { return model.total == 1 ? L("1 rilevazione da classificare") : L("%lld rilevazioni da classificare", model.total) }
        // con un filtro: forma corta (la colonna e' stretta)
        return L("%lld da classificare · %lld mostrate", model.total, model.shownCards.count)
    }

    var filters: some View {
        let cams = Array(Set(model.cards.map(\.camera))).sorted()
        func count(_ src: String) -> Int { src == "tutte" ? model.cards.count : model.cards.filter { $0.fonte == src }.count }
        return VStack(alignment: .leading, spacing: 4) {
            Picker("", selection: $model.sourceFilter) {
                ForEach(Self.sources.filter { $0.0 == "tutte" || count($0.0) > 0 || model.sourceFilter == $0.0 }, id: \.0) { k, t in
                    Text("\(t) (\(count(k)))").tag(k)
                }
            }
            .labelsHidden()
            HStack(spacing: 6) {
                Picker("", selection: $model.cameraFilter) {
                    Text("Tutte le telecamere").tag("")
                    ForEach(cams, id: \.self) { Text($0).tag($0) }
                    if !model.cameraFilter.isEmpty && !cams.contains(model.cameraFilter) { Text(model.cameraFilter).tag(model.cameraFilter) }
                }
                .labelsHidden()
                Picker("", selection: $model.kindFilter) {
                    ForEach(Self.kinds, id: \.0) { k, t in Text(t).tag(k) }
                }
                .labelsHidden()
            }
            HStack(spacing: 6) {
                Button { model.classifyAutomatically() } label: { Label("Classifica in automatico", systemImage: "wand.and.stars") }
                    .disabled(model.autoRunning || model.cards.isEmpty)
                    .help("Il sistema riprova a riconoscere da solo le immagini che sono qui. Quelle che riconosce con sicurezza vanno nel loro elemento, le altre restano da classificare")
                if model.autoRunning { ProgressView().controlSize(.small) }
            }
        }
        .controlSize(.small)
    }

    func cardSummary(_ c: ECard) -> String {
        let n = c.todo.count
        let kinds = Set(c.todo.map(\.specie))
        let what = kinds == ["veicolo"] ? (n == 1 ? L("1 veicolo") : L("%lld veicoli", n)) : (n == 1 ? L("1 figura") : L("%lld figure", n))
        let hint = c.todo.compactMap { $0.proposte.first }.first.map { " · " + L("somiglia a %@", $0.title) } ?? ""
        if c.dets.count == 1, c.dets[0].daSeparare { return L("più persone da separare") + hint }
        return what + hint
    }
}

/// Piu' schede selezionate: classificarle insieme (solo quelle con una figura sola), dopo averle guardate.
struct ElementsBulkView: View {
    @ObservedObject var model: ElementsClassifyModel
    @State private var asking: String?            // gruppo da confermare
    @State private var askingProposal: EProp?     // proposta da confermare
    @State private var askingName: (nome: String, gruppo: String)?   // nome gia' usato da confermare
    @State private var comparingBulk: ECompare?   // «Visualizza…»: le selezionate accanto alle immagini della proposta
    let cols = [GridItem(.adaptive(minimum: 120), spacing: 8)]

    var body: some View {
        let cs = model.bulkCards
        let others = model.pickedCards.count - cs.count
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("\(model.pickedCards.count) schede selezionate").font(.title3.weight(.semibold))
                if others > 0 {
                    Label(others == 1 ? L("1 scheda ha più figure (o persone da separare) e resta fuori: classificala da sola.")
                                      : L("%lld schede hanno più figure (o persone da separare) e restano fuori: classificale una per una.", others),
                          systemImage: "exclamationmark.triangle.fill")
                        .font(.callout).foregroundStyle(warningColor)
                }
                if let m = model.message { Text(m).foregroundStyle(elementsIsFailure(m) ? .red : .secondary).font(.callout) }
                if !cs.isEmpty {
                    if let p = model.commonProposal, p.id.hasPrefix("gruppo:") {
                        HStack(spacing: 8) {
                            Text("Il sistema propone per tutte: \(p.title)").font(.callout)
                            Button("Accetta la proposta per le \(cs.count) selezionate") { askingProposal = p }
                                .disabled(model.saving)
                        }
                    }
                    let props = model.bulkProposals
                    if !props.isEmpty {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Somiglia a").font(.headline)
                            HStack(spacing: 6) {
                                ForEach(props.prefix(6), id: \.prop.id) { x in
                                    Menu("\(x.prop.title) · \(x.prop.stimata ? "" : "\(Int((x.prop.p * 100).rounded()))% · ")\(x.count) su \(cs.count)") {
                                        Button("Unisci le \(cs.count) selezionate…") { askingProposal = x.prop }
                                        Button("Visualizza…") {
                                            // a sinistra tutte le selezionate (prima quelle che hanno questa proposta)
                                            let ds = cs.compactMap { $0.todo.first }
                                            let has = ds.filter { d in d.proposte.contains { $0.id == x.prop.id } }
                                            let left = has + ds.filter { d in !has.contains { $0.id == d.id } }
                                            if let d = left.first {
                                                comparingBulk = ECompare(det: d, prop: x.prop, leftDets: left,
                                                                         leftTitle: L("Le %lld selezionate", cs.count),
                                                                         note: L("Confronta le schede selezionate con le immagini già assegnate: «Unisci» le assegna tutte a questa identità (proposta per %lld di %lld).", has.count, cs.count))
                                            }
                                        }
                                    }
                                    .menuStyle(.button).buttonStyle(.bordered).fixedSize()
                                    .help("Proposto per \(x.count) delle \(cs.count) selezionate: «Visualizza…» le mette accanto alle immagini di \(x.prop.title)")
                                }
                            }
                            .disabled(model.saving)
                        }
                    }
                    let opts = model.bulkNameOptions
                    if !opts.isEmpty {
                        Menu("Nomi già usati") {
                            ForEach(opts, id: \.nome) { n in
                                Button("\(n.nome) (\(groupTitle(n.gruppo, vehicle: n.specie == "veicolo")))") { askingName = (n.nome, n.gruppo) }
                            }
                        }
                        .fixedSize().disabled(model.saving)
                        .help("Unisce le selezionate a un'identità che ha già un nome")
                    }
                    HStack(spacing: 6) {
                        Text("Classifica le \(cs.count) selezionate come:").font(.callout)
                        ForEach(elementGroups, id: \.self) { g in Button(groupTitle(g, vehicle: carCount(cs) == cs.count)) { asking = g } }
                        if model.saving { ProgressView().controlSize(.small) }
                    }
                    .disabled(model.saving)
                    Text("Guarda le immagini prima di confermare; un clic su un'immagine la toglie dalla selezione.")
                        .font(.caption).foregroundStyle(.secondary)
                    LazyVGrid(columns: cols, spacing: 8) {
                        ForEach(cs) { c in
                            VStack(alignment: .leading, spacing: 2) {
                                thumb(c).frame(height: 90).frame(maxWidth: .infinity)
                                    .clipShape(RoundedRectangle(cornerRadius: 6))
                                Text("\(elementTime(c.inizio)) · \(c.camera)").font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                                if let p = c.todo.first?.proposte.first(where: { $0.gruppo != nil }) {
                                    Text("somiglia a \(p.title)").font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                                }
                            }
                            .contentShape(Rectangle())
                            .onTapGesture { model.pick(model.picked.subtracting([c.id])) }
                            .help("Clic per togliere dalla selezione")
                        }
                    }
                }
            }
            .padding(16)
        }
        .confirmationDialog(cs.count == 1 ? L("Classificare 1 scheda come %@?", groupTitle(asking, vehicle: carCount(model.bulkCards) == model.bulkCards.count))
                                          : L("Classificare %lld schede come %@?", cs.count, groupTitle(asking, vehicle: carCount(model.bulkCards) == model.bulkCards.count)),
                            isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }), titleVisibility: .visible) {
            Button(cs.count == 1 ? L("Classifica 1 scheda") : L("Classifica le %lld schede", cs.count)) {
                if let g = asking { model.saveMany(gruppo: g) }
                asking = nil
            }
            Button("Annulla", role: .cancel) { asking = nil }
        } message: { Text(elementsGroupWarning(asking, vehicles: carCount(cs), of: cs.count)) }
        .onAppear {      // solo per le prove: --prova-visualizza-simili apre «Visualizza…» sulla prima proposta
            if CommandLine.arguments.contains("--prova-visualizza-simili"), comparingBulk == nil,
               let x = model.bulkProposals.first {
                let ds = model.bulkCards.compactMap { $0.todo.first }
                if let d = ds.first(where: { d in d.proposte.contains { $0.id == x.prop.id } }) ?? ds.first {
                    comparingBulk = ECompare(det: d, prop: x.prop, leftDets: ds, leftTitle: L("Le %lld selezionate", ds.count),
                                             note: L("Confronta le schede selezionate con le immagini già assegnate: «Unisci» le assegna tutte a questa identità."))
                }
            }
        }
        .sheet(item: $comparingBulk) { c in
            ECompareSheet(cmp: c, assignTitle: L("Unisci le %lld selezionate…", cs.count)) {
                // la conferma (con le schede che non avevano la proposta) dopo la chiusura del confronto
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { askingProposal = c.prop }
            }
        }
        .confirmationDialog(cs.count == 1 ? L("Unire 1 scheda a «%@»?", askingName?.nome ?? "") : L("Unire %lld schede a «%@»?", cs.count, askingName?.nome ?? ""),
                            isPresented: Binding(get: { askingName != nil }, set: { if !$0 { askingName = nil } }),
                            titleVisibility: .visible) {
            Button(cs.count == 1 ? L("Unisci 1 scheda") : L("Unisci le %lld schede", cs.count)) {
                if let n = askingName { model.saveMany(gruppo: n.gruppo, nome: n.nome) }
                askingName = nil
            }
            Button("Annulla", role: .cancel) { askingName = nil }
        } message: {
            let w: String = elementsGroupWarning(askingName?.gruppo, vehicles: carCount(cs), of: cs.count)
            Text(L("Gruppo: %@.", groupTitle(askingName?.gruppo, vehicle: carCount(cs) == cs.count)) + " " + w)
        }
        .confirmationDialog(cs.count == 1 ? L("Unire 1 scheda a «%@»?", askingProposal?.title ?? "") : L("Unire %lld schede a «%@»?", cs.count, askingProposal?.title ?? ""),
                            isPresented: Binding(get: { askingProposal != nil }, set: { if !$0 { askingProposal = nil } }),
                            titleVisibility: .visible) {
            Button(cs.count == 1 ? L("Accetta la proposta per 1 scheda") : L("Accetta la proposta per le %lld schede", cs.count)) {
                if let p = askingProposal { model.saveMany(proposal: p) }
                askingProposal = nil
            }
            Button("Annulla", role: .cancel) { askingProposal = nil }
        } message: {
            let allCars: Bool = carCount(cs) == cs.count
            let g: String = groupTitle(askingProposal?.gruppo, vehicle: allCars)
            let w: String = elementsGroupWarning(askingProposal?.gruppo, vehicles: carCount(cs), of: cs.count)
            let miss: Int = askingProposal.map { $0.id.hasPrefix("gruppo:") ? 0 : cs.count - model.bulkCount(proposing: $0.id) } ?? 0
            let m: String = miss == 0 ? "" : " " + (miss == 1 ? L("1 scheda non aveva questa proposta: controlla che sia la stessa.") : L("%lld schede non avevano questa proposta: controlla che siano le stesse.", miss))
            Text(L("Gruppo: %@.", g) + m + " " + w)
        }
    }

    /// Schede il cui elemento da classificare e' un veicolo.
    func carCount(_ cs: [ECard]) -> Int { cs.filter { $0.todo.first?.specie == "veicolo" }.count }

    @ViewBuilder func thumb(_ c: ECard) -> some View {
        if let d = c.todo.first {
            if d.cropFromVideo { EFigureCrop(det: d, maxPixel: 300) }
            else { ElementImage(path: d.foto ?? c.foto, box: d.box, crop: d.box != nil && d.boxOnPhoto, maxPixel: 300) }
        } else {
            ElementImage(path: c.foto, maxPixel: 300)
        }
    }
}

struct ElementsCardView: View {
    @ObservedObject var model: ElementsClassifyModel
    let card: ECard

    var numbered: [(Int, EDet)] { Array(card.dets.enumerated()).map { ($0.offset + 1, $0.element) } }
    var showBoxes: Bool { card.dets.count > 1 && card.dets.contains { $0.box != nil } }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(card.camera).font(.title3.weight(.semibold))
                        Text(elementTime(card.inizio)).foregroundStyle(.secondary)
                    }
                    Spacer()
                    // eventi e veicoli sono anche in «Eventi e registrazioni» (le presenze dell'indagine no)
                    if let ev = card.evento, ["sorveglianza", "veicoli"].contains(card.fonte) {
                        Button { openEventInBrowser(named: ev) } label: { Label("Apri in Eventi e registrazioni", systemImage: "film.stack") }
                            .help("Apri questo evento nella finestra «Eventi e registrazioni»")
                    }
                    if let v = card.video {
                        Button { NSWorkspace.shared.open(URL(fileURLWithPath: v)) } label: { Label("Guarda il filmato", systemImage: "play.rectangle") }
                            .help("Apre lo spezzone intero, dall'inizio, in un'altra app. «Guarda da qui» sotto la figura parte dal suo istante, qui dentro.")
                    }
                }
                if let d = card.dets.first(where: { $0.daSeparare }), card.dets.count == 1 {
                    HStack(spacing: 10) {
                        Image(systemName: "person.2.fill").foregroundStyle(.secondary)
                        VStack(alignment: .leading, spacing: 2) {
                            Text("In questa scena ci sono più persone. Separale per classificarle una per una.")
                            if model.separatingCard == card.id {
                                HStack(spacing: 6) {
                                    ProgressView().controlSize(.small)
                                    Text("Separo le persone… può volerci fino a un minuto. Intanto puoi classificare le altre schede: l'esito compare in alto.")
                                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                                }
                            } else if model.separating {
                                // pulsante grigio: il motivo in vista
                                Text("Sto già separando le persone di un'altra scena: aspetta che finisca.")
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }
                        Spacer()
                        Button("Separa le persone") { model.separate(card) }.disabled(model.separating)
                    }
                    .padding(10).background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.08)))
                    .help(d.id)
                }
                if card.dets.count > 1 {
                    Text("Scena: \(card.dets.count) figure. Sotto, ognuna da sola: classificale una per una. Riquadro verde = già classificata.")
                        .font(.callout).foregroundStyle(.secondary)
                    picture(maxWidth: 560).frame(maxWidth: .infinity)
                    if let note = momentNote { Text(note).font(.caption).foregroundStyle(.secondary).frame(maxWidth: .infinity) }
                } else {
                    picture()
                    if singleBox != nil {
                        Text("Da classificare: il soggetto nel riquadro evidenziato.").font(.caption).foregroundStyle(.secondary)
                    }
                }
                if let m = model.message { Text(m).foregroundStyle(elementsIsFailure(m) ? .red : .secondary).font(.callout) }
                // schede che mostrano la stessa cosa (30/11, l'autore: un pulsante solo, in parole sue): stessa prima
                // proposta del sistema (persone, veicoli, animali) e/o stesso punto della stessa telecamera (oggetti fermi)
                let same = model.sameThing(as: card)
                if !same.isEmpty {
                    Button(same.count == 1 ? L("Seleziona anche l'altra scheda uguale a questa") : L("Seleziona anche le altre %lld schede uguali a questa", same.count)) {
                        model.pick(Set([card.id] + same.map(\.id)))
                    }
                    .controlSize(.small)
                    .help("Le schede che mostrano la stessa persona, lo stesso veicolo, animale o oggetto: le guardi tutte insieme e le classifichi in un colpo solo. Puoi togliere quelle che non c'entrano.")
                }
                ForEach(numbered, id: \.1.id) { n, d in
                    ElementsDetRow(model: model, number: n, det: d, numbered: card.dets.count > 1)
                }
                // piede su piu' righe: il motivo del pulsante grigio sempre visibile, testi lunghi senza rompere la riga
                VStack(alignment: .leading, spacing: 6) {
                    let miss = model.missing
                    if model.ready {
                        Text("Scegli il gruppo di ogni figura; il nome è facoltativo (un nome già usato unisce la figura a quella identità). Puoi salvare anche solo alcune figure.")
                            .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    } else {
                        Label("Per salvare scegli il gruppo di almeno una figura.", systemImage: "exclamationmark.triangle.fill")
                            .font(.caption).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                    }
                    if model.ready && !miss.isEmpty {
                        Label(miss.count == 1 ? L("Senza gruppo: figura %@ (restano da classificare)", miss.map(String.init).joined(separator: ", "))
                                              : L("Senza gruppo: figure %@ (restano da classificare)", miss.map(String.init).joined(separator: ", ")),
                              systemImage: "exclamationmark.triangle.fill")
                            .font(.caption).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                    }
                    HStack {
                        Spacer()
                        if model.saving { ProgressView().controlSize(.small) }
                        let shown = model.shownCards
                        let i = shown.firstIndex(where: { $0.id == card.id })
                        let last = i.map { $0 + 1 >= shown.count } ?? true
                        Button("Salta") {
                            if let i, i + 1 < shown.count { model.select(shown[i + 1].id) }
                        }
                        .keyboardShortcut(.return, modifiers: [.command, .shift])
                        .disabled(last)
                        .help(last ? L("È l'ultima scheda dell'elenco") : L("Passa alla scheda successiva senza salvare (⇧⌘↩)"))
                        Button(model.ready && !miss.isEmpty ? L("Salva queste") : L("Salva e avanti")) { model.save() }
                            .keyboardShortcut(.return, modifiers: [.command])
                            .buttonStyle(.borderedProminent).disabled(!model.ready || model.saving)
                            .help(model.ready ? (miss.isEmpty ? L("Salva e passa alla prossima (⌘↩)") : L("Salva le figure con il gruppo; le altre restano qui (⌘↩)"))
                                              : L("Scegli il gruppo di almeno una figura"))
                    }
                    Text("Tastiera: ⌘1…⌘6 gruppo della figura evidenziata · ⌘↩ salva · ⇧⌘↩ salta")
                        .font(.caption2).foregroundStyle(.secondary).frame(maxWidth: .infinity, alignment: .trailing)
                }
            }
            .padding(16)
        }
        .background { groupShortcuts }
        .sheet(item: $model.playing) { clip in EClipSheet(clip: clip) }
        .sheet(item: $model.comparing) { c in ECompareSheet(cmp: c) { model.accept(c.det, c.prop) } }
    }

    /// ⌘1…⌘6: gruppo della figura evidenziata (o della prima ancora da classificare), nell'ordine del selettore.
    /// Pulsanti invisibili come le frecce di «Eventi e registrazioni»; col modificatore non tolgono tasti ai campi.
    var groupShortcuts: some View {
        let target = card.todo.first { $0.id == model.focus } ?? card.todo.first { model.choices[$0.id]?.gruppo == nil } ?? card.todo.first
        return ZStack {
            ForEach(Array(elementGroups.enumerated()), id: \.offset) { i, g in
                Button("") { if let d = target { model.choose(d, gruppo: g); model.focus = d.id } }
                    .keyboardShortcut(KeyEquivalent(Character("\(i + 1)")), modifiers: .command)
                    .disabled(target == nil || model.saving)
            }
        }
        .opacity(0).frame(width: 0, height: 0).allowsHitTesting(false).accessibilityHidden(true)
    }

    /// Figure prese in momenti diversi del filmato: quali si vedono nell'immagine grande e come vedere le altre.
    var momentNote: String? {
        let times = Set(card.dets.compactMap { $0.cropFromVideo ? $0.secondo : nil })
        guard times.count > 1, let at = model.frameAt else { return nil }
        let here = numbered.filter { $0.1.secondo == at }.map { "\($0.0)" }
        let other = numbered.filter { $0.1.cropFromVideo && $0.1.secondo != at }.map { "\($0.0)" }
        let sec = String(format: "%.1f", locale: Locale(identifier: currentInterfaceLanguage), at)   // it: virgola decimale
        return L("Momento del filmato: %@ s, figure %@. Le figure %@ sono in un altro momento: tocca la loro riga per vederle qui.",
                 sec, here.joined(separator: ", "), other.joined(separator: ", "))
    }

    /// Scheda con una figura sola: la figura (non una scena da separare).
    var singleDet: EDet? {
        guard card.dets.count == 1, let d = card.dets.first, !d.gia, !d.daSeparare else { return nil }
        return d
    }
    /// Riquadro della figura singola sull'immagine grande: sulla foto, o sul fotogramma del suo istante quando e' arrivato
    /// (la foto puo' avere il riquadro del servizio su un altro soggetto: si evidenzia quello da classificare).
    var singleBox: [Double]? {
        guard let d = singleDet, let b = d.box, b.count == 4 else { return nil }
        if d.boxOnPhoto { return b }
        return d.cropFromVideo && model.frame != nil ? b : nil
    }

    func picture(maxWidth: CGFloat = .infinity) -> some View {
        let single = singleDet
        let path = showBoxes ? (model.frame ?? card.foto)
            : (single.map { d in d.boxOnPhoto ? (d.foto ?? card.foto) : (d.cropFromVideo ? (model.frame ?? card.foto) : card.foto) } ?? card.foto)
        return ElementImage(path: path).aspectRatio(16 / 9, contentMode: .fit)
            .frame(maxWidth: maxWidth)
            .overlay(GeometryReader { g in
                if let b = singleBox {
                    RoundedRectangle(cornerRadius: 3).stroke(Color.yellow, lineWidth: 4)
                        .shadow(color: .yellow, radius: 6)
                        .frame(width: (b[2] - b[0]) * g.size.width, height: (b[3] - b[1]) * g.size.height)
                        .position(x: (b[0] + b[2]) / 2 * g.size.width, y: (b[1] + b[3]) / 2 * g.size.height)
                }
                if showBoxes {
                    let shownHere = numbered.filter { _, d in
                        model.frame == nil ? d.boxOnPhoto : (!d.boxOnPhoto && d.secondo != nil && d.secondo == model.frameAt) }
                    ForEach(numbered, id: \.1.id) { n, d in
                        // ogni riquadro sull'immagine a cui si riferisce: la foto, o il fotogramma del suo istante
                        // riquadri che coincidono (stessa figura trovata due volte): uno solo, con tutti i numeri
                        let same = shownHere.filter { $0.1.box.map { bb in d.box.map { boxIoU(bb, $0) > 0.9 } ?? false } ?? false }
                        if let b = d.box, same.first?.0 == n || same.isEmpty,
                           model.frame == nil ? d.boxOnPhoto : (!d.boxOnPhoto && d.secondo != nil && d.secondo == model.frameAt) {
                            let on = model.focus == d.id
                            let col: Color = d.gia || model.choices[d.id]?.gruppo != nil ? .green : (on ? .yellow : .white)
                            ZStack(alignment: .topLeading) {
                                RoundedRectangle(cornerRadius: 3).stroke(col, lineWidth: on ? 4 : 2)
                                    .shadow(color: on ? .yellow : .clear, radius: on ? 6 : 0)
                                Text(same.count > 1 ? same.map { "\($0.0)" }.joined(separator: "·") : "\(n)").font(.caption.weight(.bold)).padding(.horizontal, 4)
                                    .background(on ? Color.yellow : Color.black.opacity(0.75))
                                    .foregroundStyle(on ? Color.black : Color.white)
                                    .offset(x: -1, y: b[1] * g.size.height < 18 ? 2 : -17)   // in alto: dentro il riquadro
                            }
                            .frame(width: (b[2] - b[0]) * g.size.width, height: (b[3] - b[1]) * g.size.height)
                            .contentShape(Rectangle())
                            .onTapGesture { model.focus = d.id }
                            .position(x: (b[0] + b[2]) / 2 * g.size.width, y: (b[1] + b[3]) / 2 * g.size.height)
                        }
                    }
                }
            })
            .clipShape(RoundedRectangle(cornerRadius: 8))
    }
}

struct ElementsDetRow: View {
    @ObservedObject var model: ElementsClassifyModel
    let number: Int
    let det: EDet
    let numbered: Bool
    @State private var picking = false             // «Scegli fra le persone…»

    /// Scena con piu' figure: dice se il numero di questa figura si vede nell'immagine grande (stessa condizione dei
    /// riquadri di ElementsCardView.picture) e, se no, come vederla.
    @ViewBuilder var placeTag: some View {
        let here = det.box != nil && (model.frame == nil ? det.boxOnPhoto
                                      : (!det.boxOnPhoto && det.secondo != nil && det.secondo == model.frameAt))
        Group {
            if here {
                Text("nell'immagine sopra")
            } else if det.cropFromVideo && model.frameFailed.contains(det.id) {
                Text("immagine di quel momento non disponibile")
            } else if det.cropFromVideo && (model.frame == nil || model.detFrames[det.id] == nil) {
                HStack(spacing: 4) { ProgressView().controlSize(.mini); Text("carico l'immagine…") }
            } else if det.cropFromVideo {
                Button("in un altro momento: tocca per vederla") { model.focus = det.id }.buttonStyle(.link)
            } else {
                Text("non riquadrata nell'immagine")
            }
        }
        .font(.caption2).foregroundStyle(.secondary)
    }

    var choice: EChoice { model.choices[det.id] ?? EChoice() }
    /// Immagine della figura: la foto se il riquadro e' della foto (eventi con una figura, presenze dell'indagine su
    /// intera.jpg), altrimenti il fotogramma dello spezzone all'istante del riquadro.
    var shownPath: String? { det.boxOnPhoto ? det.foto : (model.detFrames[det.id] ?? det.foto) }
    /// Il riquadro vale per l'immagine mostrata (senza fotogramma, una figura separata si mostra intera).
    var boxFits: Bool { det.box != nil && (det.boxOnPhoto || model.detFrames[det.id] != nil) }
    var nameOptions: [String] {
        let sp = model.nameSpecies(det, choice.gruppo)
        return Array(Set(model.names.filter { $0.specie == sp }.map(\.nome))).sorted()
    }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            if numbered {
                // scena con piu' figure: la persona da sola, grande, ritagliata dal fotogramma nativo
                VStack(spacing: 6) {
                    Group {
                        if let cp = model.crops[det.id] {
                            ElementImage(path: cp, maxPixel: 700).aspectRatio(contentMode: .fit)
                        } else {
                            ElementImage(path: shownPath, box: det.box, crop: boxFits, maxPixel: 700)
                        }
                    }
                    .frame(width: 220, height: 300).background(Color.black.opacity(0.85))
                    .clipShape(RoundedRectangle(cornerRadius: 6))
                    .overlay(alignment: .topLeading) {
                        Text("\(number)").font(.title3.weight(.bold)).padding(.horizontal, 8).padding(.vertical, 3)
                            .background(model.focus == det.id ? Color.yellow : Color.black.opacity(0.75))
                            .foregroundStyle(model.focus == det.id ? Color.black : Color.white)
                    }
                    if let v = det.video {
                        Button { model.playing = EClip(path: v, at: det.secondo ?? 0) } label: {
                            Label("Guarda il filmato da qui", systemImage: "play.rectangle")
                        }
                        .controlSize(.small)
                    }
                }
            } else {
                VStack(spacing: 6) {
                    ElementImage(path: shownPath, box: det.box, crop: boxFits, maxPixel: 400)
                        .frame(width: 96, height: 96).clipShape(RoundedRectangle(cornerRadius: 6))
                    // come nelle scene: il filmato qui dentro, poco prima dell'istante della figura
                    if let v = det.video, let t = det.secondo {
                        Button { model.playing = EClip(path: v, at: t) } label: {
                            Label("Guarda da qui", systemImage: "play.rectangle")
                        }
                        .controlSize(.small)
                    }
                }
            }
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text(det.kindLabel).font(.callout.weight(.medium))
                    if numbered { placeTag }
                    if let r = det.descrizione { Text(r).font(.caption).foregroundStyle(.secondary).lineLimit(1) }
                }
                if det.gia {
                    HStack(spacing: 10) {
                        Label("Già classificata: \(elementName(det.nome, det.gruppo, det.radice, vehicle: det.specie == "veicolo"))", systemImage: "checkmark.circle.fill")
                            .foregroundStyle(.green).font(.callout)
                        // classificata per errore: torna da classificare (si stacca dall'identita' o perde il gruppo)
                        Button("Correggi") { model.correct(det) }.controlSize(.small)
                            .help("Toglie questa classificazione: la figura torna da classificare qui sotto. Si può annullare dalle modifiche dell'identità.")
                    }
                } else {
                    if !det.proposte.isEmpty {
                        // in riga se ci stanno, altrimenti una sotto l'altra (proposte con testi lunghi)
                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: 6) {
                                Text("Il sistema propone:").font(.caption).foregroundStyle(.secondary)
                                ForEach(det.proposte) { p in
                                    ProposalMenu(model: model, det: det, prop: p, chosen: choice.radice == p.id)
                                }
                            }
                            VStack(alignment: .leading, spacing: 4) {
                                Text("Il sistema propone:").font(.caption).foregroundStyle(.secondary)
                                ForEach(det.proposte) { p in
                                    ProposalMenu(model: model, det: det, prop: p, chosen: choice.radice == p.id)
                                }
                            }
                        }
                    }
                    Picker("", selection: Binding(get: { choice.gruppo ?? "" }, set: { model.choose(det, gruppo: $0) })) {
                        ForEach(elementGroups, id: \.self) { Text(groupTitle($0, vehicle: det.specie == "veicolo")).tag($0) }
                    }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()     // larga quanto i suoi testi (veicoli: piu' lunghi)
                    .help("Gruppo della figura: ⌘1…⌘6 nell'ordine mostrato, sulla figura evidenziata")
                    // cosa cambia oltre l'archivio (prima detto solo classificando piu' schede insieme)
                    if let g = choice.gruppo, ["familiari", "vicini", "animali", "oggetti", "disturbi"].contains(g) {
                        Label(elementsGroupWarning(g, vehicles: det.specie == "veicolo" ? 1 : 0, of: 1), systemImage: "info.circle")
                            .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                    if choice.gruppo != "disturbi" {      // un disturbo non ha nome ne' identita'
                    HStack {
                        TextField("Nome (facoltativo)", text: Binding(get: { choice.nome }, set: { v in
                            var c = choice; c.nome = v
                            if c.radiceTitolo != nil && v != c.radiceTitolo { c.radice = nil; c.radiceTitolo = nil }
                            model.choices[det.id] = c
                        }))
                        .frame(maxWidth: 260)
                        if !nameOptions.isEmpty {
                            Menu("Nomi già usati") {
                                ForEach(nameOptions, id: \.self) { n in
                                    Button(n) {
                                        // il salvataggio mette la figura nel gruppo di quell'identita': lo stesso qui
                                        var c = choice; c.nome = n; c.radice = nil; c.radiceTitolo = nil
                                        let sp = model.nameSpecies(det, c.gruppo)
                                        if let g = model.names.first(where: { $0.nome == n && $0.specie == sp })?.gruppo { c.gruppo = g }
                                        model.choices[det.id] = c
                                    }
                                }
                            }
                            .fixedSize()
                        }
                        if let pg = pickPage {
                            // anche le identita' senza nome che il sistema non propone (di notte, di spalle...)
                            Button(pg.button) { picking = true }.fixedSize()
                                .help("Unisce la figura a un'identità già nell'archivio, anche senza nome")
                        }
                        if let t = choice.radiceTitolo { Label("unita a \(t)", systemImage: "link").font(.caption).foregroundStyle(.secondary) }
                        else if let e = model.existingName(det, choice) {
                            if e.gruppo == nil || e.gruppo == choice.gruppo {
                                Label("unita a \(e.nome) (\(groupTitle(e.gruppo ?? choice.gruppo, vehicle: det.specie == "veicolo")))", systemImage: "link")
                                    .font(.caption).foregroundStyle(.secondary)
                            } else {
                                Label("verrà salvata in \(groupTitle(e.gruppo, vehicle: det.specie == "veicolo")), il gruppo di \(e.nome)", systemImage: "exclamationmark.triangle.fill")
                                    .font(.caption).foregroundStyle(warningColor)
                            }
                        }
                    }
                    }
                }
            }
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(model.focus == det.id ? Color.yellow.opacity(0.10) : Color.secondary.opacity(0.05)))
        .contentShape(Rectangle())
        .onTapGesture { model.focus = det.id }
        .sheet(isPresented: $picking) {
            if let pg = pickPage {
                EPickIdentitySheet(page: pg.page, title: pg.title, group: pg.groupFilter, exclude: det.radice,
                                   vehicle: det.specie == "veicolo") { it in
                    // come una proposta scelta: il salvataggio unisce la figura a quell'identita'
                    let c = choice
                    model.choices[det.id] = EChoice(gruppo: it.gruppo ?? c.gruppo, nome: it.nome ?? "", radice: it.id,
                                                    radiceTitolo: it.title, radiceGruppo: it.gruppo)
                    picking = false
                } close: { picking = false }
            }
        }
    }

    /// Pagina delle identita' fra cui scegliere (persone, veicoli o animali), secondo la figura e il gruppo scelto.
    var pickPage: (page: String, button: String, title: String, groupFilter: String?)? {
        let g = choice.gruppo
        // (11/12) anche gli oggetti: si sceglie a quale oggetto gia' classificato appartiene
        if g == "oggetti" { return ("oggetti", L("Scegli fra gli oggetti…"), L("Scegli l'oggetto"), nil) }
        if g == "disturbi" { return nil }                      // un disturbo non e' un'identita'
        // la pagina la decide il gruppo scelto (come nameSpecies), la specie rilevata solo senza gruppo
        switch model.nameSpecies(det, g) {
        case "animale": return ("animali", L("Scegli fra gli animali…"), L("Scegli l'animale"), nil)
        case "veicolo": return ("veicoli", L("Scegli fra i veicoli…"), L("Scegli il veicolo"), g)
        case "persona": return ("persone", L("Scegli fra le persone…"), L("Scegli la persona"), g)
        default: return nil
        }
    }
}

/// «Scegli fra le persone…» (26/11): le identita' gia' nell'archivio di quella pagina (anche senza nome, col loro
/// codice), filtrate per il gruppo scelto; «Assegna» unisce la figura come una proposta accettata.
struct EPickIdentitySheet: View {
    let page: String
    let title: String
    let group: String?
    let exclude: String
    let vehicle: Bool
    let assign: (EIdentity) -> Void
    let close: () -> Void
    @State private var items: [EIdentity] = []
    @State private var loading = true
    @State private var failed: String?
    @State private var chosen: String?
    @State private var search = ""
    @State private var allGroups = false
    let cols = [GridItem(.adaptive(minimum: 130), spacing: 10)]

    var shown: [EIdentity] {
        items.filter { i in
            !i.archiviata && i.id != exclude && (allGroups || group == nil || i.gruppo == group)
                && (search.isEmpty || i.title.localizedCaseInsensitiveContains(search))
        }
        .sorted { ($0.ultimo ?? "") > ($1.ultimo ?? "") }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(title).font(.title3.weight(.semibold))
                Spacer()
                TextField("Cerca", text: $search).textFieldStyle(.roundedBorder).frame(width: 180)
            }
            if let g = group {
                Toggle("Mostra anche gli altri gruppi (ora: \(groupTitle(g, vehicle: vehicle)))", isOn: $allGroups).font(.caption)
            }
            ScrollView {
                if loading {
                    ProgressView("Leggo l'archivio…").frame(maxWidth: .infinity).padding(30)
                } else if let e = failed {
                    Label(e, systemImage: "exclamationmark.triangle.fill").foregroundStyle(warningColor).padding()
                } else if shown.isEmpty {
                    Text(search.isEmpty ? L("Nessuna identità in questo gruppo.") : L("Nessuna identità con questo nome."))
                        .foregroundStyle(.secondary).frame(maxWidth: .infinity).padding(30)
                } else {
                    LazyVGrid(columns: cols, spacing: 10) {
                        ForEach(shown) { i in
                            let on = chosen == i.id
                            VStack(alignment: .leading, spacing: 2) {
                                ElementImage(path: i.foto, box: i.box, crop: i.box != nil, maxPixel: 300)
                                    .frame(height: 110).frame(maxWidth: .infinity)
                                    .clipShape(RoundedRectangle(cornerRadius: 6))
                                    .overlay(RoundedRectangle(cornerRadius: 6).stroke(on ? Color.accentColor : .clear, lineWidth: 3))
                                Text(i.title).font(.caption.weight(i.nome == nil ? .regular : .semibold)).lineLimit(1)
                                Text(groupTitle(i.gruppo, vehicle: vehicle) + " · " + (i.passaggi == 1 ? L("1 passaggio") : L("%lld passaggi", i.passaggi))
                                     + (i.ultimo.map { " · " + L("ultimo %@", elementTime($0)) } ?? ""))
                                    .font(.caption2).foregroundStyle(.secondary).lineLimit(2)
                            }
                            .contentShape(Rectangle())
                            .onTapGesture(count: 2) { assign(i) }
                            .onTapGesture { chosen = i.id }
                        }
                    }
                }
            }
            HStack {
                Text("Clic per scegliere, doppio clic per assegnare subito.").font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button("Chiudi") { close() }.keyboardShortcut(.cancelAction)
                Button("Assegna") { if let i = items.first(where: { $0.id == chosen }) { assign(i) } }
                    .keyboardShortcut(.defaultAction).buttonStyle(.borderedProminent)
                    .disabled(chosen == nil || !shown.contains { $0.id == chosen })
            }
        }
        .padding(16)
        .frame(width: 640, height: 520)
        .onAppear {
            runAppScript("elementi.py", ["--pagina", page], timeout: 120) { o in
                absorbElementNumbers(o)
                loading = false
                guard let l = (o as? [String: Any])?["identita"] as? [[String: Any]] else { failed = elementsReadError(); return }
                items = l.map(EIdentity.init)
            }
        }
    }
}

// ---------------------------------------------------------------- Persone / Veicoli / Animali / Oggetti

struct EIdentity: Identifiable {
    let id: String; let tipo: String; let gruppo: String?; let nome: String?; let automatico: Bool; let archiviata: Bool
    let passaggi: Int; let primo: String?; let ultimo: String?; let telecamere: [String]; let foto: String?; let box: [Double]?
    let specie: String?
    /// Immagini messe qui dal sistema (assegnazione automatica) e non ancora verificate.
    let daVerificare: Int
    init(_ d: [String: Any]) {
        id = d["id"] as? String ?? ""; tipo = d["tipo"] as? String ?? ""; gruppo = d["gruppo"] as? String
        daVerificare = (d["da_verificare"] as? NSNumber)?.intValue ?? 0
        specie = d["specie"] as? String
        nome = d["nome"] as? String; automatico = d["automatico"] as? Bool ?? false
        archiviata = d["archiviata"] as? Bool ?? false; passaggi = d["passaggi"] as? Int ?? 0
        primo = d["primo"] as? String; ultimo = d["ultimo"] as? String; telecamere = d["telecamere"] as? [String] ?? []
        let r = d["ritratto"] as? [String: Any]
        foto = r?["foto"] as? String; box = (r?["riquadro"] as? [NSNumber])?.map(\.doubleValue)
    }
    // senza nome: il codice dell'identita' (anche di una sola immagine), come nelle proposte
    var vehicle: Bool { specie == "veicolo" }
    var title: String { nome ?? (gruppo != nil || tipo == "associazione" ? elementName(nil, gruppo, id, vehicle: vehicle) : L("Senza nome")) }
}

struct ETreeNode: Identifiable {
    let id: String; let tipo: String; let nome: String?; let automatico: Bool; let figli: [ETreeNode]
    init(_ d: [String: Any]) {
        id = d["id"] as? String ?? ""; tipo = d["tipo"] as? String ?? ""; nome = d["nome"] as? String
        automatico = d["automatico"] as? Bool ?? false
        figli = (d["figli"] as? [[String: Any]] ?? []).map(ETreeNode.init)
    }
    var children: [ETreeNode]? { figli.isEmpty ? nil : figli }
}

/// Esito di un'azione sulla pagina che resta visibile anche se l'elemento esce dalla pagina (con «Apri» / «Annulla»).
struct ENotice {
    let text: String; var undo: Int? = nil; var tab: Int? = nil; var tabTitle: String? = nil
    var undoAll: [Int]? = nil                               // «Annulla» di piu' modifiche (es. piu' immagini staccate)
    var page: String? = nil; var select: String? = nil     // pagina di destinazione ed elemento da aprirvi
    var source: String? = nil                               // «Da classificare»: provenienza da mostrare ("tutte")
}

final class ElementsPageModel: ObservableObject {
    let which: String
    weak var forensic: ForensicModel?               // per «Apri» l'altra pagina
    @Published var items: [EIdentity] = []
    @Published var loading = false
    @Published var loadError: String?               // lettura non riuscita: restano gli elementi di prima
    @Published var filter = "tutti"
    @Published var search = ""
    @Published var selection: Set<String> = []
    @Published var detail: [String: Any]?
    @Published var dets: [EDet] = []
    @Published var detSel: Set<String> = []
    @Published var enlarged: EDet?                 // immagine aperta in grande
    @Published var similar: [EProp] = []
    @Published var comparing: ECompare?              // «Visualizza…» di «Somiglia a»: confronto fra le due identita'
    @Published var busy = false
    @Published var message: String?
    @Published var notice: ENotice?
    /// Selezione messa dal modello (es. dopo «Associa»): la apre load(), non il cambio di selezione (una volta sola).
    var skipOpen: String?
    @Published var onceOpen = false                 // pagina Persone: sezione «Viste una volta» aperta

    init(which: String) { self.which = which }

    /// Seleziona un elemento senza aprirlo subito: lo apre il ricaricamento che segue.
    func selectQuietly(_ id: String) {
        guard selection != [id] else { return }      // nessun cambio: niente da saltare
        skipOpen = id
        selection = [id]
    }

    var shown: [EIdentity] {
        items.filter { i in
            (filter == "tutti" || (filter == "auto" ? i.automatico : filter == "verifica" ? i.daVerificare > 0
                                   : (i.gruppo ?? "nessuno") == filter))
                // anche i codici mostrati nell'elenco e nel resoconto («Vicino · A-…») e le telecamere, come in Imparati
                && (search.isEmpty || i.title.localizedCaseInsensitiveContains(search) || i.id.localizedCaseInsensitiveContains(search)
                    || i.telecamere.contains { $0.localizedCaseInsensitiveContains(search) })
        }
    }

    /// Identita' senza nome viste una sola volta: a parte, sotto le persone che tornano.
    func seenOnce(_ i: EIdentity) -> Bool { which == "persone" && i.nome == nil && i.passaggi < 2 }

    /// Apre un'identita' arrivando da un'altra scheda o finestra: senza ricerca ne' filtri che la nascondano; la apre
    /// la lettura che parte quando la pagina compare (o il ricaricamento della pagina gia' visibile).
    func reveal(_ id: String) {
        search = ""; filter = "tutti"; notice = nil
        selectQuietly(id)
    }

    var groupsHere: [String] {
        switch which {
        case "animali": return ["animali"]
        case "oggetti": return ["oggetti"]
        case "imparati": return ["animali", "oggetti"]
        default: return ["familiari", "vicini", "sconosciuti"]
        }
    }

    // ---- accorpamento delle persone (30/11): proposte dubbie da decidere (accorpa.py)
    @Published var merges: [[String: Any]] = []
    @Published var mergesTotal = 0
    /// «Possibili stesse persone / stessi veicoli / …» (testo del pulsante e del titolo).
    var mergesTitle: String {
        switch which {
        case "veicoli": return L("Possibili stessi veicoli")
        case "animali": return L("Possibili stessi animali")
        case "oggetti": return L("Possibili stessi oggetti")
        case "imparati": return L("Possibili stessi animali o oggetti")
        default: return L("Possibili stesse persone")
        }
    }
    func loadMerges() {
        guard ["persone", "veicoli", "animali", "oggetti", "imparati"].contains(which) else { return }
        runAppScript("accorpa.py", ["--proposte", which], timeout: 120) { [weak self] o in
            guard let self, let d = o as? [String: Any], d["errore"] == nil else { return }
            self.merges = d["dubbi"] as? [[String: Any]] ?? []
            self.mergesTotal = (d["dubbi_totale"] as? NSNumber)?.intValue ?? self.merges.count
        }
    }
    /// «Unisci» (a entra in b) o «Sono diverse».
    func decideMerge(_ a: String, _ b: String, p: Double, same: Bool) {
        busy = true; message = nil; notice = nil
        runAppScript("accorpa.py", [same ? "--unisci" : "--diverse", a, b, String(p)]) { [weak self] o in
            guard let self else { return }
            self.busy = false
            let d = o as? [String: Any]
            if d == nil || d?["errore"] != nil { self.message = elementsFailure(o); return }
            let ns = (d?["audit"] as? [NSNumber])?.map(\.intValue) ?? []
            self.notice = ENotice(text: same ? L("Uniti: ora sono una sola identità.") : L("Segnati come diversi: non verranno più proposti insieme."),
                                  undoAll: same && !ns.isEmpty ? ns : nil)
            self.load()
        }
    }

    func load() {
        loadMerges()
        loading = true
        runAppScript("elementi.py", ["--pagina", which], timeout: 120) { [weak self] o in
            absorbElementNumbers(o)
            guard let self else { return }
            self.loading = false
            self.skipOpen = nil                                // riserva: un salto mai consumato non tocca i clic dopo
            guard let l = (o as? [String: Any])?["identita"] as? [[String: Any]] else {
                self.loadError = elementsReadError()           // niente «Niente qui per ora» su un errore
                return
            }
            self.loadError = nil
            self.items = l.map(EIdentity.init)
            // solo per le prove: --elementi-apri "nome" apre quell'elemento
            if let i = CommandLine.arguments.firstIndex(of: "--elementi-apri"), i + 1 < CommandLine.arguments.count,
               self.selection.isEmpty, let it = self.items.first(where: { $0.nome == CommandLine.arguments[i + 1] || $0.id == CommandLine.arguments[i + 1] }) {
                self.selectQuietly(it.id)                       // lo apre il passo qui sotto
            }
            if self.selection.count == 1, let s = self.selection.first {
                if self.items.contains(where: { $0.id == s }) { self.open(s) } else { self.selection = []; self.detail = nil }
            }
        }
    }

    func open(_ id: String) {
        runAppScript("elementi.py", ["--dettaglio", id], timeout: 120) { [weak self] o in
            absorbElementNumbers(o)
            guard let self else { return }
            guard let d = o as? [String: Any] else { self.message = elementsReadError(); return }
            self.detail = d
            self.dets = (d["rilevazioni"] as? [[String: Any]] ?? []).map(EDet.init)
            self.detSel = []
            if CommandLine.arguments.contains("--prova-confronto"), self.comparing == nil,     // solo per le prove
               let s = self.similar.first, let x = self.dets.first {
                self.comparing = ECompare(det: x, prop: s, leftDets: self.dets, leftTitle: elementName(d["nome"] as? String, d["gruppo"] as? String, id, vehicle: (d["specie"] as? String) == "veicolo"))
            }
        }
        similar = []
        if which != "oggetti" && items.first(where: { $0.id == id })?.gruppo != "oggetti" {
            runAppScript("elementi.py", ["--simili", id]) { [weak self] o in
                absorbElementNumbers(o)
                self?.similar = ((o as? [String: Any])?["simili"] as? [[String: Any]] ?? []).map {
                    EProp(id: $0["id"] as? String ?? "", nome: $0["nome"] as? String, gruppo: $0["gruppo"] as? String,
                          p: ($0["p"] as? NSNumber)?.doubleValue ?? 0, automatica: false)
                }
                // solo per le prove: --prova-confronto apre «Visualizza…» sulla prima identita' simile
                if let self, CommandLine.arguments.contains("--prova-confronto"), self.comparing == nil,
                   let s = self.similar.first, let d = self.dets.first {
                    self.comparing = ECompare(det: d, prop: s, leftDets: self.dets, leftTitle: elementName(self.detail?["nome"] as? String, self.detail?["gruppo"] as? String, id, vehicle: (self.detail?["specie"] as? String) == "veicolo"))
                }
            }
        }
    }

    /// Un'azione sull'archivio, poi un solo ricaricamento (che riapre anche l'elemento selezionato).
    func run(_ args: [String], input: [String: Any]? = nil, then: ((Any?) -> Void)? = nil) {
        busy = true; message = nil; notice = nil
        let done: (Any?) -> Void = { [weak self] o in
            guard let self else { return }
            self.busy = false
            if (o as? [String: Any])?["errore"] != nil || o == nil { self.message = elementsFailure(o) }
            then?(o)
            self.load()
        }
        if let input { runAppScriptInput("elementi.py", args, input: input) { done($0) } }
        else { runAppScript("elementi.py", args, done: done) }
    }

    /// Conteggio con il nome delle voci di questa pagina («3 persone», «1 veicolo»).
    func noun(_ n: Int) -> String {
        switch which {      // (multilingua) frasi intere: «1 persona», «%lld persone»
        case "persone": return n == 1 ? L("1 persona") : L("%lld persone", n)
        case "veicoli": return n == 1 ? L("1 veicolo") : L("%lld veicoli", n)
        case "animali": return n == 1 ? L("1 animale") : L("%lld animali", n)
        case "oggetti": return n == 1 ? L("1 oggetto") : L("%lld oggetti", n)
        case "imparati": return n == 1 ? L("1 elemento") : L("%lld elementi", n)
        default: return n == 1 ? L("1 voce") : L("%lld voci", n)
        }
    }
    /// «3 persone selezionate», «2 veicoli selezionati» (solo con due o piu' voci selezionate).
    func selectedNoun(_ n: Int) -> String {
        switch which {      // persone / voci: femminile; veicoli, animali, oggetti: maschile
        case "persone": return L("%lld persone selezionate", n)
        case "veicoli": return L("%lld veicoli selezionati", n)
        case "animali": return L("%lld animali selezionati", n)
        case "oggetti": return L("%lld oggetti selezionati", n)
        case "imparati": return L("%lld elementi selezionati", n)
        default: return L("%lld voci selezionate", n)
        }
    }
    /// «una persona», «un veicolo»… (per i testi «Scegli … a sinistra»).
    var oneNoun: String {
        ["persone": L("una persona"), "veicoli": L("un veicolo"), "animali": L("un animale"), "oggetti": L("un oggetto"), "imparati": L("un elemento")][which] ?? L("una voce")
    }

    /// Pagina in cui finisce un elemento di questa pagina con il gruppo g (scheda della finestra e titolo).
    func pageOf(_ g: String) -> (key: String, tab: Int, title: String) {
        if g == "animali" || g == "oggetti" { return ("imparati", 6, L("Elementi che non generano eventi")) }    // 26/11: scheda unica
        if g == "disturbi" { return ("disturbi", -1, "") }          // 30/11: nessuna pagina, si scarta
        return which == "veicoli" ? ("veicoli", 4, L("Veicoli")) : ("persone", 3, L("Persone"))
    }

    func setGroup(_ id: String, _ g: String) {
        run(["--gruppo", id, g]) { [weak self] o in
            guard let self, let d = o as? [String: Any], d["errore"] == nil else { return }
            // l'ultima modifica dell'etichetta, per «Annulla»
            let n = (d["audit"] as? [[String: Any]] ?? []).first { $0["azione"] as? String == "etichetta" }?["n"] as? Int
            let dest = self.pageOf(g)
            let away = dest.key != self.which
            if g == "disturbi" {
                self.notice = ENotice(text: L("Classificato «Disturbo»: esce dalle pagine e non viene imparato."), undo: n,
                                      tab: nil, tabTitle: nil, page: nil, select: nil)
                return
            }
            self.notice = ENotice(text: away ? L("Spostato in %@ (gruppo %@).", dest.title, groupTitle(g, vehicle: self.which == "veicoli")) : L("Gruppo cambiato in %@.", groupTitle(g, vehicle: self.which == "veicoli")),
                                  undo: n, tab: away ? dest.tab : nil, tabTitle: away ? dest.title : nil,
                                  page: away ? dest.key : nil, select: away ? id : nil)
        }
    }
    func setName(_ id: String, _ n: String) { run(["--nome", id, n]) }
    func setPlate(_ id: String, _ t: String) { run(["--targa", id, t]) }
    /// Anteprima dell'identita' scelta dall'utente (annullabile dalle modifiche); `then` solo se riuscita.
    func setPortrait(_ id: String, _ img: String, then: (() -> Void)? = nil) {
        run(["--ritratto", id, img]) { o in
            if let d = o as? [String: Any], d["errore"] == nil { then?() }
        }
    }      // load() riapre gia' l'elemento
    func associate(_ ids: [String], gruppo: String?, nome: String?, select: Bool = true) {
        var inp: [String: Any] = [:]
        if let gruppo { inp["gruppo"] = gruppo }
        if let nome, !nome.isEmpty { inp["nome"] = nome }
        run(["--associa"] + ids, input: inp) { [weak self] o in
            // la selezione nuova la apre load() (una volta sola: il cambio di selezione non la riapre)
            if select, let r = (o as? [String: Any])?["radice"] as? String { self?.selectQuietly(r) }
        }
    }
    /// Stacca piu' immagini con una sola chiamata (tutte o nessuna); con un archivio che ne accetta una sola alla
    /// volta, si prosegue con le altre.
    /// Verifica di un'immagine assegnata dal sistema: giusta (diventa dell'utente) o sbagliata (torna da classificare).
    func verify(_ id: String, ok: Bool, other: String? = nil, otherTitle: String? = nil, group: String? = nil) {
        let args = ok ? ["--verifica", id, "giusta"]
            : other.map { ["--verifica", id, "altro", $0] } ?? group.map { ["--verifica", id, "gruppo", $0] } ?? ["--verifica", id, "sbagliata"]
        run(args) { [weak self] o in
            guard let self, let d = o as? [String: Any], d["errore"] == nil else { return }
            let ns = (d["audit"] as? [NSNumber])?.map(\.intValue) ?? []
            let t = ok ? L("Confermata: ora è una tua classificazione.")
                : other != nil || group != nil ? L("Spostata in %@.", otherTitle ?? L("un'altra identità")) : L("Tolta da qui: torna in «Da classificare».")
            self.notice = ENotice(text: t, undoAll: ns)
        }
    }
    /// «Sono tutte di …»: conferma in un colpo tutte le immagini da verificare dell'identita'.
    func verifyAll(_ root: String) {
        run(["--verifica-tutte", root]) { [weak self] o in
            guard let self, let d = o as? [String: Any], d["errore"] == nil else { return }
            let ns = (d["audit"] as? [NSNumber])?.map(\.intValue) ?? []
            self.notice = ENotice(text: L("Confermate %lld immagini: ora sono tue classificazioni.", dint(d, "confermate")), undoAll: ns)
        }
    }

    func detach(_ ids: [String], done: [Int] = []) {
        guard !ids.isEmpty else { return }
        run(["--stacca"] + ids) { [weak self] o in
            guard let self, let d = o as? [String: Any], d["errore"] == nil else { return }
            // l'esito lo dice l'archivio: identita' tolte perche' rimaste vuote (elementi.detach)
            let before = ((d["tolte"] as? [String]) ?? []).isEmpty
            if !(d["audit"] is [Any]), ids.count > 1 { self.detach(Array(ids.dropFirst()), done: done); return }
            let ns = done + ((d["audit"] as? [NSNumber])?.map(\.intValue) ?? [])
            let k = ns.isEmpty ? ids.count : ns.count
            // identita' svuotata e senza nome: e' stata tolta, l'annullamento non saprebbe dove rimetterle
            self.notice = ENotice(text: (k == 1 ? L("Staccata 1 immagine: torna in «Da classificare».") : L("Staccate %lld immagini: tornano in «Da classificare».", k))
                                  + (before ? "" : " " + L("L'identità, rimasta vuota, è stata tolta.")),
                                  tab: 2, tabTitle: L("Da classificare"), undoAll: before && !ns.isEmpty ? ns : nil,
                                  source: "tutte")
        }
    }
    /// Immagini trascinate su un altro elemento dell'elenco (11/12): escono dal loro ed entrano li', come tue
    /// classificazioni. Stesso esito di «stacca» + riclassifica in «Da classificare».
    func move(_ ids: [String], to dest: EIdentity) {
        let mine = Set(dets.map(\.id))
        let ids = ids.filter { mine.contains($0) }
        guard !ids.isEmpty, !busy, dest.id != (detail?["id"] as? String) else { return }
        run(["--sposta", dest.id] + ids) { [weak self] o in
            guard let self, let d = o as? [String: Any], d["errore"] == nil else { return }
            let ns = (d["audit"] as? [NSNumber])?.map(\.intValue) ?? []
            let k = (d["spostate"] as? [Any])?.count ?? ids.count
            self.detSel = []
            self.notice = ENotice(text: (k == 1 ? L("1 immagine spostata in %@.", dest.title) : L("%lld immagini spostate in %@.", k, dest.title)) + discardedNote(o),
                                  undoAll: ns.isEmpty ? nil : ns)
        }
    }
    static let dragPrefix = "sentiavms-immagini:"
    func undo(_ n: Int) { run(["--annulla", String(n)]) }
    /// Piu' modifiche in una volta (tutte o nessuna), dalla piu' recente.
    func undoAll(_ ns: [Int]) { run(["--annulla"] + ns.reversed().map(String.init)) }
    /// Identita' rimasta senza passaggi (es. un nome o una targa, immagini tutte staccate): si elimina dall'archivio
    /// (elementi.py --elimina-vuota, resta nel registro delle modifiche). Non si annulla.
    func deleteEmpty(_ id: String, title: String) {
        run(["--elimina-vuota", id]) { [weak self] o in
            guard let d = o as? [String: Any], d["errore"] == nil else { return }    // l'errore lo mostra run()
            self?.notice = ENotice(text: L("«%@» eliminata: non aveva passaggi.", title))
        }
    }
    /// «Elimina» di una scheda (11/12): via l'elemento con tutte le sue immagini. Non si annulla.
    func deleteElement(_ id: String, title: String) {
        run(["--elimina-elemento", id]) { [weak self] o in
            guard let d = o as? [String: Any], d["errore"] == nil else { return }
            let k = (d["da_dimenticare"] as? NSNumber)?.intValue ?? 0
            self?.notice = ENotice(text: L("«%@» eliminato con tutte le sue immagini.", title)
                                   + (k > 0 ? " " + L("La sorveglianza smette di ignorarlo entro 2 minuti dall'accensione.") : ""))
        }
    }
    /// Oggetto da non ignorare piu': esce dagli oggetti; se la memoria della scena lo conosce, il servizio lo dimentica
    /// al giro successivo.
    func forget(_ id: String) {
        run(["--dimentica", id]) { [weak self] o in
            guard let d = o as? [String: Any], d["errore"] == nil else { return }
            let k = (d["da_dimenticare"] as? NSNumber)?.intValue ?? 0
            let text = k > 0 ? L("Non verrà più ignorato: la sorveglianza lo dimentica entro 2 minuti. Le sue immagini tornano in «Da classificare».")
                             : L("Tolto dagli oggetti (la memoria della scena non lo conosceva). Le sue immagini tornano in «Da classificare».")
            self?.notice = ENotice(text: text, tab: 2, tabTitle: L("Da classificare"), source: "tutte")
        }
    }
}

struct ElementsPageView: View {
    @ObservedObject var model: ElementsPageModel
    @State private var assocSheet = false

    /// Immagini trascinate dalla griglia su una riga dell'elenco.
    func dropImages(_ items: [String], on i: EIdentity) -> Bool {
        guard let s = items.first(where: { $0.hasPrefix(ElementsPageModel.dragPrefix) }) else { return false }
        let ids = s.dropFirst(ElementsPageModel.dragPrefix.count).split(separator: ",").map(String.init)
        guard !ids.isEmpty else { return false }
        model.move(ids, to: i)
        return true
    }

    var body: some View {
        HStack(spacing: 0) {
            VStack(spacing: 0) {
                HStack(spacing: 8) {
                    TextField("Cerca per nome, codice o telecamera", text: $model.search).textFieldStyle(.roundedBorder)
                    if model.groupsHere.count > 1 {
                        Picker("", selection: $model.filter) {
                            Text("Tutti").tag("tutti")
                            ForEach(model.groupsHere, id: \.self) { Text(groupTitle($0, vehicle: model.which == "veicoli")).tag($0) }
                            if model.which != "imparati" { Text("Senza gruppo").tag("nessuno") }
                            Text("Raggruppati dal sistema").tag("auto")
                            Text("Con immagini messe dal sistema").tag("verifica")
                        }
                        .labelsHidden().frame(width: 170)
                    }
                    if model.loading { ProgressView().controlSize(.small) }
                }
                .padding(10)
                if !model.merges.isEmpty {
                    Button {
                        model.selection = []; model.detail = nil
                    } label: {
                        Label("\(model.mergesTitle) (\(model.mergesTotal))", systemImage: "person.2.badge.gearshape")
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .buttonStyle(.bordered).controlSize(.small).padding(.horizontal, 10).padding(.bottom, 6)
                    .help("Identità che il sistema non ha unito da solo perché non abbastanza sicuro: decidi tu")
                }
                if let e = model.loadError {
                    HStack(alignment: .top, spacing: 6) {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(warningColor)
                        Text(e).font(.caption).fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                        Button("Riprova") { model.load() }.controlSize(.small)
                    }
                    .padding(8).background(RoundedRectangle(cornerRadius: 6).fill(warningColor.opacity(0.12)))
                    .padding(.horizontal, 10).padding(.bottom, 6)
                }
                List(selection: $model.selection) {
                    let once = model.shown.filter(model.seenOnce)
                    ForEach(model.shown.filter { !model.seenOnce($0) }) { i in
                        EIdentityRow(i: i).tag(i.id).dropDestination(for: String.self) { items, _ in dropImages(items, on: i) }
                    }
                    if !once.isEmpty {
                        // aperta anche cercando, filtrando, se sopra non c'e' niente o con una di queste selezionata
                        // (es. arrivando dal resoconto)
                        let open = model.onceOpen || !model.search.isEmpty || model.filter != "tutti"
                            || model.shown.count == once.count || once.contains { model.selection.contains($0.id) }
                        Section {
                            if open {
                                ForEach(once) { i in
                                    EIdentityRow(i: i).tag(i.id).dropDestination(for: String.self) { items, _ in dropImages(items, on: i) }
                                }
                            }
                        } header: {
                            VStack(alignment: .leading, spacing: 3) {
                                Button {
                                    if open { model.selection.subtract(once.map(\.id)) }   // chiudendo esce anche la selezione
                                    model.onceOpen = !open
                                } label: {
                                    Label("Viste una volta (\(once.count))", systemImage: open ? "chevron.down" : "chevron.right")
                                }
                                .buttonStyle(.plain)
                                if open {
                                    Text("Se una di queste è la stessa di una persona sopra, aprila e usa «Somiglia a», oppure selezionale con ⌘-clic e usa «Associa».")
                                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                                }
                            }
                        }
                    }
                }
                .onChange(of: model.selection) { _, s in
                    if s.count == 1, let id = s.first {
                        if model.skipOpen == id { model.skipOpen = nil } else { model.open(id) }   // la apre load()
                    } else { model.detail = nil }
                }
                HStack {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(model.noun(model.shown.count))
                        // il pulsante grigio dice perche' (prima solo nel suggerimento)
                        if model.selection.count < 2 { Text("⌘-clic su due o più voci per unirle") }
                    }
                    .font(.caption).foregroundStyle(.secondary)
                    Spacer()
                    Button("Associa le selezionate…") { assocSheet = true }.disabled(model.selection.count < 2)
                        .help("Seleziona due o più voci con ⌘-clic: nasce un'identità che le contiene")
                }
                .padding(10)
            }
            .frame(width: 340)
            Divider()
            VStack(spacing: 0) {
                if let n = model.notice { noticeBar(n) }
                if model.selection.count > 1 {
                    VStack(spacing: 10) {
                        // persone / voci: femminile; veicoli, animali, oggetti: maschile
                        Text(model.selectedNoun(model.selection.count))
                            .font(.title3)
                        Text("Associandoli nasce una nuova identità che li contiene tutti: nome, gruppo e profilo diventano uno solo. Si può sempre staccare.")
                            .multilineTextAlignment(.center).foregroundStyle(.secondary).frame(maxWidth: 420)
                        Button("Associa…") { assocSheet = true }.buttonStyle(.borderedProminent)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if let d = model.detail {
                    ElementsDetailView(model: model, d: d)
                } else if model.items.isEmpty, let e = model.loadError {
                    VStack(spacing: 8) {
                        Image(systemName: "exclamationmark.triangle").font(.system(size: 36)).foregroundStyle(warningColor)
                        Text(e).multilineTextAlignment(.center).frame(maxWidth: 420)
                        Button("Riprova") { model.load() }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if !model.merges.isEmpty {
                    MergeProposalsView(model: model)
                } else {
                    VStack(spacing: 8) {
                        if let m = model.message { Text(m).foregroundStyle(.red).font(.callout) }
                        Text(model.items.isEmpty && !model.loading ? L("Niente qui per ora.") : L("Scegli %@ a sinistra.", model.oneNoun))
                            .foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
        }
        .onAppear { model.load() }
        .sheet(isPresented: $assocSheet) {
            EAssociateSheet(model: model, ids: Array(model.selection)) { assocSheet = false }
        }
    }

    func noticeBar(_ n: ENotice) -> some View {
        HStack(spacing: 8) {
            Image(systemName: "info.circle").foregroundStyle(.blue)
            Text(n.text).font(.callout).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            if let t = n.tab, let f = model.forensic {
                Button("Apri \(n.tabTitle ?? "")") {
                    model.notice = nil
                    if let k = n.page, let s = n.select {                                // l'elemento aperto anche li'
                        f.page(k).selection = [s]
                    }
                    if n.source != nil { f.classifyPage.showAllSources() }            // le immagini tornate in coda
                    f.tab = t
                }
                .controlSize(.small)
            }
            if let u = n.undo { Button(L("Annulla", contesto: "annulla una modifica")) { model.undo(u) }.controlSize(.small) }
            else if let us = n.undoAll { Button(L("Annulla", contesto: "annulla una modifica")) { model.undoAll(us) }.controlSize(.small) }
            Button { model.notice = nil } label: { Image(systemName: "xmark") }.buttonStyle(.borderless).help("Chiudi")
        }
        .padding(10).background(Color.blue.opacity(0.08))
    }
}

struct EIdentityRow: View {
    let i: EIdentity
    var body: some View {
        HStack(spacing: 10) {
            ElementImage(path: i.foto, box: i.box, crop: i.box != nil, maxPixel: 200).frame(width: 44, height: 44)
                .clipShape(RoundedRectangle(cornerRadius: 6))
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 4) {
                    Text(i.title).font(.callout.weight(i.nome == nil ? .regular : .semibold))
                        .foregroundStyle(i.archiviata ? .secondary : .primary)
                    if i.automatico { Image(systemName: "sparkles").font(.caption2).foregroundStyle(.purple).help("Raggruppato dal sistema") }
                }
                HStack(spacing: 6) {
                    Text(groupTitle(i.gruppo, vehicle: i.vehicle)).font(.caption2).padding(.horizontal, 5).padding(.vertical, 1)
                        .background(Capsule().fill(elementGroupColor(i.gruppo).opacity(0.18)))
                    Text(i.passaggi == 1 ? L("1 passaggio") : L("%lld passaggi", i.passaggi)).font(.caption2).foregroundStyle(.secondary)
                    if i.daVerificare > 0 {
                        Text("\(i.daVerificare) messe dal sistema").font(.caption2).foregroundStyle(.secondary)
                            .help("Immagini messe qui dal sistema da solo: aprila e conferma o correggi")
                    }
                    if let u = i.ultimo { Text("ultimo \(elementTime(u))").font(.caption2).foregroundStyle(.secondary) }
                }
            }
        }
        .opacity(i.archiviata ? 0.6 : 1)
    }
}

/// Accorpamenti dubbi (accorpa.py): una scheda per identita' di destinazione con i frammenti candidati. Quelli sicuri il
/// sistema li unisce da solo (restano «da verificare» nella persona); qui solo quelli su cui ha dubbi (30/11, l'autore).
struct MergeProposalsView: View {
    @ObservedObject var model: ElementsPageModel
    @State private var comparing: ECompare?
    @State private var compareFor: (a: String, b: String, p: Double)?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let n = model.notice { Text(n.text).font(.callout).foregroundStyle(.secondary) }
                if let m = model.message { Text(m).foregroundStyle(.red).font(.callout) }
                Text(model.mergesTitle).font(.title3.weight(.semibold))
                Text("Il sistema unisce da solo quando è sicuro. Questi invece si somigliano ma non abbastanza: decidi tu. «Sono diversi» non li ripropone più.")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                ForEach(Array(model.merges.enumerated()), id: \.offset) { _, card in mergeCard(card) }
            }
            .padding(16)
        }
        .sheet(item: $comparing) { c in
            ECompareSheet(cmp: c, assignTitle: L("Unisci")) {
                if let f = compareFor { model.decideMerge(f.a, f.b, p: f.p, same: true) }
            }
        }
    }

    var vehicle: Bool { model.which == "veicoli" }
    func title(_ nome: String?, _ gruppo: String?, _ id: String) -> String { nome ?? elementName(nil, gruppo, id, vehicle: vehicle) }

    @ViewBuilder func portrait(_ d: [String: Any]?) -> some View {
        let r = d?["ritratto"] as? [String: Any]
        ElementImage(path: r?["foto"] as? String, box: (r?["riquadro"] as? [NSNumber])?.map(\.doubleValue),
                     crop: r?["riquadro"] != nil, maxPixel: 300)
            .frame(width: 70, height: 90).clipShape(RoundedRectangle(cornerRadius: 6))
    }

    func mergeCard(_ card: [String: Any]) -> some View {
        let dest = card["destinazione"] as? String ?? ""
        let dTitle = title(card["nome"] as? String, card["gruppo"] as? String, dest)
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                portrait(card)
                VStack(alignment: .leading, spacing: 2) {
                    Text(dTitle).font(.headline)
                    Text(L("%lld passaggi · %@", dint(card, "passaggi"), groupTitle(card["gruppo"] as? String, vehicle: vehicle)))
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            ForEach(Array((card["frammenti"] as? [[String: Any]] ?? []).enumerated()), id: \.offset) { _, f in
                let a = f["radice"] as? String ?? ""
                let p = (f["p"] as? NSNumber)?.doubleValue ?? 0
                let fTitle = title(f["nome"] as? String, f["gruppo"] as? String, a)
                HStack(spacing: 10) {
                    portrait(f)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(fTitle).font(.callout)
                        let when = (f["stesso_giorno"] as? Bool).map { $0 ? L("stesso giorno") : L("giorni diversi") } ?? (f["motivo"] as? String ?? "")
                        Text(L("somiglianza %lld%% · %@ · %lld passaggi", Int((p * 100).rounded()), when, dint(f, "passaggi")))
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button("Visualizza…") {
                        runAppScript("elementi.py", ["--dettaglio", a]) { o in
                            let ds = ((o as? [String: Any])?["rilevazioni"] as? [[String: Any]] ?? []).map(EDet.init)
                            guard let d0 = ds.first else { return }
                            compareFor = (a, dest, p)
                            comparing = ECompare(det: d0, prop: EProp(id: dest, nome: card["nome"] as? String,
                                                                       gruppo: card["gruppo"] as? String, p: p, automatica: false,
                                                                       vehicle: vehicle),
                                                 leftDets: ds, leftTitle: fTitle,
                                                 note: L("A sinistra il frammento, a destra %@. «Unisci» li rende una sola identità.", dTitle))
                        }
                    }
                    Button("Unisci") { model.decideMerge(a, dest, p: p, same: true) }.buttonStyle(.borderedProminent)
                    Button("Sono diversi") { model.decideMerge(a, dest, p: p, same: false) }
                }
                .controlSize(.small).disabled(model.busy)
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.06)))
    }
}

struct ElementsDetailView: View {
    @ObservedObject var model: ElementsPageModel
    let d: [String: Any]
    @State private var name = ""
    @State private var editingName = false
    @State private var plate = ""
    @State private var groupAsk: String?        // gruppo nuovo da confermare
    @State private var forgetAsk = false
    @State private var deleteAsk = false
    @State private var deleteAllAsk = false
    @State private var portraitPick: [String]?   // stacco dell'anteprima: immagini da staccare in attesa della nuova
    @State private var portraitOnly = false      // stacco dell'unica immagine (l'anteprima): non si puo'
    @State private var habitRows: [[String: Any]] = []   // abitudini dall'analisi comportamentale (comportamenti.py)
    @State private var habitsFor: String?

    var id: String { d["id"] as? String ?? "" }
    var gruppo: String? { d["gruppo"] as? String }
    var nome: String? { d["nome"] as? String }
    var vehicle: Bool { (d["specie"] as? String) == "veicolo" }
    var tree: ETreeNode { ETreeNode(d["albero"] as? [String: Any] ?? [:]) }
    /// Identita' vuota (associazione senza figli e senza passaggi): la sola che elementi.py --elimina-vuota accetta.
    var isEmptyIdentity: Bool { (d["tipo"] as? String) == "associazione" && tree.figli.isEmpty && model.dets.isEmpty }
    var audit: [[String: Any]] { d["audit"] as? [[String: Any]] ?? [] }
    /// Anteprima dell'identita' (1/12, l'autore): persone e veicoli; scelta dall'utente o, finche' non sceglie, dal sistema.
    var portrait: [String: Any]? { d["ritratto"] as? [String: Any] }
    var portraitId: String? { portrait?["id"] as? String }
    var hasPortraitChoice: Bool { model.which == "persone" || model.which == "veicoli" }
    var shownDets: [EDet] { model.dets.filter { !$0.senzaImmagine } }
    /// «Stacca»: se fra le immagini c'e' l'anteprima, prima se ne sceglie un'altra; se non ce ne sono altre, non si stacca.
    func detachSelected() {
        let ids = Array(model.detSel)
        if hasPortraitChoice, let pid = portraitId, ids.contains(pid) {
            if shownDets.contains(where: { !model.detSel.contains($0.id) }) { portraitPick = ids } else { portraitOnly = true }
            return
        }
        model.detach(ids); model.detSel = []
    }
    let cols = [GridItem(.adaptive(minimum: 130), spacing: 8)]
    let bigCols = [GridItem(.adaptive(minimum: 230), spacing: 10)]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                header
                if let m = model.message { Text(m).foregroundStyle(.red).font(.callout) }
                if isEmptyIdentity {
                    HStack(spacing: 8) {
                        Image(systemName: "tray").foregroundStyle(.secondary)
                        Text("Nessun passaggio: questa identità è rimasta vuota.").font(.callout).foregroundStyle(.secondary)
                        Button("Elimina…", role: .destructive) { deleteAsk = true }.controlSize(.small).disabled(model.busy)
                    }
                }
                if let pr = d["profilo"] as? [String: Any] { profileBox(pr) }
                if hasPortraitChoice { habitsBox }
                // per ogni oggetto, anche senza profilo (insegnato oggi, associazione nuova): il profilo si calcola di notte
                if (model.which == "oggetti" || model.which == "imparati") && gruppo == "oggetti" {
                    Button("Non ignorarlo più (dimentica)…") { forgetAsk = true }.controlSize(.small).disabled(model.busy)
                        .help("Se non è un oggetto fisso (o non è più lì): esce dagli oggetti e, se la memoria della scena lo conosce, lo dimentica; in quel punto i rilevamenti tornano ad aprire eventi")
                }
                if !isEmptyIdentity {
                    Button("Elimina questo elemento…", role: .destructive) { deleteAllAsk = true }.controlSize(.small).disabled(model.busy)
                        .help("Toglie dall'archivio questo elemento con tutte le sue immagini. Non si può annullare.")
                }
                if !model.similar.isEmpty { similarBox }
                // solo le immagini che ci sono: i passaggi senza piu' immagine restano nell'archivio e nel dataset del
                // modello (impronte), ma non si mostrano riquadri vuoti (1/12, l'autore)
                let shown = model.dets.filter { !$0.senzaImmagine }
                let toCheck = shown.filter(\.daVerificare)
                let checked = shown.filter { !$0.daVerificare }
                if !toCheck.isEmpty {
                    // assegnate dal sistema da solo (sopra soglia): si verificano qui, prima di tutto il resto (30/11)
                    let who = nome ?? elementName(nil, gruppo, id, vehicle: vehicle)
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text("Messe dal sistema (\(toCheck.count))").font(.headline)
                        if toCheck.count > 1 {
                            Button("Sono tutte di \(who)") { model.verifyAll(id) }
                                .buttonStyle(.borderedProminent).controlSize(.small).disabled(model.busy)
                        }
                    }
                    Text("Il sistema le ha messe qui da solo perché molto simili a \(who), e valgono già come le altre. Se vuoi, dai un'occhiata: se una non è \(who), scegli chi è.")
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    LazyVGrid(columns: bigCols, spacing: 10) {
                        ForEach(toCheck) { x in detTile(x, height: 190) }
                    }
                }
                if let ds = d["dataset"] as? [String: Any] {
                    // oggetti: le immagini che servono a riconoscerlo, grandi; le altre (doppioni) a parte
                    let inDs = checked.filter { $0.nelDataset == true }
                    let other = checked.filter { $0.nelDataset != true }
                    HStack(alignment: .firstTextBaseline) {
                        Text("Immagini per riconoscerlo (\(inDs.count))").font(.headline)
                        let done = ds["stato"] as? String == "completo"
                        Label(done ? L("completo") : L("in crescita"), systemImage: done ? "checkmark.seal.fill" : "arrow.up.circle")
                            .font(.caption).foregroundStyle(done ? .green : .secondary)
                    }
                    Text("Situazioni coperte: \((ds["situazioni"] as? [String] ?? []).joined(separator: ", ")). Il sistema tiene solo le immagini che aggiungono una situazione o un aspetto nuovo e smette quando le nuove non portano più niente. Doppio clic per vedere un'immagine intera; selezionale e staccale se non sono di questo elemento.")
                        .font(.caption).foregroundStyle(.secondary)
                    LazyVGrid(columns: bigCols, spacing: 10) {
                        ForEach(inDs) { x in detTile(x, height: 190) }
                    }
                    if !other.isEmpty {
                        DisclosureGroup("Altre \(other.count) immagini uguali a quelle sopra (doppioni: non servono a riconoscerlo)") {
                            LazyVGrid(columns: cols, spacing: 8) {
                                ForEach(other) { x in detTile(x) }
                            }
                        }
                    }
                } else {
                    Text(toCheck.isEmpty ? L("Immagini (%lld)", checked.count) : L("Altre immagini (%lld)", checked.count)).font(.headline)
                    Text("Seleziona le immagini che non sono di questo elemento e staccale: tornano a sé, con il loro ID. Doppio clic per vederne una intera.")
                        .font(.caption).foregroundStyle(.secondary)
                    LazyVGrid(columns: cols, spacing: 8) {
                        ForEach(checked) { x in detTile(x) }
                    }
                }
                if !model.detSel.isEmpty {
                    HStack {
                        Text("Le immagini staccate tornano in «Da classificare». Se l'identità resta vuota e senza nome viene tolta.")
                            .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        Button(model.detSel.count == 1 ? L("Stacca l'immagine selezionata") : L("Stacca le %lld immagini selezionate", model.detSel.count)) {
                            detachSelected()
                        }
                        .help("Toglie le immagini da questa identità: tornano in «Da classificare», dove puoi classificarle di nuovo. Si può annullare.")
                    }
                }
                if tree.figli.count > 0 {
                    DisclosureGroup("Composizione (ID)") {
                        OutlineGroup([tree], children: \.children) { n in
                            HStack(spacing: 6) {
                                Text(n.id).font(.caption.monospaced())
                                if let nm = n.nome { Text(nm).font(.caption) }
                                if n.automatico { Text("dal sistema").font(.caption2).foregroundStyle(.purple) }
                            }
                        }
                    }
                }
                if !audit.isEmpty {
                    DisclosureGroup("Modifiche") {
                        ForEach(Array(audit.enumerated()), id: \.offset) { _, a in
                            HStack {
                                Text(elementTime(a["ora"] as? String)).font(.caption.monospacedDigit())
                                Text(auditText(a)).font(.caption)
                                Spacer()
                                if let n = a["n"] as? Int, ["associa", "etichetta", "stacca", "attributo"].contains(a["azione"] as? String ?? "") {
                                    Button(L("Annulla", contesto: "annulla una modifica")) { model.undo(n) }.controlSize(.small)
                                }
                            }
                        }
                    }
                }
            }
            .padding(16)
        }
        .sheet(item: $model.enlarged) { x in EPhotoSheet(det: x) }
        .sheet(item: $model.comparing) { c in
            ECompareSheet(cmp: c, assignTitle: L("Associa")) { model.associate([id, c.prop.id], gruppo: nil, nome: nil) }
        }
        .confirmationDialog("Cambiare il gruppo in \(groupTitle(groupAsk, vehicle: vehicle))?",
                            isPresented: Binding(get: { groupAsk != nil }, set: { if !$0 { groupAsk = nil } }), titleVisibility: .visible) {
            Button("Cambia in \(groupTitle(groupAsk, vehicle: vehicle))") { if let g = groupAsk { model.setGroup(id, g) }; groupAsk = nil }
            Button("Annulla", role: .cancel) { groupAsk = nil }
        } message: { Text(groupChangeText(groupAsk)) }
        .sheet(isPresented: Binding(get: { portraitPick != nil }, set: { if !$0 { portraitPick = nil } })) {
            PortraitPickSheet(title: elementName(nome, gruppo, id, vehicle: vehicle),
                              dets: shownDets.filter { !(portraitPick ?? []).contains($0.id) },
                              count: portraitPick?.count ?? 0,
                              cancel: { portraitPick = nil },
                              pick: { img in
                                  let ids = portraitPick ?? []
                                  portraitPick = nil
                                  model.detSel = []
                                  model.setPortrait(id, img) { model.detach(ids) }
                              })
        }
        .alert("Non puoi staccare questa immagine", isPresented: $portraitOnly) {
            Button("OK", role: .cancel) {}
        } message: {
            Text("È l'anteprima di «\(elementName(nome, gruppo, id, vehicle: vehicle))» e non ci sono altre immagini da usare al suo posto. Potrai staccarla quando ce ne sarà un'altra.")
        }
        .confirmationDialog("Non ignorare più questo oggetto?", isPresented: $forgetAsk, titleVisibility: .visible) {
            Button("Non ignorarlo più") { model.forget(id) }
            Button("Annulla", role: .cancel) {}
        } message: {
            Text("Esce dagli oggetti. Se la memoria della scena lo conosce, lo dimentica entro 2 minuti: in quel punto i rilevamenti torneranno ad aprire eventi. Le sue immagini tornano in «Da classificare».")
        }
        .confirmationDialog("Eliminare «\(elementName(nome, gruppo, id, vehicle: vehicle))» con tutte le sue immagini?", isPresented: $deleteAllAsk, titleVisibility: .visible) {
            Button("Elimina", role: .destructive) { model.deleteElement(id, title: elementName(nome, gruppo, id, vehicle: vehicle)) }
            Button("Annulla", role: .cancel) {}
        } message: {
            Text(L("Spariscono dall'archivio l'elemento, le sue %lld immagini e tutti i suoi passaggi: il sistema non lo riconoscerà più e, se torna, lo troverai in «Da classificare» come nuovo. Foto e filmati degli eventi non vengono toccati. Non si può annullare.", shownDets.count)
                 + (gruppo == "oggetti" ? " " + L("Se la sorveglianza lo stava ignorando in un punto, lì i rilevamenti torneranno ad aprire eventi.") : ""))
        }
        .confirmationDialog("Eliminare «\(elementName(nome, gruppo, id, vehicle: vehicle))»?", isPresented: $deleteAsk, titleVisibility: .visible) {
            Button("Elimina", role: .destructive) { model.deleteEmpty(id, title: elementName(nome, gruppo, id, vehicle: vehicle)) }
            Button("Annulla", role: .cancel) {}
        } message: {
            // un veicolo di familiari o vicini con la targa scritta a mano e' un veicolo noto anche senza passaggi
            let plate = (d["attributi"] as? [String: Any])?["targa"] as? String
            let knownCar = d["specie"] as? String == "veicolo" && !(plate ?? "").isEmpty
            Text(L("Non ha immagini né passaggi: sparisce dalla pagina e resta solo nel registro delle modifiche. Non si può annullare.")
                 + (knownCar ? " " + L("La targa scritta qui non servirà più a riconoscere i suoi passaggi.") : ""))
        }
        .onAppear { name = nome ?? ""; plate = (d["attributi"] as? [String: Any])?["targa"] as? String ?? "" }
        .onChange(of: id) { _, _ in
            name = nome ?? ""; editingName = false
            plate = (d["attributi"] as? [String: Any])?["targa"] as? String ?? ""
        }
    }

    var header: some View {
        HStack(alignment: .top, spacing: 14) {
            let it = model.items.first { $0.id == id }
            // anteprima del dettaglio (scelta o del sistema), poi quella della pagina; altrimenti la prima immagine,
            // ritagliata solo se il riquadro e' della foto
            let first = model.dets.first { !$0.senzaImmagine }
            let pb = (portrait?["riquadro"] as? [NSNumber])?.map(\.doubleValue)
            let hb = portrait != nil ? pb : it != nil ? it?.box : (first?.boxOnPhoto == true ? first?.box : nil)
            ElementImage(path: portrait?["foto"] as? String ?? it?.foto ?? first?.foto, box: hb, crop: hb != nil, maxPixel: 400)
                .frame(width: 110, height: 110).clipShape(RoundedRectangle(cornerRadius: 10))
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    if editingName {
                        TextField("Nome", text: $name).frame(maxWidth: 240).onSubmit { model.setName(id, name); editingName = false }
                        Button("Salva") { model.setName(id, name); editingName = false }
                        Button("Annulla") { name = nome ?? ""; editingName = false }
                    } else {
                        Text(elementName(nome, gruppo, id, vehicle: vehicle)).font(.title2.weight(.semibold))
                        Button { name = nome ?? ""; editingName = true } label: { Image(systemName: "pencil") }.buttonStyle(.borderless)
                            .help("Cambia il nome")
                    }
                }
                // codice univoco dell'identita' solo qui (nelle altre pagine basta il nome o «… senza nome N»)
                Text("Codice: \(id)").font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                Picker("Gruppo", selection: Binding(get: { gruppo ?? "" }, set: { g in
                    guard !g.isEmpty, g != gruppo else { return }
                    if needsConfirm(g) { groupAsk = g } else { model.setGroup(id, g) }
                })) {
                    if gruppo == nil { Text("Da scegliere").tag("") }
                    ForEach(elementGroups, id: \.self) { Text(groupTitle($0, vehicle: vehicle)).tag($0) }
                }
                .frame(maxWidth: 300)
                // tutta l'identita' e' un'altra cosa (30/11, l'autore): unita a un'altra identita' o spostata in un altro gruppo
                Menu("Tutte le immagini di \(elementName(nome, gruppo, id, vehicle: vehicle)) sono in realtà…") {
                    otherChoices { o, g, _ in
                        if let o { model.associate([id, o], gruppo: nil, nome: nil) }
                        else if let g, g != gruppo { if needsConfirm(g) { groupAsk = g } else { model.setGroup(id, g) } }
                    }
                }
                .fixedSize().disabled(model.busy)
                if model.which == "veicoli" {
                    HStack {
                        TextField("Targa", text: $plate).frame(maxWidth: 140).onSubmit { model.setPlate(id, plate) }
                        Button("Salva la targa") { model.setPlate(id, plate) }
                            .disabled(plate == ((d["attributi"] as? [String: Any])?["targa"] as? String ?? ""))
                    }
                    Text("Con la targa, il sistema riconosce da solo i passaggi di questo veicolo (stessa targa e aspetto simile). I veicoli non inviano notifiche.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Text("\(model.dets.count) passaggi · \(Set(model.dets.map(\.camera)).sorted().joined(separator: ", "))")
                    .font(.caption).foregroundStyle(.secondary)
                if d["automatico"] as? Bool == true {
                    Label("Raggruppato dal sistema: controlla le immagini; se sbaglia, stacca o annulla.", systemImage: "sparkles")
                        .font(.caption).foregroundStyle(.purple)
                }
            }
            Spacer()
            if model.busy { ProgressView().controlSize(.small) }
        }
    }

    /// Cambio di gruppo da confermare: sposta l'elemento in un'altra pagina, o fa entrare o uscire una persona dai
    /// familiari (solo il familiare riconosciuto non fa scattare «Estraneo nella proprietà»; vicini e veicoli no).
    func needsConfirm(_ g: String) -> Bool {
        let fam = model.which != "veicoli"
        return model.pageOf(g).key != model.which || (fam && (g == "familiari") != (gruppo == "familiari"))
    }

    func groupChangeText(_ g: String?) -> String {
        guard let g else { return "" }
        var t: [String] = []
        let dest = model.pageOf(g)
        if g == "disturbi" {
            t.append(L("Diventa un disturbo (nebbia, pioggia, insetti…): esce da tutte le pagine, non serve a riconoscere niente e le prove dell'indagine delle sue immagini si tolgono."))
        } else if dest.key != model.which { t.append(L("L'elemento passa nella pagina %@.", dest.title)) }
        if model.which != "veicoli" {
            if g == "familiari" && gruppo != "familiari" {
                t.append(L("Diventa un familiare: se il riconoscimento è sicuro, quando entra in un'area «dentro» non viene segnalato come estraneo."))
            } else if g != "familiari" && gruppo == "familiari" {
                t.append(L("Non è più un familiare: se entra in un'area «dentro» viene segnalato come estraneo."))
            }
        }
        if g == "oggetti" { t.append(L("Le sue immagini possono essere insegnate alla memoria della scena.")) }
        if gruppo == "oggetti" && g != "oggetti" {
            t.append(L("Se la memoria della scena lo conosce, lo dimentica: in quel punto i rilevamenti torneranno ad aprire eventi."))
        }
        t.append(L("Si può annullare subito dopo con «Annulla»."))
        return t.joined(separator: " ")
    }

    static let behaviourIT: [String: String] = [
        "approaching_house": L("si avvicina alla casa"), "carrying_object": L("porta un oggetto"),
        "hiding_behind_object": L("si nasconde dietro qualcosa"), "climbing_fence_or_wall": L("scavalca recinzione o muro"),
        "trying_door_or_window": L("prova porta o finestra"), "looking_around": L("si guarda intorno"),
        "loitering": L("si trattiene"), "running": L("corre"), "crouching": L("accovacciato"), "using_phone": L("usa il telefono"),
        "photographing": L("fotografa"), "taking_object": L("prende un oggetto"), "leaving_object": L("lascia un oggetto")]

    /// Abitudini dell'identita' dall'analisi comportamentale (una sola verita': le stesse del «Quadro»).
    var habitsBox: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("Abitudini").font(.headline)
            let real = habitRows.filter { $0["ricorrenza"] as? Bool != true }
            if real.isEmpty {
                Text(habitRows.isEmpty ? L("Nessun comportamento ancora nelle giornate analizzate.") : L("Nessuna abitudine ancora: servono almeno 3 volte in 3 giornate diverse."))
                    .font(.callout).foregroundStyle(.secondary)
            }
            ForEach(Array(real.enumerated()), id: \.offset) { _, h in
                Text("\(h["titolo_tipo"] as? String ?? ""): \(h["testo"] as? String ?? "")").font(.callout)
            }
            Button("Apri il quadro") { (NSApp.delegate as? App)?.forensic.show(tab: 8) }.controlSize(.small)
        }
        .onAppear { loadHabits() }
        .onChange(of: id) { _, _ in loadHabits() }
    }

    func loadHabits() {
        let me = id
        guard habitsFor != me else { return }
        habitsFor = me; habitRows = []
        runAppScript("comportamenti.py", ["--profilo", me], timeout: 120) { o in
            guard habitsFor == me else { return }
            habitRows = (o as? [String: Any])?["abitudini"] as? [[String: Any]] ?? []
        }
    }

    func profileBox(_ p: [String: Any]) -> some View {
        var lines: [String] = []
        let n = p["passaggi"] as? Int ?? 0, g = p["giorni"] as? Int ?? 0
        let times = n == 1 ? L("1 volta") : L("%lld volte", n), days = g == 1 ? L("1 giorno") : L("%lld giorni", g)
        lines.append(L("Visto %@ in %@, dal %@ al %@.", times, days, elementTime(p["primo"] as? String), elementTime(p["ultimo"] as? String)))
        if let t = p["telecamere"] as? [String: Int] {
            lines.append(L("Telecamere: %@.", t.sorted { $0.value > $1.value }.map { "\($0.key) (\($0.value))" }.joined(separator: ", ")))
        }
        if let b = p["col_buio"] as? Double, b > 0 { lines.append(L("Col buio: %lld%% dei passaggi.", Int(b * 100))) }
        if let dm = p["durata_media_s"] as? Double { lines.append(L("Durata media in vista: %lld s.", Int(dm))) }
        if let c = p["comportamenti"] as? [String: Int], !c.isEmpty {
            lines.append(L("Cosa sembra fare (stima automatica): %@.", c.sorted { $0.value > $1.value }
                .map { "\(Self.behaviourIT[$0.key] ?? $0.key.replacingOccurrences(of: "_", with: " ")) (\($0.value))" }.joined(separator: ", ")))
        }
        if let e = p["esiti"] as? [String: Int], !e.isEmpty { lines.append(L("Movimenti: %@.", e.map { "\($0.key) \($0.value)" }.joined(separator: ", "))) }
        if let t = p["targhe"] as? [String: Int], !t.isEmpty { lines.append(L("Targhe lette: %@.", t.keys.sorted().joined(separator: ", "))) }
        if let f = p["fisso"] as? Bool { lines.append(f ? L("Oggetto fisso (sempre nello stesso punto).") : L("Oggetto che a volte si sposta.")) }
        if let k = p["in_memoria_scena"] as? Bool {
            lines.append(k ? L("Riconosciuto dalla memoria della scena: quando lo vede non apre più eventi.") : L("Non ancora nella memoria della scena: può ancora aprire eventi."))
            if let a = p["aspetti"] as? Int, a > 0 { lines.append((p["cambia_aspetto"] as? Bool) == true ? L("Aspetti memorizzati: %lld (cambia molto con la luce o di forma).", a) : L("Aspetti memorizzati: %lld.", a)) }
            if let g = p["assenze"] as? Int, g > 0 { lines.append(L("Controlli in cui non c'era: %lld.", g)) }
        }
        return VStack(alignment: .leading, spacing: 3) {
            Text("Profilo").font(.headline)
            ForEach(lines, id: \.self) { Text($0).font(.callout) }
            Text("Aggiornato ogni giorno; per un'identità associata riunisce tutte le sue immagini. Le abitudini sono nel riquadro qui sotto.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    var similarBox: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Tutte le immagini di \(elementName(nome, gruppo, id, vehicle: vehicle)) somigliano a").font(.headline)
            Text("Vale per l'identità intera. Se è la stessa, «Unisci tutto» mette insieme tutte le immagini.")
                .font(.caption).foregroundStyle(.secondary)
            HStack(spacing: 6) {
                ForEach(model.similar.prefix(5)) { s in
                    Menu(s.title + " \(Int((s.p * 100).rounded()))%") {      // nome e percentuale: niente da tradurre
                        Button("È la stessa: unisci tutto") { model.associate([id, s.id], gruppo: nil, nome: nil) }
                        Button("Visualizza…") {
                            if let d = model.dets.first { model.comparing = ECompare(det: d, prop: s, leftDets: model.dets, leftTitle: elementName(nome, gruppo, id, vehicle: vehicle)) }
                        }
                        Button("Apri questa identità") { model.selection = [s.id] }
                    }
                    .fixedSize()
                }
            }
        }
    }

    /// Scelte di «È un altro…» / «sono in realtà…»: persone (o veicoli) con nome, senza nome per gruppo, animale, oggetto,
    /// disturbo. `act(identita', gruppo, titolo)`.
    @ViewBuilder func otherChoices(_ act: @escaping (String?, String?, String) -> Void) -> some View {
        let named = model.items.filter { $0.id != id && $0.nome != nil && !$0.archiviata }
        if !named.isEmpty {
            Section(vehicle ? L("Un altro veicolo con nome") : L("Un'altra persona con nome")) {
                ForEach(named) { i in Button(i.title) { act(i.id, nil, i.title) } }
            }
        }
        Section(vehicle ? L("Un veicolo senza nome") : L("Una persona senza nome")) {
            ForEach(["familiari", "vicini", "sconosciuti"], id: \.self) { g in
                Button(groupTitle(g, vehicle: vehicle)) { act(nil, g, groupTitle(g, vehicle: vehicle)) }
            }
        }
        Section(vehicle ? L("Non è un veicolo") : L("Non è una persona")) {
            Button("Un animale") { act(nil, "animali", L("Animali")) }
            Button("Un oggetto") { act(nil, "oggetti", L("Oggetti")) }
            Button("Un disturbo (nebbia, pioggia, insetti…)") { act(nil, "disturbi", L("Disturbo")) }
        }
    }

    func detTile(_ x: EDet, height: CGFloat = 110) -> some View {
        let on = model.detSel.contains(x.id)
        return VStack(alignment: .leading, spacing: 2) {
            Group {
                // figura di una scena con piu' persone: ritaglio dal filmato (il riquadro non e' della foto)
                if x.cropFromVideo { EFigureCrop(det: x, maxPixel: height * 4) }
                else { ElementImage(path: x.foto, box: x.boxOnPhoto ? x.box : nil, crop: x.box != nil && x.boxOnPhoto, maxPixel: height * 4) }
            }
                .frame(height: height).frame(maxWidth: .infinity)
                .clipShape(RoundedRectangle(cornerRadius: 6))
                .draggable(ElementsPageModel.dragPrefix + (on ? Array(model.detSel) : [x.id]).joined(separator: ","))
                .help("Trascinala su un altro elemento dell'elenco a sinistra per spostarla lì (con più immagini selezionate si spostano tutte)")
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(on ? Color.accentColor : .clear, lineWidth: 3))
                .overlay(alignment: .topTrailing) {
                    Image(systemName: on ? "checkmark.circle.fill" : "circle").foregroundStyle(on ? Color.accentColor : .white)
                        .shadow(radius: 2).padding(4)
                }
                .overlay(alignment: .bottomLeading) {
                    if hasPortraitChoice && !x.senzaImmagine {
                        if x.id == portraitId {
                            Label("Anteprima", systemImage: "star.fill").font(.caption2.weight(.semibold))
                                .padding(.horizontal, 6).padding(.vertical, 2)
                                .background(Capsule().fill(Color.accentColor)).foregroundStyle(.white).padding(4)
                                .help(portrait?["scelta"] as? Bool == true ? L("L'hai scelta tu come anteprima")
                                      : L("Scelta dal sistema come anteprima: puoi sceglierne un'altra con la stella sulle altre immagini"))
                        } else {
                            Button { model.setPortrait(id, x.id) } label: {
                                Image(systemName: "star").font(.caption.weight(.semibold)).padding(5)
                                    .background(Circle().fill(Color.black.opacity(0.45))).foregroundStyle(.white)
                            }
                            .buttonStyle(.plain).padding(4).disabled(model.busy)
                            .help("Usa questa immagine come anteprima")
                        }
                    }
                }
            Text("\(elementTime(x.inizio)) · \(x.camera)").font(.caption2).foregroundStyle(.secondary).lineLimit(1)
            if x.pocoSimile {
                Text("somiglia poco alle altre").font(.caption2.weight(.semibold)).foregroundStyle(.orange)
                    .help("Il sistema la trova poco simile alle altre immagini: se non è la stessa persona o cosa, toglila da qui.")
            }
            if x.daVerificare {
                // assegnata dal sistema da solo: si verifica qui, con il nome (30/11, l'autore)
                let who = nome ?? elementName(nil, gruppo, id, vehicle: vehicle)
                VStack(alignment: .leading, spacing: 4) {
                    Text("messa qui dal sistema").font(.caption2.weight(.semibold)).foregroundStyle(.orange)
                    HStack(spacing: 6) {
                        Button("È \(who)") { model.verify(x.id, ok: true) }
                            .buttonStyle(.borderedProminent)
                            .help("Giusto: resta qui e non compare più fra quelle messe dal sistema")
                        Menu("È un altro…") { otherChoices { o, g, t in model.verify(x.id, ok: false, other: o, otherTitle: t, group: g) }
                            Divider()
                            Button("Non so chi è: rimettila da classificare") { model.verify(x.id, ok: false) }
                        }
                        .fixedSize()
                        .help("Sbagliato: scegli chi è, oppure rimettila in «Da classificare». Il sistema non la rimette qui da solo.")
                    }
                }
                .controlSize(.small).disabled(model.busy)
            }
            if !x.insieme.isEmpty {
                Text("con: \(x.insieme.joined(separator: ", "))").font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                    .help("Nella stessa scena: \(x.insieme.joined(separator: ", "))")
            }
        }
        .contentShape(Rectangle())
        .onTapGesture(count: 2) { model.enlarged = x }
        .onTapGesture { if on { model.detSel.remove(x.id) } else { model.detSel.insert(x.id) } }
        .contextMenu {
            if hasPortraitChoice && !x.senzaImmagine && x.id != portraitId {
                Button("Usa come anteprima") { model.setPortrait(id, x.id) }
            }
            if let v = x.video { Button("Guarda il filmato") { NSWorkspace.shared.open(URL(fileURLWithPath: v)) } }
            if let f = x.foto { Button("Apri la foto") { NSWorkspace.shared.open(URL(fileURLWithPath: f)) } }
            Text(x.id)
        }
    }

    func auditText(_ a: [String: Any]) -> String {
        let who = (a["chi"] as? String) == "utente" ? L("tu") : ((a["chi"] as? String) == "sistema" ? L("il sistema") : L("migrazione"))
        switch a["azione"] as? String {
        case "associa": return L("associazione (%@)", who)
        case "etichetta": return L("gruppo / nome (%@)", who)
        case "stacca": return L("immagine staccata (%@)", who)
        case "attributo":
            return ((a["dopo"] as? String).map { $0.contains("ritratto") } ?? false) ? L("anteprima scelta (%@)", who) : L("targa (%@)", who)
        default: return a["azione"] as? String ?? ""
        }
    }
}

struct EAssociateSheet: View {
    @ObservedObject var model: ElementsPageModel
    let ids: [String]
    let close: () -> Void
    @State private var gruppo = ""
    @State private var nome = ""

    var chosen: [EIdentity] { model.items.filter { ids.contains($0.id) } }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Associa \(ids.count) elementi").font(.title3.weight(.semibold))
            ScrollView(.horizontal) {
                HStack {
                    ForEach(chosen) { i in
                        VStack {
                            ElementImage(path: i.foto, box: i.box, crop: i.box != nil, maxPixel: 300).frame(width: 80, height: 80)
                                .clipShape(RoundedRectangle(cornerRadius: 6))
                            Text(i.title).font(.caption).lineLimit(1).frame(width: 80)
                        }
                    }
                }
            }
            Picker("Gruppo", selection: $gruppo) {
                Text("Come gli elementi (se uno solo lo ha)").tag("")
                ForEach(elementGroups, id: \.self) { Text(groupTitle($0, vehicle: model.which == "veicoli")).tag($0) }
            }
            HStack {
                TextField("Nome (facoltativo)", text: $nome)
                Menu("Nomi degli elementi") {
                    ForEach(Array(Set(chosen.compactMap(\.nome))).sorted(), id: \.self) { n in Button(n) { nome = n } }
                }
                .fixedSize().disabled(chosen.allSatisfy { $0.nome == nil })
            }
            Text("Ogni elemento tiene il suo ID; nasce un ID di associazione che li contiene e ne riunisce caratteristiche e profilo.")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Spacer()
                Button("Annulla", action: close)
                Button("Associa") {
                    model.associate(ids, gruppo: gruppo.isEmpty ? nil : gruppo, nome: nome.isEmpty ? nil : nome)
                    close()
                }
                .buttonStyle(.borderedProminent)
            }
        }
        .padding(20).frame(width: 520)
        .onAppear {
            let gs = Set(chosen.compactMap(\.gruppo))
            if gs.count == 1 { gruppo = gs.first! }
            let ns = Set(chosen.compactMap(\.nome))
            if ns.count == 1 { nome = ns.first! }
        }
    }
}

// ---------------------------------------------------------------- Analisi giornaliera (resoconto)
// 26/11 (l'autore: contezza ed evidenza): resoconto calcolato al momento da giornata.py, giornata dall'alba all'alba,
// ogni voce con la sua prova (miniatura, foto intera, filmato dall'istante) e, dove serve, i pulsanti per rispondere.

private func dstr(_ d: [String: Any], _ k: String) -> String? { d[k] as? String }
private func dint(_ d: [String: Any], _ k: String) -> Int { (d[k] as? NSNumber)?.intValue ?? 0 }

/// Ore fra due istanti ISO del resoconto («2026-11-26T07:35», anche con i secondi); nil se non si leggono.
private func hoursBetween(_ a: String?, _ b: String?) -> Double? {
    let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "yyyy-MM-dd'T'HH:mm"
    guard let a, let b, a.count >= 16, b.count >= 16, let da = f.date(from: String(a.prefix(16))),
          let db = f.date(from: String(b.prefix(16))) else { return nil }
    return db.timeIntervalSince(da) / 3600
}

private func hm(_ s: String?) -> String {
    guard let s, s.count >= 16 else { return "" }
    let i = s.index(s.startIndex, offsetBy: 11)
    return String(s[i..<s.index(i, offsetBy: 5)])
}

private func dayLabel(_ iso: String, first: Bool, second: Bool) -> String {
    // la giornata va dall'alba all'alba: la notte appena passata e' in «Ieri»
    if first { return L("Oggi (dall'alba, in corso)") }
    if second { return L("Ieri (fino all'alba di oggi, notte compresa)") }
    let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"
    guard let d = f.date(from: iso) else { return iso }
    let g = DateFormatter(); g.dateFormat = "EEEE d MMMM"     // nella lingua dell'app (in italiano come prima)
    g.locale = Locale(identifier: currentInterfaceLanguage == "it" ? "it_IT" : currentInterfaceLanguage)
    return g.string(from: d).capitalizedFirst     // «Martedì 24 novembre»: maiuscola solo all'inizio
}

// ---------------------------------------------------------------- collegamenti fra schede e finestre

/// Avviso dopo un'assegnazione fatta a mano: immagini non entrate perche' il dataset dell'elemento e' pieno e non lo
/// migliorano (campo `scartate` della risposta). Vuoto se sono entrate tutte.
func discardedNote(_ o: Any?) -> String {
    let n = ((o as? [String: Any])?["scartate"] as? [Any])?.count ?? 0
    if n == 0 { return "" }
    return " " + (n == 1
        ? L("Attenzione: 1 immagine non è stata tenuta. L'elemento ha già 40 immagini e questa non aggiunge niente per riconoscerlo: resta contato il passaggio, senza immagine.")
        : L("Attenzione: %lld immagini non sono state tenute. L'elemento ha già 40 immagini e queste non aggiungono niente per riconoscerlo: restano contati i passaggi, senza immagine.", n))
}

/// Scheda dell'Analisi forense di un'identita': animali e oggetti in «Imparati», veicoli e persone nelle loro pagine
/// (per specie: i veicoli hanno gli stessi gruppi delle persone).
func forensicTab(gruppo: String?, specie: String?) -> Int {
    if gruppo == "animali" || gruppo == "oggetti" { return 6 }
    return specie == "veicolo" ? 4 : 3
}

/// Apre (nella finestra gia' aperta) la pagina dell'identita' con l'identita' selezionata.
func openForensicIdentity(_ f: ForensicModel, radice: String, gruppo: String?, specie: String?) {
    let t = forensicTab(gruppo: gruppo, specie: specie)
    if t == 6 {
        f.page("imparati").reveal(radice)
    } else {
        f.page(t == 4 ? "veicoli" : "persone").reveal(radice)
    }
    f.tab = t
}

/// Apre «Analisi forense» sulla rilevazione di un evento (nome senza esito ne' estensione, es.
/// «Cam ingresso_2026-11-26_13-23-29»): la sua scheda di «Da classificare» se c'e' ancora da classificare,
/// altrimenti la pagina della sua identita'; se non la trova apre «Da classificare» e dice perche'.
func openForensicForEvent(named eventName: String) {
    guard let app = NSApp.delegate as? App else { return }
    runAppScript("elementi.py", ["--evento", eventName]) { o in
        absorbElementNumbers(o)
        let d = o as? [String: Any] ?? [:]
        if let r = d["radice"] as? String, d["scheda"] as? String == nil, let g = d["gruppo"] as? String {
            let sp = d["specie"] as? String
            app.forensic.show(tab: forensicTab(gruppo: g, specie: sp))
            if let f = app.forensic.model { openForensicIdentity(f, radice: r, gruppo: g, specie: sp) }
            return
        }
        app.forensic.show(tab: 2)
        let missing: String
        if o == nil { missing = L("Non riesco a cercare questo evento nell'archivio.") + (scriptErrorText("elementi.py").map { " \($0)" } ?? "") }
        else if d["trovato"] as? Bool == false {
            missing = L("Questo evento non è ancora nell'archivio: ci entra entro un paio di minuti dalla registrazione. Riprova fra poco.")
        } else if d["motivo"] as? String == "attesa" {
            missing = L("Il programma sta ancora preparando questa figura: riprova fra un paio di minuti.")
        } else if d["motivo"] as? String == "non_riconoscibile" {
            missing = L("In questo evento la figura si vede troppo poco per riconoscerla: non si può classificare.")
        } else if d["motivo"] as? String == "scartato" {
            missing = L("Questo evento l'hai scartato senza classificarlo: non c'è niente da fare.")
        } else if d["motivo"] as? String == "non_chiesto" {
            // scartato dal sistema: l'utente puo' classificarlo lo stesso -> diventa una scheda di «Da classificare»
            runAppScript("elementi.py", ["--chiedi", eventName]) { a in
                let scheda = (a as? [String: Any])?["scheda"] as? String
                let page = app.forensic.model?.classifyPage
                page?.reveal(scheda ?? eventName, missing: L("Di questo evento non restano più immagini da classificare."))
                page?.load()        // la scheda e' appena nata: l'elenco letto prima non la contiene
            }
            return
        } else {
            missing = L("Questo evento non è fra quelli da classificare: è più vecchio del periodo mostrato o i suoi file sono stati eliminati.")
        }
        app.forensic.model?.classifyPage.reveal(d["scheda"] as? String ?? eventName, missing: missing)
    }
}

/// Nome dell'evento di una prova del resoconto, come lo usa «Eventi e registrazioni» (solo per eventi della
/// sorveglianza, veicoli e accecamenti: le presenze dell'indagine non sono in quella finestra).
private func evidenceEventName(_ x: [String: Any]) -> String? {
    guard let ev = x["evento"] as? String, !ev.isEmpty else { return nil }
    if ["accecamento", "estraneo"].contains(x["tipo"] as? String ?? "") { return ev }     // nome dal registro
    guard let v = x["video"] as? String, v.contains("/EVENTS/") || v.contains("/VEICOLI/") else { return nil }
    return ev
}

/// Una prova: miniatura col riquadro, testo, pulsanti per la foto intera e il filmato; con `forensic` anche il
/// collegamento alla scheda della persona (o «Classifica…» se non e' ancora classificata).
struct EvidenceRow: View {
    let x: [String: Any]
    var title: String
    var subtitle: String = ""
    var tint: Color = .primary
    var forensic: ForensicModel? = nil
    @State private var photo: EDet?
    @State private var clip: EClip?

    /// Identita' vera (non le voci composte degli allarmi: «acc:…», «est:…»).
    var root: String? {
        guard let r = x["radice"] as? String, !r.isEmpty, !r.hasPrefix("acc:"), !r.hasPrefix("est:") else { return nil }
        return r
    }

    @ViewBuilder var openButton: some View {
        if let f = forensic, let r = root {
            if let g = x["gruppo"] as? String {
                Button("Apri la scheda") { openForensicIdentity(f, radice: r, gruppo: g, specie: x["specie"] as? String) }
                    .controlSize(.small).help("Apri la pagina di questa identità, per vederla, correggerla o darle un nome")
            } else {
                Button("Classifica…") {
                    f.classifyPage.reveal(dstr(x, "evento") ?? dstr(x, "id") ?? r,
                                          missing: L("Questo passaggio non è più fra quelli da classificare: forse è già stato classificato o i suoi file sono stati eliminati."))
                    f.tab = 2
                }
                .controlSize(.small).help("Apri questo passaggio in «Da classificare» e di' chi o cosa era")
            }
        }
    }

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            EvidenceThumb(det: EDet(x), maxPixel: 300)
                .frame(width: 84, height: 84).clipShape(RoundedRectangle(cornerRadius: 6))
                .onTapGesture { photo = EDet(x) }
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.callout.weight(.medium)).foregroundStyle(tint)
                Text("\(elementTime(dstr(x, "inizio"))) · \(dstr(x, "camera") ?? "")\(dint(x, "durata_s") > 0 ? " · \(dint(x, "durata_s")) s" : "")")
                    .font(.caption).foregroundStyle(.secondary)
                if !subtitle.isEmpty { Text(subtitle).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
                HStack(spacing: 8) {
                    Button("Foto") { photo = EDet(x) }.controlSize(.small)
                    if let v = dstr(x, "video") {
                        Button("Filmato da qui") { clip = EClip(path: v, at: (x["secondo"] as? NSNumber)?.doubleValue ?? 0) }.controlSize(.small)
                    }
                    openButton
                    if let ev = evidenceEventName(x) {
                        // poco spazio nella griglia: il collegamento meno usato in un menu
                        Menu {
                            Button("Apri in Eventi e registrazioni") { openEventInBrowser(named: ev) }
                        } label: { Image(systemName: "ellipsis.circle") }
                        .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                        .help("Altro: apri questo evento in «Eventi e registrazioni»")
                        .accessibilityLabel("Altro")
                    }
                }
            }
            Spacer(minLength: 0)
        }
        .sheet(item: $photo) { d in EPhotoSheet(det: d) }
        .sheet(item: $clip) { c in EClipSheet(clip: c) }
    }
}

/// Miniatura di una prova: le figure separate da una scena si ritagliano dal filmato (il loro riquadro non e' della
/// foto), le altre dalla foto col riquadro.
struct EvidenceThumb: View {
    let det: EDet
    var maxPixel: CGFloat = 300
    var body: some View {
        if det.cropFromVideo { EFigureCrop(det: det, maxPixel: maxPixel) }
        else { ElementImage(path: det.foto, box: det.boxOnPhoto ? det.box : nil, crop: det.box != nil && det.boxOnPhoto, maxPixel: maxPixel) }
    }
}

struct DailySection<Content: View>: View {
    let title: String
    var badge: String? = nil
    var badgeColor: Color = .secondary
    var help: String? = nil
    @ViewBuilder var content: () -> Content
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(title).font(.headline)
                if let badge { Text(badge).font(.caption.weight(.semibold)).padding(.horizontal, 7).padding(.vertical, 2)
                    .background(Capsule().fill(badgeColor.opacity(0.18))).foregroundStyle(badgeColor) }
            }
            if let help { Text(help).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
            content()
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color.secondary.opacity(0.07)))
    }
}

/// Linea del tempo dall'alba all'alba: una riga per telecamera, un segno per passaggio.
struct DailyTimeline: View {
    let rows: [[String: Any]]
    let dawn: String?
    static let colors: [String: Color] = ["persona nota": .green, "sconosciuto": .red, "persona da classificare": .orange,
                                          "veicolo": .blue, "animale": .brown, "dubbia": .gray]
    /// Parole mostrate per i tipi dei passaggi (i tipi restano i codici di giornata.py).
    static func kindTitle(_ k: String) -> String {
        ["persona nota": L("persona nota"), "sconosciuto": L("sconosciuto"), "persona da classificare": L("persona da classificare"),
         "veicolo": L("veicolo"), "animale": L("animale"), "dubbia": L("da verificare (forse non persona)")][k] ?? k
    }
    var cams: [String] { Array(Set(rows.compactMap { $0["camera"] as? String })).sorted() }
    func pos(_ t: String) -> Double {
        let p = t.split(separator: ":").compactMap { Double($0) }
        let d = hm(dawn).split(separator: ":").compactMap { Double($0) }
        guard p.count == 2 else { return 0 }
        let start = d.count == 2 ? d[0] * 60 + d[1] : 7 * 60
        var m = p[0] * 60 + p[1] - start
        if m < 0 { m += 1440 }
        return min(1, max(0, m / 1440))
    }
    /// «07:52 · <nome>» (o il tipo, senza nome).
    func tip(_ r: [String: Any]) -> String {
        let t = r["t"] as? String ?? ""
        let k = r["tipo"] as? String ?? ""
        return "\(t) · " + ((r["chi"] as? String) ?? Self.kindTitle(k))
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(cams, id: \.self) { cam in
                HStack(spacing: 8) {
                    Text(cam).font(.caption).frame(width: 130, alignment: .leading)
                    GeometryReader { g in
                        ZStack(alignment: .leading) {
                            RoundedRectangle(cornerRadius: 3).fill(Color.secondary.opacity(0.12))
                            ForEach(Array(rows.filter { $0["camera"] as? String == cam }.enumerated()), id: \.offset) { _, r in
                                // segno sottile, ma area del suggerimento piu' larga (prima 2 px: impossibile da puntare)
                                Rectangle().fill(Self.colors[r["tipo"] as? String ?? ""] ?? .gray)
                                    .frame(width: 2, height: 16).padding(.horizontal, 2).contentShape(Rectangle())
                                    .help(tip(r))
                                    .offset(x: pos(r["t"] as? String ?? "") * (g.size.width - 6))
                            }
                        }
                    }
                    .frame(height: 16)
                }
            }
            HStack(spacing: 0) {
                Text("").frame(width: 138)
                DailyHourAxis(dawn: dawn)
            }
            HStack(spacing: 12) {
                ForEach(["persona nota", "sconosciuto", "persona da classificare", "veicolo", "animale", "dubbia"], id: \.self) { k in
                    HStack(spacing: 4) {
                        Rectangle().fill(Self.colors[k]!).frame(width: 8, height: 8)
                        Text(Self.kindTitle(k)).font(.caption2).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }
}

/// Asse delle ore di una giornata dall'alba all'alba, con gli orari veri (l'alba cambia ogni giorno: si parte
/// dall'alba di quella giornata, «dal» del resoconto).
struct DailyHourAxis: View {
    let dawn: String?
    var body: some View {
        let d = hm(dawn).split(separator: ":").compactMap { Int($0) }
        let start = d.count == 2 ? d[0] * 60 + d[1] : 7 * 60
        GeometryReader { g in
            ForEach([0, 6, 12, 18, 24], id: \.self) { h in
                let m = (start + h * 60) % 1440
                Text((h == 0 || h == 24 ? L("alba") + " " : "") + String(format: "%02d:%02d", m / 60, m % 60))
                    .font(.caption2).foregroundStyle(.secondary).fixedSize()
                    .position(x: min(max(Double(h) / 24 * g.size.width, 28), g.size.width - 28), y: 6)
            }
        }
        .frame(height: 12)
    }
}

/// Giornata per il foglio «Elimina prove di questa giornata…».

struct DailyReportView: View {
    var forensic: ForensicModel? = nil
    var refreshToken = 0                            // cambia = finestra riaperta dal menu: si ricalcola la stessa giornata
    /// dentro l'analisi comportamentale (scheda «Da archiviare»): giornata fissata, senza intestazione propria
    var fixedDay: String? = nil
    var embedded = false
    @State private var rep: [String: Any] = [:]
    @State private var day: String?
    @State private var loading = false
    @State private var redoing = false
    @State private var answered: [String: String] = [:]
    @State private var answering: Set<String> = []
    @State private var answerError: [String: String] = [:]
    @State private var allPeople = false
    @State private var loadError: String?          // resoconto non letto: resta quello di prima
    @State private var redoError: String?
    @State private var detachError: String?        // «Stacca» non riuscito in «Riunite dal sistema»
    let grid = [GridItem(.adaptive(minimum: 330), spacing: 10, alignment: .top)]

    /// Quota della giornata guardata: dalla telecamera che ha guardato di piu' (0 = nessuna) e da quella che ha
    /// guardato di meno (nel resoconto ci sono solo le telecamere che erano in analisi).
    var seenMax: Double { (rep["copertura"] as? [[String: Any]] ?? []).map { ($0["quota"] as? NSNumber)?.doubleValue ?? 0 }.max() ?? 0 }
    var seenMin: Double { (rep["copertura"] as? [[String: Any]] ?? []).map { ($0["quota"] as? NSNumber)?.doubleValue ?? 0 }.min() ?? 0 }

    /// Nessuna telecamera ha guardato e non c'e' nessun dato (la copertura viene dalla raccolta dell'indagine: una
    /// telecamera in analisi senza indagine non vi compare, quindi conta anche se la giornata ha passaggi o eventi).
    var noData: Bool {
        guard seenMax < 0.05 else { return false }
        if (rep["in_corso"] as? Bool) == true, let h = hoursBetween(dstr(rep, "dal"), dstr(rep, "creato")), h < 0.5 { return false }
        return (rep["linea"] as? [Any] ?? []).isEmpty && (rep["allarmi"] as? [Any] ?? []).isEmpty
            && dint(rep["azioni"] as? [String: Any] ?? [:], "eventi") == 0
    }

    /// Testo di una sezione vuota: «Nessuno.» rassicura solo se le telecamere guardavano.
    func emptyText(_ base: String) -> String {
        if noData { return L("Nessun dato: le telecamere non guardavano.") }
        if !(rep["copertura"] as? [Any] ?? []).isEmpty, seenMin < 0.9 { return String(base.dropLast(base.hasSuffix(".") ? 1 : 0)) + " " + L("nei momenti in cui le telecamere guardavano.") }
        return base
    }

    func load(_ d: String? = nil) {
        loading = true
        if d != day { detachError = nil }           // l'avviso di «Stacca» vale per la giornata in cui e' nato
        runAppScript("giornata.py", d.map { ["--giornata", $0] } ?? ["--giornata"], timeout: 180) { o in
            loading = false
            guard let r = o as? [String: Any], r["giornata"] != nil else {
                loadError = L("Non riesco a preparare il resoconto.") + (scriptErrorText("giornata.py").map { " \($0)" } ?? "")
                return
            }
            loadError = nil
            rep = r
            day = r["giornata"] as? String
        }
    }

    /// Risposta a un comportamento diverso dal solito: confermata solo se lo script l'ha salvata.
    func answer(_ id: String, _ value: String, _ keys: [String]) {
        guard !answering.contains(id) else { return }
        answering.insert(id); answerError[id] = nil
        let ks = keys.isEmpty ? [""] : keys
        var left = ks.count
        var failed: String?
        for k in ks {
            runAppScript("giornata.py", ["--scostamento", id, value, k]) { o in
                if (o as? [String: Any])?["ok"] as? Bool != true {
                    failed = failed ?? ((o as? [String: Any])?["errore"] as? String ?? scriptErrorText("giornata.py") ?? L("errore sconosciuto"))
                }
                left -= 1
                guard left == 0 else { return }
                answering.remove(id)
                if let f = failed { answerError[id] = f }
                else { answered[id] = value == "normale" ? L("Segnato come normale") : L("Da tenere d'occhio: resta segnalato") }
            }
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                if !embedded { header }
                // solo per le prove: --giornata-da N nasconde le prime N sezioni (per vedere quelle sotto)
                let skip = CommandLine.arguments.firstIndex(of: "--giornata-da").flatMap { i in
                    i + 1 < CommandLine.arguments.count ? Int(CommandLine.arguments[i + 1]) : nil } ?? 0
                if let e = loadError {
                    HStack(alignment: .top, spacing: 8) {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(warningColor)
                        Text(rep["giornata"] == nil ? e : L("Resoconto non aggiornato. %@", e)).font(.callout)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                        Button("Riprova") { load(day) }.controlSize(.small).disabled(loading)
                    }
                    .padding(10).background(RoundedRectangle(cornerRadius: 8).fill(warningColor.opacity(0.12)))
                }
                if rep["giornata"] == nil {
                    if loading { ProgressView("Preparo il resoconto…") } else if loadError == nil { Text("Resoconto non disponibile.").foregroundStyle(.secondary) }
                } else {
                    if noData {
                        Label("Nessuna telecamera era in analisi in questa giornata: le sezioni qui sotto sono vuote perché nessuno guardava, non perché non sia successo niente.",
                              systemImage: "exclamationmark.triangle.fill")
                            .font(.callout).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                            .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                            .background(RoundedRectangle(cornerRadius: 8).fill(warningColor.opacity(0.12)))
                    }
                    if skip < 1 { summary }
                    if skip < 1 { alarmsSection }
                    if skip < 2 { coverage }
                    if skip < 3 { timeline }
                    if skip < 4 { investigation }
                    if skip < 5 { people }
                    vehicles
                    deviations
                    entries
                    actions
                    merged
                    automatic
                    technical
                }
            }
            .padding(16)
        }
        .onAppear {   // solo per le prove: --giornata-giorno AAAA-MM-GG; riapparendo resta la giornata scelta
            let i = CommandLine.arguments.firstIndex(of: "--giornata-giorno")
            load(fixedDay ?? i.flatMap { $0 + 1 < CommandLine.arguments.count ? CommandLine.arguments[$0 + 1] : nil } ?? day)
        }
        .onChange(of: refreshToken) { _, _ in load(day) }
    }

    // ---------------------------------------------------------------- intestazione
    var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("Analisi giornaliera").font(.title2.weight(.semibold))
                Spacer()
                if loading || redoing { ProgressView().controlSize(.small) }
                let gs = rep["giornate"] as? [String] ?? []
                if !gs.isEmpty {
                    Picker("Giornata", selection: Binding(get: { day ?? "" }, set: { load($0) })) {
                        ForEach(Array(gs.enumerated()), id: \.offset) { i, g in Text(dayLabel(g, first: i == 0, second: i == 1)).tag(g) }
                    }
                    .frame(width: 340)
                }
                Button { load(day) } label: { Label("Aggiorna", systemImage: "arrow.clockwise") }.disabled(loading)
            }
            if rep["giornata"] != nil {
                let dal = dstr(rep, "dal"), al = dstr(rep, "al")
                Text(L("Dall'alba %@ all'alba %@%@ · calcolato alle %@ dai dati di adesso", elementTime(dal), elementTime(al),
                       (rep["in_corso"] as? Bool) == true ? " · " + L("giornata in corso") : "", hm(dstr(rep, "creato"))))
                    .font(.callout).foregroundStyle(.secondary)
                // al mattino la giornata in corso ha pochi minuti di dati: il resoconto della notte e' in «Ieri»
                let gs = rep["giornate"] as? [String] ?? []
                if (rep["in_corso"] as? Bool) == true, gs.count > 1, let h = hoursBetween(dal, dstr(rep, "creato")), h < 6 {
                    HStack(spacing: 8) {
                        Label("Giornata appena iniziata: il resoconto completo dell'ultima notte è in «Ieri».", systemImage: "info.circle")
                            .font(.callout).foregroundStyle(.secondary)
                        Button("Vedi ieri") { load(gs[1]) }.controlSize(.small).disabled(loading)
                    }
                }
            }
        }
    }

    // ---------------------------------------------------------------- in breve
    var summary: some View {
        let ind = rep["indagine"] as? [String: Any] ?? [:]
        let lvl = dint(ind, "livello")
        let col: Color = lvl == 2 ? .red : (lvl == 1 ? warningColor : (lvl < 0 ? .gray : .green))
        let conf = rep["confronto"] as? [String: Any] ?? [:]
        let me = conf["oggi"] as? [String: Any] ?? [:]
        let avg = conf["media_7_giorni"] as? [String: Any] ?? [:]
        // giorni usati per la media (solo quelli con le telecamere accese); assente = media fissa su 7 giorni
        let nDays = (conf["giorni_confronto"] as? NSNumber)?.intValue ?? (conf["giorni"] as? NSNumber)?.intValue
            ?? (rep["giorni_confronto"] as? NSNumber)?.intValue
        func cmp(_ k: String) -> String {
            guard let a = (avg[k] as? NSNumber)?.doubleValue, a > 0 || nDays != nil else { return "" }
            return " " + L("(di solito %@)", String(format: "%.0f", a))
        }
        let split = me["sconosciuti"] != nil || me["persone_da_classificare"] != nil
        let fascia = (conf["stessa_fascia"] as? Bool) == true
        let note: String = {
            guard let n = nDays else {
                return fascia ? L("Giornata in corso: «di solito» è la media dei 7 giorni prima nella stessa fascia, dall'alba a quest'ora.")
                              : L("I numeri «di solito» sono la media dei 7 giorni prima.")
            }
            if avg.isEmpty {
                return L("Nessun confronto con i giorni prima: servono almeno 3 giorni con le telecamere accese per almeno metà giornata (negli ultimi 7: %lld).", n)
            }
            let days = n == 1 ? L("1 giorno") : L("%lld giorni", n)
            return fascia ? L("Giornata in corso: «di solito» è la media nella stessa fascia, dall'alba a quest'ora, di %@ con le telecamere accese per almeno metà giornata, fra i 7 giorni prima.", days)
                          : L("«Di solito» è la media di %@ con le telecamere accese per almeno metà giornata, fra i 7 giorni prima.", days)
        }()
        return DailySection(title: L("In breve"), badge: ind["testo"] as? String, badgeColor: col) {
            VStack(alignment: .leading, spacing: 4) {
                // in testa cosa c'e' da fare adesso (prima solo in «Dettagli tecnici»)
                let todo = dint(rep["tecnico"] as? [String: Any] ?? [:], "da_classificare")
                if todo > 0 {
                    HStack(spacing: 8) {
                        Label("Da fare: \(todo) da classificare", systemImage: "tray.full").foregroundStyle(.blue)
                        if let f = forensic { Button("Classifica ora") { f.tab = 2 }.controlSize(.small) }
                    }
                } else {
                    Label("Niente da classificare", systemImage: "checkmark.circle").foregroundStyle(.green)
                }
                if split {
                    Text("Sconosciuti: \(dint(me, "sconosciuti"))\(cmp("sconosciuti")) · persone da classificare: \(dint(me, "persone_da_classificare"))\(cmp("persone_da_classificare")) · persone in tutto: \(dint(me, "persone"))\(cmp("persone"))")
                } else {
                    Text("Persone non di casa: \(dint(me, "persone_non_di_casa"))\(cmp("persone_non_di_casa")) · persone in tutto: \(dint(me, "persone"))\(cmp("persone"))")
                }
                Text("Veicoli: \(dint(me, "veicoli"))\(cmp("veicoli")) · animali: \(dint(me, "animali"))\(cmp("animali"))")
                ForEach(Array((rep["copertura"] as? [[String: Any]] ?? []).enumerated()), id: \.offset) { _, c in
                    let q = (c["quota"] as? NSNumber)?.doubleValue ?? 0
                    let line = L("%@: ha guardato il %lld%% della giornata", dstr(c, "camera") ?? "", Int((q * 100).rounded()))
                    if q < 0.9 { Label(line, systemImage: "exclamationmark.triangle.fill").foregroundStyle(warningColor) }
                    else { Text(line).foregroundStyle(.secondary) }
                }
                Text(note).font(.caption).foregroundStyle(.secondary)
            }
            .font(.callout)
        }
    }

    // ---------------------------------------------------------------- copertura
    var coverage: some View {
        let cov = rep["copertura"] as? [[String: Any]] ?? []
        return DailySection(title: L("Quanto hanno visto le telecamere"),
                            help: L("Un quadretto per ogni quarto d'ora dall'alba: pieno = il sistema stava guardando. Un «niente da segnalare» vale solo per i momenti in cui le telecamere guardavano.")) {
            if cov.isEmpty {
                Label("Nessun dato: le telecamere esterne non erano in analisi.", systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(warningColor)
            }
            ForEach(Array(cov.enumerated()), id: \.offset) { _, c in
                let qs = Set(c["quarti"] as? [String] ?? [])
                let start = hm(dstr(rep, "dal")).split(separator: ":").compactMap { Int($0) }
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(dstr(c, "camera") ?? "").font(.callout.weight(.medium))
                        Text("\(dint(c, "minuti_visti")) minuti su \(dint(c, "minuti_totali"))").font(.caption).foregroundStyle(.secondary)
                    }
                    HStack(spacing: 1) {
                        ForEach(0..<96, id: \.self) { k in
                            let m = ((start.first ?? 7) * 60 + (start.count > 1 ? start[1] / 15 * 15 : 0) + k * 15) % 1440
                            let key = String(format: "%02d:%02d", m / 60, m % 60)
                            Rectangle().fill(qs.contains(key) ? Color.green.opacity(0.7) : Color.secondary.opacity(0.18)).frame(height: 10)
                        }
                    }
                    let gaps = c["interruzioni"] as? [[String: Any]] ?? []
                    if !gaps.isEmpty {
                        Label(L("Interruzioni: %@", gaps.prefix(8).map { "\(hm(dstr($0, "ora"))) (\(dstr($0, "motivo") ?? "?"))" }.joined(separator: ", ")),
                              systemImage: "exclamationmark.triangle.fill")
                            .font(.caption).foregroundStyle(warningColor)
                    }
                }
            }
            if !cov.isEmpty { DailyHourAxis(dawn: dstr(rep, "dal")) }     // stesse ore della linea del tempo
        }
    }

    // ---------------------------------------------------------------- linea del tempo
    var timeline: some View {
        DailySection(title: L("Linea del tempo"), help: L("Ogni segno è un passaggio, dall'alba all'alba.")) {
            DailyTimeline(rows: rep["linea"] as? [[String: Any]] ?? [], dawn: dstr(rep, "dal"))
        }
    }

    // ---------------------------------------------------------------- indagine
    var investigation: some View {
        let ind = rep["indagine"] as? [String: Any] ?? [:]
        let sig = ind["segnali"] as? [[String: Any]] ?? []
        let lvl = dint(ind, "livello")
        // notte fonda come nelle impostazioni dell'indagine (se il resoconto la indica)
        let night = (ind["notte_fonda"] as? [String]).map { $0.joined(separator: "-") } ?? (ind["notte_fonda"] as? String) ?? "00:30-05:30"
        return DailySection(title: L("Indagine sugli appostamenti"), badge: ind["testo"] as? String,
                            badgeColor: lvl == 2 ? .red : (lvl == 1 ? warningColor : (lvl < 0 ? .gray : .green)),
                            help: L("Segnali sulle persone e i veicoli non di casa: notte fonda (%@), soste lunghe, ritorni nella giornata, più telecamere, veicoli che arrivano e ripartono presto. «Attenzione» solo per sconosciuti già classificati; chi non è ancora classificato potrebbe essere di casa. %@", night, ind["nota"] as? String ?? "")) {
            if sig.isEmpty { Text(emptyText(L("Nessun segnale."))).foregroundStyle(.secondary) }
            if dint(ind, "non_classificati") > 0 {
                Label("\(dint(ind, "non_classificati")) segnali riguardano persone o veicoli non ancora classificati: classificali per sapere se contano.",
                      systemImage: "exclamationmark.triangle.fill")
                    .font(.caption).foregroundStyle(warningColor)
            }
            LazyVGrid(columns: grid, alignment: .leading, spacing: 10) {
                ForEach(Array(sig.enumerated()), id: \.offset) { _, s in
                    EvidenceRow(x: s, title: (s["segnale"] as? String ?? "").capitalizedFirst, subtitle: s["chi"] as? String ?? "",
                                tint: dint(s, "peso") >= 2 ? .red : .primary, forensic: forensic)
                }
            }
        }
    }

    // ---------------------------------------------------------------- persone non di casa
    var people: some View {
        let ps = rep["sconosciuti"] as? [[String: Any]] ?? []
        let tot = max(ps.count, dint(rep, "sconosciuti_totale"))     // l'elenco puo' essere tagliato
        return DailySection(title: L("Persone non di casa"), badge: tot > ps.count ? L("%lld di %lld", ps.count, tot) : "\(ps.count)",
                            help: L("Sconosciuti e persone non ancora classificate. Le presenze dubbie (forse non persone) sono a parte: %lld da verificare.", dint(rep, "dubbie"))) {
            if ps.isEmpty { Text(emptyText(L("Nessuna."))).foregroundStyle(.secondary) }
            LazyVGrid(columns: grid, alignment: .leading, spacing: 10) {
                // prima gli sconosciuti, poi i non classificati; le prime 12, le altre a richiesta
                let sorted = ps.sorted { ($0["gruppo"] as? String == "sconosciuti" ? 0 : 1) < ($1["gruppo"] as? String == "sconosciuti" ? 0 : 1) }
                ForEach(Array((allPeople ? sorted : Array(sorted.prefix(12))).enumerated()), id: \.offset) { _, x in
                    EvidenceRow(x: x, title: x["chi"] as? String ?? "", tint: x["gruppo"] as? String == "sconosciuti" ? .red : .primary,
                                forensic: forensic)
                }
            }
            if ps.count > 12 {
                Button(allPeople ? L("Mostra meno") : (tot > ps.count ? L("Mostra le prime %lld di %lld", ps.count, tot) : L("Mostra tutte le %lld", ps.count))) { allPeople.toggle() }
                    .controlSize(.small)
            }
            if tot > ps.count {
                Text("Qui le prime \(ps.count) di \(tot). Le altre: quelle da classificare in «Da classificare», gli sconosciuti nella pagina Persone.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            // gruppo null nel JSON = NSNull: non classificata
            if let f = forensic, (ps.contains { ($0["gruppo"] as? String) == nil } || dint(rep, "dubbie") > 0 || tot > ps.count) {
                Button("Vai a «Da classificare»") { f.tab = 2 }
            }
        }
    }

    // ---------------------------------------------------------------- allarmi (eventi che notificano)
    var alarmsSection: some View {
        let xs = rep["allarmi"] as? [[String: Any]] ?? []
        return DailySection(title: L("Allarmi"), badge: "\(xs.count)", badgeColor: xs.isEmpty ? .secondary : .red,
                            help: L("Telecamere accecate o oscurate ed estranei entrati in un'area «dentro» della proprietà (solo gli eventi abilitati in Eventi e spezzoni). Entrano anche nell'indagine come segnali forti.")) {
            if xs.isEmpty {
                Text(emptyText(L("Nessun accecamento e nessun estraneo nella proprietà."))).foregroundStyle(.secondary)
                if (rep["in_corso"] as? Bool) == true {
                    Text("Gli avvisi della notte, prima dell'alba, sono nella giornata di ieri.").font(.caption).foregroundStyle(.secondary)
                }
            } else if xs.contains(where: { ($0["tipo"] as? String) != "accecamento" }) {
                Text("Se un avviso di estraneo era sbagliato (un familiare, un oggetto, un'ombra), usa «Classifica…» o «Apri la scheda»: il sistema lo riconoscerà la prossima volta.")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            LazyVGrid(columns: grid, alignment: .leading, spacing: 10) {
                ForEach(Array(xs.enumerated()), id: \.offset) { _, x in
                    let acc = (x["tipo"] as? String) == "accecamento"
                    let ch = (x["canali"] as? [String] ?? []).joined(separator: ", ")
                    EvidenceRow(x: x, title: acc ? L("Telecamera %@", x["descrizione"] as? String ?? L("accecata")) : L("Estraneo nella proprietà"),
                                subtitle: [acc ? (dint(x, "durata_s") > 0 ? L("per %lld s", dint(x, "durata_s")) : nil) : (x["descrizione"] as? String),
                                           ch.isEmpty ? L("nessuna notifica inviata") : L("inviato su %@", ch)].compactMap { $0 }.joined(separator: " · "),
                                forensic: forensic)
                }
            }
        }
    }

    // ---------------------------------------------------------------- veicoli
    var vehicles: some View {
        let vs = rep["veicoli"] as? [[String: Any]] ?? []
        return DailySection(title: L("Veicoli"), badge: "\(vs.count)") {
            if vs.isEmpty { Text(emptyText(L("Nessun veicolo in movimento."))).foregroundStyle(.secondary) }
            LazyVGrid(columns: grid, alignment: .leading, spacing: 10) {
                ForEach(Array(vs.enumerated()), id: \.offset) { _, x in
                    EvidenceRow(x: x, title: "\((x["esito"] as? String ?? L("passaggio")).capitalizedFirst) · \(x["chi"] as? String ?? "")",
                                subtitle: [x["tipo"] as? String, (x["targa"] as? String).map { L("targa %@", $0) }].compactMap { $0 }.joined(separator: " · "),
                                forensic: forensic)
                }
            }
        }
    }

    // ---------------------------------------------------------------- scostamenti
    var deviations: some View {
        let sc = rep["scostamenti"] as? [[String: Any]] ?? []
        return DailySection(title: L("Comportamenti diversi dal solito"), badge: "\(sc.count)",
                            help: L("Solo per chi ha abbastanza storia (almeno 3 giorni e 8 passaggi; le abitudini si calcolano sui giorni prima di questa giornata). Rispondi: «È normale» non lo segnala più per quella persona.")) {
            if sc.isEmpty { Text(emptyText(L("Nessuno."))).foregroundStyle(.secondary) }
            ForEach(Array(sc.enumerated()), id: \.offset) { _, x in
                let ms = x["motivi"] as? [[String: Any]] ?? []
                VStack(alignment: .leading, spacing: 6) {
                    EvidenceRow(x: x, title: "\(x["chi"] as? String ?? "") · " + ms.compactMap { $0["testo"] as? String }.joined(separator: ", "),
                                subtitle: ms.compactMap { $0["di_solito"] as? String }.joined(separator: " · ")
                                    + " · " + L("confrontato con %@ · confronto %@", x["base"] as? String ?? "",
                                                (["alta": L("affidabile"), "media": L("abbastanza affidabile")][x["affidabilita"] as? String ?? ""] ?? L("poco affidabile"))),
                                forensic: forensic)
                    HStack {
                        let id = x["id"] as? String ?? ""
                        let keys = ms.map { $0["chiave"] as? String ?? "" }
                        if let a = answered[id] { Label(a, systemImage: "checkmark").font(.caption).foregroundStyle(.green) }
                        else if (x["risposta"] as? String) == "attenzione" {
                            // risposta gia' data (salvata nell'archivio): resta segnalato, niente altre domande
                            Label("Da tenere d'occhio: resta segnalato", systemImage: "eye").font(.caption).foregroundStyle(warningColor)
                        } else {
                            Button("È normale") { answer(id, "normale", keys) }
                                .help("Per questa persona questo motivo non verrà più segnalato")
                            Button("Da tenere d'occhio") { answer(id, "attenzione", Array(keys.prefix(1))) }
                                .help("Resta segnalato nei prossimi resoconti")
                            if answering.contains(id) { ProgressView().controlSize(.small) }
                            if let e = answerError[id] { Text("Non salvato: \(e)").font(.caption).foregroundStyle(.red) }
                        }
                    }
                    .disabled(answering.contains(x["id"] as? String ?? ""))
                    .controlSize(.small).padding(.leading, 94)
                }
            }
        }
    }

    // ---------------------------------------------------------------- ingressi
    var entries: some View {
        let ing = rep["ingressi"] as? [String: Any] ?? [:]
        let on = ing["attivo"] as? Bool ?? false
        let vs = ing["voci"] as? [[String: Any]] ?? []
        let missing = ing["senza_aree"] as? [[String: Any]] ?? []
        return DailySection(title: L("Ingressi nella proprietà"), badge: on ? "\(vs.count)" : L("controllo non attivo"),
                            badgeColor: on ? .secondary : warningColor) {
            if !on {
                Label("Per sapere chi entra il sistema deve conoscere il confine: disegna le aree «dentro» e «fuori» nella scheda di ogni telecamera esterna. Finché mancano, qui non comparirà mai nessuno.",
                      systemImage: "exclamationmark.triangle.fill")
                    .font(.callout).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
            } else if vs.isEmpty { Text(emptyText(L("Nessun ingresso di sconosciuti o non classificati."))).foregroundStyle(.secondary) }
            ForEach(Array(vs.enumerated()), id: \.offset) { _, x in
                Text("\(elementTime(x["inizio"] as? String)) · \(x["camera"] as? String ?? "") · \(x["nome"] as? String ?? elementGroupTitle(x["gruppo"] as? String)) · \(x["come"] as? String ?? "")")
            }
            if !missing.isEmpty {
                HStack {
                    ForEach(Array(missing.enumerated()), id: \.offset) { _, m in
                        Button("Disegna il confine: \(m["camera"] as? String ?? "")") {
                            // la scheda della camera si trova per nome (le Impostazioni non conoscono l'indice)
                            (NSApp.delegate as? App)?.settings.show(camera: m["camera"] as? String)
                        }
                        .controlSize(.small)
                    }
                }
            }
        }
    }

    // ---------------------------------------------------------------- cosa ha fatto il sistema
    var actions: some View {
        let a = rep["azioni"] as? [String: Any] ?? [:]
        let sil = a["persone_note_non_notificate"] as? [[String: Any]] ?? []
        let sc = a["scartati"] as? [String: Any] ?? [:]
        return DailySection(title: L("Cosa ha fatto il sistema da solo"),
                            help: L("Dal registro della sorveglianza: per controllare che le decisioni automatiche siano giuste.")) {
            VStack(alignment: .leading, spacing: 3) {
                Text("Eventi: \(dint(a, "eventi")), di cui confermati persona: \(dint(a, "persona"))")
                // dal 26/11 le uscite partono solo per «Estraneo nella proprietà» (gli accecamenti hanno righe proprie);
                // prima per ogni persona confermata
                Text("Avvisi inviati: foto su Telegram \(dint(a, "foto_telegram")) · Alexa \(dint(a, "alexa")) · allarme \(dint(a, "allarme")) · automazioni \(dint(a, "automazioni")) · luci \(dint(a, "luci"))")
                Text(((day ?? "") >= "2026-11-26" ? L("Per gli estranei nella proprietà; gli accecamenti sono nella sezione «Allarmi».")
                                                   : L("In questa giornata gli avvisi partivano per ogni persona confermata."))
                     + " " + L("Allarme, automazioni e luci decidono poi da sé se agire (modalità prova, pausa, buio…)."))
                    .font(.caption).foregroundStyle(.secondary)
                Text(L("Familiari riconosciuti (non segnalati come estranei): %lld", sil.count) + (sil.isEmpty ? "" : " (" + sil.prefix(6).map { "\(hm($0["inizio"] as? String)) \($0["nome"] as? String ?? "")" }.joined(separator: ", ") + ")"))
                Text(L("Eventi scartati come oggetti o animali: %lld", sc.values.compactMap { ($0 as? NSNumber)?.intValue }.reduce(0, +))
                     + (sc.isEmpty ? "" : " (" + sc.map { "\($0.key): \($0.value)" }.joined(separator: ", ") + ")"))
            }
            .font(.callout)
        }
    }

    // ---------------------------------------------------------------- riunite dal sistema
    var merged: some View {
        let ms = rep["riunite"] as? [[String: Any]] ?? []
        return DailySection(title: L("Riunite dal sistema"), badge: "\(ms.count)",
                            help: L("Immagini che il sistema ha messo insieme da solo perché quasi identiche. Controllale: se un'immagine non c'entra, staccala.")) {
            if ms.isEmpty { Text("Nessuna.").foregroundStyle(.secondary) }
            ForEach(Array(ms.enumerated()), id: \.offset) { _, m in
                VStack(alignment: .leading, spacing: 4) {
                    let today = m["della_giornata"] != nil ? " " + L("(%lld di questa giornata)", dint(m, "della_giornata")) : ""
                    Text("\(m["chi"] as? String ?? "") · \(dint(m, "totale")) immagini\(today)").font(.callout.weight(.medium))
                    ScrollView(.horizontal) {
                        HStack(spacing: 8) {
                            ForEach(Array((m["immagini"] as? [[String: Any]] ?? []).enumerated()), id: \.offset) { _, x in
                                VStack(spacing: 3) {
                                    EvidenceThumb(det: EDet(x), maxPixel: 400)
                                        .frame(width: 110, height: 90).clipShape(RoundedRectangle(cornerRadius: 6))
                                    Text(elementTime(dstr(x, "inizio"))).font(.caption2).foregroundStyle(.secondary)
                                    Button("Stacca") {
                                        detachError = nil
                                        runAppScript("elementi.py", ["--stacca", dstr(x, "id") ?? ""]) { o in
                                            if o == nil || (o as? [String: Any])?["errore"] != nil { detachError = elementsFailure(o) }
                                            load(day)
                                        }
                                    }
                                    .controlSize(.mini)
                                    .help("L'immagine esce dal gruppo riunito dal sistema e torna in «Da classificare». Se l'identità resta vuota e senza nome, viene tolta.")
                                }
                            }
                        }
                    }
                }
            }
            if let e = detachError { Text("Non staccata: \(e)").font(.callout).foregroundStyle(.red) }
        }
    }

    // ---------------------------------------------------------------- assegnazione automatica (30/11)
    var automatic: some View {
        let a = rep["automatica"] as? [String: Any] ?? [:]
        let people = a["persone"] as? [[String: Any]] ?? []
        return DailySection(title: L("Assegnazione automatica"),
                            help: L("Quanto il sistema sbaglia quando classifica da solo, misurato sulle tue classificazioni, e cosa manca perché possa farlo anche fra giorni diversi. Lo sblocco resta una tua decisione.")) {
            if let e = a["errore"] as? String { Text("Misura non disponibile: \(e)").foregroundStyle(.red).font(.callout) }
            ForEach(Array((a["righe"] as? [String] ?? []).enumerated()), id: \.offset) { _, l in
                Text(l).font(.callout).fixedSize(horizontal: false, vertical: true)
            }
            if !people.isEmpty {
                DisclosureGroup("Per persona (telecamere attuali)") {
                    VStack(alignment: .leading, spacing: 3) {
                        ForEach(Array(people.enumerated()), id: \.offset) { _, p in
                            let base = L("%@ · %lld passaggi in %lld giorni · decisioni di prova %lld, sbagliate %lld", p["nome"] as? String ?? "",
                                         dint(p, "passaggi"), dint(p, "giorni"), dint(p, "decisioni"), dint(p, "errori"))
                            let need = (p["manca"] as? [String] ?? []).joined(separator: ", ")
                            Text(base + " · " + ((p["pronta"] as? Bool) == true ? L("pronta") : L("mancano %@", need)))
                                .font(.caption).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .padding(.top, 4)
                }
                .font(.callout)
            }
        }
    }

    // ---------------------------------------------------------------- dettagli tecnici
    var technical: some View {
        let t = rep["tecnico"] as? [String: Any] ?? [:]
        return DisclosureGroup("Dettagli tecnici") {
            VStack(alignment: .leading, spacing: 4) {
                let night = (t["analisi_notturna"] as? String).map { elementTime($0) } ?? L("non ancora fatta per questa giornata")
                Text("Analisi notturna (profili e raggruppamenti): \(night)")
                if let p = t["profili"] as? Int { Text("Identità con profilo ricalcolato quella notte: \(p)") }
                HStack {
                    Text("Da classificare adesso: \(dint(t, "da_classificare"))")
                    if let f = forensic { Button("Apri") { f.tab = 2 }.controlSize(.small) }
                }
                Button("Ricalcola profili e resoconto") {
                    redoing = true; redoError = nil
                    runAppScript("giornata.py", ["--rifai", day ?? ""]) { o in
                        redoing = false
                        if let r = o as? [String: Any], r["giornata"] != nil { rep = r }
                        else { redoError = scriptErrorText("giornata.py") ?? L("errore sconosciuto") }
                    }
                }
                .controlSize(.small).disabled(redoing || day == nil || (rep["in_corso"] as? Bool) == true)
                if let e = redoError { Text("Ricalcolo non riuscito: \(e)").foregroundStyle(.red) }
            }
            .font(.caption).frame(maxWidth: .infinity, alignment: .leading).padding(.top, 4)
        }
    }
}


// ---------------------------------------------------------------- Proposte: Assegna / Visualizza (26/11, l'autore)

struct ECompare: Identifiable {
    let id = UUID()
    let det: EDet
    let prop: EProp
    var leftDets: [EDet]? = nil      // pagine Persone/Veicoli/Animali: tutte le immagini dell'identita' aperta
    var leftTitle: String? = nil
    var note: String? = nil          // testo in testa al confronto (selezione di piu' schede)
}

/// Pulsante della proposta con la percentuale: un menu con «Assegna» e «Visualizza…» (confronto con le immagini
/// dell'identita' proposta). La proposta assegnata resta evidenziata. Vale per le schede singole e per ogni figura
/// delle scene con piu' persone (stessa riga ElementsDetRow).
struct ProposalMenu: View {
    @ObservedObject var model: ElementsClassifyModel
    let det: EDet
    let prop: EProp
    let chosen: Bool
    var label: String {
        if prop.stimata { return (chosen ? "✓ " : "") + (prop.gruppo == "animali" ? L("Sembra un animale") : L("Sembra un oggetto fermo")) }
        return "\(chosen ? "✓ " : "")\(prop.title) \(Int((prop.p * 100).rounded()))%"
    }
    var body: some View {
        let menu = Menu(label) {
            Button("Assegna") { model.accept(det, prop) }
            if !prop.id.hasPrefix("gruppo:") {      // proposta di solo gruppo: nessuna identita' da guardare
                Button("Visualizza…") { model.comparing = ECompare(det: det, prop: prop) }
            }
        }
        .menuStyle(.button).controlSize(.small).fixedSize()
        if chosen { menu.buttonStyle(.borderedProminent).tint(.accentColor) } else { menu.buttonStyle(.bordered) }
    }
}

/// Confronto: a sinistra la figura da classificare, a destra le immagini dell'identita' proposta (prima quelle che
/// servono a riconoscerla). «Assegna» chiude e seleziona la proposta; «Chiudi» non assegna niente.
struct ECompareSheet: View {
    let cmp: ECompare
    var assignTitle = L("Assegna")
    let onAssign: () -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var dets: [EDet] = []
    @State private var gone = 0                  // immagini dell'identita' senza piu' foto ne' miniatura
    @State private var loading = true
    @State private var error: String?
    private let cols = [GridItem(.adaptive(minimum: 150, maximum: 180), spacing: 8)]

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("È davvero \(cmp.prop.title)?").font(.title3.weight(.semibold))
            Text(L("Somiglianza stimata dal sistema: %lld%%.", Int((cmp.prop.p * 100).rounded())) + " "
                 + (cmp.note ?? (cmp.leftDets == nil ? L("Confronta la figura da classificare con le immagini già assegnate.") : L("Confronta le immagini delle due identità: «Associa» le riunisce in una sola."))))
                .font(.caption).foregroundStyle(.secondary)
            HStack(alignment: .top, spacing: 16) {
                if let left = cmp.leftDets {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(L("%@: %lld immagini", cmp.leftTitle ?? L("Questa identità"), left.count)).font(.headline)
                        thumbs(left)
                    }
                } else {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Da classificare").font(.headline)
                        EvidenceThumb(det: cmp.det, maxPixel: 900)
                            .frame(width: 300, height: 420).background(Color.black.opacity(0.85))
                            .clipShape(RoundedRectangle(cornerRadius: 8))
                        Text("\(cmp.det.camera) · \(compareDate(cmp.det.inizio))").font(.caption).foregroundStyle(.secondary)
                    }
                }
                Divider()
                VStack(alignment: .leading, spacing: 6) {
                    Text(loading ? L("%@: carico le immagini…", cmp.prop.title) : L("%@: %lld immagini", cmp.prop.title, dets.count))
                        .font(.headline)
                    if gone > 0 {
                        Text("Altri \(gone) passaggi non hanno più un'immagine (prove tolte prima che si salvassero le miniature).")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    if let error { Text(error).foregroundStyle(.red).font(.callout) }
                    thumbs(dets).overlay { if loading { ProgressView() } }
                }
            }
            HStack {
                Spacer()
                Button("Chiudi") { dismiss() }.keyboardShortcut(.cancelAction)
                Button(assignTitle) { onAssign(); dismiss() }.keyboardShortcut(.defaultAction).buttonStyle(.borderedProminent)
            }
        }
        .padding(16).frame(minWidth: 1000, minHeight: 640)
        .onAppear(perform: load)
    }

    private func thumbs(_ list: [EDet]) -> some View {
        ScrollView {
            LazyVGrid(columns: cols, spacing: 8) {
                ForEach(list) { d in
                    VStack(spacing: 2) {
                        EvidenceThumb(det: d, maxPixel: 400)
                            .frame(width: 150, height: 200).background(Color.black.opacity(0.85))
                            .clipShape(RoundedRectangle(cornerRadius: 6))
                        Text("\(d.camera) · \(compareDate(d.inizio))" + (d.soloMiniatura ? " · " + L("miniatura") : ""))
                            .font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                            .help(d.soloMiniatura ? L("Le prove sono state tolte dopo che il sistema ha imparato l'elemento: resta l'immagine di riferimento.") : "")
                    }
                }
            }
        }
    }

    private func load() {
        runAppScript("elementi.py", ["--dettaglio", cmp.prop.id], timeout: 120) { o in
            absorbElementNumbers(o)
            loading = false
            guard let d = o as? [String: Any] else { error = scriptErrorText("elementi.py") ?? L("Immagini non disponibili."); return }
            let rows = (d["rilevazioni"] as? [[String: Any]] ?? []).map(EDet.init)
            let all = rows.filter { ($0.foto != nil || $0.video != nil) && !$0.senzaImmagine }
            gone = rows.count - all.count
            // l'ordine e' quello dell'archivio: prima quelle usate per riconoscere, dalla piu' sicura alla meno sicura
            dets = all
        }
    }
}

private func compareDate(_ iso: String?) -> String {
    guard let s = iso, s.count >= 16 else { return "" }
    let d = s.dropFirst(5).prefix(11)          // MM-GGTHH:MM
    return "\(d.dropFirst(3).prefix(2))/\(d.prefix(2)) \(d.suffix(5))"
}


/// Titolo del gruppo: per i veicoli le parole dei veicoli, per il resto quelle di sempre.
func groupTitle(_ g: String?, vehicle: Bool) -> String {
    guard vehicle, let g else { return elementGroupTitle(g) }
    return vehicleGroupTitle(g)
}

/// Veicoli (26/11, l'autore): il gruppo dice di chi e' il veicolo; «Animali»/«Oggetti» = non e' un veicolo.
func vehicleGroupTitle(_ g: String) -> String {
    switch g {
    case "familiari": return L("Di casa")
    case "vicini": return L("Di un vicino")
    case "sconosciuti": return L("Sconosciuto", contesto: "veicolo")
    case "animali": return L("È un animale")
    case "oggetti": return L("Non è un veicolo")
    case "disturbi": return L("Disturbo")
    default: return elementGroupTitle(g)
    }
}


func boxIoU(_ a: [Double], _ b: [Double]) -> Double {
    guard a.count == 4, b.count == 4 else { return 0 }
    let ix = max(0, min(a[2], b[2]) - max(a[0], b[0])), iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    let i = ix * iy, u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return u > 0 ? i / u : 0
}


/// Stacco dell'immagine usata come anteprima (1/12, l'autore): prima si sceglie la nuova anteprima fra le altre immagini.
struct PortraitPickSheet: View {
    let title: String
    let dets: [EDet]
    let count: Int
    let cancel: () -> Void
    let pick: (String) -> Void
    @State private var sel: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Attenzione: stai staccando l'anteprima").font(.title3.weight(.semibold))
            Text(count == 1 ? L("L'immagine che stai staccando è quella usata come anteprima di «%@». Scegli l'immagine da usare al suo posto, poi verrà staccata.", title)
                            : L("Fra le immagini che stai staccando c'è quella usata come anteprima di «%@». Scegli l'immagine da usare al suo posto, poi verrà staccata.", title))
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            ScrollView {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 150), spacing: 10)], spacing: 10) {
                    ForEach(dets) { x in
                        VStack(alignment: .leading, spacing: 3) {
                            Group {
                                if x.cropFromVideo { EFigureCrop(det: x, maxPixel: 500) }
                                else { ElementImage(path: x.foto, box: x.boxOnPhoto ? x.box : nil, crop: x.box != nil && x.boxOnPhoto, maxPixel: 500) }
                            }
                            .frame(height: 150).frame(maxWidth: .infinity)
                            .clipShape(RoundedRectangle(cornerRadius: 6))
                            .overlay(RoundedRectangle(cornerRadius: 6).stroke(sel == x.id ? Color.accentColor : .clear, lineWidth: 3))
                            Text("\(elementTime(x.inizio)) · \(x.camera)").font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                        }
                        .contentShape(Rectangle())
                        .onTapGesture { sel = x.id }
                        .onTapGesture(count: 2) { pick(x.id) }
                    }
                }
            }
            .frame(minHeight: 220, maxHeight: 460)
            HStack {
                Spacer()
                Button("Annulla", role: .cancel) { cancel() }.keyboardShortcut(.cancelAction)
                Button("Usa come anteprima e stacca") { if let s = sel { pick(s) } }
                    .buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction).disabled(sel == nil)
            }
        }
        .padding(20)
        .frame(width: 640)
    }
}
