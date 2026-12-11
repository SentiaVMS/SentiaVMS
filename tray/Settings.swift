// Finestra "Impostazioni…": modifica di tutto config.json con una form.
// Il file viene letto e riscritto mantenendo l'ordine delle chiavi e lo stesso formato di
// json.dumps(indent=2, ensure_ascii=False), cosi' resta leggibile e confrontabile anche a mano.
import AppKit
import SwiftUI

// ---------------------------------------------------------------- modello JSON ordinato

final class JNode: ObservableObject, Identifiable {
    enum Kind { case object, array, string, number, bool, null }
    let id = UUID()
    var key: String
    let kind: Kind
    @Published var children: [JNode]
    @Published var text: String      // stringa, o numero come testo
    @Published var flag: Bool

    init(key: String = "", kind: Kind, children: [JNode] = [], text: String = "", flag: Bool = false) {
        self.key = key; self.kind = kind; self.children = children; self.text = text; self.flag = flag
    }

    func child(_ k: String) -> JNode? { children.first { $0.key == k } }

    func copy(key: String? = nil) -> JNode {
        JNode(key: key ?? self.key, kind: kind, children: children.map { $0.copy() }, text: text, flag: flag)
    }
}

struct JSONError: Error, CustomStringConvertible { let description: String }

struct JParser {
    let b: [UInt8]
    var i = 0
    init(_ s: String) { b = Array(s.utf8) }

    mutating func ws() { while i < b.count, [0x20, 0x0A, 0x0D, 0x09].contains(b[i]) { i += 1 } }
    func fail(_ m: String) -> JSONError { JSONError(description: L("%@ (carattere %lld)", m, i)) }
    /// carattere attuale; a fine testo un errore (prima un file troncato chiudeva l'app)
    func peek() throws -> UInt8 {
        guard i < b.count else { throw fail(L("fine inattesa")) }
        return b[i]
    }

    mutating func parse() throws -> JNode {
        let v = try value(key: "")
        ws()
        if i != b.count { throw fail(L("testo in piu' dopo la fine")) }
        return v
    }

    mutating func value(key: String) throws -> JNode {
        ws()
        guard i < b.count else { throw fail(L("fine inattesa")) }
        switch b[i] {
        case UInt8(ascii: "{"):
            i += 1
            var kids: [JNode] = []
            ws()
            if try peek() == UInt8(ascii: "}") { i += 1; return JNode(key: key, kind: .object) }
            while true {
                ws()
                let k = try string()
                ws()
                guard try peek() == UInt8(ascii: ":") else { throw fail(L("manca ':'")) }
                i += 1
                kids.append(try value(key: k))
                ws()
                if try peek() == UInt8(ascii: ",") { i += 1; continue }
                if try peek() == UInt8(ascii: "}") { i += 1; break }
                throw fail(L("manca ',' o '}'"))
            }
            return JNode(key: key, kind: .object, children: kids)
        case UInt8(ascii: "["):
            i += 1
            var kids: [JNode] = []
            ws()
            if try peek() == UInt8(ascii: "]") { i += 1; return JNode(key: key, kind: .array) }
            while true {
                kids.append(try value(key: ""))
                ws()
                if try peek() == UInt8(ascii: ",") { i += 1; continue }
                if try peek() == UInt8(ascii: "]") { i += 1; break }
                throw fail(L("manca ',' o ']'"))
            }
            return JNode(key: key, kind: .array, children: kids)
        case UInt8(ascii: "\""):
            return JNode(key: key, kind: .string, text: try string())
        case UInt8(ascii: "t"): try lit("true"); return JNode(key: key, kind: .bool, flag: true)
        case UInt8(ascii: "f"): try lit("false"); return JNode(key: key, kind: .bool, flag: false)
        case UInt8(ascii: "n"): try lit("null"); return JNode(key: key, kind: .null)
        default:
            let s = i
            while i < b.count, "+-0123456789.eE".utf8.contains(b[i]) { i += 1 }
            guard i > s else { throw fail(L("valore non valido")) }
            return JNode(key: key, kind: .number, text: String(decoding: b[s..<i], as: UTF8.self))
        }
    }

    mutating func lit(_ w: String) throws {
        let u = Array(w.utf8)
        guard i + u.count <= b.count, Array(b[i..<i + u.count]) == u else { throw fail(L("valore non valido")) }
        i += u.count
    }

    mutating func hex4() throws -> UInt32 {
        guard i + 4 <= b.count, let v = UInt32(String(decoding: b[i..<i + 4], as: UTF8.self), radix: 16)
        else { throw fail(L("\\u non valido")) }
        i += 4
        return v
    }

    mutating func string() throws -> String {
        guard i < b.count, b[i] == UInt8(ascii: "\"") else { throw fail(L("attesa una stringa")) }
        i += 1
        var out: [UInt8] = []
        while true {
            guard i < b.count else { throw fail(L("stringa non chiusa")) }
            let c = b[i]; i += 1
            if c == UInt8(ascii: "\"") { break }
            if c != UInt8(ascii: "\\") { out.append(c); continue }
            guard i < b.count else { throw fail(L("stringa non chiusa")) }
            let e = b[i]; i += 1
            switch e {
            case UInt8(ascii: "n"): out.append(0x0A)
            case UInt8(ascii: "t"): out.append(0x09)
            case UInt8(ascii: "r"): out.append(0x0D)
            case UInt8(ascii: "b"): out.append(0x08)
            case UInt8(ascii: "f"): out.append(0x0C)
            case UInt8(ascii: "u"):
                var v = try hex4()
                if (0xD800..<0xDC00).contains(v), i + 6 <= b.count, b[i] == UInt8(ascii: "\\"), b[i + 1] == UInt8(ascii: "u") {
                    i += 2
                    let lo = try hex4()
                    guard (0xDC00..<0xE000).contains(lo) else { throw fail(L("\\u non valido")) }   // senza: sottrazione in negativo = crash
                    v = 0x10000 + ((v - 0xD800) << 10) + (lo - 0xDC00)
                }
                out += Array(String(Character(Unicode.Scalar(v) ?? "?")).utf8)
            default: out.append(e)
            }
        }
        return String(decoding: out, as: UTF8.self)
    }
}

/// Come json.dumps(indent=2, ensure_ascii=False).
func serialize(_ n: JNode, _ ind: Int = 0) -> String {
    let pad = String(repeating: "  ", count: ind), pad1 = String(repeating: "  ", count: ind + 1)
    switch n.kind {
    case .object:
        if n.children.isEmpty { return "{}" }
        return "{\n" + n.children.map { pad1 + quote($0.key) + ": " + serialize($0, ind + 1) }.joined(separator: ",\n") + "\n" + pad + "}"
    case .array:
        if n.children.isEmpty { return "[]" }
        return "[\n" + n.children.map { pad1 + serialize($0, ind + 1) }.joined(separator: ",\n") + "\n" + pad + "]"
    case .string: return quote(n.text)
    case .number: return n.text
    case .bool: return n.flag ? "true" : "false"
    case .null: return "null"
    }
}

func quote(_ s: String) -> String {
    var o = "\""
    for u in s.unicodeScalars {
        switch u {
        case "\"": o += "\\\""
        case "\\": o += "\\\\"
        case "\n": o += "\\n"
        case "\r": o += "\\r"
        case "\t": o += "\\t"
        case "\u{08}": o += "\\b"
        case "\u{0C}": o += "\\f"
        default:
            if u.value < 0x20 { o += String(format: "\\u%04x", u.value) } else { o.unicodeScalars.append(u) }
        }
    }
    return o + "\""
}

/// Numero scritto dall'utente (accetta la virgola) -> testo JSON; nil se non valido.
func normalizeNumber(_ s: String, wasInteger: Bool) -> String? {
    let t = s.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ",", with: ".")
    guard let d = Double(t), d.isFinite else { return nil }
    if !t.contains(".") && !t.lowercased().contains("e"), let i = Int(t) { return wasInteger ? String(i) : String(i) + ".0" }
    if d == d.rounded() && abs(d) < 1e15 && wasInteger { return String(Int(d)) }
    var r = String(d)
    if r.hasSuffix(".0") == false && !r.contains(".") && !r.contains("e") { r += ".0" }
    return r
}

// ---------------------------------------------------------------- etichette

let sectionTitles: [String: String] = [
    "eventi": L("Eventi e spezzoni"),
    "riconoscimento": L("Riconoscimento persone"),
    "verifica_vlm": L("Seconda verifica"),   // persona o animale: lo dice l'introduzione
    "oggetto_fisso": L("Filtro oggetto fisso"),
    "filtro_sfocati": L("Filtro sfocati (insetti)"),
    "notifiche_telegram": L("Notifiche Telegram"),
    "notifiche_alexa": L("Notifiche Alexa"),
    "allarme_tuya": L("Allarme (centrale)"),
    "azioni_tuya": L("Automazioni"),
    "tuya": "Tuya Cloud",
    "shelly": "Shelly Cloud",
    "simulazione_presenza": L("Simulazione presenza"),
    "log": L("Registro del programma"),
    "persone_note": L("Persone note"),
    "veicoli": L("Veicoli"),
    "indagine": L("Analisi dei comportamenti"),
]
let sectionIcons: [String: String] = [
    "eventi": "film.stack", "riconoscimento": "person.crop.rectangle", "persone_note": "person.2.badge.gearshape", "veicoli": "car", "indagine": "binoculars", "verifica_vlm": "checkmark.seal",
    "oggetto_fisso": "pin", "filtro_sfocati": "ladybug", "notifiche_telegram": "paperplane", "notifiche_alexa": "hifispeaker", "allarme_tuya": "bell.badge", "azioni_tuya": "lightbulb.2",
    "tuya": "cloud", "smart_life": "qrcode", "log": "doc.text", "shelly": "powerplug", "simulazione_presenza": "house.and.flag",
]

let fieldLabels: [String: String] = [
    "secondi_prima_rilevamento": L("Secondi prima del rilevamento"),
    "secondi_dopo_fine_rilevamento": L("Secondi dopo l'ultimo rilevamento"),
    "soglia_confidenza": L("Soglia di confidenza (0–1)"),
    "fotogrammi_conferma": L("Rilevamenti per aprire un evento"),
    "finestra_conferma_secondi": L("Tempo per contarli (s)"),
    "fotogrammi_al_secondo_analisi": L("Fotogrammi analizzati al secondo"),
    "altezza_minima_persona_px": L("Altezza minima persona (px)"),
    "durata_massima_secondi": L("Durata massima evento (s)"),
    "log_rilevamenti": L("Registro dettagliato"),
    "modello": L("Modello"),
    "dispositivo": L("Fai i calcoli con"),
    "tasselli": L("Tasselli (colonne, righe)"),
    "sovrapposizione_tasselli": L("Sovrapposizione tasselli (0–1)"),
    "tasselli_ogni_fotogrammi": L("Tasselli ogni N fotogrammi"),
    "attiva": L("Attiva", contesto: "voce"),
    "attivo": L("Attivo", contesto: "voce"),
    "fotogrammi_max": L("Voti massimi per evento"),
    "voti_persona_minimi": L("Voti \"persona\" necessari"),
    "intervallo_secondi": L("Intervallo minimo fra i voti (s)"),
    "eredita_conferma_secondi": L("Stessa persona se ricompare entro (s)"),
    "punteggio_massimo": L("Punteggio massimo"),
    "nitidezza_minima": L("Nitidezza minima"),
    "altezza_minima_px": L("Altezza minima riquadro (px)"),
    "sovrapposizione_minima": L("Quanto deve restare fermo (0–1)"),
    "numeri": L("Numeri di telefono"),
    "device_id": L("Identificativo Tuya"),
    "ip": L("Indirizzo IP"),
    "local_key": L("Chiave locale"),
    "versione_protocollo": L("Versione del protocollo"),
    "onvif": L("ONVIF (movimento PTZ)"),
    "porta": L("Porta"),
    "profilo": L("Profilo"),
    "velocita": L("Velocità"),
    "endpoint": L("Regione dell'account"),
    "client_id": "Access ID",
    "secret": "Access Secret",
    "cartella_registrazioni": L("Cartella registrazioni"),
    "cartella_analisi": L("Cartella dell'analisi"),
    "giorni_conservazione_predefiniti": L("Giorni di conservazione predefiniti"),
    "spazio_libero_minimo_gb": L("Spazio libero minimo (GB)"),
    "ore_conservazione": L("Conserva il registro per"),
    "nome": L("Nome"),
    "url": L("Indirizzo RTSP"),
    "registrazione_continua": L("Registrazione continua"),
    "giorni_conservazione": L("Giorni di conservazione"),
    "riconoscimento_persone": L("Riconoscimento persone"),
    "riconoscimento_veicoli": L("Riconosci auto, moto e furgoni"),
    "notifica_telegram": L("Notifica Telegram"),
    "notifica_alexa": L("Notifica Alexa"),
    "mostra_foto": L("Mostra la foto sugli Echo Show"),
    "frase": L("Frase dell'annuncio"),
    "cloudflare_r2": L("Spazio per le foto (Cloudflare R2)"),
    "account_id": "Account ID",
    "access_key_id": "Access Key ID",
    "secret_access_key": "Secret Access Key",
    "bucket": L("Nome del bucket"),
    "bot_token": L("Codice del bot"),
    "utenti": L("Chi riceve le notifiche"),
    "solo_persone_confermate": L("Solo persone confermate dalla seconda verifica"),
    "intervallo_minimo_foto_secondi": L("Intervallo minimo fra le foto (s)"),
    "comandi_telecamere": L("Telecamere che si possono accendere e spegnere dal bot"),
    "allarme_intrusione": L("Allarme intrusione"),
    "input_args": L("Argomenti di ingresso ffmpeg (prova)"),
    "ffmpeg": L("Percorso di ffmpeg"),
    "_nota": L("Nota"),
    "_nota_tecnica": L("Nota tecnica"),
    "attivo_allarme": L("Attivo", contesto: "voce"),
    "modalita_prova": L("Modalità prova (non invia l'SOS)"),
    "solo_se_centrale_armata": L("Solo se la centrale è armata"),
    "conferma_da_telegram": L("Suona solo se confermato da Telegram"),
    "ritardo_secondi": L("Ritardo prima dell'SOS (s)"),
    "intervallo_minimo_minuti": L("Intervallo minimo fra due SOS (min)"),
    "annulla_da_telegram": L("Annulla da Telegram"),
    "azioni": L("Elenco delle azioni"),
    "pausa_dopo_annulla_minuti": L("Pausa dopo un annullamento (min)"),
    "azioni_tuya": L("Automazioni"),
    "codice_utente": L("Codice utente"),
    "auth_key": L("Chiave di autorizzazione cloud"),
    "server_uri": L("Indirizzo del server"),
    "nome_app": L("Nome nell'app"),
    "resta_attiva_con_allarme": L("Resta attiva con allarme confermato"),
    "inizio": L("Inizio della serata"),
    "minuti_dopo_tramonto": L("Minuti dopo il tramonto"),
    "fine": L("Fine della serata"),
    "variazione_casuale_minuti": L("Variazione casuale"),
    "mattina": L("Anche al mattino (se è buio)"),
    "mattina_inizio": L("Mattino: dalle"),
    "mattina_fine": L("Mattino: alle"),
    "massimo_accese_insieme": L("Stanze accese insieme al massimo"),
    "latitudine": L("Latitudine di casa"),
    "longitudine": L("Longitudine di casa"),
    "luci_su_intrusione": L("Luci quando c'è un estraneo"),
    "minuti_luci_intrusione": L("Luci accese per"),
    "avvisi_telegram": L("Avvisi su Telegram"),
]
let secretKeys: Set<String> = ["secret", "local_key", "client_id", "bot_token", "auth_key", "codice_utente", "token", "access_key_id", "secret_access_key"]

func label(_ k: String) -> String { fieldLabels[k] ?? L(k.replacingOccurrences(of: "_", with: " ").capitalized) }

// ---------------------------------------------------------------- ricerca nelle Impostazioni (26/11)

extension Notification.Name {
    /// testo della ricerca cambiato (oggetto: String): le «Avanzate» aperte controllano se contengono la voce
    static let settingsSearchChanged = Notification.Name("SentiaVMS.settingsSearchChanged")
}

/// Pagine della barra laterale che non sono sezioni del file.
let settingsAppPages: Set<String> = ["avvisi", "prestazioni", "programmazioni", "spazio", "generale", "mcp"]

/// Parole che la ricerca trova anche se non sono nel titolo di una voce (pagine dell'app, voci disegnate a parte).
private let settingsSearchKeywords: [String: String] = [
    "avvisi": L("prontezza avvisi notifiche cosa manca"),
    "prestazioni": L("processore CPU GPU memoria temperatura rete consumo"),
    "programmazioni": L("orari giorni notte giorno programmazione interrompi"),
    "spazio": L("disco spazio libero conserva cancella libera spazio prove dell'indagine cestino"),
    "mcp": L("server MCP assistente AI Claude intelligenza artificiale codice di accesso token collegare analisi dati"),
    "generale": L("località casa alba tramonto cartella registrazioni app background finestra chiudi esci accesso avvio login"),
    "eventi": L("pausa fra due notifiche invia notifiche Estraneo nella proprietà Telecamera accecata o oscurata spezzone"),
    "notifiche_telegram": L("bot destinatari utenti permessi vicini famiglia comandi messaggio di prova verifica"),
    "notifiche_alexa": L("Echo Voice Monkey annuncio foto Cloudflare"),
    "allarme_tuya": L("centrale sirena SOS conto alla rovescia"),
    "azioni_tuya": L("interruttori dispositivi Shelly Tuya"),
    "simulazione_presenza": L("luci stanze sera quando"),
    "persone_note": L("familiari riconosciuti silenzio"),
]
/// Voci della scheda della telecamera disegnate a parte (sezioni, aree, protezione).
private let cameraSearchKeywords = L("telecamera indirizzo password modello posizione interna esterna obiettivo principale dettaglio ")
    + L("aree dentro fuori proprietà disegna notifiche Telegram Alexa Allarme Automazioni protezione dell'inquadratura HLC ")
    + L("alte luci accecamento movimento PTZ inseguimento avvio dell'analisi quando analizzare filtro nebbia prova collegamento")
/// Sezioni con voci nascoste che pero' si vedono in un altro modo (frasi, eventi che inviano notifiche).
private let searchShownHidden: Set<String> = ["eventi", "verifica_vlm"]

/// Parole cercate (vuoto = nessuna ricerca).
func settingsSearchWords(_ q: String) -> [String] {
    q.split(whereSeparator: { $0.isWhitespace }).map(String.init)
}

/// Il testo contiene tutte le parole (senza badare a maiuscole e accenti).
func searchMatches(_ text: String, _ words: [String]) -> Bool {
    !words.isEmpty && words.allSatisfy { text.localizedStandardContains($0) }
}

/// Testo in cui cercare per una pagina: titolo, introduzione, titoli e spiegazioni delle voci visibili (anche avanzate).
func settingsPageSearchText(_ k: String, root: JNode) -> String {
    var parts: [String] = []
    switch k {
    case "avvisi": parts.append(alertsSummaryTitle)
    case "prestazioni": parts.append(L("Prestazioni"))
    case "programmazioni": parts.append(L("Programmazioni"))
    case "spazio": parts.append(L("Spazio su disco"))
    case "generale": parts.append(L("Generale"))
    case "mcp": parts.append(L("Server MCP"))
    default: parts.append(sectionTitles[k] ?? label(k))
    }
    if let i = sectionIntros[k] { parts.append(i) }
    if let w = settingsSearchKeywords[k] { parts.append(w) }
    let hidden = searchShownHidden.contains(k) ? [] : (hiddenKeys[k] ?? [])
    let fields: [JNode] = k == "generale" ? root.children.filter { $0.kind != .object && !["telecamere", "cameras", "programmazioni"].contains($0.key) }
        : (root.child(k)?.kind == .object ? root.child(k)!.children : [])
    let ctx = k == "generale" ? "" : k
    for f in fields where !f.key.hasPrefix("_") && !hidden.contains(f.key) {
        parts.append(shownTitle(ctx, f.key))
        if let h = helpText(ctx, f.key) { parts.append(h) }
    }
    if !ctx.isEmpty {   // spiegazioni di voci annidate della sezione (non quelle nascoste)
        for (key, h) in helpTexts where key.hasPrefix(ctx + ".") {
            let first = key.dropFirst(ctx.count + 1).split(separator: ".").first.map(String.init) ?? ""
            if !hidden.contains(first) { parts.append(h) }
        }
    }
    return parts.joined(separator: "\n")
}

func settingsPageMatchesSearch(_ k: String, root: JNode, _ words: [String]) -> Bool {
    searchMatches(settingsPageSearchText(k, root: root), words)
}

/// Testo comune a tutte le schede delle telecamere (calcolato una volta: non dipende dal file).
private let cameraSearchText: String = {
    var parts = [cameraSearchKeywords]
    for (key, h) in helpTexts where key.hasPrefix("telecamera.") {
        parts.append(h); parts.append(fieldTitle("telecamera", String(key.dropFirst("telecamera.".count))))
    }
    for (key, t) in contextLabels where key.hasPrefix("telecamera.") { parts.append(t) }
    for k in Array(virtualCameraFields.keys) + Array(virtualCameraNumbers) { if let t = nestedFieldTitle(k) { parts.append(t) } }
    return parts.joined(separator: "\n")
}()

/// Una telecamera compare fra i risultati se il nome contiene le parole, o se le parole sono di una voce della scheda.
func cameraMatchesSearch(_ cam: JNode, _ words: [String]) -> Bool {
    let name = cam.child("nome")?.text ?? cam.child("name")?.text ?? ""
    let own = cam.children.map { shownTitle("telecamera", $0.key) }.joined(separator: "\n")
    return searchMatches(name + "\n" + own + "\n" + cameraSearchText, words)
}

// ---------------------------------------------------------------- stato della finestra

final class SettingsModel: ObservableObject {
    let path: URL
    @Published var root: JNode
    @Published var selection: String? = "generale"
    /// parte della scheda della telecamera da mostrare all'apertura (chiave di cameraPartAnchors: «aree», «protezione»,
    /// «avvio_analisi»…): la scheda ci scorre e la azzera. Si imposta insieme a selection = "cam:…".
    @Published var focusPart: String?
    /// testo del campo «Cerca un'impostazione» (barra laterale); vuoto = barra di sempre
    @Published var searchQuery = ""
    @Published var error: String?
    var originalText: String
    let trailingNewline: Bool

    init(path: URL) throws {
        self.path = path
        let text = try String(contentsOf: path, encoding: .utf8)
        var p = JParser(text)
        root = try p.parse()
        originalText = text
        trailingNewline = text.hasSuffix("\n")
        guard root.kind == .object else { throw JSONError(description: L("config.json non e' un oggetto JSON")) }
        rememberNames()
    }

    // ------------------------------------------------ nomi delle telecamere (rinomina)

    /// Nome di ogni telecamera com'e' nel file (per id del nodo): serve a riconoscere una telecamera rinominata.
    private var savedNames: [UUID: String] = [:]

    func rememberNames() {
        var m: [UUID: String] = [:]
        for c in cameras?.children ?? [] { if let n = c.child("nome")?.text { m[c.id] = n } }
        savedNames = m
    }

    /// Telecamere rinominate rispetto al file: nome vecchio -> nuovo. Per gli obiettivi EZVIZ anche il nome della
    /// telecamera fisica, che negli elenchi (destinatari Telegram, programmazioni) compare senza l'obiettivo.
    func cameraRenames() -> (full: [(String, String)], map: [String: String]) {
        var full: [(String, String)] = [], map: [String: String] = [:]
        for c in cameras?.children ?? [] {
            guard let old = savedNames[c.id], let new = c.child("nome")?.text, old != new, !new.isEmpty else { continue }
            full.append((old, new)); map[old] = new
            let ob = cameraBaseName(old), nb = cameraBaseName(new)
            if ob != old && nb != new && ob != nb && map[ob] == nil { full.append((ob, nb)); map[ob] = nb }
        }
        // gli obiettivi della stessa camera rinominata danno la stessa coppia fisica: una sola riga
        var seen = Set<String>()
        return (full.filter { seen.insert($0.0).inserted }, map)
    }

    /// Elenchi di nomi di telecamere fuori dalle telecamere (destinatari Telegram, programmazioni, analisi
    /// giornaliera, comandi del bot) che contengono un nome rinominato: (dove, elenco).
    func renameTargets(_ map: [String: String]) -> [(String, JNode)] {
        var out: [(String, JNode)] = []
        func walk(_ n: JNode, _ place: String) {
            for c in n.children {
                if c.kind == .array && ["telecamere", "comandi_telecamere"].contains(c.key) {
                    if c.children.contains(where: { $0.kind == .string && map[$0.text] != nil }) {
                        out.append((place + (c.key == "comandi_telecamere" ? L(" (comandi del bot)") : ""), c))
                    }
                } else if c.kind == .object || c.kind == .array {
                    let who = c.child("utente")?.text ?? c.child("nome")?.text
                    walk(c, who.map { place + " › " + $0 } ?? place)
                }
            }
        }
        for s in root.children where !["telecamere", "cameras"].contains(s.key) && (s.kind == .object || s.kind == .array) {
            walk(s, s.key == "programmazioni" ? L("Programmazioni") : (sectionTitles[s.key] ?? label(s.key)))
        }
        return out
    }

    /// Prima di salvare una telecamera rinominata: spiega cosa cambia e cosa resta col nome vecchio. Alla conferma
    /// aggiorna da solo gli elenchi delle impostazioni (solo nomi uguali, mai per prefisso). Restituisce come rimettere
    /// gli elenchi com'erano, se poi la scrittura non riesce (cosi' la domanda successiva dice il vero).
    func confirmRenames() throws -> () -> Void {
        let r = cameraRenames()
        guard !r.full.isEmpty else { return {} }
        let targets = renameTargets(r.map)
        // obiettivi di una telecamera rinominata: basta il nome della telecamera
        let shown = r.full.filter { cameraBaseName($0.0) == $0.0 || r.map[cameraBaseName($0.0)] == nil }
        let a = NSAlert()
        a.messageText = shown.count == 1 ? L("Rinominare «%@» in «%@»?", shown[0].0, shown[0].1)
            : L("Rinominare queste telecamere?") + "\n" + shown.map { "«\($0.0)» → «\($0.1)»" }.joined(separator: "\n")
        var t: [String] = []
        if targets.isEmpty {
            t.append(L("Nessun altro elenco delle impostazioni usa questo nome."))
        } else {
            t.append(L("Aggiorno da solo il nome anche qui:"))
            t += targets.map { "• " + $0.0 }
        }
        t.append("")
        t.append(L("Restano col nome vecchio:"))
        t.append(L("• gli oggetti fermi già imparati dalla memoria della scena: la telecamera li reimpara da capo (quelli insegnati a mano vanno insegnati di nuovo) e nel frattempo possono tornare falsi allarmi su quegli oggetti;"))
        t.append(L("• le registrazioni già fatte, nella cartella col nome vecchio, che non viene più cancellata per età (solo se manca spazio sul disco): toglila da «Spazio su disco» quando non serve più (le nuove vanno in una cartella col nome nuovo);"))
        t.append(L("• l'archivio dell'analisi forense, la disposizione della Live view e il profilo letto dalla telecamera (si rilegge da solo)."))
        a.informativeText = t.joined(separator: "\n")
        a.addButton(withTitle: L("Rinomina e salva"))
        a.addButton(withTitle: L("Annulla"))
        guard a.runModal() == .alertFirstButtonReturn else {
            throw JSONError(description: L("Salvataggio annullato: il file non è stato cambiato."))
        }
        var before: [(JNode, [JNode], [String])] = []
        for (_, list) in targets {
            before.append((list, list.children, list.children.map(\.text)))
            var names: [String] = []
            for n in list.children where n.kind == .string {
                n.text = r.map[n.text] ?? n.text
                if names.contains(n.text) { n.text = "" } else { names.append(n.text) }   // doppioni dopo la rinomina
            }
            list.children.removeAll { $0.kind == .string && $0.text.isEmpty }
            list.objectWillChange.send()
        }
        return {
            for (list, kids, texts) in before {
                for (n, t) in zip(kids, texts) { n.text = t }
                list.children = kids
                list.objectWillChange.send()
            }
        }
    }

    // ------------------------------------------------ dati per le schede delle telecamere (AnalysisStart.swift)

    /// Telecamere su cui spegnere il rilevamento Tuya (134/170) dopo il salvataggio: il comando parte solo se la
    /// scelta «Sempre» viene salvata (buttando le modifiche la camera resta com'era).
    var pendingDetectionOff: Set<String> = []
    /// Stato dell'inseguimento letto dalla camera (nome -> valore, ora della lettura), per non rileggerlo a ogni pagina.
    var trackingState: [String: (Bool?, Date)] = [:]
    private var savedRootCache: (text: String, root: JNode)?

    /// La telecamera e' salvata com'e' a video (stesso nome e indirizzo): gli script che la cercano per nome nel file
    /// vedono gli stessi dati.
    func savedCameraMatches(_ cam: JNode) -> Bool {
        if savedRootCache?.text != originalText {
            var p = JParser(originalText)
            guard let r = try? p.parse() else { return false }
            savedRootCache = (originalText, r)
        }
        guard let saved = savedRootCache?.root else { return false }
        let name = cam.child("nome")?.text, url = cam.child("url")?.text
        return (saved.child("telecamere") ?? saved.child("cameras"))?.children
            .contains { $0.child("nome")?.text == name && $0.child("url")?.text == url } ?? false
    }

    var cameras: JNode? { root.child("telecamere") ?? root.child("cameras") }
    var sections: [JNode] { root.children.filter { $0.kind == .object && !$0.key.hasPrefix("_") } }
    /// versione_impostazioni: tecnica (conversione alla versione 2), non si mostra ma resta nel file
    var generalFields: [JNode] { root.children.filter { $0.kind != .object && !["telecamere", "cameras", "programmazioni", "versione_impostazioni", "radici_precedenti"].contains($0.key) } }

    /// Controlla i numeri (e gli orari che il servizio legge come HH:MM) e restituisce il testo da salvare, o un
    /// errore leggibile.
    func render() -> Result<String, JSONError> {
        var bad: [String] = []
        var badTimes: [String] = []
        if let ind = root.child("indagine") {
            // un orario scritto «9.30» bloccava ogni mattina l'elaborazione della giornata
            func checkTime(_ n: JNode, _ title: String) {
                n.text = n.text.trimmingCharacters(in: .whitespaces)
                if n.kind != .string || n.text.range(of: hhmmPattern, options: .regularExpression) == nil { badTimes.append(title) }
            }
            let sec = sectionTitles["indagine"] ?? "indagine"
            if let o = ind.child("ora_elaborazione") { checkTime(o, sec + " › " + fieldTitle("indagine", "ora_elaborazione")) }
            if let nf = ind.child("notte_fonda"), nf.kind == .array {
                let title = sec + " › " + fieldTitle("indagine", "notte_fonda")
                if nf.children.count != 2 { badTimes.append(title + L(" (servono due orari: dalle, alle)")) }
                else { nf.children.forEach { checkTime($0, title) } }
            }
        }
        func check(_ n: JNode, _ where_: String) {
            if n.kind == .string && secretKeys.contains(n.key) {
                n.text = n.text.trimmingCharacters(in: .whitespacesAndNewlines)  // chiavi incollate con un a capo
            }
            if n.kind == .number {
                let wasInt = !n.text.contains(".") && !n.text.lowercased().contains("e")
                if let v = normalizeNumber(n.text, wasInteger: wasInt) { n.text = v } else { bad.append(where_) }
            }
            for c in n.children { check(c, where_.isEmpty ? label(c.key) : where_ + " › " + (c.key.isEmpty ? L("elemento") : label(c.key))) }
        }
        check(root, "")
        var msg: [String] = []
        if !bad.isEmpty { msg.append(L("Numeri non validi:") + "\n" + bad.joined(separator: "\n")) }
        if !badTimes.isEmpty { msg.append(L("Orari non validi (scrivili come 09:30):") + "\n" + badTimes.joined(separator: "\n")) }
        if !msg.isEmpty { return .failure(JSONError(description: msg.joined(separator: "\n\n"))) }
        return .success(serialize(root) + (trailingNewline ? "\n" : ""))
    }

    /// Le modifiche non ancora salvate, in parole («notifiche_telegram.attiva: false -> true»), per l'assistente in
    /// colonna: gli strumenti leggono il file, quindi senza questo non le vedrebbe. Valori segreti mai scritti.
    func unsavedChanges(limit: Int = 25) -> [String] {
        guard let a = (try? JSONSerialization.jsonObject(with: Data(originalText.utf8))) as? [String: Any],
              let b = (try? JSONSerialization.jsonObject(with: Data(serialize(root).utf8))) as? [String: Any] else { return [] }
        var out: [String] = []
        func show(_ key: String, _ v: Any?) -> String {
            guard let v else { return "(assente)" }
            if secretKeys.contains(key) { return "(valore riservato)" }
            if v is [String: Any] || v is [Any] { return "(…)" }
            if let n = v as? NSNumber, CFGetTypeID(n) == CFBooleanGetTypeID() { return n.boolValue ? "true" : "false" }
            let s = "\(v)"
            return String((s.contains("://") ? maskedURL(s).masked : s).prefix(80))
        }
        func walk(_ path: String, _ key: String, _ x: Any?, _ y: Any?) {
            guard out.count < limit else { return }
            if let dx = x as? [String: Any], let dy = y as? [String: Any] {
                for k in Set(dx.keys).union(dy.keys).sorted() where !k.hasPrefix("_") { walk(path.isEmpty ? k : path + "." + k, k, dx[k], dy[k]) }
            } else if let ax = x as? [Any], let ay = y as? [Any], ax.count == ay.count {
                for i in ax.indices {
                    let name = ((ay[i] as? [String: Any])?["nome"] as? String).map { "«\($0)»" } ?? "\(i + 1)"
                    walk(path + "[" + name + "]", key, ax[i], ay[i])
                }
            } else if !((x as? NSObject)?.isEqual(y) ?? (y == nil)) {
                out.append("\(path): \(show(key, x)) -> \(show(key, y))")
            }
        }
        walk("", "", a, b)
        return out
    }

    var dirty: Bool {
        // confronto senza normalizzare (non modifica i campi mentre l'utente scrive)
        !pendingFolders.isEmpty || serialize(root) + (trailingNewline ? "\n" : "") != originalText
    }

    // ------------------------------------------------ cartelle (FolderMove.swift)

    /// Cartelle scelte e non ancora salvate ("registrazioni" / "analisi" -> percorso completo). Fuori dall'albero: al
    /// «Salva» non si scrivono, parte lo spostamento (sposta_cartelle.py), che cambia il config da solo alla fine.
    @Published var pendingFolders: [String: String] = [:]

    func chooseFolder(_ kind: String, _ path: String) {
        let p = folderPath(path), f = configuredFolders(root)
        let now = kind == "analisi" ? (f.analysis ?? f.recordings + "/FORENSE") : f.recordings
        pendingFolders[kind] = p == now ? nil : p
    }

    /// Config cambiato da fuori solo nelle cartelle (spostamento finito) mentre qui ci sono modifiche in sospeso: le
    /// cartelle nuove entrano nell'albero e il file diventa quello di riferimento, le altre modifiche restano.
    /// false = il file e' cambiato anche in altro (si chiede di ricaricare, come sempre).
    private static let folderKeys = ["cartella_registrazioni", "output_dir", "cartella_analisi", "radici_precedenti"]
    func onlyFoldersChanged(_ onDisk: String) -> JNode? {
        var p1 = JParser(originalText), p2 = JParser(onDisk)
        guard let a = try? p1.parse(), let b = try? p2.parse() else { return nil }
        SettingsModel.copyFolderKeys(from: b, to: a)
        return serialize(a) + (trailingNewline ? "\n" : "") == onDisk ? b : nil
    }
    static func copyFolderKeys(from b: JNode, to a: JNode) {
        for k in folderKeys {
            let nb = b.child(k)
            if let i = a.children.firstIndex(where: { $0.key == k }) {
                if let nb { a.children[i] = nb.copy() } else { a.children.remove(at: i) }
            } else if let nb { a.children.append(nb.copy()) }
        }
    }

    /// Butta le modifiche non salvate. Restituisce la voce selezionata corrispondente nel nuovo albero
    /// (le telecamere sono indicate per id, che cambia rileggendo).
    func revert(mapping sel: String?) -> String? {
        var mapped = sel
        pendingDetectionOff = []
        pendingFolders = [:]
        if let s = sel, s.hasPrefix("cam:"), let i = cameras?.children.firstIndex(where: { "cam:" + $0.id.uuidString == s }) {
            mapped = nil
            var p = JParser(originalText)
            if let r = try? p.parse() {
                root = r
                rememberNames()
                if let c = cameras?.children[safe: i] { mapped = "cam:" + c.id.uuidString }
            }
            return mapped ?? "generale"
        }
        var p = JParser(originalText)
        if let r = try? p.parse() { root = r; rememberNames() }
        return mapped
    }

    /// File cambiato da un altro programma (bot Telegram, menu della barra, sorveglianza.py) con modifiche non salvate qui.
    @Published var changedOnDisk = false
    /// Avviso breve dopo un aggiornamento automatico dal file.
    @Published var reloadNotice: String?

    /// Ricontrollato ogni secondo: se il file e' cambiato fuori dalla finestra, senza modifiche in sospeso qui la finestra
    /// si aggiorna da sola (es. telecamere accese dal bot); con modifiche in sospeso lo segnala e lascia scegliere.
    func checkDisk() {
        guard let onDisk = try? String(contentsOf: path, encoding: .utf8), onDisk != originalText else {
            if changedOnDisk { changedOnDisk = false }
            return
        }
        guard (try? { var p = JParser(onDisk); return try p.parse() }()) != nil else { return }  // file a meta' scrittura
        let foldersOnly = onlyFoldersChanged(onDisk)
        if dirty {
            if let disk = foldersOnly {
                // spostamento finito mentre si modificava altro: le modifiche restano, le cartelle si aggiornano
                SettingsModel.copyFolderKeys(from: disk, to: root)
                originalText = onDisk
                changedOnDisk = false
                root.objectWillChange.send(); objectWillChange.send()
            } else if !changedOnDisk { changedOnDisk = true }
            if foldersOnly == nil { return }
        } else {
            reloadFromDisk(onDisk)
        }
        reloadNotice = foldersOnly != nil
            ? L("Spostamento finito: i dati sono nella cartella nuova, che ora è in uso")
            : L("Impostazioni aggiornate: sono state cambiate da un altro programma (per esempio dal bot Telegram)")
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) { [weak self] in self?.reloadNotice = nil }
    }

    /// Rilegge il file (le modifiche non salvate qui vanno perse), restando sulla stessa pagina.
    func reloadFromDisk(_ text: String? = nil) {
        guard let t = text ?? (try? String(contentsOf: path, encoding: .utf8)) else { return }
        // la voce selezionata va calcolata sull'albero attuale, prima di cambiare il testo
        let sel = selection
        var idx: Int?
        if let s = sel, s.hasPrefix("cam:") { idx = cameras?.children.firstIndex { "cam:" + $0.id.uuidString == s } }
        var p = JParser(t)
        guard let r = try? p.parse() else { return }
        originalText = t
        root = r
        rememberNames()
        resetConnectionChecks()
        pendingDetectionOff = []
        if let i = idx { selection = cameras?.children[safe: i].map { "cam:" + $0.id.uuidString } ?? "generale" }
        changedOnDisk = false
        pendingFolders = [:]
        objectWillChange.send()
    }

    /// Titolo della voce selezionata, per le domande.
    func pageTitle(_ sel: String?) -> String {
        let s = sel ?? "generale"
        if s.hasPrefix("sec:") { let k = String(s.dropFirst(4)); return sectionTitles[k] ?? label(k) }
        if s.hasPrefix("cam:") { return cameras?.children.first { "cam:" + $0.id.uuidString == s }?.child("nome")?.text ?? L("Telecamera") }
        return s == "prestazioni" ? L("Prestazioni") : s == "spazio" ? L("Spazio su disco") : s == "programmazioni" ? L("Programmazioni")
            : s == "avvisi" ? L("Cosa ti avvisa") : s == "iniziare" ? L("Per iniziare") : s == "mcp" ? L("Server MCP") : L("Generale")
    }

    func save() throws {
        let changedElsewhere = L("Le impostazioni sono state cambiate da un altro programma (per esempio dal bot Telegram) mentre questa finestra era aperta. Usa «Ricarica…» in basso per vedere quelle attuali.")
        // numeri, orari e file cambiato da fuori prima della domanda sulla rinomina
        if case .failure(let e) = render() { throw e }
        if let onDisk = try? String(contentsOf: path, encoding: .utf8), onDisk != originalText {
            throw JSONError(description: changedElsewhere)
        }
        let renames = cameraRenames().map       // nome salvato -> nuovo, per lo spegnimento rimandato del rilevamento
        let undoRenames = try confirmRenames()  // telecamera rinominata: conferma e aggiorna gli altri elenchi
        var written = false
        defer { if !written { undoRenames() } } // scrittura non riuscita: elenchi come prima
        let text: String
        switch render() {
        case .failure(let e): throw e
        case .success(let t): text = t
        }
        var check = JParser(text)
        _ = try check.parse()
        let fm = FileManager.default
        let dir = path.deletingLastPathComponent()
        // stesso lock di sorveglianza.py (bot e barra): controllo e scrittura senza che un altro scriva in mezzo
        let fd = open(dir.appendingPathComponent(".sorveglianza.lock").path, O_WRONLY | O_CREAT, 0o600)
        if fd >= 0 {
            var locked = false
            for _ in 0..<20 {
                if flock(fd, LOCK_EX | LOCK_NB) == 0 { locked = true; break }
                usleep(100_000)
            }
            guard locked else {
                close(fd)
                throw JSONError(description: L("Le impostazioni sono in uso da un altro programma (per esempio il bot Telegram): riprova fra qualche secondo."))
            }
        }
        defer { if fd >= 0 { flock(fd, LOCK_UN); close(fd) } }
        if let onDisk = try? String(contentsOf: path, encoding: .utf8), onDisk != originalText {
            throw JSONError(description: changedElsewhere)
        }
        let backup = dir.appendingPathComponent("config.json.bak")
        try? fm.removeItem(at: backup)
        try? fm.copyItem(at: path, to: backup)
        try? fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: backup.path)
        let tmp = dir.appendingPathComponent(".config.json.\(getpid()).tmp")   // proprio di questo programma
        defer { try? fm.removeItem(at: tmp) }   // resta solo se la scrittura si e' fermata a meta'
        try text.write(to: tmp, atomically: false, encoding: .utf8)
        try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: tmp.path)
        _ = try fm.replaceItemAt(path, withItemAt: tmp)
        written = true
        try? fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: path.path)
        originalText = text
        // cartelle cambiate: lo spostamento parte ora (controllo, poi in sottofondo); la cartella nel config la cambia
        // lo script alla fine, quindi non resta niente in sospeso qui
        let moves = pendingFolders.map { (kind: $0.key, path: $0.value) }
        pendingFolders = [:]
        if !moves.isEmpty { FolderMover.shared.request(moves) }
        setUnsavedMarker(false)
        // Generale › «Apri l'app all'accesso al Mac»: vale subito (file dell'agente dell'accesso)
        if let e = applyLoginItem(appSetting(.login, root)) {
            DispatchQueue.main.async {
                let a = NSAlert()
                a.messageText = L("Apertura all'accesso non cambiata")
                a.informativeText = L("Le impostazioni sono salvate, ma non sono riuscito a cambiare l'apertura dell'app all'accesso al Mac.") + "\n" + L("Dettagli: %@", e)
                a.runModal()
            }
        }
        rememberNames()
        resetConnectionChecks()   // credenziali Tuya/Shelly o centrale forse cambiate: si ricontrolla alla prossima visita
        objectWillChange.send()
        // rilevamento sulla camera spento solo ora che «Sempre» e' salvato (e solo se e' ancora la scelta salvata)
        let off = pendingDetectionOff
        pendingDetectionOff = []
        for old in off {
            let name = renames[old] ?? old   // camera rinominata nello stesso salvataggio
            guard let c = cameras?.children.first(where: { $0.child("nome")?.text == name }) else {
                SettingsModel.detectionOffFailed(name, L("la telecamera non si trova più con questo nome nelle impostazioni"))
                continue
            }
            guard c.child("avvio_analisi")?.child("solo_su_evento")?.flag == false else { continue }
            runCameraEvents(["--disattiva-rilevamento", name]) { text, _ in
                // stesso esito di disableDetection() nella scheda (lo script segnala gli errori nel JSON, uscendo con 0)
                let r = DetectionStatus(json: text)
                if let e = r.error {
                    SettingsModel.detectionOffFailed(name, e)
                } else if r.items.contains(where: { $0.needed && $0.present && $0.on == true }) {
                    SettingsModel.detectionOffFailed(name, L("la telecamera non ha confermato lo spegnimento (è in linea?)"))
                }
            }
        }
    }

    /// Spegnimento rimandato non riuscito: la scheda aveva detto «si spegne quando salvi», quindi va detto.
    static func detectionOffFailed(_ name: String, _ why: String) {
        DispatchQueue.main.async {   // dopo la fine del salvataggio, non in mezzo
            let a = NSAlert()
            a.messageText = L("Rilevamento non spento su «%@»", name)
            a.informativeText = L("Motivo: %@.", why) + "\n" + L("Sulla telecamera restano accesi il rilevamento del movimento e della figura umanoide (con le notifiche dell'app Smart Life). Riprova dalla scheda della telecamera, sezione «Avvio dell'analisi», oppure spegnili dall'app Smart Life.")
            a.runModal()
        }
    }


    func removeCamera(_ cam: JNode) {
        cameras?.children.removeAll { $0.id == cam.id }
        selection = "generale"
    }
}

/// Errore di salvataggio a parole: i nostri messaggi (numeri non validi, file cambiato da fuori…) cosi' come sono,
/// quelli del sistema con una frase e il dettaglio (prima compariva «Error Domain=NSCocoaErrorDomain…»).
func saveErrorText(_ error: Error) -> String {
    if let e = error as? JSONError { return e.description }
    return L("Salvataggio non riuscito: le impostazioni non sono state scritte (spazio sul disco o permessi della cartella).") + "\n" + L("Dettagli: %@", error.localizedDescription)
}

// ---------------------------------------------------------------- viste

struct SettingsView: View {
    static var testDone = false
    @ObservedObject var model: SettingsModel
    let close: () -> Void
    @State private var message: String?
    @State private var confirmDelete: JNode?
    @State private var showAdd = CommandLine.arguments.contains("--aggiungi")   // --aggiungi: solo per le prove
    /// pagina scelta nella barra laterale mentre quella aperta ha modifiche non salvate
    @State private var pendingPage: String??
    @State private var askReload = false
    @FocusState private var searchFocused: Bool

    /// Cambiare pagina con modifiche non salvate chiede prima cosa farne.
    var selectionBinding: Binding<String?> {
        Binding(get: { model.selection }, set: { v in
            // nil: la ricerca ha nascosto la voce aperta, la pagina resta quella
            guard let v, v != model.selection else { return }
            if model.dirty { pendingPage = .some(v) } else { model.selection = v }
        })
    }

    var body: some View {
        // Pulsanti SOTTO la vista divisa (non safeAreaInset: la barra laterale non ne tiene conto e le ultime voci
        // restavano coperte dalla barra dei pulsanti anche scorrendo fino in fondo)
        VStack(spacing: 0) {
            split
            Divider()
            footer
        }
        .sheet(isPresented: $showAdd) { AddCameraSheet(settings: model).environmentObject(model) }
        .onAppear {
            // solo per le prove: --prova-cambio-pagina modifica una voce e prova a cambiare pagina;
            // --prova-chiusura modifica, salva nel finto config e chiude la finestra
            // --prova-cambio-schermata modifica una voce e prova a passare alla pagina «Eventi e registrazioni»
            // (una volta sola: la pagina si ricrea a ogni ritorno)
            let args = CommandLine.arguments
            // --prova-sposta <registrazioni|analisi> <cartella>: sceglie la cartella e salva (stesso percorso di «Salva»)
            if !SettingsView.testDone, let i = args.firstIndex(of: "--prova-sposta"), i + 2 < args.count {
                SettingsView.testDone = true
                DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
                    model.chooseFolder(args[i + 1], args[i + 2])
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
                        do { try model.save() } catch { message = saveErrorText(error) }   // come «Salva», senza l'avviso di riuscita
                        // --prova-sposta-modifica: un'altra modifica in sospeso mentre i dati si spostano (deve restare)
                        if args.contains("--prova-sposta-modifica"), let n = model.root.child("spazio_libero_minimo_gb") {
                            n.text = String((Int(n.text) ?? 20) + 1)
                        }
                    }
                }
                return
            }
            guard !SettingsView.testDone, args.contains("--prova-cambio-pagina") || args.contains("--prova-chiusura")
                    || args.contains("--prova-cambio-schermata") else { return }
            SettingsView.testDone = true
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
                if let n = model.root.child("spazio_libero_minimo_gb") { n.text = String((Int(n.text) ?? 20) + 1) }
                if args.contains("--prova-cambio-pagina") { selectionBinding.wrappedValue = "sec:eventi"; return }
                if args.contains("--prova-cambio-schermata") { (NSApp.delegate as? App)?.main.show(.events); return }
                NSApp.windows.first { $0.identifier == mainWindowID }?.performClose(nil)
            }
        }
        .alert("Impostazioni", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) {
            Button("OK", role: .cancel) { message = nil }   // senza ruolo macOS mostrava due «OK»
        } message: { Text(message ?? "") }
        .confirmationDialog("Eliminare la telecamera \"\(confirmDelete?.child("nome")?.text ?? "")\" dalla configurazione?",
                            isPresented: Binding(get: { confirmDelete != nil }, set: { if !$0 { confirmDelete = nil } })) {
            Button("Elimina", role: .destructive) { if let c = confirmDelete { model.removeCamera(c) }; confirmDelete = nil }
        } message: { Text("Le registrazioni già salvate restano sul disco. La telecamera viene tolta davvero quando salvi: fino ad allora puoi tornare indietro con «Non salvare».") }
        .confirmationDialog("Hai modificato «\(model.pageTitle(model.selection))» senza salvare.",
                            isPresented: Binding(get: { pendingPage != nil }, set: { if !$0 { pendingPage = nil } })) {
            Button("Salva") {
                guard case .some(let next) = pendingPage else { return }
                do { try model.save(); model.selection = next } catch { message = saveErrorText(error) }
                pendingPage = nil
            }
            Button("Non salvare", role: .destructive) {
                guard case .some(let next) = pendingPage else { return }
                // la pagina scelta e' una telecamera: si ritrova per posizione dopo aver riletto il file
                let idx = next.flatMap { n in model.cameras?.children.firstIndex { "cam:" + $0.id.uuidString == n } }
                _ = model.revert(mapping: model.selection)
                if let idx, let c = model.cameras?.children[safe: idx] { model.selection = "cam:" + c.id.uuidString }
                else { model.selection = next }
                pendingPage = nil
            }
            Button("Resta qui", role: .cancel) { pendingPage = nil }
        } message: { Text("Vuoi salvare le modifiche prima di cambiare pagina?") }
    }

    var split: some View {
        NavigationSplitView {
            VStack(spacing: 0) {
                searchField
                List(selection: selectionBinding) {
                    if settingsSearchWords(model.searchQuery).isEmpty { fullSidebar } else { searchResults }
                }
            }
            // i titoli piu' lunghi vanno a capo (SidebarRow)
            .navigationSplitViewColumnWidth(min: 240, ideal: 300)
        } detail: {
            detail
                .frame(minWidth: 460)
        }
        .onChange(of: model.searchQuery) { q in
            // le «Avanzate» della pagina aperta si aprono se contengono la voce cercata (AdvancedFields)
            NotificationCenter.default.post(name: .settingsSearchChanged, object: q)
        }
    }

    /// Ricerca nelle Impostazioni (26/11, l'autore): campo in cima alla barra laterale, ⌘F per arrivarci, Esc per svuotarlo.
    var searchField: some View {
        HStack(spacing: 4) {
            Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
            TextField("Cerca un'impostazione", text: $model.searchQuery)
                .textFieldStyle(.plain)
                .focused($searchFocused)
                .onExitCommand { model.searchQuery = "" }
            if !model.searchQuery.isEmpty {
                Button { model.searchQuery = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary) }
                    .buttonStyle(.borderless).help("Svuota la ricerca")
            }
            // ⌘F: porta il fuoco nel campo (pulsante invisibile: serve solo la scorciatoia)
            Button("") { searchFocused = true }.keyboardShortcut("f", modifiers: .command)
                .opacity(0).frame(width: 0, height: 0).accessibilityHidden(true)
        }
        .padding(.horizontal, 8).padding(.vertical, 6)
        .background(RoundedRectangle(cornerRadius: 6).fill(Color(nsColor: .quaternaryLabelColor).opacity(0.5)))
        .padding(.horizontal, 10).padding(.top, 8).padding(.bottom, 4)
        .help("Cerca fra titoli, voci e spiegazioni delle Impostazioni (⌘F)")
    }

    /// Voce della barra laterale per una pagina (sezione del file o pagina dell'app); nil se la sezione manca nel file.
    @ViewBuilder func pageRow(_ k: String) -> some View {
        if k == "avvisi" {
            HStack {
                Label(alertsSummaryTitle, systemImage: "bell")
                Spacer()
                let s = alertReadinessSummary(model.root)
                if s.level == "fermo" || s.level == "parziale" { StatusTag(text: L("da sistemare"), color: warningColor) }
            }
            .tag("avvisi")
        } else if k == "prestazioni" {
            Label("Prestazioni", systemImage: "gauge.with.dots.needle.33percent").tag("prestazioni")
        } else if k == "programmazioni" {
            Label("Programmazioni", systemImage: "calendar.badge.clock").tag("programmazioni")
        } else if k == "spazio" {
            Label("Spazio su disco", systemImage: "internaldrive").tag("spazio")
        } else if k == "generale" {
            Label("Generale", systemImage: "gearshape").tag("generale")
        } else if k == "mcp" {
            HStack {
                Label("Server MCP", systemImage: "point.3.connected.trianglepath.dotted")
                Spacer()
                if mcpEnabled(model.root) { StatusTag(text: L("acceso"), color: .secondary) }
            }
            .tag("mcp")
        } else if let n = model.root.child(k), n.kind == .object {
            SidebarRow(node: n).tag("sec:" + k)
        }
    }

    /// Pagine di un gruppo che esistono davvero (un gruppo senza voci non si mostra); «Avanzate» prende anche le
    /// sezioni del file non elencate in nessun gruppo.
    func groupKeys(_ g: SidebarGroup) -> [String] {
        var keys = g.keys
        if g.title == sidebarAdvancedGroup {
            let known = Set(sidebarGroups.flatMap(\.keys)).union(["server_mcp", "assistente", "smart_life"])   // pagina «mcp», pagina «Assistente»; «smart_life» = voce di versioni vecchie, non piu' usata
            keys += model.sections.map(\.key).filter { !known.contains($0) }
        }
        return keys.filter { settingsAppPages.contains($0) || model.root.child($0)?.kind == .object }
    }

    /// Barra laterale completa (campo di ricerca vuoto): come sempre.
    @ViewBuilder var fullSidebar: some View {
        // finche' manca uno dei tre passi: i primi passi in cima (si apre li' solo senza telecamere pronte)
        if gettingStartedIncomplete(model.root) || model.selection == "iniziare" {
            Section { Label("Per iniziare", systemImage: "flag.checkered").tag("iniziare") }
        }
        if let cams = model.cameras {
            Section("Telecamere") {
                // una riga per telecamera fisica: gli obiettivi della stessa camera si aprono sotto il suo nome
                ForEach(cameraGroups(cams.children), id: \.members[0].id) { g in
                    if g.members.count > 1 {
                        LensGroupRow(base: g.base, members: g.members, selection: model.selection)
                    } else {
                        CameraRow(cam: g.members[0]).tag("cam:" + g.members[0].id.uuidString)
                    }
                }
                Button { showAdd = true } label: { Label("Aggiungi telecamera…", systemImage: "plus.circle") }
                    .buttonStyle(.borderless).foregroundStyle(Color(nsColor: .controlAccentColor))
                    .help("Scegli marca e modello: la procedura chiede solo i dati che servono")
            }
        }
        ForEach(sidebarGroups, id: \.title) { g in
            let keys = groupKeys(g)
            if !keys.isEmpty {
                Section(g.title) { ForEach(keys, id: \.self) { k in pageRow(k) } }
            }
        }
    }

    /// Risultati della ricerca: telecamere e pagine che contengono tutte le parole cercate, nell'ordine della barra.
    @ViewBuilder var searchResults: some View {
        let words = settingsSearchWords(model.searchQuery)
        let cams = (model.cameras?.children ?? []).filter { $0.kind == .object && cameraMatchesSearch($0, words) }
        let pages = sidebarGroups.flatMap(groupKeys).filter { settingsPageMatchesSearch($0, root: model.root, words) }
        if cams.isEmpty && pages.isEmpty {
            Text("Nessuna impostazione trovata.").foregroundStyle(.secondary).font(.callout)
        } else {
            if !cams.isEmpty {
                Section("Telecamere") { ForEach(cams) { CameraRow(cam: $0).tag("cam:" + $0.id.uuidString) } }
            }
            if !pages.isEmpty {
                Section("Pagine") { ForEach(pages, id: \.self) { k in pageRow(k) } }
            }
        }
    }

    @ViewBuilder var detail: some View {
        let sel = model.selection ?? "generale"
        if sel == "avvisi" {
            AlertsOverviewPage().navigationTitle("Cosa ti avvisa")
        } else if sel == "iniziare" {
            GettingStartedPage(addCamera: { showAdd = true }).navigationTitle("Per iniziare")
        } else if sel == "prestazioni" {
            PerformanceView().navigationTitle("Prestazioni")
        } else if sel == "programmazioni" {
            SchedulesPage().navigationTitle("Programmazioni")
        } else if sel == "spazio" {
            DiscoView(store: DiscoStore(model: model)).navigationTitle("Spazio su disco")
        } else if sel == "mcp" {
            McpServerPage().navigationTitle("Server MCP")

        } else if sel == "generale" {
            Form {
                if let intro = sectionIntros["generale"] { Section { NoteView(text: intro) } }
                // le due cartelle sempre insieme, anche se «cartella_analisi» non c'e' nel file (FolderMove.swift)
                Section { FolderField(kind: "registrazioni"); FolderField(kind: "analisi") }
                Section { ForEach(model.generalFields.filter { !$0.key.hasPrefix("_") && !(advancedKeys["generale"] ?? []).contains($0.key)
                                                               && !["localita", "latitudine", "longitudine", "cartella_registrazioni",
                                                                    "output_dir", "cartella_analisi"].contains($0.key) }) { FieldView(node: $0, context: "") } }
                ModelChoiceSection()                  // modello completo o leggero (config: generale › modello)
                AppLifecycleSection()                 // avvio e chiusura dell'app (config: generale › app)
                LocationPicker(section: model.root)   // localita' di casa: generale (presenza, programmazioni)
                AdvancedFields(nodes: model.generalFields.filter { (advancedKeys["generale"] ?? []).contains($0.key) }, context: "")
            }
            .formStyle(.grouped).navigationTitle("Generale")
        } else if sel == "sec:notifiche_alexa", let s = model.root.child("notifiche_alexa") {
            AlexaSection(node: s).navigationTitle("Notifiche Alexa")
        } else if sel.hasPrefix("sec:"), let s = model.root.child(String(sel.dropFirst(4))) {
            SectionForm(node: s, extra: s.key == "notifiche_telegram"
                ? AnyView(scriptTest("telegram.py", L("Invia messaggio di prova"),
                                     L("Salva e invia un messaggio di prova a tutti gli utenti. Ogni utente deve prima aprire il bot in Telegram e premere Avvia.")))
                : s.key == "indagine"
                ? AnyView(Section {
                    HStack {
                        Text("Le analisi delle giornate sono nella finestra «Analisi forense», schede «Da archiviare» e «Quadro».")
                            .font(.callout).foregroundStyle(.secondary)
                        Spacer()
                        Button("Apri le analisi…") { (NSApp.delegate as? App)?.forensic.show(tab: 5) }
                    }
                })
                : s.key == "veicoli"
                ? AnyView(Section {
                    HStack {
                        Text("I veicoli classificati, le targhe e le identità sono nella finestra «Analisi forense», scheda Veicoli; arrivi, ripartenze e abitudini nelle schede «Da archiviare» e «Quadro».")
                            .font(.callout).foregroundStyle(.secondary)
                        Spacer()
                        Button("Apri veicoli…") { (NSApp.delegate as? App)?.forensic.show(tab: 4) }
                    }
                })
                : s.key == "log"
                ? AnyView(Section {
                    HStack {
                        Text("Il registro completo si apre in Console: utile quando un avviso dice di controllarlo.")
                            .font(.callout).foregroundStyle(.secondary)
                        Spacer()
                        Button("Apri il registro completo") { (NSApp.delegate as? App)?.openLog() }
                    }
                })
                : s.key == "persone_note"
                ? AnyView(Section {
                    HStack {
                        Text("Nella finestra «Analisi forense» le persone classificate sono nella scheda Persone, oggetti e animali nella scheda «Elementi che non generano eventi».")
                            .font(.callout).foregroundStyle(.secondary)
                        Spacer()
                        Button("Apri le persone…") { (NSApp.delegate as? App)?.forensic.show(tab: 3) }
                        Button("Apri gli imparati…") { (NSApp.delegate as? App)?.forensic.show(tab: 6) }
                    }
                })
                : nil)
                .navigationTitle(sectionTitles[s.key] ?? label(s.key))
        } else if sel.hasPrefix("cam:"), let cams = model.cameras,
                  let c = cams.children.first(where: { "cam:" + $0.id.uuidString == sel }) {
            CameraForm(cam: c) { confirmDelete = c }
        } else {
            Text("Seleziona una voce").foregroundStyle(.secondary)
        }
    }

    @State private var testing = false

    /// Salva (se serve) e lancia "<script> --prova": per Telegram abbina gli utenti al bot e manda un messaggio
    /// di prova, per Alexa carica una foto su R2 e manda un annuncio di prova.
    func scriptTest(_ script: String, _ title: String, _ note: String) -> some View {
        Section {
            HStack {
                Button {
                    if model.dirty {
                        do { try model.save() } catch { message = saveErrorText(error); return }
                    }
                    testing = true
                    DispatchQueue.global().async {
                        let p = Process()
                        p.executableURL = Paths.python
                        p.arguments = ["-I", Paths.script(script).path, "--prova"]
                        // esito dallo stdout; le righe tecniche dello stderr solo se l'esito manca o lo script fallisce
                        let out = Pipe(), err = Pipe()
                        p.standardOutput = out
                        p.standardError = err
                        var text = ""
                        do {
                            try p.run()
                            var errData = Data()
                            let g = DispatchGroup(); g.enter()
                            DispatchQueue.global().async { errData = err.fileHandleForReading.readDataToEndOfFile(); g.leave() }
                            text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                            g.wait()
                            p.waitUntilExit()
                            let errText = String(decoding: errData, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
                            if !errText.isEmpty && (text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || p.terminationStatus != 0) {
                                text += (text.isEmpty ? "" : "\n\n") + errText
                            }
                        } catch { text = L("Prova non avviata: il programma non è installato del tutto (va reinstallato).") + "\n" + L("Dettagli: %@", error.localizedDescription) }
                        DispatchQueue.main.async {
                            testing = false
                            message = text.trimmingCharacters(in: .whitespacesAndNewlines)
                        }
                    }
                } label: { Label(title, systemImage: script == "alexa.py" ? "hifispeaker" : "paperplane") }
                .disabled(testing)
                if testing { ProgressView().controlSize(.small) }
            }
        } footer: {
            Text(note).font(.caption).foregroundStyle(.secondary)
        }
    }

    var footer: some View {
        // ricontrollo ogni secondo: le modifiche ai campi non passano dal modello della finestra
        TimelineView(.periodic(from: .now, by: 1)) { _ in
            let dirty = model.dirty
            HStack {
                if model.changedOnDisk {
                    Label("Impostazioni cambiate da un altro programma (per esempio dal bot Telegram) mentre modificavi",
                          systemImage: "exclamationmark.triangle.fill")
                        .font(.caption).foregroundStyle(warningColor)
                    Button("Ricarica…") { askReload = true }
                        .help("Mostra le impostazioni attuali del file: le tue modifiche non salvate vanno perse")
                } else if let n = model.reloadNotice {
                    Label(n, systemImage: "arrow.clockwise.circle").font(.caption).foregroundStyle(Color.secondary)
                } else if dirty {
                    Label("Modifiche non salvate", systemImage: "circle.fill")
                        .font(.caption).foregroundStyle(warningColor)
                        .help(model.path.path)
                } else {
                    Label("Tutto salvato", systemImage: "checkmark.circle")
                        .font(.caption).foregroundStyle(Color.secondary)
                        .help(model.path.path)
                }
                Spacer()
                Button("Chiudi") { close() }.keyboardShortcut(.cancelAction)
                // un solo pulsante (2/12, l'autore): il programma mette in uso da solo le modifiche salvate
                // stile pieno solo con qualcosa da salvare: da disattivato il prominente resta colorato e sembra premibile
                if dirty {
                    Button("Salva") { save() }.keyboardShortcut("s", modifiers: .command)
                        .buttonStyle(.borderedProminent)
                        .help("Salva (⌘S): il programma mette in uso da solo le modifiche, ogni telecamera appena finisce l'evento in corso")
                } else {
                    Button("Salva") { save() }.keyboardShortcut("s", modifiers: .command)
                        .buttonStyle(.bordered).disabled(true)
                        .help("Niente da salvare")
                }
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 10)
        .background(.bar)
        .onReceive(Timer.publish(every: 1, on: .main, in: .common).autoconnect()) { _ in
            model.checkDisk()
            (NSApp.delegate as? App)?.settings.syncUnsavedMarker()
        }
        .confirmationDialog("Ricaricare le impostazioni dal file?", isPresented: $askReload) {
            Button("Ricarica e perdi le mie modifiche", role: .destructive) { model.reloadFromDisk() }
            Button("Annulla", role: .cancel) {}
        } message: {
            Text("Un altro programma (per esempio il bot Telegram) ha cambiato le impostazioni mentre questa finestra era aperta. Ricaricando vedi quelle attuali; le modifiche che hai fatto qui e non hai salvato vanno perse.")
        }
    }

    func save() {
        do {
            try model.save()
            message = L("Impostazioni salvate. Il programma le mette in uso da solo.")
        } catch {
            message = saveErrorText(error)
        }
    }
}

struct CameraRow: View {
    @ObservedObject var cam: JNode
    @EnvironmentObject var model: SettingsModel
    var body: some View {
        let active = cam.child("attiva")?.flag ?? cam.child("enabled")?.flag ?? true
        Label {
            HStack {
                Text(cam.child("nome")?.text ?? cam.child("name")?.text ?? L("Telecamera"))
                Spacer()
                if let b = cameraBadge(cam, root: model.root) { StatusTag(text: b.text, color: b.color) }
            }
        } icon: {
            Image(systemName: active ? "video.fill" : "video.slash").foregroundStyle(active ? .green : .secondary)
        }
    }
}

/// Telecamera a piu' obiettivi nella barra laterale: il nome apre l'elenco degli obiettivi, che sono le voci da scegliere.
struct LensGroupRow: View {
    let base: String
    let members: [JNode]
    let selection: String?
    @EnvironmentObject var model: SettingsModel
    @State private var open = false
    var body: some View {
        DisclosureGroup(isExpanded: $open) {
            ForEach(members) { c in LensRow(cam: c).tag("cam:" + c.id.uuidString) }
        } label: {
            let active = members.contains { $0.child("attiva")?.flag ?? true }
            Label {
                HStack {
                    Text(base)
                    Spacer()
                    // «da completare» se un obiettivo ha ancora valori da inserire, «spenta» se nessuno e' attivo
                    let todo = members.contains(where: hasPlaceholder)
                    // «non avvisa» / «mancano le aree» (cameraBadge): prima «non avvisa» se un obiettivo lo dice
                    let tags = todo || !active ? [] : members.compactMap { cameraBadge($0, root: model.root)?.text }
                    let mute = tags.first { $0 == "non avvisa" } ?? tags.first { $0 == "mancano le aree" }
                    StatusTag(text: L("%lld obiettivi", members.count) + (todo ? " · " + L("da completare") : !active ? " · " + L("spenta") : mute.map { " · " + StatusTag.shown($0) } ?? ""),
                              color: todo || mute != nil ? warningColor : Color.secondary)
                }
            } icon: {
                Image(systemName: active ? "video.fill" : "video.slash").foregroundStyle(active ? .green : .secondary)
            }
            .contentShape(Rectangle())
            .onTapGesture { withAnimation { open.toggle() } }
        }
        .onAppear { openIfSelected(selection) }
        .onChange(of: selection) { openIfSelected($0) }
    }
    func openIfSelected(_ s: String?) {
        if members.contains(where: { "cam:" + $0.id.uuidString == s }) { open = true }
    }
}

struct LensRow: View {
    @ObservedObject var cam: JNode
    var body: some View {
        let active = cam.child("attiva")?.flag ?? true
        let lens = cameraLens(cam)
        Label {
            HStack {
                VStack(alignment: .leading, spacing: 0) {
                    Text(lens?.name ?? cam.child("nome")?.text ?? L("Obiettivo"))
                    // prima il compito (distingue i due obiettivi), poi la descrizione: se la riga si taglia, si perde questa
                    let role = lensRole(cam) == "principale" ? L("principale") : lensRole(cam) == "dettaglio" ? L("dettaglio") : ""
                    let d = [role, (lens?.detail ?? "").components(separatedBy: ",").first ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
                    if !d.isEmpty { Text(d).font(.caption2).foregroundStyle(.secondary).lineLimit(1) }
                }
                Spacer()
                if let b = cameraBadge(cam), b.text == "da completare" { StatusTag(text: b.text, color: b.color) }
            }
        } icon: {
            Image(systemName: active ? "circle.fill" : "circle").font(.caption2).foregroundStyle(active ? .green : .secondary)
        }
    }
}

/// Nome di una telecamera a piu' obiettivi: si scrive il nome della camera, gli obiettivi lo seguono.
struct LensNameField: View {
    @ObservedObject var cam: JNode
    @EnvironmentObject var model: SettingsModel
    var siblings: [JNode] {
        let base = cameraBaseName(cam.child("nome")?.text ?? "")
        return model.cameras?.children.filter { cameraLens($0) != nil && cameraBaseName($0.child("nome")?.text ?? "") == base } ?? [cam]
    }
    var body: some View {
        LabeledContent {
            TextField("", text: Binding(get: { cameraBaseName(cam.child("nome")?.text ?? "") }, set: { v in
                for c in siblings {
                    guard let n = c.child("nome"), let l = cameraLens(c) else { continue }
                    n.text = v + l.suffix
                    c.objectWillChange.send()
                }
                model.objectWillChange.send()
            }))
            .multilineTextAlignment(.trailing)
        } label: {
            HStack(spacing: 6) { Text("Nome della telecamera"); InfoButton(text: L("Vale per tutti gli obiettivi: ognuno prende il nome della telecamera seguito dall'obiettivo."), title: L("Nome della telecamera")) }
        }
        if let l = cameraLens(cam) {
            LabeledContent("Obiettivo") {
                Text((l.word.isEmpty ? l.name.replacingOccurrences(of: "Obiettivo ", with: "") : l.word).capitalized + " · " + l.detail).foregroundStyle(.secondary)
            }
        }
    }
}

/// Voci tecniche raccolte in un gruppo chiuso in fondo alla sezione (A4).
struct AdvancedFields: View {
    let nodes: [JNode]
    let context: String
    /// sezione fatta solo di voci avanzate: il gruppo parte aperto
    var startOpen = false
    @State private var open = false
    var body: some View {
        if !nodes.isEmpty {
            Section {
                DisclosureGroup(isExpanded: $open) {
                    ForEach(nodes) { FieldView(node: $0, context: context) }
                } label: {
                    Label("Avanzate", systemImage: "slider.horizontal.3").foregroundStyle(.secondary)
                }
            } footer: {
                if !open { Text("Valori tecnici: di solito non serve cambiarli.").font(.caption).foregroundStyle(.secondary) }
            }
            .onAppear {
                if startOpen { open = true }
                openIfSearched((NSApp.delegate as? App)?.settings.model?.searchQuery ?? "")
            }
            .onReceive(NotificationCenter.default.publisher(for: .settingsSearchChanged)) { openIfSearched($0.object as? String ?? "") }
        }
    }

    /// Ricerca nelle Impostazioni: se una voce avanzata contiene le parole cercate, il gruppo si apre da solo.
    func openIfSearched(_ q: String) {
        let words = settingsSearchWords(q)
        guard !words.isEmpty else { return }
        if nodes.contains(where: { searchMatches(shownTitle(context, $0.key) + "\n" + (helpText(context, $0.key) ?? ""), words) }) { open = true }
    }
}

/// Nessuna telecamera pronta (nessuna, o tutte con valori da completare): le Impostazioni si aprono su «Per iniziare».
func needsGettingStarted(_ root: JNode) -> Bool {
    let cams = cameraList(root).filter { $0.kind == .object }
    return cams.isEmpty || cams.allSatisfy(hasPlaceholder)
}

/// Stato dei tre passi di «Per iniziare» (usato dalla pagina e dalla barra laterale).
func gettingStartedSteps(_ root: JNode) -> (camera: Bool, areas: Bool, telegram: Bool) {
    let ready = cameraList(root).filter { $0.kind == .object && !hasPlaceholder($0) }
    let tg = root.child("notifiche_telegram")
    let token = tg?.child("bot_token")?.text.trimmingCharacters(in: .whitespaces) ?? ""
    let tgOK = tg != nil && (tg?.child("attiva")?.flag ?? true) && !token.isEmpty && !token.contains("INSERISCI")
        && !(tg?.child("utenti")?.children.isEmpty ?? true)
    return (!ready.isEmpty, ready.contains(where: hasInsideArea), tgOK)
}

/// Almeno un passo di «Per iniziare» ancora da fare: la voce resta nella barra laterale.
func gettingStartedIncomplete(_ root: JNode) -> Bool {
    let s = gettingStartedSteps(root)
    return !(s.camera && s.areas && s.telegram)
}

/// «Per iniziare»: tre passi nell'ordine giusto, ognuno con il suo stato e il pulsante per farlo.
struct GettingStartedPage: View {
    @EnvironmentObject var model: SettingsModel
    let addCamera: () -> Void

    var body: some View {
        let cams = cameraList(model.root).filter { $0.kind == .object }
        let ready = cams.filter { !hasPlaceholder($0) }
        let steps = gettingStartedSteps(model.root)
        let areas = steps.areas
        let tg = model.root.child("notifiche_telegram")
        let tgOK = steps.telegram
        Form {
            Section {
                NoteView(text: L("Tre passi per avere i primi avvisi. Ogni passo si può rifare quando vuoi."))
            }
            Section {
                step(1, L("Aggiungi una telecamera"), done: !ready.isEmpty,
                     note: cams.isEmpty ? L("Scegli marca e modello: la procedura chiede solo i dati che servono.")
                         : ready.isEmpty ? L("Le telecamere che ci sono hanno ancora dati da completare (indirizzo o codice).") : nil) {
                    Button("Aggiungi telecamera…") { addCamera() }
                }
                step(2, L("Disegna le aree «dentro» la proprietà"), done: areas,
                     note: ready.isEmpty ? L("Prima aggiungi una telecamera.") : L("Senza aree «dentro» l'avviso «Estraneo nella proprietà» non può scattare.")) {
                    Button("Vai alla telecamera") { if let c = ready.first { model.selection = "cam:" + c.id.uuidString } }
                        .disabled(ready.isEmpty)
                }
                step(3, L("Collega Telegram e invia un messaggio di prova"), done: tgOK,
                     note: tg == nil ? L("La sezione «Notifiche Telegram» manca nelle impostazioni.") : L("Serve il codice del bot e almeno una persona che lo riceva.")) {
                    Button("Vai a Notifiche Telegram") { model.selection = "sec:notifiche_telegram" }.disabled(tg == nil)
                }
            }
        }
        .formStyle(.grouped)
    }

    @ViewBuilder func step<B: View>(_ n: Int, _ title: String, done: Bool, note: String?, @ViewBuilder button: () -> B) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: done ? "checkmark.circle.fill" : "\(n).circle").foregroundStyle(done ? Color.green : Color.secondary)
                .font(.title3)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.body.weight(.semibold))
                if !done, let note { Text(note).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
                if done { Text("Fatto.").font(.caption).foregroundStyle(.secondary) }
            }
            Spacer()
            button()
        }
        .padding(.vertical, 4)
    }
}

struct NoteView: View {
    let text: String
    var body: some View {
        if !text.isEmpty {
            Text(text).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }
}

struct SectionForm: View {
    @ObservedObject var node: JNode
    var extra: AnyView? = nil
    var body: some View {
        Form {
            // introduzione curata (le note _nota del config sono appunti tecnici: non si mostrano)
            if let intro = sectionIntros[node.key] {
                Section {
                    NoteView(text: intro)
                    if node.key == "allarme_tuya" { AlarmBanner() }
                    // su quali telecamere ed eventi agisce il canale (A007)
                    if let ch = ["notifiche_telegram": "telegram", "allarme_tuya": "allarme", "azioni_tuya": "automazioni"][node.key] {
                        ChannelUsageView(channel: ch)
                    }
                }
            }
            Section { ForEach(node.children.filter { !$0.key.hasPrefix("_") && !(node.key == "azioni_tuya" && $0.key == "azioni")
                                                     && !(advancedKeys[node.key] ?? []).contains($0.key)
                                                     && !(hiddenKeys[node.key] ?? []).contains($0.key)
                                                     && !(node.key == "simulazione_presenza" && ["dispositivi", "localita", "latitudine", "longitudine", "programmazione"].contains($0.key)) }) { FieldView(node: $0, context: node.key) } }
            if node.key == "eventi", let a = node.child("fotogrammi_conferma"), let b = node.child("finestra_conferma_secondi") {
                Section { SentenceRow(parts: [L("Apri un evento dopo"), a, L("rilevamenti in"), b, L("secondi")],
                                      info: [helpText("eventi", "fotogrammi_conferma"), helpText("eventi", "finestra_conferma_secondi")]
                                          .compactMap { $0 }.joined(separator: "\n\n")) }
            }
            if node.key == "verifica_vlm", let a = node.child("fotogrammi_max"), let b = node.child("voti_persona_minimi") {
                Section {
                    SentenceRow(parts: [L("Guarda fino a"), a, L("immagini dell'evento; è una persona se lo dice in almeno"), b],
                                info: [helpText("verifica_vlm", "fotogrammi_max"), helpText("verifica_vlm", "voti_persona_minimi")]
                                    .compactMap { $0 }.joined(separator: "\n\n"))
                        .disabled(!(node.child("attiva")?.flag ?? true))
                }
            }
            if node.key == "simulazione_presenza" { PresenceSchedule(section: node) }
            if node.key == "simulazione_presenza" { HomeLocationNote() }
            if node.key == "azioni_tuya", let list = node.child("azioni") { ActionsEditor(list: list) }
            if node.key == "notifiche_telegram" { TelegramVerifyRow() }
            if node.key == "tuya" { ConnectionStatusRow(kind: "tuya") }
            if node.key == "shelly" { ConnectionStatusRow(kind: "shelly") }
            if node.key == "allarme_tuya" { ConnectionStatusRow(kind: "centrale", central: node) }
            if node.key == "simulazione_presenza", let list = node.child("dispositivi") { PresenceEditor(list: list) }
            if let extra = extra { extra }
            AdvancedFields(nodes: node.children.filter { (advancedKeys[node.key] ?? []).contains($0.key) }, context: node.key,
                           startOpen: !node.children.contains { !$0.key.hasPrefix("_") && !(advancedKeys[node.key] ?? []).contains($0.key) })
        }
        .formStyle(.grouped)
    }
}

struct CameraForm: View {
    @ObservedObject var cam: JNode
    let onDelete: () -> Void
    @State private var profileVersion = 0
    @EnvironmentObject var model: SettingsModel

    static let shownKeys: Set<String> = ["nome", "url", "attiva", "_nota", "registrazione_continua", "giorni_conservazione",
                                         // voci della versione 1 (riconoscimento_*, notifica_*, allarme_intrusione, azioni_tuya):
                                         // tolte dalla conversione; se restano in un file a mano non si mostrano
                                         "riconoscimento_persone", "riconoscimento_veicoli", "notifica_telegram", "notifica_alexa", "allarme_intrusione", "azioni_tuya", "posizione",
                                         "avvio_analisi", "inseguimento", "filtro_nebbia", "zone_ignorate", "aree",
                                         // notifiche per evento e protezione dell'inquadratura
                                         "notifiche", "protezione", "ruolo"]
    var active: Bool { cam.child("attiva")?.flag ?? true }
    /// con la telecamera spenta c'e' l'avviso unico in testa: niente lucchetto su ogni riga
    var quiet: Set<String> { active ? [] : ["camera_spenta"] }

    /// gruppo «Altre regolazioni» aperto/chiuso a mano, per telecamera (la vista resta la stessa cambiando telecamera)
    @State private var techOpen: [UUID: Bool] = [:]

    /// Il gruppo si apre da solo quando dentro c'e' un valore non predefinito o qualcosa da sistemare.
    var techAutoOpen: Bool {
        let fog = cam.child("filtro_nebbia")?.child("modalita")?.text ?? "automatico"
        return fog != "automatico" || cam.child("avvio_analisi")?.child("solo_su_evento")?.flag == true
            || cam.child("inseguimento")?.flag == true || (recognizeModel(cam).isTuya && cam.child("tuya") == nil)
    }

    /// stesse condizioni di CameraMotionSection e del ramo dell'inseguimento qui sotto
    var showsMotion: Bool { recognizeModel(cam).isTuya || cam.child("tuya") != nil || cam.child("onvif") != nil }
    var showsTracking: Bool {
        cam.child("tuya") != nil && cam.child("inseguimento") != nil && profileVersion >= 0
            && loadCameraEvents(cam.child("nome")?.text ?? "")?.tracking == true
    }

    /// Riassunto del gruppo chiuso: cosa c'e' dentro e com'e' impostato ora.
    func techSummary(_ detail: Bool) -> String {
        var parts: [String] = []
        if !detail {
            let fog = cam.child("filtro_nebbia")?.child("modalita")?.text ?? "automatico"
            let fogShown = fog == "automatico" ? L("automatico") : fog == "acceso" ? L("acceso") : fog == "spento" ? L("spento") : fog
            parts.append(L("Filtro nebbia: %@", fogShown))
            if cam.child("avvio_analisi") != nil {
                parts.append(L("Quando analizzare: %@", cam.child("avvio_analisi")?.child("solo_su_evento")?.flag == true ? L("solo su evento") : L("sempre")))
            }
            if showsTracking { parts.append(L("Inseguimento: %@", (cam.child("inseguimento")?.flag ?? false) ? L("acceso") : L("spento"))) }
        }
        if showsMotion { parts.append(cam.child("onvif") != nil ? L("Movimento della telecamera") : L("Account Tuya")) }
        return parts.joined(separator: " · ")
    }

    /// Scorre a una parte della scheda (cameraPartAnchors); «avvio_analisi» sta nel gruppo chiuso: prima lo apre, poi
    /// scorre al render dopo (la riga non esiste finche' il gruppo e' chiuso).
    func focus(_ part: String, _ proxy: ScrollViewProxy) {
        if part == "avvio_analisi" { techOpen[cam.id] = true }
        guard let id = cameraPartAnchors[part] else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { withAnimation { proxy.scrollTo(id, anchor: .top) } }
    }

    // Ordine (26/11, revisione UX): prima cio' che decide gli avvisi (Telecamera, riepilogo, Notifiche, Aree), poi
    // Obiettivi, Registrazione, Riconoscimento e Protezione, infine le regolazioni tecniche in un gruppo chiuso.
    // Le chiavi del file non cambiano.
    var body: some View {
        ScrollViewReader { proxy in
        Form {
            Section("Telecamera") {
                Group {
                    if cameraLens(cam) != nil { LensNameField(cam: cam) }
                    else if let n = cam.child("nome") { FieldView(node: n, context: "telecamera") }
                }
                .id(cameraPartAnchors["indirizzo"]!)
                PlacePicker(cam: cam)
                CameraAddressFields(cam: cam)          // IP, utente, password secondo il modello (non piu' la stringa RTSP)
                if let a = cam.child("attiva") { FieldView(node: a, context: "telecamera") }
                CameraTestRow(cam: cam)
            }
            let principal = detailPrincipal(cam, in: model.cameras?.children ?? [])
            if let a = cam.child("attiva") { CameraOffBanner(active: a, principal: principal) }
            if let p = principal { DetailLensBanner(principal: p) }
            // obiettivo di dettaglio: l'analisi la fa il principale, quindi le sue sezioni non si mostrano (erano solo
            // grigie, con avvisi che non si potevano seguire); il riquadro sopra apre il principale
            if principal == nil {
                if active { CameraAlertSummary(cam: cam) }   // spenta: lo dice gia' l'avviso qui sopra
                // le notifiche si preparano anche a telecamera spenta (matrice: camera_spenta e' una regola di preparazione)
                NotificationsSection(cam: cam, quiet: quiet) { part in focus(part, proxy) }
                // aree dentro / fuori (classificazione unica): servono anche per i giorni gia' registrati, quindi si
                // disegnano anche a telecamera spenta (l'immagine si prende direttamente dalla camera, senza il servizio);
                // l'ultima riga delle Notifiche qui sopra e' l'ancora di «Disegna le aree»
                IgnoreZonesSection(cam: cam, key: "aree")
            }
            LensRoleSection(cam: cam)                   // telecamere a piu' obiettivi: principale / dettaglio
            Section("Registrazione") {
                ForEach(cam.children.filter { ["registrazione_continua", "giorni_conservazione"].contains($0.key) }) {
                    FieldView(node: $0, context: "telecamera", quietRules: quiet)
                }
            }
            if principal == nil {
                // versione 2 (2/12): niente interruttori del riconoscimento, una telecamera accesa e' sempre analizzata
                // (persone e veicoli, regole generali). Sensibilita' dell'accecamento e HLC (vale anche per la Live view)
                ProtectionSection(cam: cam, quiet: quiet) { part in focus(part, proxy) }
            }
            // regolazioni tecniche in un gruppo chiuso: una riga con la freccia e, aperto, le loro sezioni
            if principal == nil || showsMotion {
                let open = techOpen[cam.id] ?? techAutoOpen
                Section {
                    Button {
                        withAnimation { techOpen[cam.id] = !open }
                    } label: {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Image(systemName: open ? "chevron.down" : "chevron.right").foregroundStyle(.secondary).frame(width: 12)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("Altre regolazioni").foregroundStyle(.primary)
                                Text(open ? L("Regolazioni tecniche: di solito non serve cambiarle.") : techSummary(principal != nil))
                                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                            }
                            Spacer()
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(open ? L("Chiudi altre regolazioni") : L("Apri altre regolazioni"))
                    .id(cameraPartAnchors["avvio_analisi"]!)
                }
                if open {
                    if principal == nil {
                        FogSection(cam: cam)   // solo configurazione: si prepara anche a telecamera spenta
                        // a telecamera spenta restano ferme solo le sezioni che agiscono subito sulla camera o sul cloud
                        // (avvio dell'analisi, inseguimento)
                        Group {
                            if cam.child("zone_ignorate") != nil { IgnoreZonesSection(cam: cam, key: "zone_ignorate") }   // solo se gia' presenti
                            if let aa = cam.child("avvio_analisi") {
                                AnalysisStartSection(cam: cam, block: aa)
                            }
                        }
                        .disabled(!active)
                        // solo se il modello ha l'inseguimento (profilo letto dalla camera; profileVersion lo fa rileggere)
                        if showsTracking, let tr = cam.child("inseguimento") {
                            TrackingSection(cam: cam, node: tr).disabled(!active)
                        }
                    }
                    CameraMotionSection(cam: cam)
                }
            }
            if let note = cam.child("_nota") {
                Section("Nota") { NoteEditor(node: note) }
            }
            let extra = cam.children.filter { !CameraForm.shownKeys.contains($0.key) && !$0.key.hasPrefix("_") && !["tuya", "onvif"].contains($0.key) }
            AdvancedFields(nodes: extra, context: "telecamera")
            Section {
                Button(role: .destructive) { onDelete() } label: { Label("Elimina telecamera", systemImage: "trash") }
            }
        }
        .formStyle(.grouped)
        // apertura su una parte (pulsanti della prontezza, «Cosa ti avvisa», Eventi e spezzoni, barra dei menu)
        .task(id: cam.id.uuidString + "|" + (model.focusPart ?? "")) {
            guard let p = model.focusPart else { return }
            try? await Task.sleep(nanoseconds: 300_000_000)
            model.focusPart = nil
            focus(p, proxy)
        }
        }
        .navigationTitle(cameraLens(cam).map { cameraBaseName(cam.child("nome")?.text ?? "") + " · " + $0.name } ?? cam.child("nome")?.text ?? L("Telecamera"))
        .onReceive(NotificationCenter.default.publisher(for: .cameraProfileUpdated)) { _ in profileVersion += 1 }
    }
}

struct NoteEditor: View {
    @ObservedObject var node: JNode
    var body: some View {
        TextField("", text: $node.text, axis: .vertical).lineLimit(2...6).labelsHidden()
    }
}

struct FieldView: View {
    @ObservedObject var node: JNode
    var context = ""
    /// regole il cui lucchetto non si mostra sulla riga (c'e' gia' un avviso unico), la voce resta senza effetto
    var quietRules: Set<String> = []
    @EnvironmentObject var model: SettingsModel
    @State private var reveal = false

    var body: some View { content }
    /// senza effetto (grigia, col lucchetto)
    var off: Bool { !blockedBy.isEmpty }
    /// anche non modificabile: solo se una regola che la blocca non e' di preparazione (DepRule.locks)
    var locked: Bool { dependencyLocks(blockedBy) }

    /// Regole della matrice delle dipendenze che rendono questa voce senza effetto.
    var blockedBy: [DepRule] {
        guard let loc = locate(node, in: model.root) else { return [] }
        return evaluateDependencies(model.root).blocked[loc.ref] ?? []
    }

    /// Le voci si'/no passano dalla matrice: se il cambio blocca o sblocca altre voci chiede conferma.
    var flagBinding: Binding<Bool> {
        Binding(get: { node.flag }, set: { v in
            guard v != node.flag else { return }
            if confirmDependencyChange(root: model.root, node: node, value: v, window: NSApp.keyWindow) {
                node.flag = v
            }
            model.objectWillChange.send()   // aggiorna le voci bloccate (o riporta il cursore se annullato)
        })
    }

    @ViewBuilder var content: some View {
        switch node.kind {
        case .bool:
            LabeledContent {
                // grigio anche se acceso: un interruttore senza effetto non deve sembrare attivo
                Toggle(fieldTitle(context, node.key), isOn: flagBinding).labelsHidden().toggleStyle(.switch)
                    .disabled(locked).tint(off ? Color.gray : nil)
            } label: { fieldLabel }
        case .number where sliderSpecs[ctxKey] != nil:
            VStack(alignment: .leading, spacing: 2) {
                LevelSlider(node: node, spec: sliderSpecs[ctxKey]!, context: context, off: off, locked: locked)
                BlockedBadge(rules: blockedBy.filter { !quietRules.contains($0.id) })
            }
        case .number where choiceSpecs[ctxKey] != nil:
            ChoiceMenu(node: node, spec: choiceSpecs[ctxKey]!, context: context).disabled(locked)
        case .number where unitSpecs[node.key] != nil:
            LabeledContent { UnitNumberField(node: node, spec: unitSpecs[node.key]!, off: locked) } label: { fieldLabel }
        case .number:
            LabeledContent {
                TextField(fieldTitle(context, node.key), text: $node.text)
                    .labelsHidden().textFieldStyle(.roundedBorder)
                    .multilineTextAlignment(.trailing).frame(width: 110).monospacedDigit()
                    .foregroundStyle(numberOK ? Color.primary : Color.red)
                    .disabled(locked).opacity(locked ? 0.7 : 1)
            } label: {
                fieldLabel
            }
        case .string where node.key == "dispositivo":
            LabeledContent {
                Picker(fieldTitle(context, node.key), selection: $node.text) {
                    Text("GPU del Mac").tag("mps")
                    Text("Processore").tag("cpu")
                    if !["mps", "cpu"].contains(node.text) { Text(node.text).tag(node.text) }
                }
                .labelsHidden().fixedSize()
            } label: { fieldLabel }
        case .string where node.key == "cartella_registrazioni" || node.key == "output_dir":
            FolderField(kind: "registrazioni")
        case .string where node.key == "cartella_analisi":
            FolderField(kind: "analisi")
        case .string where node.key == "modello":
            ModelNameRow(node: node)
        case .string where node.key == "endpoint" && context == "tuya":
            RegionMenu(node: node)
        case .string where node.key == "url":
            // indirizzo RTSP su una riga sua, con la password nascosta (A5, B3)
            VStack(alignment: .leading, spacing: 6) {
                fieldLabel
                HStack {
                    let m = maskedURL(node.text)
                    if m.hasSecret && !reveal {
                        Text(m.masked).font(.callout.monospaced()).textSelection(.disabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        TextField("Indirizzo RTSP", text: $node.text).labelsHidden()
                            .textFieldStyle(.roundedBorder).font(.callout.monospaced())
                    }
                    if m.hasSecret || reveal {
                        Button { reveal.toggle() } label: { Image(systemName: reveal ? "eye.slash" : "eye") }
                            .buttonStyle(.borderless).help(reveal ? L("Nascondi la password") : L("Mostra e modifica"))
                    }
                }
            }
            .disabled(locked).opacity(locked ? 0.7 : 1)
        case .string:
            LabeledContent {
                HStack {
                    if secretKeys.contains(node.key) && !reveal {
                        SecureField("", text: $node.text)
                    } else {
                        TextField("", text: $node.text)
                    }
                    if secretKeys.contains(node.key) {
                        Button { reveal.toggle() } label: { Image(systemName: reveal ? "eye.slash" : "eye") }
                            .buttonStyle(.borderless).help(reveal ? L("Nascondi") : L("Mostra"))
                    }
                }
                .frame(minWidth: 220)
                .disabled(locked).opacity(locked ? 0.7 : 1)
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    fieldLabel
                    if let e = stringError { Text(e).font(.caption).foregroundStyle(.red) }
                }
            }
        case .array where node.key == "comandi_telecamere":
            CameraChecklist(node: node, context: context)
        case .array where node.key == "telecamere" && context == "indagine":
            CameraChecklist(node: node, context: context, onlyOutdoor: true).disabled(locked)   // nomi esatti, mai scritti a mano
        case .array where node.key == "notte_fonda" && context == "indagine":
            TimeRangeField(node: node, context: context).disabled(locked)
        case .array where node.key == "tasselli":
            TilesMenu(node: node)
        case .array where node.key == "utenti" && context == "notifiche_telegram":
            // destinatari: si preparano anche con Telegram spento (lucchetto «senza effetto» nell'intestazione)
            TelegramUsersField(node: node, blocked: blockedBy).disabled(locked)
        case .array:
            ArrayField(node: node, context: context)
        case .object:
            DisclosureGroup {
                ForEach(node.children) { FieldView(node: $0, context: context.isEmpty ? node.key : context + "." + node.key) }
            } label: { fieldLabel }
        case .null:
            LabeledContent(label(node.key), value: "—")
        }
    }

    /// "sezione.chiave" per le tabelle dei controlli (il contesto puo' essere "telecamera.onvif")
    var ctxKey: String { (context.split(separator: ".").last.map(String.init) ?? context) + "." + node.key }

    /// controlli di forma sulle stringhe che si copiano da altre app
    var stringError: String? {
        let t = node.text.trimmingCharacters(in: .whitespaces)
        if t.isEmpty || t.contains("INSERISCI") { return nil }
        if node.key == "bot_token", t.range(of: #"^\d{6,}:[A-Za-z0-9_-]{30,}$"#, options: .regularExpression) == nil {
            return L("Non sembra un codice di bot: copialo intero dal messaggio di BotFather.")
        }
        if context == "indagine" && node.key == "ora_elaborazione" && t.range(of: hhmmPattern, options: .regularExpression) == nil {
            return L("Scrivi l'ora come 09:30.")
        }
        return nil
    }

    var numberOK: Bool {
        normalizeNumber(node.text, wasInteger: true) != nil
    }

    var fieldLabel: some View {
        HStack(spacing: 6) {
            Text(node.kind == .number ? shownTitle(context, node.key) : fieldTitle(context, node.key))
                .foregroundStyle(off ? .secondary : .primary)
            InfoButton(text: helpText(context, node.key), title: node.kind == .number ? shownTitle(context, node.key) : fieldTitle(context, node.key))
            BlockedBadge(rules: blockedBy.filter { !quietRules.contains($0.id) })
            if node.kind == .string && node.text.contains("INSERISCI") {
                // colore degli avvisi come testo (non come fondo: in tema scuro e' giallo e il bianco non si leggerebbe)
                Label("da completare", systemImage: "exclamationmark.triangle.fill")
                    .font(.caption.weight(.semibold)).foregroundStyle(warningColor)
            }
        }
    }
}

/// Lucchetto accanto a una voce senza effetto: il motivo nel tooltip e nel riquadro, con il pulsante per andare alla
/// voce che la blocca. La voce e' grigia; non modificabile solo se una regola non e' di preparazione (DepRule.locks).
struct BlockedBadge: View {
    let rules: [DepRule]
    @State private var show = false
    /// voci generali che bloccano (una per pagina): «Vai a …»
    var places: [(title: String, selection: String)] {
        guard let root = (NSApp.delegate as? App)?.settings.model?.root else { return [] }
        var out: [(title: String, selection: String)] = []
        let here = (NSApp.delegate as? App)?.settings.model?.selection   // la pagina aperta non serve proporla
        for r in rules {
            if let p = blockerPlace(r, root: root), p.selection != here, !out.contains(where: { $0.title == p.title }) { out.append(p) }
        }
        return out
    }
    var summary: String {
        L("Senza effetto perché %@.", rules.map(\.short).joined(separator: " " + L("e", contesto: "congiunzione") + " "))
    }
    var body: some View {
        if !rules.isEmpty {
            Button { show.toggle() } label: {
                Label("senza effetto", systemImage: "lock.fill")
                    .font(.caption).padding(.horizontal, 6).padding(.vertical, 1)
                    .background(Color.secondary.opacity(0.22), in: Capsule()).foregroundStyle(.primary.opacity(0.75))
            }
            .buttonStyle(.borderless)
            .help(summary)
            .popover(isPresented: $show, arrowEdge: .trailing) {
                VStack(alignment: .leading, spacing: 8) {
                    Text(summary).font(.callout.bold())
                    ForEach(rules.map(\.reason), id: \.self) { Text($0).font(.callout) }
                    Text(dependencyLocks(rules)
                         ? L("Il valore resta quello impostato e torna valido da solo quando cambia la voce che la blocca.")
                         : L("Puoi cambiarla già ora: il valore resta salvato e vale quando cambia la voce che la blocca."))
                        .font(.caption).foregroundStyle(.secondary)
                    ForEach(places, id: \.selection) { p in
                        Button("Vai a «\(p.title)»") {
                            show = false
                            (NSApp.delegate as? App)?.settings.show(section: p.selection)
                        }
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(width: 340, alignment: .leading)
                .padding(14)
            }
        }
    }
}

/// Icona "i": al clic apre un riquadro con la spiegazione della voce.
struct InfoButton: View {
    let text: String?
    /// nome della voce per VoiceOver e per l'aiuto (facoltativo: le chiamate senza restano valide)
    var title: String? = nil
    @State private var show = false
    var body: some View {
        if let text = text {
            Button { show.toggle() } label: {
                Image(systemName: "info.circle").foregroundStyle(.secondary)
            }
            .buttonStyle(.borderless)
            .help(title.map { L("Cosa fa «%@»", $0) } ?? L("Cosa fa questa voce"))
            .accessibilityLabel(title.map { L("Spiegazione: %@", $0) } ?? L("Spiegazione della voce"))
            .popover(isPresented: $show, arrowEdge: .trailing) {
                Text(text)
                    .font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(width: 340, alignment: .leading)
                    .padding(14)
            }
        }
    }
}

struct ArrayField: View {
    @ObservedObject var node: JNode
    var context = ""
    @EnvironmentObject var model: SettingsModel
    var blockedBy: [DepRule] {
        guard let loc = locate(node, in: model.root) else { return [] }
        return evaluateDependencies(model.root).blocked[loc.ref] ?? []
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Text(fieldTitle(context, node.key)).foregroundStyle(blockedBy.isEmpty ? .primary : .secondary)
                InfoButton(text: helpText(context, node.key), title: fieldTitle(context, node.key))
                BlockedBadge(rules: blockedBy)
            }
            Group {
                ForEach(node.children) { item in
                    HStack {
                        ArrayItem(node: item)
                        Button { node.children.removeAll { $0.id == item.id } } label: { Image(systemName: "minus.circle") }
                            .buttonStyle(.borderless).help("Rimuovi")
                    }
                }
                // elenchi di blocchi (es. immagini e contorni): «Aggiungi» metterebbe un testo vuoto fra i blocchi
                if ![JNode.Kind.object, .array].contains(node.children.first?.kind ?? .string) {
                    Button {
                        let kind = node.children.first?.kind ?? .string
                        node.children.append(JNode(kind: kind == .number ? .number : .string, text: kind == .number ? "0" : ""))
                    } label: { Label("Aggiungi", systemImage: "plus.circle") }
                        .buttonStyle(.borderless)
                }
            }
            .disabled(dependencyLocks(blockedBy)).opacity(dependencyLocks(blockedBy) ? 0.7 : 1)
        }
    }
}

struct ArrayItem: View {
    @ObservedObject var node: JNode
    var body: some View {
        switch node.kind {
        case .bool: Toggle("", isOn: $node.flag).labelsHidden()
        case .string, .number: TextField("", text: $node.text)
        // blocco: solo le voci (il contenuto intero puo' essere lungo centinaia di KB, es. immagini in base64)
        case .object: Text("{ " + node.children.map(\.key).joined(separator: ", ") + " }").font(.caption.monospaced())
            .foregroundStyle(.secondary).lineLimit(2)
        case .array: Text("[\(node.children.count) elementi]").font(.caption.monospaced()).foregroundStyle(.secondary)
        case .null: Text("null").font(.caption.monospaced()).foregroundStyle(.secondary)
        }
    }
}

// ---------------------------------------------------------------- finestra

extension Array { subscript(safe i: Int) -> Element? { indices.contains(i) ? self[i] : nil } }

final class SettingsPageController {
    var model: SettingsModel?
    let configPath: URL

    init(configPath: URL) {
        self.configPath = configPath
    }

    /// Pagina «Impostazioni» della finestra unica. camera: apre direttamente la sua scheda (dalla Live view)
    func show(camera: String? = nil, section: String? = nil) {
        guard (NSApp.delegate as? App)?.main.show(.settings) == true, let m = model else { return }
        // con una telecamera, section "parte:<aree|protezione|avvio_analisi|indirizzo|riconoscimento|notifiche>"
        // apre la sua scheda su quella parte (target «parte:» della prontezza)
        if let section, !(camera != nil && section.hasPrefix("parte:")) { m.selection = section }
        if let camera, let c = m.cameras?.children.first(where: { $0.child("nome")?.text == camera }) {
            if let section, section.hasPrefix("parte:") { m.focusPart = String(section.dropFirst(6)) }
            m.selection = "cam:" + c.id.uuidString
        }
    }

    /// Prima di mostrare la pagina: legge il file delle impostazioni se non e' gia' letto (come l'apertura della
    /// finestra di prima, con le stesse domande se e' illeggibile). Falso = la pagina non si apre.
    func prepare() -> Bool {
        if model != nil { return true }
        createFromExampleIfMissing()
        let m: SettingsModel
        do { m = try SettingsModel(path: configPath) } catch {
            NSApp.activate(ignoringOtherApps: true)   // le domande davanti, anche aperte dal menu della barra
            // file illeggibile: si propone l'ultima copia salvata (config.json.bak, scritta a ogni salvataggio) se si legge
            let fm = FileManager.default
            let dir = configPath.deletingLastPathComponent()
            let bak = dir.appendingPathComponent("config.json.bak")
            let bakOK: Bool = {
                guard let t = try? String(contentsOf: bak, encoding: .utf8) else { return false }
                var p = JParser(t)
                guard let r = try? p.parse() else { return false }
                return r.kind == .object
            }()
            let a = NSAlert()
            let exists = fm.fileExists(atPath: configPath.path)
            a.messageText = exists ? L("Il file delle impostazioni è danneggiato") : L("Il file delle impostazioni non c'è")
            a.informativeText = (exists ? L("Forse è stato modificato a mano.") : L("Forse è stato spostato o cancellato."))
                + (bakOK ? " " + (exists ? L("Puoi tornare all'ultima copia salvata dal programma: il file danneggiato resta conservato a parte.")
                                         : L("Puoi tornare all'ultima copia salvata dal programma.")) : "")
                + "\n\n" + L("Dettagli: %@", "\(error)")
            if bakOK { a.addButton(withTitle: L("Ripristina l'ultima copia salvata")) }
            if exists { a.addButton(withTitle: L("Apri il file (per esperti)")) }
            a.addButton(withTitle: L("Annulla"))
            let r = a.runModal()
            let restore = bakOK && r == .alertFirstButtonReturn
            let openFile = exists && (bakOK ? r == .alertSecondButtonReturn : r == .alertFirstButtonReturn)
            if restore {
                // il file rotto si tiene (config.json.rotto, o con data se c'e' gia'); niente riavvio automatico
                var kept = dir.appendingPathComponent("config.json.rotto")
                if fm.fileExists(atPath: kept.path) {
                    let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd_HH-mm-ss"
                    kept = dir.appendingPathComponent("config.json.rotto-" + f.string(from: Date()))
                }
                do {
                    // copia del rotto, poi sostituzione in un colpo solo: il file non manca mai, nemmeno a meta'
                    if exists { try fm.copyItem(at: configPath, to: kept) }
                    let tmp = dir.appendingPathComponent(".config.json.\(getpid()).ripristino")
                    try? fm.removeItem(at: tmp)
                    try fm.copyItem(at: bak, to: tmp)
                    try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: tmp.path)
                    if exists { _ = try fm.replaceItemAt(configPath, withItemAt: tmp) } else { try fm.moveItem(at: tmp, to: configPath) }
                    try? fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: configPath.path)
                    try? fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: kept.path)
                } catch {
                    let e = NSAlert()
                    e.messageText = L("Ripristino non riuscito")
                    e.informativeText = L("La copia salvata non si è potuta rimettere al suo posto.") + "\n" + L("Dettagli: %@", error.localizedDescription)
                    e.runModal()
                    updateActivationPolicy()
                    return false
                }
                return prepare()
            }
            if openFile && exists {
                NSWorkspace.shared.open([configPath], withApplicationAt: URL(fileURLWithPath: "/System/Applications/TextEdit.app"),
                                        configuration: NSWorkspace.OpenConfiguration())
            }
            updateActivationPolicy()
            return false
        }
        model = m
        if needsGettingStarted(m.root) { m.selection = "iniziare" }   // nessuna telecamera pronta: i primi passi
        // solo per le prove: --sezione sec:eventi | cam:N (indice della telecamera)
        if let i = CommandLine.arguments.firstIndex(of: "--sezione"), i + 1 < CommandLine.arguments.count {
            let v = CommandLine.arguments[i + 1]
            if v.hasPrefix("cam:"), let n = Int(v.dropFirst(4)), let c = m.cameras?.children[safe: n] {
                m.selection = "cam:" + c.id.uuidString
            } else { m.selection = v }
        }
        return true
    }

    /// Primo avvio (installazione nuova): senza file delle impostazioni e senza una copia salvata valida si parte dal
    /// modello config.example.json (dentro l'app con il codice, Resources/codice; in sviluppo accanto a config.json),
    /// copiato con permessi 600; un file che c'e' non si tocca mai.
    /// Con una copia salvata valida resta la domanda di ripristino (e' un recupero, non un primo avvio).
    func createFromExampleIfMissing() {
        let fm = FileManager.default
        let dir = configPath.deletingLastPathComponent()
        guard let example = [Paths.script("config.example.json"), dir.appendingPathComponent("config.example.json")]
                .first(where: { fm.fileExists(atPath: $0.path) }),
              !fm.fileExists(atPath: configPath.path) else { return }
        let bak = dir.appendingPathComponent("config.json.bak")
        if let t = try? String(contentsOf: bak, encoding: .utf8) {
            var p = JParser(t)
            if let r = try? p.parse(), r.kind == .object { return }
        }
        let tmp = dir.appendingPathComponent(".config.json.\(getpid()).nuovo")
        try? fm.removeItem(at: tmp)
        do {
            try fm.copyItem(at: example, to: tmp)
            try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: tmp.path)
            try fm.moveItem(at: tmp, to: configPath)   // non sovrascrive: se nel frattempo il file c'e', resta quello
        } catch { try? fm.removeItem(at: tmp) }
    }

    /// Uscita dalla pagina (closing falso: un'altra pagina; vero: chiusura della finestra o uscita dal programma).
    /// Con modifiche non salvate la domanda di sempre: Salva / Non salvare / «Resta qui» (o «Annulla» chiudendo).
    /// «Non salvare» cambiando pagina rimette i valori del file: tornando la pagina e' senza modifiche, come una
    /// finestra riaperta.
    func confirmLeave(closing: Bool) -> Bool {
        guard let m = model, m.dirty else { return true }
        let a = NSAlert()
        a.messageText = L("Hai modifiche non salvate in «%@»", m.pageTitle(m.selection))
        a.informativeText = closing ? L("Vuoi salvarle prima di chiudere?") : L("Vuoi salvarle prima di cambiare pagina?")
        a.addButton(withTitle: L("Salva"))
        a.addButton(withTitle: L("Non salvare"))
        a.addButton(withTitle: closing ? L("Annulla") : L("Resta qui"))
        NSApp.activate(ignoringOtherApps: true)
        switch a.runModal() {
        case .alertFirstButtonReturn:
            do { try m.save() } catch {
                let e = NSAlert(); e.messageText = L("Salvataggio non riuscito"); e.informativeText = saveErrorText(error); e.runModal()
                return false
            }
        case .alertSecondButtonReturn:
            if !closing { m.selection = m.revert(mapping: m.selection) }
        default: return false
        }
        syncUnsavedMarker()
        return true
    }

    /// Finestra chiusa: alla prossima apertura le impostazioni si rileggono dal file.
    func windowClosed() { model = nil; setUnsavedMarker(false) }

    /// <dati>/.modifiche_non_salvate finche' ci sono modifiche non salvate (installa.sh aspetta prima di aggiornare).
    func syncUnsavedMarker() { setUnsavedMarker(model?.dirty ?? false) }
}


/// Posizione della telecamera (interna / esterna): serve ad accendere e spegnere a gruppi da menu e Telegram.
/// Vale per tutta la telecamera fisica: cambiandola su un obiettivo si scrive su tutti.
struct PlacePicker: View {
    @ObservedObject var cam: JNode
    @EnvironmentObject var model: SettingsModel
    var siblings: [JNode] {
        guard cameraLens(cam) != nil else { return [cam] }
        let base = cameraBaseName(cam.child("nome")?.text ?? "")
        return model.cameras?.children.filter { cameraLens($0) != nil && cameraBaseName($0.child("nome")?.text ?? "") == base } ?? [cam]
    }
    var body: some View {
        LabeledContent {
            Picker("", selection: Binding(get: { cam.child("posizione")?.text ?? "" }, set: { v in
                for c in siblings {
                    setField(c, "posizione", v)
                    // subito dopo il nome, come nelle telecamere nuove
                    if let i = c.children.firstIndex(where: { $0.key == "posizione" }), let n = c.children.firstIndex(where: { $0.key == "nome" }), i != n + 1 {
                        let node = c.children.remove(at: i); c.children.insert(node, at: min(n + 1, c.children.count))
                    }
                    c.objectWillChange.send()
                }
                model.objectWillChange.send()
            })) {
                Text("Interna").tag("interna")
                Text("Esterna").tag("esterna")
                Text("Non indicata").tag("")
            }
            .labelsHidden().fixedSize()
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) { Text("Posizione"); InfoButton(text: L("Interna o esterna. Non cambia come lavora la telecamera: serve solo a comandarle a gruppi, per esempio spegnere le interne quando sei in casa e lasciare accese le esterne."), title: L("Posizione")) }
                Text((cam.child("posizione")?.text ?? "").isEmpty ? L("Indica se è interna o esterna per comandarla insieme alle altre.")
                     : L("Serve per accendere o spegnere insieme le telecamere interne o esterne, dal menu e da Telegram."))
                    .font(.caption).foregroundStyle((cam.child("posizione")?.text ?? "").isEmpty ? warningColor : Color.secondary)
            }
        }
    }
}
