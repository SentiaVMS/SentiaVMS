// Finestra «Eventi e registrazioni»: dati. Legge la cartella delle registrazioni (sola lettura, tranne "Sposta nel
// Cestino"): per ogni telecamera
//   <cam>/AAAA/MM/GG/<cam>_AAAA-MM-GG.ts                       registrazione continua del giorno
//   <cam>/AAAA/MM/GG/EVENTS/<cam>_AAAA-MM-GG_HH-MM-SS[_ESITO].mp4 (+ .jpg)  spezzone dell'evento
//   <cam>/AAAA/MM/GG/ACCECAMENTO/<cam>_AAAA-MM-GG_HH-MM-SS_<tipo>.jpg   foto della telecamera accecata (26/11)
//   <cam>/AAAA/MM/GG/VEICOLI/<cam>_AAAA-MM-GG_HH-MM-SS.mp4 (+ .jpg)  veicolo in movimento (sola consultazione)
//   <cam>/CLIP/<cam>_AAAA-MM-GG_HH-MM-SS.mp4, <cam>/SCREENSHOT/....jpg   catture dalla Live view
// Gli avvisi (estraneo, accecamento) si leggono dal registro della sorveglianza (FORENSE/sorveglianza/eventi_*.jsonl):
// solo lettura, l'unico scrittore e' il servizio.
import AppKit
import AVFoundation
import SwiftUI

enum MediaKind { case event, blinding, vehicle, recording, clip, screenshot }

/// Avviso deciso dal servizio per un evento (righe «estraneo» / «accecamento» del registro della sorveglianza).
struct AlertInfo: Hashable {
    let event: String              // "estraneo" | "accecamento"
    let sent: [String]             // canali partiti davvero (telegram, alexa, allarme, automazioni); «luci» del registro
                                   // no: il servizio la segna anche se la simulazione non accende niente
    let active: Bool               // evento acceso in «Eventi e spezzoni»
    let paused: Bool               // pausa dopo l'avviso precedente
    var chosen = true              // almeno un canale scelto per la telecamera
    var kind: String? = nil        // accecamento: abbagliamento / oscuramento / sfocatura
    var duration: Double? = nil    // accecamento: durata (riga «fine»)
    var ended = false              // accecamento: riga «fine» presente

    static let channelNames = ["telegram": "Telegram", "alexa": "Alexa", "allarme": L("Allarme"),
                               "automazioni": L("Automazioni")]
    /// «avviso inviato su Telegram e Alexa» oppure perche' non e' partito.
    var text: String {
        if !sent.isEmpty {
            let n = sent.map { AlertInfo.channelNames[$0] ?? $0 }
            let list = n.count == 1 ? n[0] : L("%@ e %@", n.dropLast().joined(separator: ", "), n.last!)
            return L("avviso inviato su %@", list)
        }
        if !active { return L("nessun avviso: l'evento non invia notifiche (spento in «Eventi e spezzoni»)") }
        if paused { return L("nessun avviso: in pausa dopo l'avviso precedente") }
        return chosen ? L("nessun avviso: i canali scelti non sono pronti (da configurare nelle Impostazioni)")
                      : L("nessun avviso: nessun canale scelto per questa telecamera")
    }
}

struct MediaItem: Identifiable, Hashable {
    let id: String            // percorso
    let kind: MediaKind
    let camera: String
    let date: Date            // inizio (registrazione: mezzanotte del giorno)
    let url: URL
    let photo: URL?           // foto dell'evento (con il riquadro)
    let verdict: String?      // PERSONA | NON_CONFERMATO | nil (accecamento: il tipo)
    let size: Int64
    var alert: AlertInfo? = nil

    var confirmed: Bool { kind == .event && verdict == "PERSONA" }
    var alertSent: Bool { !(alert?.sent.isEmpty ?? true) }
    var isEstraneo: Bool { kind == .event && alert?.event == "estraneo" }
    /// Nome dell'evento senza esito ne' estensione (= «evento» del registro, nome usato fra le finestre).
    var eventName: String {
        let stem = url.deletingPathExtension().lastPathComponent
        guard kind == .event, let v = verdict, stem.hasSuffix("_" + v) else { return stem }
        return String(stem.dropLast(v.count + 1))
    }
    var isToday: Bool { Calendar.current.isDateInToday(date) }
}

enum BrowserSection: String, CaseIterable, Identifiable {
    case alerts, allEvents, confirmed, unconfirmed, vehicles, recordings, clips, screenshots
    var id: String { rawValue }
    var title: String {
        switch self {
        case .alerts: return L("Avvisi inviati")
        case .allEvents: return L("Tutti gli eventi")
        case .confirmed: return L("Persone confermate")
        case .unconfirmed: return L("Non confermati")
        case .vehicles: return L("Veicoli")
        case .recordings: return L("Registrazioni continue")
        case .clips: return L("Clip")
        case .screenshots: return L("Screenshot")
        }
    }
    var icon: String {
        switch self {
        case .alerts: return "exclamationmark.triangle.fill"
        case .allEvents: return "bell.badge"
        case .confirmed: return "person.fill.checkmark"
        case .unconfirmed: return "questionmark.circle"
        case .vehicles: return "car.fill"
        case .recordings: return "film.stack"
        case .clips: return "video"
        case .screenshots: return "photo"
        }
    }
    var emptyText: (String, String) {
        switch self {
        case .alerts:
            return (L("Nessun avviso"), L("Qui compaiono gli eventi «Estraneo nella proprietà» e «Telecamera accecata o oscurata» per cui è partita una notifica."))
        case .allEvents, .confirmed, .unconfirmed:
            return (L("Nessun evento"), L("Gli spezzoni e le foto degli eventi delle telecamere in analisi compaiono qui."))
        case .vehicles:
            return (L("Nessun veicolo"), L("Gli spezzoni di auto, moto e furgoni in movimento compaiono qui, per le telecamere con il riconoscimento dei veicoli acceso."))
        case .recordings:
            return (L("Nessuna registrazione continua"), L("Si registra di continuo solo se è acceso nella scheda della telecamera (sezione Registrazione) e solo mentre la telecamera è accesa. I giorni più vecchi si cancellano da soli secondo «Conserva per»."))
        case .clips:
            return (L("Nessuna clip"), L("Le clip di 10 secondi si salvano dalla Live view con il pulsante di registrazione."))
        case .screenshots:
            return (L("Nessuno screenshot"), L("Gli screenshot si salvano dalla Live view con il pulsante della fotocamera."))
        }
    }
    func matches(_ m: MediaItem) -> Bool {
        switch self {
        case .alerts: return m.alertSent
        case .allEvents: return m.kind == .event || m.kind == .blinding
        case .confirmed: return m.kind == .event && m.confirmed
        case .unconfirmed: return m.kind == .event && !m.confirmed
        case .vehicles: return m.kind == .vehicle
        case .recordings: return m.kind == .recording
        case .clips: return m.kind == .clip
        case .screenshots: return m.kind == .screenshot
        }
    }
}

enum BrowserPeriod: String, CaseIterable, Identifiable {
    case all, today, yesterday, tonight, week, month
    var id: String { rawValue }
    var title: String {
        switch self {
        case .all: return L("Tutto il periodo")
        case .today: return L("Oggi")
        case .yesterday: return L("Ieri")
        case .tonight: return L("Stanotte (dal tramonto all'alba)")
        case .week: return L("Ultimi 7 giorni")
        case .month: return L("Ultimi 30 giorni")
        }
    }
    /// night = notte in questione (browserTonight); senza, «Stanotte» non contiene niente
    func contains(_ d: Date, night: DateInterval? = nil) -> Bool {
        let cal = Calendar.current
        switch self {
        case .all: return true
        case .tonight: return night?.contains(d) ?? false
        case .today: return cal.isDateInToday(d)
        case .yesterday: return cal.isDateInYesterday(d)
        case .week: return d >= cal.date(byAdding: .day, value: -6, to: cal.startOfDay(for: Date()))!
        case .month: return d >= cal.date(byAdding: .day, value: -29, to: cal.startOfDay(for: Date()))!
        }
    }
}

/// Coordinate di casa (voci «latitudine» e «longitudine» in cima alle impostazioni); nil se mancano.
func browserHome() -> (lat: Double, lon: Double)? {
    guard let data = try? Data(contentsOf: Paths.data("config.json")),
          let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
    func num(_ k: String) -> Double? { (obj[k] as? NSNumber)?.doubleValue ?? (obj[k] as? String).flatMap { Double($0) } }
    guard let la = num("latitudine"), let lo = num("longitudine"), la != 0 || lo != 0 else { return nil }
    return (la, lo)
}

/// Alba e tramonto del giorno «day» a casa (equazione NOAA, come presenza.sun_times e isNightAtHome).
/// nil se quel giorno il sole non sorge o non tramonta.
func browserSunTimes(_ day: Date, _ h: (lat: Double, lon: Double)) -> (rise: Date, set: Date)? {
    let cal = Calendar.current
    let start = cal.startOfDay(for: day)
    let n = Double(cal.ordinality(of: .day, in: .year, for: start) ?? 1)
    let g = 2 * Double.pi / 365 * (n - 1)
    let eqt = 229.18 * (0.000075 + 0.001868 * cos(g) - 0.032077 * sin(g) - 0.014615 * cos(2 * g) - 0.040849 * sin(2 * g))
    let decl = 0.006918 - 0.399912 * cos(g) + 0.070257 * sin(g) - 0.006758 * cos(2 * g) + 0.000907 * sin(2 * g)
        - 0.002697 * cos(3 * g) + 0.00148 * sin(3 * g)
    let lat = h.lat * Double.pi / 180
    let c = cos(90.833 * Double.pi / 180) / (cos(lat) * cos(decl)) - tan(lat) * tan(decl)
    guard c > -1, c < 1 else { return nil }
    let ha = acos(c) * 180 / Double.pi
    // fuso del giorno stesso (ora legale compresa)
    let tz = Double(TimeZone.current.secondsFromGMT(for: start.addingTimeInterval(12 * 3600))) / 60
    let rise = 720 - 4 * (h.lon + ha) - eqt + tz, set = 720 - 4 * (h.lon - ha) - eqt + tz   // minuti locali
    return (start.addingTimeInterval(rise * 60), start.addingTimeInterval(set * 60))
}

/// «Stanotte»: dal tramonto all'alba della notte in corso o, di giorno, di quella appena finita.
/// Alba e tramonto ricalcolati ogni volta per i giorni in questione (mai orari salvati).
func browserTonight(_ h: (lat: Double, lon: Double)?, now: Date = Date()) -> DateInterval? {
    guard let h else { return nil }
    let cal = Calendar.current
    guard let today = browserSunTimes(now, h),
          let yest = browserSunTimes(cal.date(byAdding: .day, value: -1, to: now)!, h) else { return nil }
    if now >= today.set {
        guard let tom = browserSunTimes(cal.date(byAdding: .day, value: 1, to: now)!, h) else { return nil }
        return DateInterval(start: today.set, end: tom.rise)
    }
    return DateInterval(start: yest.set, end: today.rise)
}

/// Lingua delle date (nomi dei giorni e dei mesi): quella dell'app (italiano = it_IT, come prima).
let itLocale = Locale(identifier: currentInterfaceLanguage == "it" ? "it_IT" : currentInterfaceLanguage)

func fmtDate(_ d: Date, _ format: String) -> String {
    let f = DateFormatter(); f.locale = itLocale; f.dateFormat = format
    return f.string(from: d)
}

/// "Oggi", "Ieri" o "mercoledì 18 novembre".
func dayTitle(_ d: Date) -> String {
    let cal = Calendar.current
    if cal.isDateInToday(d) { return L("Oggi") }
    if cal.isDateInYesterday(d) { return L("Ieri") }
    let s = fmtDate(d, cal.isDate(d, equalTo: Date(), toGranularity: .year) ? "EEEE d MMMM" : "EEEE d MMMM yyyy")
    return s.prefix(1).uppercased() + s.dropFirst()
}

func fmtDuration(_ s: Double) -> String {
    let t = Int(s.rounded())
    if t >= 3600 { return String(format: "%d h %02d min", t / 3600, (t % 3600) / 60) }
    return t >= 60 ? String(format: "%d:%02d", t / 60, t % 60) : "\(t) s"
}

func fmtSize(_ b: Int64) -> String {
    let f = ByteCountFormatter(); f.countStyle = .file; f.allowedUnits = [.useKB, .useMB, .useGB]
    return f.string(fromByteCount: b)
}

/// "<cam>_AAAA-MM-GG_HH-MM-SS[_ESITO]" -> (camera, data, esito)
func parseMediaName(_ stem: String) -> (String, Date, String?)? {
    guard let re = try? NSRegularExpression(pattern: #"^(.+)_(\d{4}-\d{2}-\d{2})_(\d{2}-\d{2}-\d{2})(?:_(.+))?$"#),
          let m = re.firstMatch(in: stem, range: NSRange(stem.startIndex..., in: stem)) else { return nil }
    func g(_ i: Int) -> String? { Range(m.range(at: i), in: stem).map { String(stem[$0]) } }
    let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "yyyy-MM-dd HH-mm-ss"
    guard let cam = g(1), let d = f.date(from: g(2)! + " " + g(3)!) else { return nil }
    return (cam, d, g(4))
}

/// Righe «estraneo» e «accecamento» del registro della sorveglianza, lette in sola lettura. Il registro cresce solo in
/// coda: di ogni file si ricorda fin dove e' stato letto e si legge solo il nuovo (la scansione gira a ogni file scritto).
enum AlertLog {
    private struct Row { let tipo, key, fase: String; let sent: [String]; let active, paused, chosen: Bool; let kind: String?; let duration: Double? }
    private static let lock = NSLock()
    private static var files: [String: (offset: UInt64, rows: [Row])] = [:]
    private static let marks = [#""tipo":"estraneo""#, #""tipo":"accecamento""#].map { Data($0.utf8) }

    static func read(_ archive: URL) -> (estraneo: [String: AlertInfo], blinding: [String: AlertInfo]) {
        let dir = archive.appendingPathComponent("sorveglianza")
        let names = ((try? FileManager.default.contentsOfDirectory(atPath: dir.path)) ?? [])
            .filter { $0.hasPrefix("eventi_") && $0.hasSuffix(".jsonl") }.sorted()
        lock.lock(); defer { lock.unlock() }
        var rows: [Row] = []
        for n in names {
            let path = dir.appendingPathComponent(n).path
            var entry = files[path] ?? (0, [])
            let size = ((try? FileManager.default.attributesOfItem(atPath: path)[.size]) as? NSNumber)?.uint64Value ?? 0
            if size < entry.offset { entry = (0, []) }          // file sostituito: si rilegge da capo
            if size > entry.offset, let h = FileHandle(forReadingAtPath: path) {
                defer { try? h.close() }
                try? h.seek(toOffset: entry.offset)
                let data = h.readDataToEndOfFile()
                // solo righe complete: l'ultima puo' essere ancora in scrittura
                if let last = data.lastIndex(of: 0x0A) {
                    for line in data[data.startIndex...last].split(separator: 0x0A)
                    where marks.contains(where: { line.range(of: $0) != nil }) {
                        if let r = parse(Data(line)) { entry.rows.append(r) }
                    }
                    entry.offset += UInt64(data.distance(from: data.startIndex, to: last) + 1)
                }
            }
            files[path] = entry
            rows += entry.rows
        }
        var est: [String: AlertInfo] = [:], acc: [String: AlertInfo] = [:]
        for r in rows where r.tipo == "estraneo" {
            // piu' righe per lo stesso evento: vale l'unione dei canali partiti
            if let o = est[r.key] {
                est[r.key] = AlertInfo(event: "estraneo", sent: o.sent + r.sent.filter { !o.sent.contains($0) },
                                       active: o.active || r.active, paused: o.paused && r.paused, chosen: o.chosen || r.chosen)
            } else {
                est[r.key] = AlertInfo(event: "estraneo", sent: r.sent, active: r.active, paused: r.paused, chosen: r.chosen)
            }
        }
        for r in rows where r.tipo == "accecamento" && r.fase == "inizio" {
            acc[r.key] = AlertInfo(event: "accecamento", sent: r.sent, active: r.active, paused: r.paused, chosen: r.chosen, kind: r.kind)
        }
        for r in rows where r.tipo == "accecamento" && r.fase == "fine" { acc[r.key]?.duration = r.duration; acc[r.key]?.ended = true }
        return (est, acc)
    }

    private static func parse(_ line: Data) -> Row? {
        guard let o = try? JSONSerialization.jsonObject(with: line) as? [String: Any], let tipo = o["tipo"] as? String,
              let key = (tipo == "estraneo" ? o["evento"] : o["id"]) as? String else { return nil }
        let ch = (o["canali"] as? [String: Any]) ?? [:]
        let order = ["telegram", "alexa", "allarme", "automazioni"]   // altre chiavi («luci») ignorate: non dicono se e' partito qualcosa
        let sent = order.filter { (ch[$0] as? Bool) == true }
        return Row(tipo: tipo, key: key, fase: (o["fase"] as? String) ?? "", sent: sent,
                   active: (o["attivo"] as? Bool) ?? true, paused: (o["pausa"] as? Bool) ?? false,
                   chosen: ((o["canali_scelti"] as? [String: Any]) ?? [:]).values.contains { ($0 as? Bool) == true } || !sent.isEmpty,
                   kind: o["tipo_accecamento"] as? String, duration: (o["durata_s"] as? NSNumber)?.doubleValue)
    }
}

/// Perche' un file non viene cancellato dalla rotazione (comportamenti.py --motivi, 2/12): classificazione in sospeso,
/// immagine da verificare, giornata non ancora analizzata, prova proposta di un'analisi da archiviare.
struct HeldReason: Hashable {
    let motivo: String; let evento: String?; let giornata: String?; let rilevazione: String?
    init(_ d: [String: Any]) {
        motivo = d["motivo"] as? String ?? ""; evento = d["evento"] as? String
        giornata = d["giornata"] as? String; rilevazione = d["rilevazione"] as? String
    }
    var text: String {
        switch motivo {
        case "classificazione": return L("Da classificare")
        case "verifica": return L("Da verificare (messa dal sistema)")
        case "giornata": return L("La giornata %@ non è ancora stata analizzata", giornata.map(heldDay) ?? "")
        case "analisi": return L("Prova proposta nell'analisi del %@: da decidere", giornata.map(heldDay) ?? "")
        default: return motivo
        }
    }
}

func heldDay(_ g: String) -> String {
    let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"
    guard let d = f.date(from: g) else { return g }
    let o = DateFormatter(); o.locale = itLocale; o.dateFormat = "d MMMM"
    return o.string(from: d)
}

final class BrowserModel: ObservableObject {
    @Published var items: [MediaItem] = []
    /// file trattenuti dalla rotazione (badge «Classificazioni in sospeso» / «Da decidere nell'analisi»)
    @Published var held: [String: [HeldReason]] = [:]
    // sezione e periodo ricordati fra un'apertura e l'altra (prima volta: tutti gli eventi degli ultimi 7 giorni)
    @Published var section: BrowserSection = BrowserSection(rawValue: UserDefaults.standard.string(forKey: "SentiaVMSEventiSezione") ?? "") ?? .allEvents {
        didSet {
            if section != oldValue { selection = nil }
            if remember { UserDefaults.standard.set(section.rawValue, forKey: "SentiaVMSEventiSezione") }
        }
    }
    @Published var camera: String? = nil            // nil = tutte
    @Published var period: BrowserPeriod = BrowserPeriod(rawValue: UserDefaults.standard.string(forKey: "SentiaVMSEventiPeriodo") ?? "") ?? .week {
        didSet { if remember { UserDefaults.standard.set(period.rawValue, forKey: "SentiaVMSEventiPeriodo") } }
    }
    /// coordinate di casa, rilette a ogni scansione: senza, il periodo «Stanotte» non si mostra
    var home: (lat: Double, lon: Double)? = browserHome()
    var periods: [BrowserPeriod] { BrowserPeriod.allCases.filter { $0 != .tonight || browserTonight(home) != nil } }
    func inPeriod(_ d: Date) -> Bool { period.contains(d, night: period == .tonight ? browserTonight(home) : nil) }
    /// false mentre la scelta la fa il programma (apertura su un evento o su una raccolta): non si ricorda
    var remember = true
    func setQuietly(_ s: BrowserSection? = nil, period p: BrowserPeriod? = nil) {
        remember = false; defer { remember = true }
        if let s { section = s }
        if let p { period = p }
    }
    /// evento da mostrare appena la scansione lo trova (openEventInBrowser con la finestra appena aperta)
    var pendingReveal: String?
    // la scheda guardata non e' piu' «Nuovo», anche se ci si arriva con le frecce o con ‹ ›
    @Published var selection: MediaItem.ID? { didSet { if let s = selection { fresh.remove(s) } } }
    @Published var durations: [String: Double] = [:]
    /// registrazioni continue: tratto registrato (secondi dalla mezzanotte, inizio-fine)
    @Published var spans: [String: (Double, Double)] = [:]
    var scanning = false                            // non mostrato: niente ridisegni a ogni scansione
    /// arrivati mentre la finestra e' aperta (segno «Nuovo»)
    @Published var fresh: Set<String> = []
    let thumbs = NSCache<NSString, NSImage>()
    private var timer: Timer?
    private var stream: FSEventStreamRef?
    private var pending: DispatchWorkItem?
    private var firstScan = true
    /// registrazione continua di oggi: tratto riletto (ffprobe) al massimo ogni 60 s
    private var spanRead: [String: Date] = [:]
    private var watchRoot = URL(fileURLWithPath: "/")

    init() {
        scan()
        startWatching()
        // di riserva, se gli avvisi del sistema non arrivano (es. cartella su un disco di rete)
        timer = Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in self?.scan() }
    }
    func close() {
        timer?.invalidate(); timer = nil
        if let s = stream { FSEventStreamStop(s); FSEventStreamInvalidate(s); FSEventStreamRelease(s); stream = nil }
    }
    /// Ritorno alla pagina dopo close(): si rilegge la cartella e si riprende a seguirla.
    func resume() {
        guard timer == nil else { return }
        scan()
        startWatching()
        timer = Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in self?.scan() }
    }

    /// Il sistema avvisa a ogni file scritto nella cartella delle registrazioni: si rilegge subito (raggruppando
    /// gli avvisi di 1 s, la registrazione continua scrive di continuo). Non contano CODE (registro del servizio),
    /// FORENSE, i file nascosti (".nome.part" in scrittura), la crescita di una registrazione continua gia' in elenco
    /// e i .ts degli eventi in corso (EVENTS/, VEICOLI/).
    private func startWatching() {
        var ctx = FSEventStreamContext(version: 0, info: Unmanaged.passUnretained(self).toOpaque(),
                                       retain: nil, release: nil, copyDescription: nil)
        let cb: FSEventStreamCallback = { _, info, _, paths, _, _ in
            guard let info = info else { return }
            let me = Unmanaged<BrowserModel>.fromOpaque(info).takeUnretainedValue()
            let list = (Unmanaged<CFArray>.fromOpaque(paths).takeUnretainedValue() as NSArray) as? [String] ?? []
            DispatchQueue.main.async { if me.matters(list) { me.scheduleScan() } }
        }
        watchRoot = recordingsRoot()
        guard let s = FSEventStreamCreate(nil, cb, &ctx, [watchRoot.path] as CFArray,
                                          FSEventStreamEventId(kFSEventStreamEventIdSinceNow), 1.0,
                                          FSEventStreamCreateFlags(kFSEventStreamCreateFlagFileEvents | kFSEventStreamCreateFlagNoDefer |
                                                                   kFSEventStreamCreateFlagUseCFTypes))
        else { return }
        FSEventStreamSetDispatchQueue(s, DispatchQueue.main)
        FSEventStreamStart(s)
        stream = s
    }

    /// Almeno un percorso che puo' cambiare l'elenco (vedi startWatching).
    private func matters(_ paths: [String]) -> Bool {
        if paths.isEmpty { return true }
        let root = watchRoot
        var skip = [Paths.code.path, Paths.code.resolvingSymlinksInPath().path, Paths.data.path, Paths.data.resolvingSymlinksInPath().path]
        for r in [root, root.resolvingSymlinksInPath()] { skip += [r.appendingPathComponent("CODE").path, r.appendingPathComponent("FORENSE").path] }
        let archive = analysisRoot()   // archivio dell'analisi anche se scelto a parte dentro le registrazioni
        skip += [archive.path, archive.resolvingSymlinksInPath().path]
        let known = Set(items.filter { $0.kind == .recording }.map { $0.url.resolvingSymlinksInPath().path })
        let roots = [root.path, root.resolvingSymlinksInPath().path]
        return paths.contains { p in
            if skip.contains(where: { p == $0 || p.hasPrefix($0 + "/") }) { return false }
            let rel = roots.first { p.hasPrefix($0 + "/") }.map { String(p.dropFirst($0.count + 1)) } ?? p
            if rel.split(separator: "/").contains(where: { $0.hasPrefix(".") }) { return false }
            if p.hasSuffix(".ts") && known.contains(URL(fileURLWithPath: p).resolvingSymlinksInPath().path) { return false }
            // spezzone di un evento (persona o veicolo) in scrittura: l'mp4 e il .jpg della chiusura fanno rileggere
            let parent = URL(fileURLWithPath: p).deletingLastPathComponent().lastPathComponent
            if p.hasSuffix(".ts") && (parent == "EVENTS" || parent == "VEICOLI") { return false }
            return true
        }
    }

    private func scheduleScan() {
        pending?.cancel()
        let w = DispatchWorkItem { [weak self] in self?.scan() }
        pending = w
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.0, execute: w)
    }

    var cameras: [String] { Array(Set(items.map(\.camera))).sorted() }

    func count(_ s: BrowserSection) -> Int { items.filter { s.matches($0) }.count }

    var filtered: [MediaItem] {
        let night = period == .tonight ? browserTonight(home) : nil   // una volta per elenco, non per scheda
        return items.filter { section.matches($0) && (camera == nil || $0.camera == camera) && period.contains($0.date, night: night) }
            .sorted { $0.date > $1.date }
    }

    var groups: [(day: Date, items: [MediaItem])] {
        let cal = Calendar.current
        var out: [(Date, [MediaItem])] = []
        for m in filtered {
            let d = cal.startOfDay(for: m.date)
            if let i = out.firstIndex(where: { $0.0 == d }) { out[i].1.append(m) } else { out.append((d, [m])) }
        }
        return out.map { (day: $0.0, items: $0.1) }
    }

    var selected: MediaItem? { selection.flatMap { id in items.first { $0.id == id } } }

    /// Elemento precedente / successivo nell'ordine mostrato (offset -1 = piu' recente).
    func neighbor(_ offset: Int) -> MediaItem? {
        let list = filtered
        guard let id = selection, let i = list.firstIndex(where: { $0.id == id }) else { return list.first }
        let j = i + offset
        return list.indices.contains(j) ? list[j] : nil
    }

    func scan() {
        scanning = true
        home = browserHome()
        if period == .tonight, browserTonight(home) == nil { setQuietly(period: .week) }   // coordinate tolte
        let root = recordingsRoot()
        DispatchQueue.global(qos: .userInitiated).async {
            let found = BrowserModel.collect(root)
            DispatchQueue.main.async {
                if found != self.items {
                    if !self.firstScan {
                        let old = Set(self.items.map(\.id))
                        let added = found.filter { !old.contains($0.id) && $0.kind != .recording }.map(\.id)
                        if !added.isEmpty {
                            self.fresh.formUnion(added)
                            withAnimation(.easeOut(duration: 0.25)) { self.items = found }
                        } else { self.items = found }
                    } else { self.items = found }
                }
                self.firstScan = false
                self.loadHeld(found)
                if let s = self.selection, !found.contains(where: { $0.id == s }) { self.selection = nil }
                if let r = self.pendingReveal { self.pendingReveal = nil; self.reveal(r, wait: false) }
                self.scanning = false
                for m in found where [.event, .vehicle, .clip].contains(m.kind) && self.durations[m.id] == nil { self.loadDuration(m) }
                for m in found where m.kind == .recording && (self.spans[m.id] == nil || m.isToday)
                        && Date().timeIntervalSince(self.spanRead[m.id] ?? .distantPast) >= 60 {
                    self.spanRead[m.id] = Date()
                    self.loadSpan(m)
                }
            }
        }
    }

    /// Motivi per cui eventi e veicoli sono trattenuti (una sola chiamata per tutta la raccolta).
    func loadHeld(_ found: [MediaItem]) {
        let ev = found.filter { $0.kind == .event || $0.kind == .vehicle }
        guard !ev.isEmpty else { held = [:]; return }
        var paths: [String] = []
        for m in ev { paths.append(m.url.path); if let p = m.photo { paths.append(p.path) } }
        runAppScriptInput("comportamenti.py", ["--motivi"], input: ["percorsi": paths], timeout: 60) { [weak self] o in
            guard let self, let o, o["errore"] == nil else { return }
            var out: [String: [HeldReason]] = [:]
            for m in ev {
                var rs: [HeldReason] = []
                for p in [m.url.path] + (m.photo.map { [$0.path] } ?? []) {
                    for x in (o[p] as? [[String: Any]] ?? []) { let r = HeldReason(x); if !rs.contains(r) { rs.append(r) } }
                }
                if !rs.isEmpty { out[m.id] = rs }
            }
            if out != self.held { self.held = out }
        }
    }

    /// Mostra l'evento «nome» (nome dell'evento senza esito ne' estensione): raccolta, filtri e selezione. Se gli
    /// elementi non sono ancora letti aspetta la prossima scansione; se non c'e' resta la finestra com'e'.
    func reveal(_ name: String, wait: Bool = true) {
        let hit = items.first { $0.kind == .event && $0.eventName == name }
            ?? items.first { [.vehicle, .blinding].contains($0.kind) && $0.eventName == name }
        guard let m = hit else { if wait { pendingReveal = name; scan() }; return }
        if !section.matches(m) { setQuietly(m.kind == .vehicle ? .vehicles : .allEvents) }
        if let c = camera, c != m.camera { camera = nil }
        if !inPeriod(m.date) { setQuietly(period: .all) }
        selection = m.id
    }

    static func collect(_ root: URL) -> [MediaItem] {
        let fm = FileManager.default
        var out: [MediaItem] = []
        let keys: [URLResourceKey] = [.fileSizeKey, .contentModificationDateKey]
        func size(_ u: URL) -> Int64 { Int64((try? u.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0) }
        func list(_ d: URL) -> [URL] {
            (try? fm.contentsOfDirectory(at: d, includingPropertiesForKeys: keys, options: [.skipsHiddenFiles])) ?? []
        }
        let dayFmt = DateFormatter(); dayFmt.locale = Locale(identifier: "en_US_POSIX"); dayFmt.dateFormat = "yyyy/MM/dd"
        let archive = analysisRoot()
        let alerts = AlertLog.read(archive)
        for camDir in list(root) where (try? camDir.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true {
            let cam = camDir.lastPathComponent
            if ["CODE", "FORENSE"].contains(cam) || camDir.standardizedFileURL.path == archive.standardizedFileURL.path { continue }
            for y in list(camDir) where y.lastPathComponent.count == 4 && Int(y.lastPathComponent) != nil {
                for mo in list(y) {
                    for d in list(mo) {
                        guard let day = dayFmt.date(from: "\(y.lastPathComponent)/\(mo.lastPathComponent)/\(d.lastPathComponent)") else { continue }
                        for f in list(d) where f.pathExtension == "ts" {
                            out.append(MediaItem(id: f.path, kind: .recording, camera: cam, date: day, url: f, photo: nil,
                                                 verdict: nil, size: size(f)))
                        }
                        for (sub, kind) in [("EVENTS", MediaKind.event), ("VEICOLI", MediaKind.vehicle)] {
                            for f in list(d.appendingPathComponent(sub)) where f.pathExtension == "mp4" {
                                guard let (c, t, v) = parseMediaName(f.deletingPathExtension().lastPathComponent) else { continue }
                                let jpg = f.deletingPathExtension().appendingPathExtension("jpg")
                                var m = MediaItem(id: f.path, kind: kind, camera: c, date: t, url: f,
                                                  photo: fm.fileExists(atPath: jpg.path) ? jpg : nil, verdict: kind == .event ? v : nil,
                                                  size: size(f))
                                if kind == .event { m.alert = alerts.estraneo[m.eventName] }
                                out.append(m)
                            }
                        }
                        for f in list(d.appendingPathComponent("ACCECAMENTO")) where f.pathExtension == "jpg" {
                            guard let (c, t, v) = parseMediaName(f.deletingPathExtension().lastPathComponent) else { continue }
                            var m = MediaItem(id: f.path, kind: .blinding, camera: c, date: t, url: f, photo: f, verdict: v, size: size(f))
                            m.alert = alerts.blinding[f.deletingPathExtension().lastPathComponent]
                            out.append(m)
                        }
                    }
                }
            }
            for (sub, kind, ext) in [("CLIP", MediaKind.clip, "mp4"), ("SCREENSHOT", MediaKind.screenshot, "jpg")] {
                for f in list(camDir.appendingPathComponent(sub)) where f.pathExtension == ext {
                    let parsed = parseMediaName(f.deletingPathExtension().lastPathComponent)
                    let date = parsed?.1 ?? ((try? f.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? Date())
                    out.append(MediaItem(id: f.path, kind: kind, camera: cam, date: date, url: f,
                                         photo: kind == .screenshot ? f : nil, verdict: nil, size: size(f)))
                }
            }
        }
        return out
    }

    func loadSpan(_ m: MediaItem) {
        DispatchQueue.global(qos: .utility).async {
            guard let p = RecordingSegment.probe(m.url) else { return }
            DispatchQueue.main.async { self.spans[m.id] = (p.start, min(86400, p.start + p.duration)) }
        }
    }

    func loadDuration(_ m: MediaItem) {
        let asset = AVURLAsset(url: m.url)
        Task {
            if let d = try? await asset.load(.duration), d.seconds.isFinite {
                await MainActor.run { self.durations[m.id] = d.seconds }
            }
        }
    }

    /// Miniatura: foto dell'evento / screenshot, oppure un fotogramma della clip.
    func thumbnail(_ m: MediaItem, _ done: @escaping (NSImage?) -> Void) {
        if let t = thumbs.object(forKey: m.id as NSString) { done(t); return }
        DispatchQueue.global(qos: .utility).async {
            var img: NSImage?
            if let p = m.photo, let src = NSImage(contentsOf: p) {
                img = BrowserModel.downscale(src, 480)
            } else if m.kind == .clip {
                let gen = AVAssetImageGenerator(asset: AVURLAsset(url: m.url))
                gen.appliesPreferredTrackTransform = true
                gen.maximumSize = CGSize(width: 480, height: 270)
                if let cg = try? gen.copyCGImage(at: CMTime(seconds: 1, preferredTimescale: 600), actualTime: nil) {
                    img = NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
                }
            }
            DispatchQueue.main.async {
                if let i = img { self.thumbs.setObject(i, forKey: m.id as NSString) }
                done(img)
            }
        }
    }

    static func downscale(_ src: NSImage, _ w: CGFloat) -> NSImage {
        let h = w * src.size.height / max(src.size.width, 1)
        let out = NSImage(size: NSSize(width: w, height: h))
        out.lockFocus()
        src.draw(in: NSRect(x: 0, y: 0, width: w, height: h))
        out.unlockFocus()
        return out
    }

    /// Eventi della stessa camera nello stesso giorno (segni sulla linea del tempo delle registrazioni), accecamenti compresi.
    func events(camera: String, day: Date) -> [MediaItem] {
        items.filter { ($0.kind == .event || $0.kind == .blinding) && $0.camera == camera && Calendar.current.isDate($0.date, inSameDayAs: day) }
            .sorted { $0.date < $1.date }
    }

    /// Sposta nel Cestino (evento: filmato + foto). La registrazione di oggi e' in scrittura: non si tocca.
    func trash(_ m: MediaItem) -> String? {
        if m.kind == .recording && m.isToday { return L("La registrazione di oggi è ancora in scrittura.") }
        var urls = [m.url]
        if m.kind == .event || m.kind == .vehicle, let p = m.photo { urls.append(p) }
        if m.kind == .event, let d = eventDetailURL(m) { urls.append(d) }   // spezzone dell'obiettivo di dettaglio
        for u in urls {
            do { try FileManager.default.trashItem(at: u, resultingItemURL: nil) } catch { return error.localizedDescription }
        }
        let next = neighbor(1) ?? neighbor(-1)
        items.removeAll { $0.id == m.id }
        selection = next?.id
        return nil
    }
}

// ---------------------------------------------------------------- registrazioni continue: un tratto da guardare

/// Il file .ts del giorno non si apre con il lettore del Mac: si copia (senza ricomprimere) un tratto di 10 minuti
/// in un mp4 temporaneo, cancellato quando si cambia tratto o si chiude la finestra.
final class RecordingSegment {
    static let dir = FileManager.default.temporaryDirectory.appendingPathComponent("sentiavms-registrazioni", isDirectory: true)
    static let length: Double = 600

    static func cleanup() { try? FileManager.default.removeItem(at: dir) }

    /// Primo istante del file (secondi dalla mezzanotte: i tempi interni sono l'ora del giorno) e codifica video.
    static func probe(_ ts: URL) -> (start: Double, hevc: Bool, duration: Double)? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: ffprobePath())
        p.arguments = ["-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name:format=start_time,duration",
                       "-of", "json", ts.path]
        let out = Pipe(); p.standardOutput = out; p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return nil }
        let data = out.fileHandleForReading.readDataToEndOfFile(); p.waitUntilExit()
        guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        let fmt = obj["format"] as? [String: Any]
        let start = Double((fmt?["start_time"] as? String) ?? "") ?? 0
        let dur = Double((fmt?["duration"] as? String) ?? "") ?? 0
        let codec = ((obj["streams"] as? [[String: Any]])?.first?["codec_name"] as? String) ?? ""
        return (start, codec == "hevc", dur)
    }

    /// Tratto da `at` (secondi dalla mezzanotte). Ritorna l'mp4 e l'istante effettivo d'inizio.
    static func extract(_ ts: URL, at: Double) -> (URL, Double)? {
        guard let info = probe(ts) else { return nil }
        let from = max(info.start, at)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let out = dir.appendingPathComponent(UUID().uuidString + ".mp4")
        let p = Process()
        p.executableURL = URL(fileURLWithPath: ffmpegPath())
        var args = ["-hide_banner", "-loglevel", "error", "-y", "-ss", String(format: "%.2f", from - info.start), "-i", ts.path,
                    "-t", String(length), "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy"]
        if info.hevc { args += ["-tag:v", "hvc1"] }
        args += ["-movflags", "+faststart", out.path]
        p.arguments = args
        p.standardError = FileHandle.nullDevice; p.standardOutput = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return nil }
        p.waitUntilExit()
        guard p.terminationStatus == 0, (try? out.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0) ?? 0 > 0 else {
            try? FileManager.default.removeItem(at: out); return nil
        }
        return (out, from)
    }
}

/// Spezzone dell'obiettivo di dettaglio di un evento (dettaglio.py): EVENTS/DETTAGLIO/<stesso nome>, se c'e'.
/// Se il secondo obiettivo non ha inquadrato la persona il nome finisce con _NON_INQUADRATO (eventDetailMissed).
func eventDetailURL(_ m: MediaItem) -> URL? {
    guard m.kind == .event else { return nil }
    let dir = m.url.deletingLastPathComponent().appendingPathComponent("DETTAGLIO")
    let stem = m.url.deletingPathExtension().lastPathComponent
    for n in [m.url.lastPathComponent, stem + "_NON_INQUADRATO." + m.url.pathExtension] {
        let u = dir.appendingPathComponent(n)
        if FileManager.default.fileExists(atPath: u.path) { return u }
    }
    return nil
}

func eventDetailMissed(_ m: MediaItem) -> Bool {
    eventDetailURL(m)?.deletingPathExtension().lastPathComponent.hasSuffix("_NON_INQUADRATO") ?? false
}
