import AppKit
import SwiftUI

// Prontezza degli avvisi (26/11, revisione UX): «questa telecamera ti avvisera' davvero? cosa manca?».
// STESSA logica e STESSE frasi di notifiche.readiness / readiness_summary in Python (usate dal bot): barra, Live view e
// scheda della telecamera non devono piu' dire «attiva» quando nessun avviso puo' partire. Solo lettura del config.
// Le condizioni ricopiano il servizio (events.Notifier, telegram.configured/user_entries/sees, alexa.configured,
// alarm.Alarm.ready/_run/sos, azioni_tuya.Actions.ready, dettaglio.is_detail, recorder.load_config/run/cam_name): per
// questo i valori si leggono «alla Python» (pyTruthy, pyStr, pyChild = ULTIMA voce con quel nome, come json.loads) e
// non con le regole dell'interfaccia (es. hasInsideArea guarda tutte le inquadrature, il servizio solo la prima).
// Controllo: SentiaVMS --prontezza <config> deve dare lo stesso JSON di notifiche.py --prontezza
// (prove/prova_prontezza.py). Non si considerano programmazioni in corso ne' stato del programma: li aggiunge chi mostra.
// Limite: se un destinatario Telegram ha gia' aperto il bot (telegram_chat.json) non si controlla.
// Versione 2 (2/12): eventi e canali solo sulla telecamera (notifiche.<evento>.attivo + canali), nessun interruttore
// generale dei canali; con un config non convertito (versione_impostazioni < 2) nessun evento e' scelto.
// Lingua (10/12): frasi e tabelle tradotte con L() e le STESSE chiavi (forma Swift %@/%lld) che notifiche.py usa con
// lingua.t (`_tt`): le due uscite restano uguali in ogni lingua; codici, eventi e canali nel JSON non si traducono.

enum ReadyLevel: String {
    case nonScelto = "non_scelto", fermo, parziale, pronto
    /// Ordine dal peggiore (fermo) al migliore; nonScelto e' neutro e non entra nel confronto.
    var rank: Int { [.fermo: 0, .parziale: 1, .pronto: 2][self] ?? 3 }
}

/// target = dove si sistema il problema. Valori ammessi:
/// - "sec:<chiave>": pagina delle Impostazioni (selezione «sec:<chiave>»). Settings mostra la pagina solo se la chiave
///   esiste nel config (es. «verifica_vlm» assente = pagina vuota): il chiamante ripieghi su una pagina generale.
/// - "parte:<aree|indirizzo|avvio_analisi>": una parte della scheda della telecamera; la
///   selezione e' quella della telecamera (`selection(for:)`), la parte da mostrare e' `part`.
/// - "azione:accendi": non si sistema da una pagina: si accende la telecamera (sorveglianza.py --imposta).
/// - nil: nessun posto (es. valore non valido: si corregge il file delle impostazioni).
struct ReadinessIssue {
    let code: String
    let text: String
    let target: String?

    /// Parte della scheda della telecamera da aprire (solo per i target «parte:»).
    var part: String? { target.flatMap { $0.hasPrefix("parte:") ? String($0.dropFirst(6)) : nil } }

    /// Selezione delle Impostazioni (`SettingsModel.selection`) per sistemare il problema di questa telecamera: «sec:…»
    /// cosi' com'e', le parti della scheda -> «cam:» + id del NODO della telecamera nel modello delle Impostazioni (per
    /// una telecamera a due obiettivi il primo obiettivo, come la barra laterale); nil per le azioni o senza posto.
    func selection(for cam: JNode) -> String? {
        guard let t = target else { return nil }
        if t.hasPrefix("sec:") { return t }
        if t.hasPrefix("parte:") { return "cam:" + cam.id.uuidString }
        return nil
    }
}

struct EventReadiness {
    let event: String
    let level: ReadyLevel
    let chosen: [String]
    let channels: [String]   // canali che partiranno davvero (vuoto se l'evento non puo' scattare)
    let issues: [ReadinessIssue]
}

struct CameraReadiness {
    let name: String
    let isDetail: Bool
    let principal: String?
    let events: [EventReadiness]

    /// Il peggiore fra gli eventi con canali scelti; nonScelto se nessun evento ne ha (o obiettivo di dettaglio).
    /// «parziale» invece di «fermo» se un evento avvisa comunque (= notifiche._camera_text: livello, frase e riepilogo
    /// dicono la stessa cosa).
    var level: ReadyLevel {
        let w = events.filter { $0.level != .nonScelto }.map(\.level).min { $0.rank < $1.rank } ?? .nonScelto
        if w == .fermo && events.contains(where: { !$0.channels.isEmpty }) { return .parziale }
        return w
    }

    /// Una frase: «Pronta: Estraneo su Telegram e Allarme» / «Non avvisa: manca un'area «dentro»…» (= notifiche._camera_text).
    var summary: String {
        if let p = principal { return L("Obiettivo di dettaglio: gli avvisi sono quelli di %@", p) }
        let chosen = events.filter { $0.level != .nonScelto }
        if chosen.isEmpty { return L("Nessun avviso scelto") }
        // spenta di proposito: una frase breve; l'elenco completo resta in issues per la scheda
        if chosen.contains(where: { $0.issues.contains { $0.code == "telecamera_spenta" } }) { return L("Spenta: non avvisa") }
        let works = chosen.filter { !$0.channels.isEmpty }.map {
            L("%@ su %@", readinessEventShort[$0.event] ?? $0.event, italianJoin($0.channels.map { readinessChannelTitle[$0] ?? $0 }))
        }
        var issues: [String] = []
        for e in chosen { for i in e.issues where !issues.contains(i.text) { issues.append(i.text) } }
        if level == .pronto { return L("Pronta: %@", works.joined(separator: "; ")) }
        if works.isEmpty { return L("Non avvisa: %@", issues.joined(separator: "; ")) }
        return L("Avvisa in parte (%@): %@", works.joined(separator: "; "), issues.joined(separator: "; "))
    }
}

/// Colore degli avvisi «da sistemare» (livello fermo/parziale). DISTINTO dall'accento: se l'accento di sistema e'
/// arancione, un avviso arancione sembrerebbe un pulsante. Ocra scura spostata verso il giallo in tema chiaro (tinta
/// ~48°, contrasto ~5,5:1 su bianco e ~4,7:1 sullo sfondo della finestra: si legge anche come testo breve), giallo di
/// sistema in tema scuro. Usarlo sempre accanto a un'icona (exclamationmark.triangle.fill): il significato non deve
/// dipendere dal solo colore. Non per i pulsanti.
let warningColor = Color(nsColor: NSColor(name: nil) { ap in
    ap.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? .systemYellow : NSColor(srgbRed: 0.50, green: 0.40, blue: 0.0, alpha: 1)
})

/// = notifiche.ISSUE_TEXT (stesse chiavi, stesse frasi).
let readinessIssueText: [String: String] = [
    "da_completare": L("l'indirizzo della telecamera è da completare"),
    "telecamera_spenta": L("la telecamera è spenta"),
    "riconoscimento_spento": L("il riconoscimento delle persone è spento"),
    "valore_non_valido": L("un valore delle notifiche o della protezione non è valido: l'analisi non può partire"),
    "estraneo_spento": L("l'avviso «Estraneo nella proprietà» è spento in «Eventi e spezzoni»"),        // (versione 1)
    "accecamento_spento": L("l'avviso «Telecamera accecata o oscurata» è spento in «Eventi e spezzoni»"),  // (versione 1)
    "verifica_spenta": L("la seconda verifica (persona o animale) è spenta"),
    "senza_aree_dentro": L("manca un'area «dentro» (scheda della telecamera › Aree della proprietà)"),
    "rilevamento_spento": L("il rilevamento dell'accecamento è spento"),
    "solo_su_evento": L("l'analisi parte solo sugli eventi della telecamera: l'accecamento non si può controllare"),
    "telegram_spento": L("Telegram non è configurato (codice del bot e almeno un destinatario)"),
    "telegram_nessuno_vede": L("nessun destinatario Telegram vede questa telecamera"),
    "alexa_spenta": L("nessun account Alexa con un Echo collegato"),
    "allarme_spento": L("la centrale d'allarme non è configurata"),
    "allarme_senza_conferma": L("l'allarme chiede conferma su Telegram, ma nessuno può riceverla"),
    "allarme_in_prova": L("l'allarme è in modalità prova: la sirena non suona"),
    "automazioni_spente": L("nessuna automazione è pronta"),
]

/// Dove si sistema ogni problema (valori ammessi: commento di ReadinessIssue).
let readinessIssueTarget: [String: String] = [
    // (versione 1: riconoscimento_spento, estraneo_spento, accecamento_spento e rilevamento_spento non si producono piu')
    "da_completare": "parte:indirizzo", "telecamera_spenta": "azione:accendi", "verifica_spenta": "sec:verifica_vlm",
    "senza_aree_dentro": "parte:aree", "solo_su_evento": "parte:avvio_analisi",
    "telegram_spento": "sec:notifiche_telegram", "telegram_nessuno_vede": "sec:notifiche_telegram",
    "alexa_spenta": "sec:notifiche_alexa", "allarme_spento": "sec:allarme_tuya", "allarme_senza_conferma": "sec:allarme_tuya",
    "allarme_in_prova": "sec:allarme_tuya", "automazioni_spente": "sec:azioni_tuya",
]

let readinessEvents = ["estraneo", "accecamento"]
let readinessChannels = ["telegram", "alexa", "allarme", "automazioni"]
let readinessEventShort = ["estraneo": L("Estraneo"), "accecamento": L("Accecamento")]
let readinessChannelTitle = ["telegram": "Telegram", "alexa": "Alexa", "allarme": L("Allarme"), "automazioni": L("Automazioni")]

func readinessIssue(_ code: String) -> ReadinessIssue {
    ReadinessIssue(code: code, text: readinessIssueText[code] ?? code, target: readinessIssueTarget[code])
}

// ---------------------------------------------------------------- valori letti come in Python

fileprivate extension JNode {
    /// d.get(k) di Python: con una chiave ripetuta nel file json.loads tiene l'ULTIMA (child() la prima).
    func pyChild(_ k: String) -> JNode? { children.last { $0.key == k } }
}

/// bool(valore) di Python; nil (voce assente) = predefinito.
private func pyTruthy(_ n: JNode?, _ def: Bool = false) -> Bool {
    guard let n else { return def }
    switch n.kind {
    case .bool: return n.flag
    case .null: return false
    case .string: return !n.text.isEmpty
    case .number: return (Double(n.text) ?? 0) != 0
    case .object, .array: return !n.children.isEmpty
    }
}

/// str(valore) di Python, quanto basta per cercare «INSERISCI» e per i confronti di testo.
private func pyStr(_ n: JNode?) -> String {
    guard let n else { return "None" }
    switch n.kind {
    case .string, .number: return n.text
    case .bool: return n.flag ? "True" : "False"
    case .null: return "None"
    case .object: return "{" + n.children.map { "'\($0.key)': " + pyStr($0) }.joined(separator: ", ") + "}"
    case .array: return "[" + n.children.map { pyStr($0) }.joined(separator: ", ") + "]"
    }
}

/// float(valore) di Python riesce? Numeri e bool si'; testo con spazi intorno, segno, «inf»/«nan», «_» fra cifre.
/// Limite: casi rari come «nan(…)» non sono distinti (il servizio li rifiuterebbe).
private func pyFloatOK(_ n: JNode?) -> Bool {
    guard let n else { return false }
    switch n.kind {
    case .number, .bool: return true
    case .string:
        var s = n.text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if s.isEmpty || s.contains("x") { return false }          // niente esadecimale (Double lo accetta, Python no)
        if s.contains("_") {
            // solo fra due cifre, come Python
            guard s.range(of: #"(^|\D)_|_(\D|$)"#, options: .regularExpression) == nil else { return false }
            s = s.replacingOccurrences(of: "_", with: "")
        }
        let u = s.hasPrefix("+") || s.hasPrefix("-") ? String(s.dropFirst()) : s
        if ["inf", "infinity", "nan"].contains(u) { return true }
        return u.first.map { $0.isNumber || $0 == "." } == true && Double(s) != nil
    default: return false
    }
}

/// d.get(k) or {} / isinstance(..., dict)
private func obj(_ n: JNode?) -> JNode? { n?.kind == .object ? n : nil }
private func arr(_ n: JNode?) -> [JNode] { n?.kind == .array ? n!.children : [] }
/// (v or {}).get(...) non solleva: v falso o oggetto
private func getOK(_ n: JNode?) -> Bool { !pyTruthy(n) || n!.kind == .object }
/// str(d.get(k, "")) con il predefinito «""» per la voce assente
private func getStr(_ d: JNode?, _ k: String, _ def: String = "") -> String {
    guard let v = d?.pyChild(k) else { return def }
    return pyStr(v)
}
private func strippedPy(_ s: String) -> String { s.trimmingCharacters(in: .whitespacesAndNewlines) }
private func isStr(_ n: JNode?, _ s: String) -> Bool { n?.kind == .string && n!.text == s }

/// = recorder.opt: primo valore presente fra i nomi.
private func opt(_ d: JNode, _ keys: [String]) -> JNode? { keys.lazy.compactMap { d.pyChild($0) }.first }

/// = dettaglio._name
private func readyCamName(_ c: JNode) -> String {
    if pyTruthy(c.pyChild("nome")) { return pyStr(c.pyChild("nome")) }
    if pyTruthy(c.pyChild("name")) { return pyStr(c.pyChild("name")) }
    return ""
}

/// = recorder.cam_name (safe_name): il nome con cui il servizio manda le foto (telegram.sees lo confronta).
private func serviceCamName(_ c: JNode) -> String {
    let raw = opt(c, ["nome", "name"]).map { pyStr($0) } ?? "camera"
    let s = strippedPy(raw.replacingOccurrences(of: #"[^\w\- ]+"#, with: "_", options: .regularExpression))
    return s.isEmpty ? "camera" : s
}

/// = recorder.load_config: conta la PRESENZA della voce («telecamere»: [] non ripiega su «cameras»).
private func readyCams(_ root: JNode) -> [JNode] {
    arr(opt(root, ["telecamere", "cameras"])).filter { $0.kind == .object }
}

private func italianJoin(_ items: [String]) -> String {
    items.count <= 1 ? items.joined() : L("%@ e %@", items.dropLast().joined(separator: ", "), items.last!)
}

private func hasLensSuffix(_ n: String) -> Bool { n.range(of: lensSuffixPattern, options: .regularExpression) != nil }

// ---------------------------------------------------------------- canali (come il servizio)

private struct TGEntry { let allarme: Bool; let all: Bool; let cams: [String] }

/// = telegram.user_entries (nome, permesso allarme, telecamere): voce di testo = tutto; oggetto: permessi assenti = no,
/// telecamere «tutte» solo se scritto (o con i comandi senza elenco), altrimenti l'elenco.
private func telegramEntries(_ root: JNode) -> [TGEntry] {
    arr(obj(root.pyChild("notifiche_telegram"))?.pyChild("utenti")).compactMap { u -> TGEntry? in
        let full = u.kind == .string
        guard full || (u.kind == .object && !u.children.isEmpty) else { return nil }
        let name = full ? strippedPy(u.text) : strippedPy(getStr(u, "utente"))
        guard !name.isEmpty, !name.contains("INSERISCI") else { return nil }
        let cmd = full || pyTruthy(u.pyChild("comandi"))
        let t = full ? nil : u.pyChild("telecamere").flatMap { $0.kind == .null ? nil : $0 }   // null = assente (is None)
        let tutte = isStr(t, "tutte") || (t?.kind == .array && t!.children.count == 1 && isStr(t!.children[0], "tutte"))
        let all = full || tutte || (t == nil && cmd)
        return TGEntry(allarme: full || pyTruthy(u.pyChild("allarme")), all: all,
                       cams: all ? [] : arr(t).map { pyStr($0) })
    }
}

/// = telegram.sees: nome esatto o della camera fisica (senza l'obiettivo), mai per prefisso.
private func tgSees(_ e: TGEntry, _ camera: String) -> Bool {
    e.all || e.cams.contains(camera) || e.cams.contains(cameraBaseName(camera))
}

/// = telegram.configured: codice del bot e almeno un destinatario (nessun interruttore: versione 2)
private func telegramReady(_ root: JNode) -> Bool {
    let s = obj(root.pyChild("notifiche_telegram"))
    let tok = strippedPy(getStr(s, "bot_token"))
    return !tok.isEmpty && !tok.contains("INSERISCI") && !telegramEntries(root).isEmpty
}

/// = alexa._filled
private func filled(_ v: JNode?) -> Bool {
    let s = pyTruthy(v) ? pyStr(v) : ""
    return !strippedPy(s).isEmpty && !pyStr(v).contains("INSERISCI")
}

/// = alexa.configured: un account con codice ed Echo (nessun interruttore: versione 2).
private func alexaReady(_ root: JNode) -> Bool {
    let s = obj(root.pyChild("notifiche_alexa"))
    let accReady = arr(s?.pyChild("account")).contains { a in
        guard a.kind == .object else { return false }
        let devs = arr(a.pyChild("dispositivi")).map { d in d.kind == .object ? d.pyChild("id") : d }
        return filled(a.pyChild("token")) && devs.contains { filled($0) }
    }
    return accReady
}

/// = alarm.Alarm(cfg).ready(): dati della centrale compilati (nessun interruttore: versione 2)
private func alarmReady(_ root: JNode) -> Bool {
    let a = obj(root.pyChild("allarme_tuya"))
    return ["device_id", "ip", "local_key"].allSatisfy {
        pyTruthy(a?.pyChild($0)) && !pyStr(a?.pyChild($0)).contains("INSERISCI")
    }
}

/// = shelly.configured
private func shellyReady(_ root: JNode) -> Bool {
    let s = obj(root.pyChild("shelly"))
    return ["auth_key", "server_uri"].allSatisfy { pyTruthy(s?.pyChild($0)) && !pyStr(s?.pyChild($0)).contains("INSERISCI") }
}

/// = azioni_tuya.Action.valid(a, cfg) is None
private func actionValid(_ a: JNode, _ root: JNode) -> Bool {
    if !pyTruthy(a.pyChild("attiva"), true) { return false }
    let forbidden = getStr(a, "dispositivo").lowercased().contains("sparo")   // = tuya_dispositivi.vietato
    let isNone = { (k: String) in a.pyChild(k) == nil || a.pyChild(k)!.kind == .null }
    if isStr(a.pyChild("fonte"), "shelly") {
        return pyTruthy(a.pyChild("device_id")) && !isNone("canale") && shellyReady(root) && !forbidden
            && a.pyChild("stato")?.kind == .bool && a.pyChild("stato_finale")?.kind == .bool
    }
    for k in ["device_id", "ip", "local_key", "dp"] where !pyTruthy(a.pyChild(k)) || pyStr(a.pyChild(k)).contains("INSERISCI") {
        return false
    }
    return !forbidden && !isNone("stato") && !isNone("stato_finale")
}

/// = azioni_tuya.Actions(cfg).ready(). Le luci della simulazione (solo «estraneo», solo col buio e in una sera
/// programmata) non si possono prevedere dal config: il canale conta come «parte» solo con automazioni pronte.
private func actionsReady(_ root: JNode) -> Bool {
    let s = obj(root.pyChild("azioni_tuya"))
    return arr(s?.pyChild("azioni")).contains { $0.kind == .object && actionValid($0, root) }
}

/// Il canale e' configurato (= telegram.configured, alexa.configured, alarm.Alarm.ready, azioni_tuya.Actions.ready):
/// per la matrice delle dipendenze e i riepiloghi delle pagine. Nessun interruttore generale (versione 2).
func alertChannelConfigured(_ ch: String, _ root: JNode) -> Bool {
    switch ch {
    case "telegram": return telegramReady(root)
    case "alexa": return alexaReady(root)
    case "allarme": return alarmReady(root)
    case "automazioni": return actionsReady(root)
    default: return false
    }
}

/// Codice del problema del canale o nil (parte) (= notifiche._telegram_issue / _alarm_issue / ...).
private func channelIssue(_ ch: String, _ root: JNode, _ cam: JNode) -> String? {
    switch ch {
    case "telegram":
        // Notifier._route -> notify_photo/send_async(camera=nome): arriva solo a chi vede la telecamera
        if !telegramReady(root) { return "telegram_spento" }
        let name = serviceCamName(cam)
        return telegramEntries(root).contains { tgSees($0, name) } ? nil : "telegram_nessuno_vede"
    case "alexa": return alexaReady(root) ? nil : "alexa_spenta"
    case "allarme":
        // alarm.Alarm._run: con la conferma da Telegram l'SOS parte solo dopo «Suona allarme» (domanda a chi ha il
        // permesso allarme); in modalita' prova (predefinita) alarm.sos non lo manda mai
        if !alarmReady(root) { return "allarme_spento" }
        let a = obj(root.pyChild("allarme_tuya"))
        // senza Telegram configurato la conferma e' ignorata e vale il conto alla rovescia (l'SOS parte)
        if pyTruthy(a?.pyChild("conferma_da_telegram")) && telegramReady(root)
            && !telegramEntries(root).contains(where: { $0.allarme }) { return "allarme_senza_conferma" }
        if pyTruthy(a?.pyChild("modalita_prova"), true) { return "allarme_in_prova" }
        return nil
    case "automazioni": return actionsReady(root) ? nil : "automazioni_spente"
    default: return nil
    }
}

// ---------------------------------------------------------------- telecamera

/// = notifiche.converted: int(config["versione_impostazioni"]) >= 2 (voce assente = 1), con le regole di int() di Python.
func settingsConverted(_ root: JNode) -> Bool {
    guard let v = root.pyChild("versione_impostazioni") else { return false }
    return (pyInt(v) ?? 0) >= 2
}

/// int(valore) di Python; nil se solleva (None, liste, oggetti, testo non intero, inf/nan).
private func pyInt(_ n: JNode) -> Int? {
    switch n.kind {
    case .bool: return n.flag ? 1 : 0
    case .number:
        guard let d = Double(n.text), d.isFinite else { return nil }
        return d >= Double(Int.max) ? Int.max : d <= Double(Int.min) ? Int.min : Int(d)
    case .string:
        var t = n.text.trimmingCharacters(in: .whitespacesAndNewlines)
        if t.hasPrefix("+") || t.hasPrefix("-") {
            let neg = t.hasPrefix("-"); t.removeFirst()
            guard let v = pyIntDigits(t) else { return nil }
            return neg ? -v : v
        }
        return pyIntDigits(t)
    default: return nil
    }
}

/// cifre con «_» solo fra due cifre (come int() di Python)
private func pyIntDigits(_ t: String) -> Int? {
    guard !t.isEmpty, t.range(of: #"^[0-9]+(_[0-9]+)*$"#, options: .regularExpression) != nil else { return nil }
    return Int(t.replacingOccurrences(of: "_", with: "")) ?? Int.max
}

/// = notifiche._chosen (cam_channels senza eccezioni): canali scelti di un evento ATTIVO sulla telecamera, solo con il
/// config convertito alla versione 2. Letto alla Python.
private func chosenChannels(_ root: JNode, _ cam: JNode, _ event: String) -> [String] {
    let e = obj(obj(cam.pyChild("notifiche"))?.pyChild(event))
    guard settingsConverted(root), pyTruthy(e?.pyChild("attivo")) else { return [] }
    return readinessChannels.filter { pyTruthy(e?.pyChild($0)) }
}

/// = dettaglio.is_detail (regola sul NOME, non sul modello come lensSiblings): nome del primo «principale».
private func readinessPrincipal(_ root: JNode, _ cam: JNode) -> String? {
    guard isStr(cam.pyChild("ruolo"), "dettaglio") else { return nil }
    let n = readyCamName(cam)
    guard hasLensSuffix(n) else { return nil }
    let key = cameraBaseName(n)
    // = dettaglio._siblings: «telecamere» or «cameras» (sulla verita' del valore)
    let list = pyTruthy(root.pyChild("telecamere")) ? root.pyChild("telecamere") : root.pyChild("cameras")
    for c in arr(list) where c.kind == .object {
        let cn = readyCamName(c)
        if c !== cam, cn != n, hasLensSuffix(cn), cameraBaseName(cn) == key, isStr(c.pyChild("ruolo"), "principale") { return cn }
    }
    return nil
}

/// INSERISCI nell'indirizzo (recorder.load_config) o nessun url: recorder.run analizza solo camere con un url RTSP
/// locale (input_args o device_id del cloud registrano ma non analizzano: niente avvisi).
private func readinessIncomplete(_ cam: JNode) -> Bool {
    if ["url", "device_id"].contains(where: { getStr(cam, $0).contains("INSERISCI") }) { return true }
    return !pyTruthy(cam.pyChild("url"))
}

/// = notifiche._service_reads_ok: events.watch_camera chiama all'avvio enabled (tutti e due gli eventi), cam_channels e
/// protection: un valore che li fa sollevare ferma l'analisi, quindi tutti e due gli avvisi.
private func readinessServiceReadsOK(_ root: JNode, _ cam: JNode) -> Bool {
    for e in readinessEvents {
        // = _ev_block: un blocco che non e' un oggetto vale spento (non e' un errore)
        if let p = obj(obj(cam.pyChild("notifiche"))?.pyChild(e))?.pyChild("pausa_minuti"), !pyFloatOK(p) { return false }
    }
    let p = cam.pyChild("protezione")
    guard getOK(p) else { return false }
    for (k, f) in [("accecamento", "sensibilita"), ("hlc", "intensita")] {
        let v = obj(p)?.pyChild(k)
        guard getOK(v) else { return false }
        if let x = obj(v)?.pyChild(f), !pyFloatOK(x) { return false }
    }
    return true
}

/// = events.inside_areas: solo la PRIMA inquadratura delle aree, zona «dentro» con almeno 3 punti.
private func readinessHasInside(_ cam: JNode) -> Bool {
    guard let v = arr(cam.pyChild("aree")).first else { return false }
    return arr(obj(v)?.pyChild("zone")).contains {
        $0.kind == .object && isStr($0.pyChild("tipo"), "dentro") && arr($0.pyChild("punti")).count >= 3
    }
}

/// events.watch_camera: il controllo dell'accecamento gira solo con analisi continua; «solo su evento» senza eventi
/// scelti resta continua (verificato sul codice: blind.update solo con src None). Come il servizio
/// (`for e in aa.get("eventi", [])`): una stringa conta per i suoi caratteri, un oggetto per le chiavi.
private func readinessOnlyOnEvent(_ cam: JNode) -> Bool {
    let aa = obj(cam.pyChild("avvio_analisi"))
    guard pyTruthy(aa?.pyChild("solo_su_evento")) else { return false }
    guard let ev = aa?.pyChild("eventi") else { return false }
    switch ev.kind {
    case .array: return ev.children.contains { !strippedPy(pyStr($0)).isEmpty }
    case .string: return ev.text.contains { !$0.isWhitespace }
    case .object: return ev.children.contains { !strippedPy($0.key).isEmpty }
    default: return false
    }
}

private func cameraOn(_ cam: JNode) -> Bool { pyTruthy(opt(cam, ["attiva", "enabled"]), true) }

func alertReadiness(root: JNode, cam: JNode) -> CameraReadiness {
    let name = readyCamName(cam)
    if let p = readinessPrincipal(root, cam) { return CameraReadiness(name: name, isDetail: true, principal: p, events: []) }
    var base: [String] = []
    if readinessIncomplete(cam) { base.append("da_completare") }
    if !cameraOn(cam) { base.append("telecamera_spenta") }
    if !readinessServiceReadsOK(root, cam) { base.append("valore_non_valido") }
    var events: [EventReadiness] = []
    for ev in readinessEvents {
        let chosen = chosenChannels(root, cam, ev)
        if chosen.isEmpty {
            events.append(EventReadiness(event: ev, level: .nonScelto, chosen: [], channels: [], issues: []))
            continue
        }
        var block = base
        if ev == "estraneo" {
            if !pyTruthy(obj(root.pyChild("verifica_vlm"))?.pyChild("attiva")) { block.append("verifica_spenta") }
            if !readinessHasInside(cam) { block.append("senza_aree_dentro") }
        } else {
            if readinessOnlyOnEvent(cam) { block.append("solo_su_evento") }
        }
        let why = chosen.map { ($0, channelIssue($0, root, cam)) }
        let ok = why.filter { $0.1 == nil }.map(\.0)
        let down = why.compactMap(\.1)
        let level: ReadyLevel = !block.isEmpty || ok.isEmpty ? .fermo : (down.isEmpty ? .pronto : .parziale)
        events.append(EventReadiness(event: ev, level: level, chosen: chosen, channels: block.isEmpty ? ok : [],
                                     issues: (block + down).map(readinessIssue)))
    }
    return CameraReadiness(name: name, isDetail: false, principal: nil, events: events)
}

/// Tutte le telecamere del config, anche spente, nell'ordine del file.
func alertReadinessAll(_ root: JNode) -> [CameraReadiness] { readyCams(root).map { alertReadiness(root: root, cam: $0) } }

/// = notifiche._shown_name: nome della telecamera fisica per gli obiettivi con un fratello (una sola voce nelle
/// Impostazioni, nella barra e nel bot).
private func readinessShownName(_ cams: [JNode], _ name: String) -> String {
    guard hasLensSuffix(name) else { return name }
    let key = cameraBaseName(name)
    return cams.contains { let cn = readyCamName($0); return cn != name && hasLensSuffix(cn) && cameraBaseName(cn) == key }
        ? key : name
}

/// = notifiche.readiness_summary: la casa e' avvisata? Contano solo le telecamere ACCESE (non i dettagli).
func alertReadinessSummary(_ root: JNode) -> (level: String, text: String, ready: Int, problems: [String]) {
    let cams = readyCams(root)
    let rows = cams.map { alertReadiness(root: root, cam: $0) }
    let on = zip(rows, cams).filter { !$0.0.isDetail && cameraOn($0.1) }.map(\.0)
    let chosen = on.filter { $0.level != .nonScelto }
    let ready = chosen.filter { $0.level == .pronto }.count
    var problems: [String] = []
    for r in chosen where r.level != .pronto {
        let n = readinessShownName(cams, r.name)
        if !problems.contains(n) { problems.append(n) }
    }
    let sends = chosen.contains { $0.events.contains { !$0.channels.isEmpty } }
    func n(_ k: Int) -> String { k == 1 ? L("1 telecamera") : L("%lld telecamere", k) }
    if cams.isEmpty { return ("nessuno", L("Nessuna telecamera configurata"), 0, []) }
    if on.isEmpty { return ("nessuno", L("Tutte le telecamere sono spente: nessun avviso"), 0, []) }
    if chosen.isEmpty { return ("nessuno", L("Nessuna telecamera accesa ha avvisi scelti"), 0, []) }
    if problems.isEmpty { return ("pronto", L("Avvisi pronti su %@", n(ready)), ready, problems) }
    if !sends { return ("fermo", L("Nessun avviso può partire: da sistemare %@", italianJoin(problems)), ready, problems) }
    if ready == 0 { return ("parziale", L("Avvisi solo in parte: da sistemare %@", italianJoin(problems)), ready, problems) }
    return ("parziale", L("Avvisi pronti su %@; da sistemare %@", n(ready), italianJoin(problems)), ready, problems)
}

// ---------------------------------------------------------------- controllo (SentiaVMS --prontezza [config])

/// Stampa lo stesso JSON di `notifiche.py --prontezza` (prove/prova_prontezza.py li confronta). Niente GUI.
func printAlertReadiness(configPath: URL) -> Int32 {
    guard let text = try? String(contentsOf: configPath, encoding: .utf8) else { FileHandle.standardError.write("impostazioni non leggibili\n".data(using: .utf8)!); return 1 }
    var p = JParser(text)
    guard let root = try? p.parse() else { FileHandle.standardError.write("impostazioni non valide\n".data(using: .utf8)!); return 1 }
    let cams: [[String: Any]] = alertReadinessAll(root).map { c in
        var evs: [String: Any] = [:]
        for e in c.events {
            evs[e.event] = ["livello": e.level.rawValue, "scelti": e.chosen, "canali": e.channels, "manca": e.issues.map(\.code)]
        }
        return ["telecamera": c.name, "dettaglio": c.isDetail, "principale": c.principal.map { $0 as Any } ?? NSNull(), "eventi": evs,
                "livello": c.level.rawValue, "testo": c.summary]
    }
    let s = alertReadinessSummary(root)
    let out: [String: Any] = ["telecamere": cams,
                              "riepilogo": ["livello": s.level, "testo": s.text, "telecamere_pronte": s.ready,
                                            "telecamere_con_problemi": s.problems],
                              "testi": readinessIssueText]
    guard let d = try? JSONSerialization.data(withJSONObject: out, options: [.sortedKeys, .withoutEscapingSlashes]) else { return 1 }
    print(String(decoding: d, as: UTF8.self))
    return 0
}
