// Finestra "Live view": stream delle telecamere in diretta, in una griglia automatica.
// - a sinistra l'elenco delle telecamere da mostrare (caselle);
// - i riquadri si spostano trascinandoli sopra un altro riquadro;
// - "Salva disposizione" memorizza scelta e ordine in CODE/liveview.json.
// Ogni riquadro e' un ffmpeg che decodifica lo stream RTSP in fotogrammi BGRA su pipe.
// Qualita' bassa (predefinita): sottoflusso 640x360 (stream2 / profile1), leggero.
// Alta qualita': flusso principale decodificato con VideoToolbox e ridotto a 1280x720.
import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct LiveCamera: Identifiable, Hashable {
    let name: String
    let url: String
    var ptz = false      // dati Tuya o blocco "onvif" in config: si puo' muovere (pan/tilt)
    var flags: [String: Bool] = [:]   // attiva, registrazione_continua, canali delle notifiche
    var blocked: [String: String] = [:]  // voce accesa ma senza effetto -> motivo (matrice delle dipendenze)
    /// compensazione delle alte luci (protezione.hlc): intensita' 0..1, nil = spenta
    var hlc: Double? = nil
    /// coordinate di casa (per la notte dell'HLC automatico)
    var home: (lat: Double, lon: Double)? = nil
    /// Canali delle notifiche dalla prontezza degli avvisi (AlertReadiness): chiave del canale -> stato e righe.
    var channels: [String: LiveChannel] = [:]
    /// Una frase sugli avvisi («Pronta: …», «Non avvisa: …», «Obiettivo di dettaglio: …»).
    var alertSummary = ""
    /// Per evento con canali scelti che non partono: «Estraneo nella proprietà: non parte perché …» (una riga per evento).
    var alertProblems: [String] = []
    /// Obiettivo di una telecamera a due obiettivi: «principale» / «dettaglio» (vuoto = telecamera normale o indipendente).
    var lensRoleName = ""
    /// Obiettivo di dettaglio con un principale: nome del principale (il servizio non guarda «attiva» del dettaglio:
    /// il suo flusso segue l'analisi del principale e ne salva lo spezzone in EVENTS/DETTAGLIO).
    var detailOf: String? = nil
    /// Aree della proprieta' (PRIMA inquadratura, come events.inside_areas), in frazioni dell'immagine.
    var areas: [LiveArea] = []
    static func == (a: LiveCamera, b: LiveCamera) -> Bool {
        a.name == b.name && a.url == b.url && a.ptz == b.ptz && a.flags == b.flags && a.blocked == b.blocked && a.hlc == b.hlc
            && a.channels == b.channels && a.alertSummary == b.alertSummary && a.alertProblems == b.alertProblems
            && a.lensRoleName == b.lensRoleName && a.areas == b.areas && a.detailOf == b.detailOf
    }
    func hash(into h: inout Hasher) { h.combine(name); h.combine(url) }
    /// Flusso principale HEVC (Xiongmai; EZVIZ probabile): nei file mp4 serve il tag hvc1 per QuickTime.
    /// Se il flusso non e' HEVC la clip viene rifatta senza tag.
    var mainIsHEVC: Bool { url.hasSuffix("/stream1") || isEzviz }
    /// EZVIZ / Hikvision: rtsp://admin:codice@IP:554/Streaming/Channels/101 (obiettivo 1), 201 (obiettivo 2).
    var isEzviz: Bool { url.range(of: "/Streaming/Channels/", options: .caseInsensitive) != nil }
    var id: String { name }
    var usable: Bool { url.hasPrefix("rtsp://") && !url.contains("INSERISCI") }

    /// Sottoflusso leggero: stream1 -> stream2 (lampadine Xiongmai), profile0 -> profile1 (Tuya ONVIF),
    /// /Streaming/Channels/X01 -> X02 (EZVIZ, per ogni obiettivo).
    var lowURL: String {
        if url.hasSuffix("/stream1") { return String(url.dropLast(1)) + "2" }
        if url.hasSuffix("/profile0") { return String(url.dropLast(1)) + "1" }
        if let r = url.range(of: #"/Streaming/Channels/(\d)01(?=/?$)"#, options: [.regularExpression, .caseInsensitive]) {
            var s = url
            s.replaceSubrange(r, with: String(url[r].dropLast(1)) + "2")
            return s
        }
        // marche del catalogo: flusso principale -> flusso leggero come lo indica il produttore
        if let a = CameraAddress(url: url),
           let m = cameraModels.first(where: { $0.lowPath != nil && $0.lenses[0].path == a.path && $0.port == a.port }) {
            var b = a; b.path = m.lowPath!
            return b.url
        }
        return url
    }
}

/// Stato di un canale di notifica nella Live view: parte davvero (verde), scelto ma non parte (avviso), non scelto.
struct LiveChannel: Hashable {
    enum State: Hashable { case off, warning, on }
    var state: State = .off
    var text = ""
}

/// Area «dentro» / «fuori» disegnata nella scheda della telecamera (solo per mostrarla nel mirino).
struct LiveArea: Hashable {
    let inside: Bool
    let name: String
    let points: [[Double]]      // [x, y] in frazioni dell'immagine
}

/// «a», «a e b», «a, b e c».
private func liveJoin(_ items: [String]) -> String {
    items.count <= 1 ? (items.first ?? "") : L("%@ e %@", items.dropLast().joined(separator: ", "), items.last!)
}

/// Codici della prontezza che riguardano un solo canale (gli altri bloccano l'evento intero).
private let liveChannelIssues: [String: Set<String>] = [
    "telegram": ["telegram_spento", "telegram_nessuno_vede"], "alexa": ["alexa_spenta"],
    "allarme": ["allarme_spento", "allarme_senza_conferma", "allarme_in_prova"], "automazioni": ["automazioni_spente"],
]

/// Canali, frase e problemi per la Live view dalla prontezza degli avvisi (stessa logica di barra e Impostazioni).
private func liveAlerts(_ r: CameraReadiness) -> (channels: [String: LiveChannel], summary: String, problems: [String]) {
    let title = Dictionary(uniqueKeysWithValues: notifyEvents.map { ($0.key, $0.title) })
    var out: [String: LiveChannel] = [:]
    for ch in readinessChannels {
        let going = r.events.filter { $0.channels.contains(ch) }.map { L("«%@»", title[$0.event] ?? $0.event) }
        let stuck = r.events.filter { $0.chosen.contains(ch) && !$0.channels.contains(ch) }.map { L("«%@»", title[$0.event] ?? $0.event) }
        let name = readinessChannelTitle[ch] ?? ch
        var c = LiveChannel()
        if r.isDetail {
            c.text = L("%@: non usato (obiettivo di dettaglio)", name)
        } else if going.isEmpty && stuck.isEmpty {
            c.text = L("%@: nessun evento attivo lo usa", name)
        } else if stuck.isEmpty {
            c.state = .on; c.text = L("%@: avvisa per %@", name, liveJoin(going))
        } else {
            c.state = .warning
            c.text = going.isEmpty ? L("%@: scelto per %@, ma non parte", name, liveJoin(stuck))
                                   : L("%@: avvisa per %@; per %@ non parte", name, liveJoin(going), liveJoin(stuck))
        }
        out[ch] = c
    }
    var problems: [String] = []
    let off = r.events.contains { $0.issues.contains { $0.code == "telecamera_spenta" } }
    if !r.isDetail && !off {
        let all = liveChannelIssues.values.reduce(Set<String>()) { $0.union($1) }
        for e in r.events where e.level != .nonScelto && e.level != .pronto {
            // una riga per evento: prima cio' che blocca l'evento, altrimenti i canali che non partono
            let block = e.issues.filter { !all.contains($0.code) }
            let why = (block.isEmpty ? e.issues : block).map(\.text)
            var seen: [String] = []
            for w in why where !seen.contains(w) { seen.append(w) }
            if !seen.isEmpty { problems.append("\(title[e.event] ?? e.event): " + seen.joined(separator: "; ")) }
        }
    }
    return (out, r.summary, problems)
}

func readConfigRoot() -> JNode? {
    guard let text = try? String(contentsOf: Paths.data("config.json"), encoding: .utf8) else { return nil }
    var p = JParser(text)
    return try? p.parse()
}

func ffmpegPath() -> String {
    if let f = readConfigRoot()?.child("ffmpeg")?.text, !f.isEmpty { return f }
    let own = Paths.ffmpegDir.map { [$0.appendingPathComponent("ffmpeg").path] } ?? []
    for p in own + ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"] where FileManager.default.isExecutableFile(atPath: p) { return p }
    return "/opt/homebrew/bin/ffmpeg"
}

/// ffprobe accanto a ffmpeg: quello dell'app se c'e', altrimenti accanto all'ffmpeg scelto (Homebrew).
func ffprobePath() -> String {
    if let d = Paths.ffmpegDir?.appendingPathComponent("ffprobe").path, FileManager.default.isExecutableFile(atPath: d) { return d }
    return (ffmpegPath() as NSString).deletingLastPathComponent + "/ffprobe"
}

// ---------------------------------------------------------------- un riquadro = un ffmpeg

final class FrameView: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.backgroundColor = NSColor.black.cgColor
        layer?.contentsGravity = .resizeAspect
        layer?.cornerRadius = 8
        layer?.masksToBounds = true
    }
    required init?(coder: NSCoder) { fatalError() }
}

struct FrameViewRep: NSViewRepresentable {
    let tile: StreamTile
    func makeNSView(context: Context) -> FrameView {
        let v = FrameView()
        tile.attach(v)
        return v
    }
    func updateNSView(_ v: FrameView, context: Context) { tile.attach(v) }
}

final class StreamTile: ObservableObject {
    /// aggiornata da LiveModel.refreshFlags quando cambia il config (icone di stato, «sorveglianza ferma»)
    @Published var cam: LiveCamera
    @Published var status = L("connessione…")
    /// Video che non arriva da 3 tentativi di fila: sotto la causa compaiono «Riprovo…» e il pulsante delle Impostazioni.
    @Published var failing = false
    @Published var clipBusy = false
    @Published var clipLeft: Int?        // secondi mancanti alla fine della clip (nil = in avvio)
    @Published var snapBusy = false
    /// Interruttore «HLC» del riquadro (26/11, l'autore): solo per la Live view, nil = come nelle Impostazioni della camera.
    /// Non cambia il config: la registrazione e l'analisi seguono soltanto le Impostazioni.
    @Published var hlcView: Bool?
    /// HLC automatico (26/11, l'autore): con l'HLC abilitato nelle Impostazioni si applica da solo solo con luce scarsa
    /// e bagliori, come nel servizio (sabotaggio.HLCAuto): decisione con isteresi, riquadro rifatto solo al cambio.
    @Published var hlcAutoOn = false
    private var autoSince: Date?
    private var autoChanged = Date.distantPast
    /// Intensita' effettivamente usata nel riquadro (nil = filtro spento).
    var hlcShown: Double? {
        switch hlcView {
        case .some(true): return cam.hlc ?? 0.5
        case .some(false): return nil
        case .none: return hlcAutoOn ? cam.hlc : nil
        }
    }
    /// Con l'HLC abilitato nelle Impostazioni: automatica -> sempre accesa -> spenta -> automatica (si torna sempre
    /// all'automatica); senza: accesa / spenta.
    func toggleHLC() {
        if cam.hlc != nil {
            switch hlcView {
            case .none: hlcView = true
            case .some(true): hlcView = false
            case .some(false): hlcView = nil; hlcAutoOn = false; autoSince = nil
            }
        } else {
            hlcView = hlcShown == nil
        }
        if let q = hq { start(hq: q) }      // il riquadro riparte con il filtro nuovo
    }
    /// Misura della luce sul fotogramma (grezzo: misurata solo con il filtro spento, per non ingannarsi da sola).
    fileprivate func measureLight(_ data: Data, w: Int, h: Int) {
        guard cam.hlc != nil, hlcView == nil else { return }
        var sum = 0, n = 0, bright = 0
        data.withUnsafeBytes { (raw: UnsafeRawBufferPointer) in
            let b = raw.bindMemory(to: UInt8.self)
            var y = h / 10
            while y < h {
                var x = 0
                while x < w {
                    let i = (y * w + x) * 4          // BGRA
                    let l = (Int(b[i + 2]) * 299 + Int(b[i + 1]) * 587 + Int(b[i]) * 114) / 1000
                    sum += l; n += 1; if l >= 235 { bright += 1 }
                    x += 8
                }
                y += 8
            }
        }
        guard n > 0 else { return }
        let want = (isNightAtHome(cam.home) || Double(sum) / Double(n) / 255 < 0.30) && Double(bright) / Double(n) >= 0.001
        DispatchQueue.main.async {
            if want == self.hlcAutoOn { self.autoSince = nil; return }
            let now = Date()
            if self.autoSince == nil { self.autoSince = now; return }
            guard now.timeIntervalSince(self.autoSince!) >= (want ? 3 : 15),
                  now.timeIntervalSince(self.autoChanged) >= 20 else { return }   // mai piu' di un riavvio ogni 20 s
            self.hlcAutoOn = want; self.autoSince = nil; self.autoChanged = now
            if let q = self.hq { self.start(hq: q) }
        }
    }
    private weak var view: FrameView?
    private var lastImage: CGImage?
    private(set) var hq: Bool?           // qualita' con cui sta trasmettendo (nil = fermo)
    private var proc: Process?
    private var generation = 0
    private let lock = NSLock()

    init(cam: LiveCamera) { self.cam = cam }

    func attach(_ v: FrameView) {
        view = v
        if let img = lastImage { v.layer?.contents = img }
    }

    func start(hq: Bool) {
        stop()
        guard cam.usable else { status = L("indirizzo da completare in Impostazioni"); return }
        lock.lock(); generation += 1; let gen = generation; lock.unlock()
        self.hq = hq
        status = lastImage == nil ? L("connessione…") : ""  // cambio qualita': resta l'ultima immagine
        failing = false
        let (w, h) = hq ? (1280, 720) : (640, 360)
        let url = hq ? cam.url : cam.lowURL
        let ffmpeg = ffmpegPath()
        Thread.detachNewThread { [weak self] in
            var fails = 0           // tentativi falliti di fila (azzerati al primo fotogramma)
            while let self = self, self.isCurrent(gen) {
                let p = Process()
                p.executableURL = URL(fileURLWithPath: ffmpeg)
                var args = ["-hide_banner", "-loglevel", "error", "-rtsp_transport", "tcp", "-timeout", "10000000",
                            "-fflags", "nobuffer", "-flags", "low_delay"]
                if hq { args += ["-hwaccel", "videotoolbox"] }
                args += ["-i", url, "-an", "-vf", "fps=15,scale=\(w):\(h)" + hlcFilter(self.hlcShown), "-pix_fmt", "bgra", "-f", "rawvideo", "pipe:1"]
                p.arguments = args
                let out = Pipe()
                p.standardOutput = out
                // errori di ffmpeg letti di continuo (la pipe non si riempie mai): si tiene solo l'ultima riga,
                // usata per spiegare in parole semplici perche' il video non arriva (mai mostrata: contiene l'indirizzo)
                let errPipe = Pipe()
                let errLock = NSLock()
                var lastErr = ""
                errPipe.fileHandleForReading.readabilityHandler = { fh in
                    let data = fh.availableData
                    guard !data.isEmpty else { fh.readabilityHandler = nil; return }
                    if let l = String(decoding: data, as: UTF8.self).split(whereSeparator: \.isNewline).last {
                        errLock.lock(); lastErr = String(l); errLock.unlock()
                    }
                }
                p.standardError = errPipe
                p.standardInput = FileHandle.nullDevice
                do { try p.run() } catch {
                    errPipe.fileHandleForReading.readabilityHandler = nil
                    DispatchQueue.main.async { self.status = L("Manca il programma che legge il video (ffmpeg): esegui di nuovo l'installazione.") }
                    return
                }
                self.lock.lock(); self.proc = p; self.lock.unlock()
                let fh = out.fileHandleForReading
                let size = w * h * 4
                var frames = 0
                while self.isCurrent(gen) {
                    let data = fh.readData(ofLength: size)
                    if data.count < size { break }
                    frames += 1
                    if frames % 30 == 1 && self.hlcShown == nil { self.measureLight(data, w: w, h: h) }   // ~ogni 2 s
                    guard let provider = CGDataProvider(data: data as CFData),
                          let img = CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: w * 4,
                                            space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                            bitmapInfo: CGBitmapInfo(rawValue: CGBitmapInfo.byteOrder32Little.rawValue |
                                                                     CGImageAlphaInfo.premultipliedFirst.rawValue),
                                            provider: provider, decode: nil, shouldInterpolate: true, intent: .defaultIntent)
                    else { continue }
                    DispatchQueue.main.async {
                        guard self.isCurrent(gen) else { return }
                        self.lastImage = img
                        CATransaction.begin(); CATransaction.setDisableActions(true)
                        self.view?.layer?.contents = img
                        CATransaction.commit()
                        if frames == 1 || !self.status.isEmpty { self.status = "" }
                        if self.failing { self.failing = false }
                    }
                }
                if p.isRunning { p.terminate() }
                // flusso fermato mentre ffmpeg scriveva: senza chi legge restava bloccato sulla pipe piena (e il
                // SIGTERM non bastava); chiusa la lettura, la scrittura fallisce ed esce
                try? fh.close()
                p.waitUntilExit()
                Thread.sleep(forTimeInterval: 0.1)          // ultime righe dello stderr ancora in arrivo
                errPipe.fileHandleForReading.readabilityHandler = nil
                guard self.isCurrent(gen) else { return }
                fails = frames > 0 ? 1 : fails + 1
                errLock.lock(); let why = lastErr; errLock.unlock()
                let msg = fails >= 3 ? streamFailureText(why) : L("nessun segnale, riprovo…")
                DispatchQueue.main.async {
                    if self.isCurrent(gen) { self.status = msg; self.failing = fails >= 3 }
                }
                Thread.sleep(forTimeInterval: 3)
            }
        }
    }

    private func isCurrent(_ gen: Int) -> Bool {
        lock.lock(); defer { lock.unlock() }
        return gen == generation
    }

    func stop() {
        lock.lock()
        generation += 1
        let p = proc
        proc = nil
        lock.unlock()
        hq = nil
        if let p = p, p.isRunning { p.terminate() }
    }
}

/// Causa in parole semplici dall'ultima riga d'errore di ffmpeg (la riga stessa non si mostra: contiene l'indirizzo).
func streamFailureText(_ line: String) -> String {
    let l = line.lowercased()
    if l.contains("401") || l.contains("unauthorized") { return L("Nome utente o password non accettati dalla telecamera") }
    if ["no route to host", "connection refused", "timed out", "host is down", "network is unreachable"].contains(where: l.contains) {
        return L("La telecamera non risponde: è accesa e in rete? L'indirizzo è giusto?")
    }
    if l.contains("404") || l.contains("not found") { return L("Indirizzo del video non trovato sulla telecamera") }
    return L("La telecamera non manda il video")
}

// ---------------------------------------------------------------- PTZ (processo ptz.py, Tuya in rete locale)

final class PtzClient {
    private var proc: Process?
    private var input: FileHandle?
    private var output: FileHandle?
    /// Errore da mostrare; nil = comando di movimento non avviabile (manca l'installazione).
    var onError: ((String?) -> Void)?

    private func ensure() -> FileHandle? {
        if let p = proc, p.isRunning, let i = input { return i }
        let py = Paths.python.path
        let p = Process()
        p.executableURL = URL(fileURLWithPath: py)
        p.arguments = ["-I", Paths.script("ptz.py").path]
        let inPipe = Pipe(), outPipe = Pipe()
        p.standardInput = inPipe
        p.standardOutput = outPipe
        p.standardError = FileHandle.nullDevice
        outPipe.fileHandleForReading.readabilityHandler = { [weak self] fh in
            let data = fh.availableData
            // fine del flusso (ptz.py terminato): il gestore va tolto, se no viene richiamato senza sosta
            guard !data.isEmpty else { fh.readabilityHandler = nil; return }
            for line in String(decoding: data, as: UTF8.self).split(separator: "\n") {
                if let obj = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any],
                   obj["ok"] as? Bool == false, let e = obj["errore"] as? String {
                    DispatchQueue.main.async { self?.onError?(e) }
                }
            }
        }
        do { try p.run() } catch {
            NSLog("ptz.py non avviato: %@", error.localizedDescription)
            onError?(nil); return nil
        }
        proc = p
        input = inPipe.fileHandleForWriting
        output?.readabilityHandler = nil
        output = outPipe.fileHandleForReading
        return input
    }

    func send(_ obj: [String: String]) {
        guard let i = ensure(), let data = try? JSONSerialization.data(withJSONObject: obj) else { return }
        i.write(data + Data("\n".utf8))
    }

    func move(_ cam: String, _ dir: Int) { send(["cam": cam, "cmd": "move", "dir": String(dir)]) }
    func stop(_ cam: String) { send(["cam": cam, "cmd": "stop"]) }

    /// Chiudere stdin fa fermare a ptz.py eventuali movimenti in corso e lo fa terminare.
    func close() {
        try? input?.close()
        input = nil
        output?.readabilityHandler = nil
        output = nil
        proc = nil
    }
}

// ---------------------------------------------------------------- stato della finestra

final class LiveModel: ObservableObject {
    @Published var cameras: [LiveCamera] = []      // tutte, nell'ordine di visualizzazione
    @Published var selected: Set<String> = []
    @Published var hq = false { didSet { if hq != oldValue { restartAll(); if loaded { saveLayout(quiet: true) } } } }
    var loaded = false
    @Published var dragging: String?
    @Published var focused: String?                // camera a pieno riquadro (nil = griglia)
    @Published var savedMessage: String?
    // rilevamenti del modello sopra il video (solo a pieno riquadro, Detections.swift)
    @Published var detCam: String?
    @Published var detStatus: DetStatus?
    var detOwnPreview = false      // analisi avviata solo per l'anteprima: da fermare alla chiusura
    var detTimer: Timer?
    var detFailures = 0
    var detInFlight = false
    var tiles: [String: StreamTile] = [:]
    let ptz = PtzClient()
    @Published var ptzError: String?
    let layoutPath = Paths.data("liveview.json")

    init() {
        load()
        ptz.onError = { [weak self] e in
            // dettaglio tecnico solo nel registro, all'utente una frase che dice cosa controllare
            if let e = e { NSLog("PTZ: %@", e) }
            self?.ptzError = e == nil ? L("Comando di movimento non disponibile: esegui di nuovo l'installazione.")
                                      : L("La telecamera non si è mossa: controlla che sia accesa e collegata a Tuya nelle Impostazioni.")
            DispatchQueue.main.asyncAfter(deadline: .now() + 4) { self?.ptzError = nil }
        }
    }

    var visible: [LiveCamera] { cameras.filter { selected.contains($0.name) } }

    /// Telecamere del config (nell'ordine del file) e nomi di quelle attive nel servizio; `ok` falso = config illeggibile.
    static func readCameras() -> (cams: [LiveCamera], active: Set<String>, ok: Bool) {
        var cams: [LiveCamera] = []
        var active: Set<String> = []
        let root = readConfigRoot()
        let deps = root.map(evaluateDependencies)
        if let list = root.flatMap({ $0.child("telecamere") ?? $0.child("cameras") }) {
            for c in list.children {
                let name = c.child("nome")?.text ?? c.child("name")?.text ?? ""
                let url = c.child("url")?.text ?? ""
                guard !name.isEmpty, !cams.contains(where: { $0.name == name }) else { continue }
                var flags: [String: Bool] = [:]
                var blocked: [String: String] = [:]
                for f in statusFlags {
                    // canali di notifica (26/11): dalla prontezza degli avvisi (liveAlerts), non dalla matrice
                    if notifyChannels.contains(where: { $0.key == f.key }) { continue }
                    flags[f.key] = c.child(f.key)?.flag ?? false
                    if let rules = deps?.blocked[FieldRef(path: "telecamera." + f.key, cam: c.id)] {
                        blocked[f.key] = rules.map(\.short).joined(separator: L(" e "))
                    }
                }
                var hlc: Double?
                if let h = c.child("protezione")?.child("hlc"), h.child("attivo")?.flag == true {
                    hlc = min(max(Double(h.child("intensita")?.text ?? "") ?? 0.5, 0), 1)
                }
                var lc = LiveCamera(name: name, url: url, ptz: c.child("tuya")?.child("local_key") != nil || c.child("onvif")?.kind == .object,
                                    flags: flags, blocked: blocked, hlc: hlc)
                if let root {
                    let r = alertReadiness(root: root, cam: c)
                    if r.isDetail { lc.detailOf = r.principal }
                    let a = liveAlerts(r)
                    lc.channels = a.channels; lc.alertSummary = a.summary; lc.alertProblems = a.problems
                    for (k, v) in a.channels { flags[k] = v.state != .off }
                    lc.flags = flags
                }
                if cameraLens(c) != nil { lc.lensRoleName = lensRole(c) }
                // aree: solo la prima inquadratura, zone con almeno 3 punti (= events.inside_areas)
                if let v = c.child("aree")?.children.first {
                    for (k, z) in (v.child("zone")?.children ?? []).enumerated() {
                        let t = z.child("tipo")?.text ?? ""
                        let pts = (z.child("punti")?.children ?? []).compactMap { p -> [Double]? in
                            let xy = p.children.compactMap { Double($0.text) }
                            return xy.count == 2 ? xy : nil
                        }
                        guard t == "dentro" || t == "fuori", pts.count >= 3 else { continue }
                        lc.areas.append(LiveArea(inside: t == "dentro", name: z.child("nome")?.text ?? (t == "dentro" ? L("dentro %lld", k + 1) : L("fuori %lld", k + 1)), points: pts))
                    }
                }
                if let la = Double(root?.child("latitudine")?.text ?? ""), let lo = Double(root?.child("longitudine")?.text ?? ""),
                   la != 0 || lo != 0 { lc.home = (la, lo) }
                cams.append(lc)
                if c.child("attiva")?.flag ?? c.child("enabled")?.flag ?? true { active.insert(name) }
            }
        }
        return (cams, active, root != nil)
    }

    func load() {
        let read = LiveModel.readCameras()
        var cams = read.cams
        let active = read.active
        // disposizione salvata: ordine e scelta; le telecamere nuove in coda
        if let data = try? Data(contentsOf: layoutPath),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            let order = obj["telecamere"] as? [String] ?? []
            let byName = Dictionary(uniqueKeysWithValues: cams.map { ($0.name, $0) })
            let first = order.compactMap { byName[$0] }
            cams = first + cams.filter { !order.contains($0.name) }
            selected = Set(order.filter { byName[$0] != nil })
            hq = obj["alta_qualita"] as? Bool ?? false
        } else {
            // prima apertura: solo le telecamere attive nel servizio (le altre si accendono dall'elenco)
            selected = Set(cams.filter { $0.usable && active.contains($0.name) }.map(\.name))
        }
        cameras = cams
        loaded = true
    }

    /// Config cambiato mentre la finestra e' aperta (bot, barra, Impostazioni): stato, «solo visione» e PTZ aggiornati;
    /// un riquadro riparte solo se e' cambiato il suo indirizzo. Telecamere nuove in coda (non scelte), tolte via.
    /// Restituisce falso se il config non si e' potuto leggere (per esempio a meta' di una scrittura): niente cambi.
    @discardableResult func refreshFlags() -> Bool {
        let read = LiveModel.readCameras()
        guard read.ok else { return false }
        let fresh = read.cams
        let byName = Dictionary(uniqueKeysWithValues: fresh.map { ($0.name, $0) })
        var list = cameras.compactMap { byName[$0.name] }
        list += fresh.filter { c in !cameras.contains { $0.name == c.name } }
        for old in cameras where byName[old.name] == nil {
            tiles.removeValue(forKey: old.name)?.stop()
            if detCam == old.name { stopDetections() }
            if focused == old.name { focused = nil }
        }
        for c in list {
            guard let t = tiles[c.name], t.cam != c else { continue }
            let moved = t.cam.url != c.url || t.cam.hlc != c.hlc   // anche la compensazione delle alte luci rifa' il filtro
            t.cam = c
            if moved && !paused { t.start(hq: quality(c.name)) } else if moved { t.stop() }
        }
        if list != cameras { cameras = list }
        if !paused { updateQuality() }
        return true
    }

    // ------------------------------------------------ finestra ridotta o coperta: flussi fermi (l'ultima immagine resta)
    private(set) var paused = false

    func pauseStreams() {
        guard !paused else { return }
        paused = true
        stopDetections()
        for t in tiles.values { t.stop() }
    }

    func resumeStreams() {
        guard paused else { return }
        paused = false
        updateQuality()          // i riquadri fermi (qualita' nil) ripartono con la qualita' giusta
    }

    /// Disposizione (scelta, ordine, qualita') salvata da sola a ogni cambio.
    func saveLayout(quiet: Bool = false) {
        let obj: [String: Any] = ["telecamere": visible.map(\.name), "alta_qualita": hq]
        do {
            let data = try JSONSerialization.data(withJSONObject: obj, options: [.prettyPrinted])
            try data.write(to: layoutPath)
            if quiet { return }
            savedMessage = L("Disposizione salvata")
        } catch {
            savedMessage = L("Disposizione non salvata: %@", error.localizedDescription)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) { [weak self] in self?.savedMessage = nil }
    }

    func tile(_ c: LiveCamera) -> StreamTile {
        if let t = tiles[c.name] { return t }
        let t = StreamTile(cam: c)
        if closed { return t }      // Live view chiusa: una vista non ancora smontata non riapre i flussi
        tiles[c.name] = t
        if !paused { t.start(hq: quality(c.name)) }
        return t
    }

    func toggle(_ c: LiveCamera, _ on: Bool) {
        if on { selected.insert(c.name) } else {
            selected.remove(c.name)
            tiles.removeValue(forKey: c.name)?.stop()
            if detCam == c.name { stopDetections() }
            if focused == c.name { focused = nil; updateQuality() }
        }
        saveLayout(quiet: true)
    }

    /// Sposta il riquadro trascinato nella posizione di quello su cui e' stato rilasciato.
    func move(_ name: String, onto target: String) {
        guard name != target, let from = cameras.firstIndex(where: { $0.name == name }),
              let to = cameras.firstIndex(where: { $0.name == target }) else { return }
        withAnimation(.easeInOut(duration: 0.2)) {
            let c = cameras.remove(at: from)
            cameras.insert(c, at: to)
        }
    }

    /// A pieno riquadro si passa da solo al flusso principale.
    func quality(_ name: String) -> Bool { hq || focused == name }

    func toggleFocus(_ name: String) {
        if focused == name, detCam == name { stopDetections() }   // si esce dal pieno riquadro: rilevamenti spenti
        withAnimation(.easeInOut(duration: 0.2)) { focused = focused == name ? nil : name }
        updateQuality()
    }

    /// Riavvia solo i riquadri la cui qualita' deve cambiare.
    func updateQuality() {
        guard !paused else { return }
        for (name, t) in tiles where t.hq != quality(name) { t.start(hq: quality(name)) }
    }

    // ------------------------------------------------ clip e screenshot dal flusso principale
    @Published var toast: (text: String, file: URL?)?

    func showToast(_ text: String, _ file: URL? = nil) {
        toast = (text, file)
        // con un file c'e' da scegliere dove aprirlo: l'avviso resta un po' di piu'
        DispatchQueue.main.asyncAfter(deadline: .now() + (file == nil ? 5 : 8)) { [weak self] in
            if self?.toast?.text == text { self?.toast = nil }
        }
    }

    /// Salva in <cartella registrazioni>/<camera>/<CLIP|SCREENSHOT>/<camera>_AAAA-MM-GG_HH-MM-SS.<ext>.
    /// Si scrive su un file nascosto ".nome.part" e lo si rinomina solo a lavoro finito.
    func capture(_ c: LiveCamera, clip: Bool) {
        guard c.usable, let tile = tiles[c.name] else { return }
        if clip { if tile.clipBusy { return }; tile.clipBusy = true } else { if tile.snapBusy { return }; tile.snapBusy = true }
        let dir = recordingsRoot().appendingPathComponent(c.name).appendingPathComponent(clip ? "CLIP" : "SCREENSHOT")
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd_HH-mm-ss"; f.locale = Locale(identifier: "en_US_POSIX")
        let name = "\(c.name)_\(f.string(from: Date())).\(clip ? "mp4" : "jpg")"
        let final = dir.appendingPathComponent(name)
        let part = dir.appendingPathComponent(".\(name).part")
        var args = ["-hide_banner", "-loglevel", "error", "-y", "-rtsp_transport", "tcp", "-timeout", "10000000", "-i", c.url]
        if clip {
            args += ["-map", "0:v:0", "-map", "0:a:0?", "-t", "10", "-c:v", "copy", "-c:a", "aac", "-b:a", "64k"]
            if c.mainIsHEVC { args += ["-tag:v", "hvc1"] }  // tolto e riprovato se il flusso non e' HEVC
            args += ["-movflags", "+faststart", "-f", "mp4", part.path, "-progress", "pipe:1", "-nostats"]
        } else {
            args += ["-map", "0:v:0", "-frames:v", "1", "-q:v", "2", "-f", "image2", "-update", "1", part.path]
        }
        let ffmpeg = ffmpegPath()
        DispatchQueue.global().async { [weak self] in
            var ok = false
            var err = ""
            var diskError = false       // errore nello scrivere il file (non della telecamera)
            do {
                try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
                var runArgs = args
                attempt: while true {
                let started = Date()
                let p = Process()
                p.executableURL = URL(fileURLWithPath: ffmpeg)
                p.arguments = runArgs
                let errPipe = Pipe(), outPipe = Pipe()
                p.standardError = errPipe
                p.standardOutput = clip ? outPipe : FileHandle.nullDevice
                if clip {
                    DispatchQueue.main.async { tile.clipLeft = nil }
                    // avanzamento reale di ffmpeg (out_time_us) -> conto alla rovescia sul riquadro
                    outPipe.fileHandleForReading.readabilityHandler = { fh in
                        let text = String(decoding: fh.availableData, as: UTF8.self)
                        for line in text.split(separator: "\n") where line.hasPrefix("out_time_us=") {
                            if let us = Double(line.dropFirst("out_time_us=".count)), us >= 0 {
                                let left = max(0, Int(ceil(10 - us / 1_000_000)))
                                DispatchQueue.main.async { if tile.clipBusy { tile.clipLeft = left } }
                            }
                        }
                    }
                }
                p.standardInput = FileHandle.nullDevice
                try p.run()
                let deadline = Date().addingTimeInterval(clip ? 40 : 20)
                while p.isRunning && Date() < deadline { Thread.sleep(forTimeInterval: 0.2) }
                if p.isRunning { p.terminate(); err = "tempo scaduto" }
                p.waitUntilExit()
                outPipe.fileHandleForReading.readabilityHandler = nil
                if err.isEmpty { err = String(decoding: errPipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self) }
                let size = (try? FileManager.default.attributesOfItem(atPath: part.path)[.size] as? Int) ?? 0
                if p.terminationStatus == 0 && size > 0 {
                    try FileManager.default.moveItem(at: part, to: final)
                    ok = true
                } else if let i = runArgs.firstIndex(of: "-tag:v"), Date().timeIntervalSince(started) < 8 {
                    // tag hvc1 rifiutato subito: il flusso non e' HEVC (es. EZVIZ in H.264), si rifa' senza
                    runArgs.removeSubrange(i...i + 1)
                    try? FileManager.default.removeItem(at: part)
                    err = ""
                    continue attempt
                }
                break attempt
                }
            } catch { err = error.localizedDescription; diskError = true }
            if !ok { try? FileManager.default.removeItem(at: part) }
            DispatchQueue.main.async {
                if clip { tile.clipBusy = false; tile.clipLeft = nil } else { tile.snapBusy = false }
                if ok {
                    self?.showToast(clip ? L("Clip salvata (10 s)") : L("Screenshot salvato"), final)
                } else {
                    // riga grezza di ffmpeg solo nel registro (puo' contenere l'indirizzo: si toglie la parte rtsp://)
                    let line = err.split(separator: "\n").last.map(String.init) ?? ""
                    NSLog("%@ non salvato: %@", clip ? "Clip" : "Screenshot",
                          line.replacingOccurrences(of: #"rtsp://\S+"#, with: "rtsp://…", options: .regularExpression))
                    let what = clip ? L("Clip non salvata") : L("Screenshot non salvato")
                    self?.showToast(diskError ? L("%@: non riesco a scrivere nella cartella delle registrazioni.", what)
                                    : clip ? L("%@: la telecamera non ha risposto in tempo. Riprova.", what)
                                    : L("%@: la telecamera non risponde. Riprova.", what))
                }
            }
        }
    }

    func restartAll() { updateQuality() }
    /// Live view chiusa (uscita dalla pagina o finestra chiusa): da qui in poi nessun flusso riparte.
    private(set) var closed = false
    func stopAll() { closed = true; stopDetections(); for t in tiles.values { t.stop() }; tiles.removeAll(); ptz.close() }
}

// ---------------------------------------------------------------- viste

/// Colonne e righe che rendono i riquadri 16:9 piu' grandi possibile nello spazio disponibile.
func gridShape(_ n: Int, _ size: CGSize, spacing: CGFloat) -> (cols: Int, tile: CGSize) {
    guard n > 0 else { return (1, .zero) }
    var best = (cols: 1, tile: CGSize.zero)
    for cols in 1...n {
        let rows = Int(ceil(Double(n) / Double(cols)))
        let w = (size.width - spacing * CGFloat(cols - 1)) / CGFloat(cols)
        let h = (size.height - spacing * CGFloat(rows - 1)) / CGFloat(rows)
        let tw = min(w, h * 16 / 9)
        if tw > best.tile.width { best = (cols, CGSize(width: tw, height: tw * 9 / 16)) }
    }
    return best
}

struct LiveView: View {
    @ObservedObject var model: LiveModel

    func cameraToggle(_ c: LiveCamera) -> some View {
        Toggle(isOn: Binding(get: { model.selected.contains(c.name) }, set: { model.toggle(c, $0) })) {
            HStack(spacing: 6) {
                Circle().fill(c.detailOf != nil ? Color.secondary : (c.flags["attiva"] ?? false) ? Color.green : Color.secondary.opacity(0.5))
                    .frame(width: 7, height: 7)
                    .help(c.detailOf.map { L("Obiettivo di dettaglio di %@: segue la sua sorveglianza", $0) }
                          ?? ((c.flags["attiva"] ?? false) ? L("Accesa: in sorveglianza") : L("Spenta: solo visione")))
                Text(c.name)
                // telecamera a due obiettivi: si vede quale fa l'analisi (stessi ruoli della scheda nelle Impostazioni)
                if !c.lensRoleName.isEmpty {
                    Text(c.lensRoleName == "principale" ? L("principale") : L("di dettaglio"))
                        .font(.caption2).foregroundStyle(.secondary)
                        .help(c.lensRoleName == "principale" ? L("Obiettivo principale: fa l'analisi per tutta la telecamera")
                                                             : L("Obiettivo di dettaglio: registra uno spezzone a ogni evento dell'obiettivo principale, non analizza da solo"))
                }
            }
        }
        .toggleStyle(.checkbox)
    }

    var body: some View {
        NavigationSplitView {
            List {
                Section("Telecamere") {
                    ForEach(model.cameras.filter(\.usable)) { c in cameraToggle(c) }
                }
                let todo = model.cameras.filter { !$0.usable }
                if !todo.isEmpty {
                    Section("Da configurare") {
                        ForEach(todo) { c in
                            Button {
                                NotificationCenter.default.post(name: .openCameraSettings, object: c.name)
                            } label: {
                                VStack(alignment: .leading, spacing: 1) {
                                    Text(c.name).foregroundStyle(.secondary)
                                    Text("indirizzo da completare · clic per completarlo").font(.caption2).foregroundStyle(.orange)
                                }
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .help("Apri la scheda di questa telecamera nelle Impostazioni")
                        }
                    }
                }
            }
            .navigationSplitViewColumnWidth(min: 190, ideal: 220)
        } detail: {
            grid
                .navigationTitle("Live view")
                .toolbar {
                    ToolbarItem(placement: .primaryAction) {
                        // pulsante a due stati della barra (l'interruttore nel vetro della barra veniva tagliato a destra)
                        Toggle(isOn: $model.hq) {
                            Label("Alta qualità", systemImage: model.hq ? "sparkles.tv.fill" : "sparkles.tv")
                                .labelStyle(.titleAndIcon)
                        }
                        .toggleStyle(.button)
                        .help("Alta qualità per tutte: immagine più nitida, Mac più impegnato. Senza, l'immagine è leggera e diventa nitida quando ingrandisci una telecamera. La scelta e la disposizione si salvano da sole.")
                    }
                }
        }
        .overlay(alignment: .top) {
            if let e = model.ptzError {
                Text(e).padding(.horizontal, 14).padding(.vertical, 8)
                    .background(.regularMaterial, in: Capsule()).padding(.top, 60)
            }
        }
        .overlay(alignment: .bottom) {
            if let t = model.toast {
                HStack(spacing: 12) {
                    Text(t.text)
                    if let f = t.file {
                        // clip e screenshot si rivedono nella finestra Eventi e registrazioni; il Finder resta seconda via
                        Button("Apri in Eventi e registrazioni") {
                            let shots = f.deletingLastPathComponent().lastPathComponent == "SCREENSHOT"
                            (NSApp.delegate as? App)?.browser.show(section: shots ? .screenshots : .clips)
                            model.toast = nil
                        }
                        .buttonStyle(.plain).foregroundStyle(Color.accentColor)
                        Button("Mostra nel Finder") { NSWorkspace.shared.activateFileViewerSelecting([f]) }
                            .buttonStyle(.plain).foregroundStyle(Color.accentColor)
                    }
                }
                .padding(.horizontal, 14).padding(.vertical, 8)
                .background(.regularMaterial, in: Capsule())
                .padding(.bottom, 16)
            } else if let m = model.savedMessage {
                Text(m).padding(.horizontal, 14).padding(.vertical, 8)
                    .background(.regularMaterial, in: Capsule()).padding(.bottom, 16)
                    .transition(.opacity)
            }
        }
        .animation(.easeInOut(duration: 0.2), value: model.savedMessage)
    }

    var grid: some View {
        GeometryReader { geo in
            let cams = model.visible.filter { model.focused == nil || $0.name == model.focused }
            let spacing: CGFloat = 8
            let area = CGSize(width: geo.size.width - 16, height: geo.size.height - 16)
            let shape = gridShape(cams.count, area, spacing: spacing)
            let rows = stride(from: 0, to: cams.count, by: shape.cols).map { Array(cams[$0..<min($0 + shape.cols, cams.count)]) }
            if cams.isEmpty {
                VStack(spacing: 8) {
                    Image(systemName: "video.slash").font(.largeTitle).foregroundStyle(.secondary)
                    Text("Seleziona una o più telecamere a sinistra").foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                VStack(spacing: spacing) {
                    ForEach(rows, id: \.self) { row in
                        HStack(spacing: spacing) {
                            ForEach(row) { c in
                                TileView(tile: model.tile(c), focused: model.focused == c.name,
                                         toggleFocus: { model.toggleFocus(c.name) },
                                         saveClip: { model.capture(c, clip: true) },
                                         saveShot: { model.capture(c, clip: false) },
                                         detections: model.focused == c.name
                                            ? (model.detCam == c.name, { model.toggleDetections(c) }) : nil)
                                    .overlay {
                                        if model.focused == c.name && model.detCam == c.name {
                                            DetectionOverlay(status: model.detStatus, areas: c.areas)
                                        }
                                    }
                                    .overlay(alignment: .bottomTrailing) {
                                        if model.focused == c.name && c.ptz {
                                            PtzPad(move: { model.ptz.move(c.name, $0) }, stop: { model.ptz.stop(c.name) })
                                                .padding(14)
                                        }
                                    }
                                    .frame(width: shape.tile.width, height: shape.tile.height)
                                    .modifier(Reorderable(enabled: model.focused == nil, name: c.name, model: model))
                            }
                        }
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .padding(8)
        .background(Color.black.opacity(0.85))
        .background {
            // Esc a pieno riquadro torna alla griglia (scorciatoia della finestra: non dipende da dove sta il fuoco)
            if let f = model.focused {
                Button("Torna alla griglia") { model.toggleFocus(f) }
                    .keyboardShortcut(.cancelAction)
                    .opacity(0).frame(width: 0, height: 0).accessibilityHidden(true)
            }
        }
    }
}

/// Croce direzionale: la camera si muove finche' il tasto resta premuto e si ferma al rilascio.
/// A fine corsa la camera ignora il comando in quella direzione.
struct PtzPad: View {
    let move: (Int) -> Void
    let stop: () -> Void
    // direzioni Tuya: 0 su, 1 su-destra, 2 destra, 3 giu'-destra, 4 giu', 5 giu'-sinistra, 6 sinistra, 7 su-sinistra
    let grid: [[(Int, String)?]] = [
        [(7, "arrow.up.left"), (0, "arrow.up"), (1, "arrow.up.right")],
        [(6, "arrow.left"), nil, (2, "arrow.right")],
        [(5, "arrow.down.left"), (4, "arrow.down"), (3, "arrow.down.right")],
    ]
    var body: some View {
        VStack(spacing: 4) {
            ForEach(0..<3, id: \.self) { r in
                HStack(spacing: 4) {
                    ForEach(0..<3, id: \.self) { c in
                        if let (dir, icon) = grid[r][c] {
                            PtzKey(icon: icon, down: { move(dir) }, up: stop)
                        } else {
                            Button(action: stop) {
                                Image(systemName: "stop.fill").font(.system(size: 12, weight: .bold))
                                    .frame(width: 38, height: 38)
                            }
                            .buttonStyle(.plain).foregroundStyle(.white.opacity(0.8)).help("Ferma")
                        }
                    }
                }
            }
        }
        .padding(6)
        .background(.black.opacity(0.5), in: RoundedRectangle(cornerRadius: 12))
        .help("Tieni premuta una freccia per muovere la telecamera")
    }
}

struct PtzKey: View {
    let icon: String
    let down: () -> Void
    let up: () -> Void
    @State private var pressed = false
    var body: some View {
        Image(systemName: icon)
            .font(.system(size: 15, weight: .semibold)).foregroundStyle(.white)
            .frame(width: 38, height: 38)
            .background(pressed ? Color.accentColor : Color.white.opacity(0.12), in: RoundedRectangle(cornerRadius: 8))
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 0)
                .onChanged { _ in if !pressed { pressed = true; down() } }
                .onEnded { _ in pressed = false; up() })
    }
}

/// Trascinamento per riordinare: solo nella griglia (a pieno riquadro i tasti PTZ usano il mouse).
struct Reorderable: ViewModifier {
    let enabled: Bool
    let name: String
    let model: LiveModel
    func body(content: Content) -> some View {
        if enabled {
            content
                .onDrag {
                    model.dragging = name
                    return NSItemProvider(object: name as NSString)
                }
                .onDrop(of: [UTType.text], delegate: TileDrop(target: name, model: model))
        } else {
            content
        }
    }
}

struct TileDrop: DropDelegate {
    let target: String
    let model: LiveModel
    func dropEntered(info: DropInfo) {
        if let d = model.dragging { model.move(d, onto: target) }
    }
    func dropUpdated(info: DropInfo) -> DropProposal? { DropProposal(operation: .move) }
    func performDrop(info: DropInfo) -> Bool { model.dragging = nil; model.saveLayout(quiet: true); return true }
}

struct TileView: View {
    @ObservedObject var tile: StreamTile
    let focused: Bool
    let toggleFocus: () -> Void
    let saveClip: () -> Void
    let saveShot: () -> Void
    /// Solo a pieno riquadro: (accesi, accendi/spegni) dei rilevamenti del modello.
    var detections: (on: Bool, toggle: () -> Void)? = nil
    @State private var hover = false

    func tileButton(_ icon: String, _ help: String, busy: Bool = false, disabled: Bool = false,
                    _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            ZStack {
                if busy { ProgressView().controlSize(.small).tint(.white) } else {
                    Image(systemName: icon).font(.system(size: 13, weight: .semibold)).foregroundStyle(.white)
                }
            }
            .frame(width: 28, height: 28)
            .background(.black.opacity(0.55), in: RoundedRectangle(cornerRadius: 6))
        }
        .buttonStyle(.plain)
        .disabled(busy || disabled || !tile.cam.usable)
        .help(help)
        // griglia: semitrasparenti senza mouse (il video resta libero), pieni al passaggio; a pieno riquadro sempre pieni
        .opacity(disabled ? 0.35 : (hover || focused ? 1 : 0.3))
        .animation(.easeInOut(duration: 0.15), value: hover)
    }

    var body: some View {
        ZStack {
            // aiuto del trascinamento solo sull'immagine: messo su tutto il riquadro copriva i tooltip delle icone
            // solo nella griglia: a pieno riquadro non si sposta nulla (il suggerimento compariva anche li')
            FrameViewRep(tile: tile)
                .help(focused ? "" : L("Trascina il riquadro su un altro per scambiarne la posizione"))
            VStack {
                HStack(spacing: 6) {
                    Spacer()
                    if let d = detections {
                        tileButton(d.on ? "viewfinder.circle.fill" : "viewfinder",
                                   d.on ? L("Nascondi i rilevamenti") :
                                    (tile.cam.areas.isEmpty ? L("Mostra cosa riconosce il sistema: riquadri su persone e oggetti")
                                     : L("Mostra cosa riconosce il sistema: riquadri su persone e oggetti, con le aree della proprietà")), d.toggle)
                            .overlay(RoundedRectangle(cornerRadius: 6).stroke(d.on ? Color.green : .clear, lineWidth: 1.5))
                    }
                    tileButton(tile.hlcShown != nil ? "sun.max.fill" : "sun.max",
                               L("Compensazione delle alte luci (riduce i bagliori di fari e lampioni): %@%@ (solo in questa Live view, le Impostazioni non cambiano)",
                                 tile.hlcView == nil && tile.cam.hlc != nil ? (tile.hlcAutoOn ? L("automatica, ora accesa") : L("automatica, ora spenta"))
                                  : tile.hlcShown != nil ? L("sempre accesa") : L("spenta"),
                                 tile.cam.hlc != nil ? L(". Clic per cambiare: automatica › sempre accesa › spenta") : L(". Clic per accenderla o spegnerla")),
                               tile.toggleHLC)
                        .overlay(RoundedRectangle(cornerRadius: 6).stroke(tile.hlcShown != nil ? Color.yellow : .clear, lineWidth: 1.5))
                    tileButton("camera", L("Salva screenshot (risoluzione piena) nella cartella SCREENSHOT della telecamera"),
                               busy: tile.snapBusy, saveShot)
                    tileButton("record.circle", tile.clipBusy ? L("Clip in registrazione…") :
                               L("Salva clip di 10 secondi (risoluzione piena) nella cartella CLIP della telecamera"),
                               disabled: tile.clipBusy, saveClip)
                    tileButton(focused ? "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right",
                               focused ? L("Riduci (torna alla griglia; anche con Esc)")
                                       : tile.cam.ptz ? L("Pieno riquadro (qui trovi anche i rilevamenti e i comandi per muovere la telecamera)")
                                                      : L("Pieno riquadro (qui trovi anche i rilevamenti)"), toggleFocus)
                }
                Spacer()
            }
            .padding(8)
            if tile.clipBusy {
                VStack(spacing: 2) {
                    HStack(spacing: 6) {
                        Circle().fill(Color.red).frame(width: 10, height: 10)
                        Text("REC").font(.caption.weight(.bold))
                    }
                    Text(tile.clipLeft.map { "\($0)" } ?? "…")
                        .font(.system(size: focused ? 72 : 40, weight: .bold, design: .rounded)).monospacedDigit()
                    Text(tile.clipLeft == nil ? L("avvio clip") : L("secondi alla fine della clip")).font(.caption)
                }
                .foregroundStyle(.white.opacity(0.85))
                .padding(.horizontal, 22).padding(.vertical, 12)
                .background(.black.opacity(0.4), in: RoundedRectangle(cornerRadius: 14))
                .allowsHitTesting(false)
            }
            if !tile.status.isEmpty {
                VStack(spacing: 8) {
                    if tile.status == L("connessione…") { ProgressView().controlSize(.small) }
                    Text(tile.status).font(.callout).foregroundStyle(.white.opacity(0.8))
                        .multilineTextAlignment(.center)
                    if tile.failing {
                        Text("Riprovo ogni 3 secondi").font(.caption).foregroundStyle(.white.opacity(0.6))
                        Button("Apri le impostazioni di questa telecamera") {
                            NotificationCenter.default.post(name: .openCameraSettings, object: tile.cam.name)
                        }
                    }
                }
                .padding(.horizontal, 12)
            }
            VStack {
                Spacer()
                HStack(spacing: 6) {
                    Text(tile.cam.name).font(.callout.weight(.medium)).foregroundStyle(.white)
                        .shadow(color: .black.opacity(0.8), radius: 2)
                        .padding(.horizontal, 8).padding(.vertical, 3)
                    StatusIcons(cam: tile.cam)
                    Spacer()
                }
                .padding(8)
                // fascia sfumata scura su tutta la larghezza: nome e icone si leggono senza riquadri neri sopra il video
                .background {
                    LinearGradient(colors: [.clear, .black.opacity(0.6)], startPoint: .top, endPoint: .bottom)
                        .clipShape(UnevenRoundedRectangle(bottomLeadingRadius: 8, bottomTrailingRadius: 8))
                        .allowsHitTesting(false)
                }
            }
        }
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.white.opacity(0.12)))
        .contentShape(Rectangle())
        .onHover { hover = $0 }
        .onTapGesture(count: 2, perform: toggleFocus)
    }
}

/// Stato della camera in config: verde semitrasparente = attivo, grigio = spento.
let statusFlags: [(key: String, icon: String, label: String, female: Bool)] = [
    ("attiva", "power", L("Telecamera accesa"), true),
    ("registrazione_continua", "internaldrive", L("Registrazione continua"), true),   // record.circle e' il pulsante della clip
    // versione 2 (2/12): niente icona del riconoscimento, una telecamera accesa e' sempre analizzata
    // canali delle notifiche per evento (26/11): accesi se scelti per almeno un evento attivo
    ("telegram", "paperplane.fill", L("Notifica Telegram"), true),
    ("alexa", "hifispeaker.fill", L("Notifica Alexa"), true),
    ("allarme", "bell.fill", L("Allarme"), false),
    ("automazioni", "lightbulb.fill", L("Automazioni"), true),
]

/// Compensazione delle alte luci nella Live view: curva che lascia uguali ombre e toni medi (fino a 0,6) e comprime
/// solo le luci, il bianco pieno scende a 1 - 0,25 x intensita' (0,875 con l'intensita' consigliata 0,5).
func hlcFilter(_ intensity: Double?) -> String {
    // 26/11: SOLO compressione delle luci forti (puo' solo scurire). La curva di ffmpeg e' una spline: con pochi punti si
    // gonfiava sopra la diagonale e schiariva i toni medi; qui i toni fino al 75% sono punti sulla diagonale
    guard let raw = intensity else { return "" }
    let i = min(max(raw, 0), 1)
    guard i > 0 else { return "" }
    let f = { (x: Double) in String(format: "%.3f", locale: Locale(identifier: "en_US_POSIX"), x) }
    let a = 0.875 - 0.06 * i, b = 1 - 0.2 * i           // 0,875 -> 0,845 e 1 -> 0,90 con l'intensita' 0,5
    return ",curves=all='0/0 0.25/0.25 0.5/0.5 0.75/0.75 0.875/\(f(a)) 1/\(f(b))'"
}

struct StatusIcons: View {
    let cam: LiveCamera
    @State private var show = false

    /// Canale di notifica: stato dalla prontezza degli avvisi; altre voci: accese e con effetto (matrice).
    func state(_ key: String) -> LiveChannel.State {
        if let c = cam.channels[key] { return c.state }
        return (cam.flags[key] ?? false) && cam.blocked[key] == nil ? .on : .off
    }

    var body: some View {
        let active = cam.flags["attiva"] ?? false
        Button { show.toggle() } label: {
            HStack(spacing: 6) {
                if let p = cam.detailOf {
                    Text("dettaglio di \(p)").font(.caption.weight(.semibold)).foregroundStyle(.white.opacity(0.85))
                } else if !active {
                    Text("spenta · solo visione").font(.caption.weight(.semibold)).foregroundStyle(.orange)
                } else {
                    ForEach(statusFlags.filter { $0.key != "attiva" }, id: \.key) { f in
                        let st = state(f.key)
                        // scelto ma non parte: icona gialla con il triangolo (il colore da solo non basta)
                        Image(systemName: f.icon)
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(st == .on ? Color.green : st == .warning ? Color.yellow : Color.white.opacity(0.35))
                            .frame(width: 20, height: 20)
                            .overlay(alignment: .topTrailing) {
                                if st == .warning {
                                    Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 8, weight: .bold))
                                        .foregroundStyle(.yellow).offset(x: 3, y: -3)
                                }
                            }
                            .accessibilityLabel(cam.channels[f.key]?.text
                                                ?? (st == .on ? L("%@: attiva", f.label) : L("%@: spenta", f.label)))
                    }
                }
            }
            .padding(.horizontal, 7).padding(.vertical, 4)
            .background(.black.opacity(0.45), in: RoundedRectangle(cornerRadius: 6))
        }
        .buttonStyle(.plain)
        .help("Cosa fa questa telecamera e per quali eventi avvisa: clic per i dettagli")
        .popover(isPresented: $show, arrowEdge: .bottom) {
            VStack(alignment: .leading, spacing: 6) {
                Text(cam.name).font(.headline)
                if !cam.alertSummary.isEmpty {
                    let bad = cam.channels.values.contains { $0.state == .warning }
                    Label(cam.alertSummary, systemImage: bad ? "exclamationmark.triangle.fill" : "bell")
                        .font(.callout).foregroundStyle(bad ? warningColor : .secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(cam.alertProblems, id: \.self) { p in
                    Text(p).font(.caption).foregroundStyle(warningColor)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Divider()
                ForEach(statusFlags, id: \.key) { f in
                    let st = state(f.key)
                    Label(tooltip(f, cam.flags[f.key] ?? false, active, cam.blocked[f.key]),
                          systemImage: st == .warning ? "exclamationmark.triangle.fill" : f.icon)
                        .font(.callout).foregroundStyle(st == .on ? AnyShapeStyle(.primary)
                                                        : st == .warning ? AnyShapeStyle(warningColor) : AnyShapeStyle(.secondary))
                        .fixedSize(horizontal: false, vertical: true)
                }
                Divider()
                Button("Apri le impostazioni di questa telecamera") {
                    show = false
                    NotificationCenter.default.post(name: .openCameraSettings, object: cam.name)
                }
            }
            .padding(14).frame(width: 360, alignment: .leading)
        }
    }

    func tooltip(_ f: (key: String, icon: String, label: String, female: Bool), _ on: Bool, _ active: Bool, _ why: String?) -> String {
        if f.key == "attiva" {
            if let p = cam.detailOf {
                return L("Obiettivo di dettaglio: registra gli spezzoni quando %@ vede un evento", p)
            }
            return on ? L("Telecamera accesa: in sorveglianza (riconosce persone e veicoli)")
                      : L("Telecamera spenta: solo visione dal vivo, non registra e non avvisa")
        }
        if let c = cam.channels[f.key] { return c.text }      // canale: per quali eventi avvisa
        let state = on ? (f.female ? L("attiva") : L("attivo")) : (f.female ? L("disattivata") : L("disattivato"))
        if on, let why = why { return L("%@: %@ ma senza effetto perché %@", f.label, state, why) }
        return "\(f.label): \(state)"
    }
}

// ---------------------------------------------------------------- finestra

extension Notification.Name {
    static let openCameraSettings = Notification.Name("openCameraSettings")
}

/// Icona nel Dock solo mentre c'e' almeno una finestra aperta.
func updateActivationPolicy(closing: NSWindow? = nil) {
    let open = NSApp.windows.contains { $0 !== closing && $0.isVisible && $0.styleMask.contains(.titled) }
    NSApp.setActivationPolicy(open ? .regular : .accessory)
}

/// Live view: pagina della finestra unica oppure, staccata («Apri in una nuova finestra»), una finestra a parte (per
/// esempio su un secondo schermo). Ne esiste una sola: staccata, la voce del menu a sinistra porta davanti la sua
/// finestra. Se era staccata si ricorda. Uscendo dalla pagina o chiudendo la finestra a parte si fermano gli ffmpeg,
/// come alla chiusura della finestra di prima; tornando si ricollega.
final class LiveController: NSObject, NSWindowDelegate, ObservableObject {
    private static let detachedKey = "SentiaVMSLiveStaccata"
    @Published private(set) var model: LiveModel?
    /// staccata in una finestra a parte (ricordato; le prove scelgono con --live-staccata, senza scriverlo)
    @Published private(set) var detached: Bool = {
        if CommandLine.arguments.contains("--live") { return CommandLine.arguments.contains("--live-staccata") }
        return UserDefaults.standard.bool(forKey: detachedKey)
    }() {
        didSet { if testWindowSize == nil && !CommandLine.arguments.contains("--live") { UserDefaults.standard.set(detached, forKey: Self.detachedKey) } }
    }
    @Published private(set) var windowOpen = false
    private(set) var window: NSWindow?           // finestra a parte
    private weak var observed: NSWindow?          // finestra che mostra la Live view (pausa se coperta)
    private var configTimer: Timer?
    private var configStamp: Date?
    private var pauseWork: DispatchWorkItem?
    private var occlusionObserver: NSObjectProtocol?
    private var reattaching = false
    private static var testsStarted = false

    static func configDate() -> Date? {
        (try? Paths.data("config.json").resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
    }

    private var main: MainWindowController? { (NSApp.delegate as? App)?.main }

    /// Dal menu della barra: dove l'utente l'ha lasciata (finestra a parte o pagina della finestra unica).
    func show() {
        if detached { openWindow() } else { main?.show(.live) }
    }

    /// Voce «Live view» del menu a sinistra.
    func pageEntered() {
        if detached { openWindow(); return }
        start()
        watch(main?.window)
    }

    func pageLeft() {
        if !detached { stop() }
    }

    /// «Apri in una nuova finestra»: la stessa Live view (senza ricollegarsi) passa nella sua finestra.
    func detach() {
        detached = true
        openWindow()
    }

    /// «Riporta qui»: la Live view torna nella pagina della finestra unica.
    func reattach() {
        detached = false
        if let w = window { reattaching = true; w.close() }
        if main?.isShowing(.live) == true { start(); watch(main?.window) } else { stop() }
        main?.show(.live)
    }

    /// Finestra a parte, aperta o portata davanti.
    func openWindow() {
        start()
        NSApp.setActivationPolicy(.regular); NSApp.applicationIconImage = makeAppIcon(512)
        NSApp.activate(ignoringOtherApps: true)
        if let w = window {
            w.makeKeyAndOrderFront(nil); w.orderFrontRegardless(); return
        }
        guard let m = model else { return }
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 720),
                         styleMask: [.titled, .closable, .resizable, .miniaturizable, .fullSizeContentView],
                         backing: .buffered, defer: false)
        w.title = L("Live view SentiaVMS")
        w.isReleasedWhenClosed = false
        w.delegate = self
        w.contentViewController = NSHostingController(rootView: LiveView(model: m))
        w.setContentSize(NSSize(width: 1200, height: 720))
        w.setFrameAutosaveName("SentiaVMSLiveView")
        if w.frame.origin == .zero { w.center() }
        window = w
        windowOpen = true
        watch(w)
        w.makeKeyAndOrderFront(nil)
        w.orderFrontRegardless()
    }

    /// Modello e flussi: come l'apertura della finestra di prima (la prima volta), poi come il ritorno a una finestra
    /// gia' aperta (contrassegni riletti dal file).
    private func start() {
        if let m = model {
            let d = LiveController.configDate()
            if m.refreshFlags() { configStamp = d }
            return
        }
        let m = LiveModel()
        model = m
        configStamp = LiveController.configDate()
        if !LiveController.testsStarted {      // solo per le prove, una volta sola
            LiveController.testsStarted = true
            if let i = CommandLine.arguments.firstIndex(of: "--pieno"), i + 1 < CommandLine.arguments.count {
                m.focused = CommandLine.arguments[i + 1]
            }
            if CommandLine.arguments.contains("--prova-rilevamenti"), let name = m.focused {
                DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
                    if let c = m.cameras.first(where: { $0.name == name }) { m.toggleDetections(c) }
                }
            }
            if let i = CommandLine.arguments.firstIndex(of: "--prova-cattura"), i + 1 < CommandLine.arguments.count {
                let name = CommandLine.arguments[i + 1]   // clip + screenshot dopo 4 s
                DispatchQueue.main.asyncAfter(deadline: .now() + 4) {
                    if let c = m.cameras.first(where: { $0.name == name }) { m.capture(c, clip: true); m.capture(c, clip: false) }
                }
            }
        }
        // config cambiato da fuori (bot, barra, Impostazioni): controllo ogni 10 s solo con la Live view aperta
        configTimer = Timer.scheduledTimer(withTimeInterval: 10, repeats: true) { [weak self] _ in
            guard let self, let m = self.model else { return }
            let d = LiveController.configDate()
            if d != self.configStamp, m.refreshFlags() { self.configStamp = d }
        }
    }

    /// Ridotta nel Dock, su un'altra scrivania o coperta: dopo 25 s si fermano i flussi (si riprende tornando visibile).
    private func watch(_ w: NSWindow?) {
        if let o = occlusionObserver { NotificationCenter.default.removeObserver(o); occlusionObserver = nil }
        pauseWork?.cancel(); pauseWork = nil
        model?.resumeStreams()
        observed = w
        guard let w else { return }
        occlusionObserver = NotificationCenter.default.addObserver(forName: NSWindow.didChangeOcclusionStateNotification,
                                                                   object: w, queue: .main) { [weak self] _ in
            guard let self, let w = self.observed, let m = self.model else { return }
            if w.occlusionState.contains(.visible) {
                self.pauseWork?.cancel(); self.pauseWork = nil
                m.resumeStreams()
            } else if self.pauseWork == nil {
                let work = DispatchWorkItem { [weak self] in
                    self?.pauseWork = nil
                    if let w = self?.observed, !w.occlusionState.contains(.visible) { self?.model?.pauseStreams() }
                }
                self.pauseWork = work
                DispatchQueue.main.asyncAfter(deadline: .now() + 25, execute: work)
            }
        }
    }

    /// Come la chiusura della finestra di prima: timer, osservatori e ffmpeg fermi.
    private func stop() {
        configTimer?.invalidate(); configTimer = nil
        pauseWork?.cancel(); pauseWork = nil
        if let o = occlusionObserver { NotificationCenter.default.removeObserver(o); occlusionObserver = nil }
        observed = nil
        model?.stopAll()
        model = nil
    }

    /// Live view a parte come unica finestra aperta, con «Resta attiva in background» spento: chiuderla chiude tutto
    /// (dopo la conferma), come la finestra unica. Riportarla nella finestra unica non chiede niente.
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        guard !reattaching, let app = NSApp.delegate as? App, app.main.window == nil else { return true }
        return app.windowClosingQuits()
    }

    func windowWillClose(_ notification: Notification) {
        window = nil
        windowOpen = false
        if reattaching { reattaching = false; return }      // la Live view continua nella finestra unica
        stop()
        updateActivationPolicy(closing: notification.object as? NSWindow)
    }
}


/// Notte a casa (alba/tramonto con l'equazione NOAA, come presenza.sun_times; senza coordinate: 18-7).
func isNightAtHome(_ home: (lat: Double, lon: Double)?, _ now: Date = Date()) -> Bool {
    let cal = Calendar.current
    guard let h = home else { let hr = cal.component(.hour, from: now); return hr < 7 || hr >= 18 }
    let n = Double(cal.ordinality(of: .day, in: .year, for: now) ?? 1)
    let g = 2 * Double.pi / 365 * (n - 1)
    let eqt = 229.18 * (0.000075 + 0.001868 * cos(g) - 0.032077 * sin(g) - 0.014615 * cos(2 * g) - 0.040849 * sin(2 * g))
    let decl = 0.006918 - 0.399912 * cos(g) + 0.070257 * sin(g) - 0.006758 * cos(2 * g) + 0.000907 * sin(2 * g)
        - 0.002697 * cos(3 * g) + 0.00148 * sin(3 * g)
    let lat = h.lat * Double.pi / 180
    let c = cos(90.833 * Double.pi / 180) / (cos(lat) * cos(decl)) - tan(lat) * tan(decl)
    guard c > -1, c < 1 else { return false }
    let ha = acos(c) * 180 / Double.pi
    let tz = Double(TimeZone.current.secondsFromGMT(for: now)) / 60
    let rise = 720 - 4 * (h.lon + ha) - eqt + tz, set = 720 - 4 * (h.lon - ha) - eqt + tz   // minuti locali
    let m = Double(cal.component(.hour, from: now) * 60 + cal.component(.minute, from: now))
    return m < rise - 20 || m > set + 10
}
