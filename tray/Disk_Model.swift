import SwiftUI

// «Spazio su disco» (progetto di Fable 5.2): tipi e calcoli.

/// Ordine = ordine mostrato; gli elenchi qui e il colore (Disk_View.swift) vanno tenuti con lo stesso numero di voci.
enum DiscoKind: Int, CaseIterable, Identifiable { case continui, eventi, veicoli, clip, screenshot
    var id: Int { rawValue }
    var title: String { [L("Filmati continui"), L("Eventi"), L("Eventi dei veicoli"), L("Clip salvate"), L("Screenshot")][rawValue] }
    var short: String { [L("Filmati continui"), L("Eventi"), L("Veicoli"), L("Clip"), L("Screenshot")][rawValue] }
    var icon: String { ["record.circle", "figure.walk", "car", "film", "camera"][rawValue] }
    /// Solo questi tipi (cartelle del giorno) vengono cancellati dalla pulizia automatica.
    var rotates: Bool { self == .continui || self == .eventi || self == .veicoli }
}

/// Byte e file di una telecamera, in un giorno, di un tipo.
struct DiscoEntry: Identifiable {
    let id = UUID(); let cam: String; let day: Date; let kind: DiscoKind; var bytes: Int64; var files: Int
    /// cosa spostare nel Cestino: file della registrazione continua, cartelle EVENTS e VEICOLI del giorno, singole clip/screenshot
    var urls: [URL] = []
}

struct DiscoCamera: Identifiable { var id: String { name }
    let name: String
    var group: String? = nil        // telecamera fisica (piu' obiettivi)
    var active = true               // sta registrando adesso
    var keepDays = 1                // giorni_conservazione (0 = solo oggi)
    var known = true                // false = cartella senza telecamera in elenco
}

struct DiscoScan {
    var cameras: [DiscoCamera] = []
    var entries: [DiscoEntry] = []
    var programBytes: Int64 = 0     // cartella del programma (mai toccata)
    var forensicBytes: Int64 = 0    // FORENSE/: archivio e prove dell'indagine; da soli si tolgono solo le prove dei non persona
    var investigationBytes: Int64 = 0  // di cui prove dell'indagine (FORENSE/indagine/prove): si eliminano dal foglio con i filtri
    var forensicRate = 0.0          // crescita media al giorno delle prove dell'indagine (FORENSE/indagine/prove/AAAA-MM-GG)
    var diskTotal: Int64 = 0, diskFree: Int64 = 0
    /// archivio dell'analisi su un altro disco (nil = sullo stesso disco delle registrazioni)
    var archive: DiscoArchiveDisk?
    var minFreeGB = 20.0
    var date = Date()
    var today: Date { Calendar.current.startOfDay(for: date) }

    func bytes(_ f: (DiscoEntry) -> Bool = { _ in true }) -> Int64 { entries.lazy.filter(f).reduce(0) { $0 + $1.bytes } }
    func files(_ f: (DiscoEntry) -> Bool = { _ in true }) -> Int { entries.lazy.filter(f).reduce(0) { $0 + $1.files } }
    var recordings: Int64 { bytes() }
    /// analisi forense sul disco delle registrazioni (0 se l'archivio sta su un altro disco)
    var forensicHere: Int64 { archive == nil ? forensicBytes : 0 }
    var other: Int64 { max(0, diskTotal - diskFree - recordings - programBytes - forensicHere) }
    var minFree: Int64 { Int64(minFreeGB * 1e9) }

    /// Consumo medio al giorno (byte) di una telecamera: media dei giorni interi presenti (al massimo gli ultimi 7);
    /// se c'e' solo oggi, oggi riportato a 24 ore. Solo i tipi che ruotano. `estimated` = stima dal solo giorno di oggi.
    func dailyRate(_ cam: String) -> (bytes: Double, estimated: Bool) {
        let mine = entries.filter { $0.cam == cam && $0.kind.rotates }
        var perDay: [Date: Int64] = [:]
        for e in mine where e.day < today { perDay[e.day, default: 0] += e.bytes }
        let last = perDay.keys.sorted().suffix(7)
        if !last.isEmpty { return (Double(last.reduce(0) { $0 + perDay[$1]! }) / Double(last.count), false) }
        let t = mine.filter { $0.day == today }.reduce(0) { $0 + $1.bytes }
        let frac = max(date.timeIntervalSince(today) / 86400, 1.0 / 24)
        return (Double(t) / frac, true)
    }

    /// Previsione giorno per giorno dello spazio libero (byte), con la pulizia automatica. Le prove dell'indagine
    /// crescono senza tetto (solo con almeno una telecamera accesa: l'indagine usa le camere in funzione).
    func forecast(days: Int = 60) -> DiscoForecast {
        var rate = 0.0, steady = 0.0, estimated = false
        let foro = cameras.contains(where: \.active) ? forensicRate : 0
        var perCam: [(cur: Double, rate: Double, cap: Double)] = []
        for c in cameras {
            let cur = Double(bytes { $0.cam == c.name && $0.kind.rotates })
            let r = c.active ? dailyRate(c.name) : (0, false)
            if r.0 > 0 && r.1 { estimated = true }
            let cap = c.active ? r.0 * Double(c.keepDays + 1) : 0      // a regime: oggi + i giorni conservati
            rate += r.0; steady += c.active ? cap : cur
            perCam.append((cur, r.0, cap))
        }
        let now = perCam.reduce(0) { $0 + $1.cur }
        var points: [(Int, Double)] = []; var hit: Int?; var byForensic = false
        for d in 0...days {
            let foot = perCam.reduce(0.0) { $0 + ($1.rate > 0 ? min(max($1.cur, $1.cap), $1.cur + $1.rate * Double(d)) : $1.cur) }
                + foro * Double(d)
            var free = Double(diskFree) - (foot - now)
            if free <= Double(minFree) {
                if hit == nil {
                    hit = d
                    // registrazioni gia' a regime quando si arriva al minimo: lo spazio finisce per le prove dell'indagine
                    byForensic = foro > 0 && perCam.allSatisfy { $0.rate <= 0 || $0.cur + $0.rate * Double(d) >= $0.cap }
                }
                free = min(Double(diskFree), Double(minFree))
            }
            points.append((d, free))
        }
        // spazio che le registrazioni possono usare, tolte le prove dell'indagine cresciute fino al minimo (o alla fine)
        let room = Double(diskFree - minFree) + now - foro * Double(hit ?? days)
        return DiscoForecast(ratePerDay: rate + foro, steady: steady, daysToLimit: hit, keptDays: rate > 0 ? max(0, room / rate - 1) : nil,
                             wanted: cameras.filter(\.active).map(\.keepDays).max() ?? 0, points: points, estimated: estimated,
                             forensicPerDay: foro, limitByForensic: byForensic)
    }
}

/// Disco dell'archivio dell'analisi, se diverso da quello delle registrazioni (cartella_analisi).
struct DiscoArchiveDisk {
    let path: String
    let name: String                // nome del disco nel Finder
    let total: Int64, free: Int64
}

struct DiscoForecast {
    let ratePerDay: Double          // byte al giorno, tutte le telecamere e le prove dell'indagine
    let steady: Double              // byte occupati a regime
    let daysToLimit: Int?           // fra quanti giorni si arriva allo spazio libero minimo (nil = mai)
    let keptDays: Double?           // giorni che il disco riesce davvero a contenere (al minimo, o fra 60 giorni)
    let wanted: Int                 // giorni di conservazione piu' alti fra le telecamere attive
    let points: [(Int, Double)]
    let estimated: Bool
    var forensicPerDay = 0.0        // di cui prove dell'indagine (crescono senza tetto)
    var limitByForensic = false     // al minimo per le prove dell'indagine (registrazioni gia' a regime)
}

// ---------------------------------------------------------------- formati

func discoNum(_ v: Double, _ dec: Int = 0) -> String {
    let f = NumberFormatter(); f.locale = Locale(identifier: currentInterfaceLanguage); f.numberStyle = .decimal
    f.minimumFractionDigits = dec; f.maximumFractionDigits = dec
    return f.string(from: v as NSNumber) ?? "\(v)"
}
/// Come il Finder: unita' decimali, una cifra sotto i 100.
func discoSize(_ b: Int64) -> String { discoSize(Double(b)) }
func discoSize(_ b: Double) -> String {
    if b < 1 { return "0 MB" }
    if b < 1e6 { return L("meno di 1 MB") }
    if b < 1e9 { return discoNum(b / 1e6) + " MB" }
    return discoNum(b / 1e9, b < 100e9 ? 1 : 0) + " GB"
}
func discoFiles(_ n: Int) -> String { n == 1 ? L("1 file") : L("%@ file", discoNum(Double(n))) }
func discoDays(_ n: Int) -> String { n == 1 ? L("1 giorno") : L("%lld giorni", n) }
func discoDay(_ d: Date, long: Bool = false) -> String {
    let c = Calendar.current
    if c.isDateInToday(d) { return L("oggi") }; if c.isDateInYesterday(d) { return L("ieri") }
    let f = DateFormatter(); f.locale = Locale(identifier: currentInterfaceLanguage); f.dateFormat = long ? "EEEE d MMMM" : "EEE d MMM"
    return f.string(from: d)
}
