// Matrice delle dipendenze fra le voci di configurazione.
//
// Una regola dice: quando la voce "blocco" vale "quando", le voci "bloccate" non hanno effetto sul
// servizio. Le voci bloccate NON vengono modificate: restano col loro valore (on/off, testo, numero),
// diventano grigie col lucchetto «senza effetto» e tornano valide con lo stesso valore quando il blocco cade.
// Le regole «di preparazione» (locks = false: telecamera spenta, Telegram, Alexa, centrale e automazioni non ancora
// configurati) lasciano le voci MODIFICABILI: si prepara ora, vale quando si accende (26/11,
// revisione UX). Le altre (sotto-voci di un interruttore: sensibilita', soglie, orari) le rendono anche non
// modificabili. Un solo punto: DepRule.locks, letto con dependencyLocks(_:).
// Una regola vale solo se la sua voce di blocco non e' a sua volta bloccata (es. senza Telegram configurato
// "Suona solo se confermato da Telegram" non ha effetto, quindi non blocca piu' "Solo se la centrale e' armata" e
// il ritardo).
//
// Percorsi: "sezione.voce" (chiave in config.json), "sezione.*" = tutte le voci della sezione tranne
// il blocco stesso, "telecamera.voce" = voce di ogni telecamera. Se il blocco e' una voce di
// telecamera la regola vale solo dentro quella telecamera.
//
// La matrice deve corrispondere a cio' che fa davvero il servizio (recorder.py, events.py, alarm.py,
// telegram.py). Controllo: SentiaVMS --verifica-dipendenze.
import AppKit
import Foundation

struct DepRule {
    let id: String
    let blocker: String
    let when: Bool
    let blocked: [String]
    let short: String      // per i tooltip
    let reason: String     // spiegazione completa nell'avviso
    /// blocco calcolato (non e' una voce si'/no del file): la regola vale quando restituisce vero
    var computed: ((JNode) -> Bool)? = nil
    /// vero = le voci bloccate non si possono nemmeno modificare; falso = regola di preparazione (restano modificabili)
    var locks = true
}

/// Le regole che bloccano una voce la rendono anche non modificabile? (falso se sono tutte di preparazione)
func dependencyLocks(_ rules: [DepRule]) -> Bool { rules.contains { $0.locks } }

// ---------------------------------------------------------------- notifiche per evento (26/11; versione 2 del 2/12)

/// Eventi che inviano notifiche e canali (come notifiche.py).
let notifyEvents: [(key: String, title: String)] = [("accecamento", L("Telecamera accecata o oscurata")), ("estraneo", L("Estraneo nella proprietà"))]
let notifyChannels: [(key: String, title: String)] = [("telegram", "Telegram"), ("alexa", "Alexa"), ("allarme", L("Allarme")), ("automazioni", L("Automazioni"))]

/// Percorsi "telecamera.notifiche.<evento>.<canale>" di un canale (tutti gli eventi) o di un evento (tutti i canali).
func notifyPaths(channel: String? = nil, event: String? = nil) -> [String] {
    notifyEvents.filter { event == nil || $0.key == event }.flatMap { e in
        notifyChannels.filter { channel == nil || $0.key == channel }.map { "telecamera.notifiche.\(e.key).\($0.key)" }
    }
}

/// Percorsi "telecamera.notifiche.<evento>.attivo" (riconoscimento dell'evento sulla telecamera).
func notifyEventPaths() -> [String] { notifyEvents.map { "telecamera.notifiche.\($0.key).attivo" } }

/// Voci di telecamera previste dallo schema anche se il blocco non c'e' ancora nel file (si crea alla prima modifica):
/// percorso dopo "telecamera." -> valore predefinito (come notifiche.py).
let virtualCameraFields: [String: Bool] = {
    var d: [String: Bool] = ["protezione.hlc.attivo": false]
    for p in notifyPaths() + notifyEventPaths() { d[String(p.dropFirst("telecamera.".count))] = false }
    return d
}()
let virtualCameraNumbers: Set<String> = Set(["protezione.accecamento.sensibilita", "protezione.hlc.intensita"]
                                            + notifyEvents.map { "notifiche.\($0.key).pausa_minuti" })
func isVirtualCameraField(_ rest: String) -> Bool { virtualCameraFields[rest] != nil || virtualCameraNumbers.contains(rest) }

/// Nodo a piu' livelli: "notifiche.estraneo.telegram".
func nestedChild(_ n: JNode?, _ dotted: String) -> JNode? {
    var cur = n
    for k in dotted.split(separator: ".") { cur = cur?.child(String(k)) }
    return cur
}

/// Titolo leggibile delle voci a piu' livelli (nil = voce semplice).
func nestedFieldTitle(_ dotted: String) -> String? {
    let p = dotted.split(separator: ".").map(String.init)
    if p.count == 3, p[0] == "notifiche", let e = notifyEvents.first(where: { $0.key == p[1] }) {
        if let c = notifyChannels.first(where: { $0.key == p[2] }) { return L("Notifiche › %@ › %@", e.title, c.title) }
        if p[2] == "attivo" { return L("Notifiche › %@", e.title) }
        if p[2] == "pausa_minuti" { return L("Notifiche › %@ › Pausa fra due avvisi", e.title) }
    }
    switch dotted {
    case "protezione.accecamento.sensibilita": return L("Sensibilità del controllo dell'accecamento")
    case "protezione.hlc.attivo": return L("Compensazione delle alte luci (HLC)")
    case "protezione.hlc.intensita": return L("Intensità della compensazione delle alte luci")
    default: return nil
    }
}

let dependencyRules: [DepRule] = [
    DepRule(id: "camera_spenta", blocker: "telecamera.attiva", when: false,
            // 26/11 (l'autore): la protezione dell'inquadratura si prepara anche a telecamera spenta (e' solo configurazione)
            blocked: ["telecamera.registrazione_continua", "telecamera.protezione.accecamento.sensibilita"] + notifyEventPaths()
                     + notifyEvents.map { "telecamera.notifiche.\($0.key).pausa_minuti" } + notifyPaths(),
            short: L("la telecamera è spenta"),
            reason: L("Una telecamera spenta non viene analizzata: niente registrazione continua, niente riconoscimento di persone e veicoli, niente eventi e quindi niente notifiche né allarme. Le impostazioni si possono preparare: valgono quando la accendi. Resta visibile nella Live view (anche con la compensazione delle alte luci)."),
            locks: false),
    // versione 2 (2/12): l'evento si attiva sulla telecamera; spento, canali, azioni e pausa non servono
    DepRule(id: "estraneo_spento", blocker: "telecamera.notifiche.estraneo.attivo", when: false,
            blocked: notifyPaths(event: "estraneo") + ["telecamera.notifiche.estraneo.pausa_minuti"],
            short: L("l'evento «Estraneo nella proprietà» è spento su questa telecamera"),
            reason: L("Con l'evento «Estraneo nella proprietà» spento questa telecamera non lo riconosce: dove inviarlo, cosa far partire e la pausa non hanno effetto."),
            locks: false),
    DepRule(id: "accecamento_spento", blocker: "telecamera.notifiche.accecamento.attivo", when: false,
            blocked: ["telecamera.protezione.accecamento.sensibilita", "telecamera.notifiche.accecamento.pausa_minuti"]
                     + notifyPaths(event: "accecamento"),
            short: L("l'evento «Telecamera accecata o oscurata» è spento su questa telecamera"),
            reason: L("Con l'evento «Telecamera accecata o oscurata» spento (sezione «Notifiche») questa telecamera non controlla se viene accecata o oscurata: la sensibilità, dove inviarlo, cosa far partire e la pausa non hanno effetto.")),
    DepRule(id: "hlc_spenta", blocker: "telecamera.protezione.hlc.attivo", when: false,
            blocked: ["telecamera.protezione.hlc.intensita"],
            short: L("la compensazione delle alte luci è spenta"),
            reason: L("Con la compensazione spenta l'intensità non viene usata.")),
    DepRule(id: "veicoli_spenti", blocker: "veicoli.attiva", when: false,
            // 26/11: notifica_telegram, noti_senza_notifica, mai_col_buio e mai_con_centrale_armata non servono piu' (i
            // veicoli non inviano notifiche: veicoli.py tg_on = False; il modello config.example.json non le ha piu')
            blocked: ["veicoli.soglia", "veicoli.secondi_prima", "veicoli.secondi_quiete", "veicoli.durata_massima_secondi",
                      "veicoli.lettura_targhe", "veicoli.confidenza_minima_targa"],
            short: L("il riconoscimento dei veicoli è spento"),
            reason: L("Nessuna telecamera cerca auto, moto e furgoni: niente eventi dei veicoli, niente targhe e niente foto dei veicoli.")),
    DepRule(id: "veicoli_senza_targhe", blocker: "veicoli.lettura_targhe", when: false,
            blocked: ["veicoli.confidenza_minima_targa"],
            short: L("la lettura delle targhe è spenta"),
            reason: L("Senza lettura delle targhe i veicoli si riconoscono solo dall'aspetto, come suggerimento nell'Analisi forense.")),
    DepRule(id: "persone_note_spente", blocker: "persone_note.attiva", when: false,
            blocked: ["persone_note.probabilita_minima", "persone_note.passaggi_simili_minimi", "persone_note.secondi_osservazione",
                      "persone_note.anche_col_buio",
                      "persone_note.mai_con_centrale_armata", "persone_note.anche_allarme_e_automazioni"],
            short: L("il riconoscimento delle persone note è spento"),
            reason: L("Queste voci decidono quando non avvisare per una persona nota: con la funzione spenta le notifiche partono sempre.")),
    DepRule(id: "senza_vlm", blocker: "verifica_vlm.attiva", when: false,
            // «Solo persone confermate» (Telegram e Alexa) resta valida: senza verifica decide se foto e annuncio
            // partono all'apertura di ogni evento (events.py), e l'intervallo minimo fra le foto le limita anche allora
            // (photo_now): resta modificabile. I dati della centrale restano modificabili: il servizio li usa anche per
            // persone note, veicoli e indagine.
            // 26/11: allarme e automazioni restano validi, li puo' far partire anche «Telecamera accecata o oscurata»
            blocked: ["verifica_vlm.*", "oggetto_fisso.*", "persone_note.*",
                      "simulazione_presenza.luci_su_intrusione", "simulazione_presenza.minuti_luci_intrusione"] + notifyPaths(event: "estraneo"),
            short: L("la seconda verifica è spenta"),
            reason: L("Senza la seconda verifica nessuna persona viene \"confermata\": il filtro oggetto fisso non ha voti da annullare; l'evento «Estraneo nella proprietà» (con le sue notifiche, l'allarme e le automazioni) e le luci della simulazione per l'estraneo non scattano mai. L'evento «Telecamera accecata o oscurata» non dipende dalla seconda verifica: per lui allarme e automazioni restano validi.")),
    DepRule(id: "senza_oggetto_fisso", blocker: "oggetto_fisso.attivo", when: false,
            blocked: ["oggetto_fisso.*"],
            short: L("il filtro oggetto fisso è spento"),
            reason: L("Con il filtro spento le sue soglie non vengono usate: il voto della seconda verifica vale anche per gli oggetti immobili (es. un telo o un cespuglio).")),
    DepRule(id: "senza_filtro_sfocati", blocker: "filtro_sfocati.attivo", when: false,
            blocked: ["filtro_sfocati.*"],
            short: L("il filtro sfocati è spento"),
            reason: L("Con il filtro spento le sue soglie non vengono usate: anche gli insetti davanti all'obiettivo possono aprire eventi.")),
    // versione 2 (2/12): Telegram non ha interruttore, e' acceso appena configurato (codice del bot e un destinatario)
    DepRule(id: "senza_telegram", blocker: "notifiche_telegram.bot_token", when: true,
            blocked: ["allarme_tuya.conferma_da_telegram", "azioni_tuya.annulla_da_telegram"] + notifyPaths(channel: "telegram"),
            short: L("Telegram non è configurato"),
            reason: L("Senza il codice del bot e almeno un destinatario (pagina «Notifiche Telegram») non parte niente su Telegram: niente avvisi degli eventi, l'allarme non può chiedere conferma con i pulsanti (usa il conto alla rovescia, annullabile solo disarmando la centrale) e le automazioni non si possono annullare: rientrano allo scadere della loro durata senza Telegram."),
            computed: { root in !alertChannelConfigured("telegram", root) }, locks: false),
    DepRule(id: "alexa_senza_account", blocker: "notifiche_alexa.account", when: true,
            blocked: notifyPaths(channel: "alexa"),
            short: L("nessun account Alexa è configurato"),
            reason: L("Senza un account Alexa (sezione «Notifiche Alexa», «Configura Alexa…») non c'è nessun Echo a cui mandare l'annuncio: le caselle «Alexa» delle telecamere non hanno effetto."),
            computed: { root in (root.child("notifiche_alexa")?.child("account")?.children.isEmpty ?? true) }, locks: false),
    DepRule(id: "alexa_senza_foto", blocker: "notifiche_alexa.mostra_foto", when: false,
            blocked: ["notifiche_alexa.secondi_a_schermo", "notifiche_alexa.minuti_link", "notifiche_alexa.minuti_conservazione_foto"],
            short: L("la foto sugli Echo Show è spenta"),
            reason: L("Senza foto l'annuncio è solo a voce: la durata a schermo e la scadenza dei link non servono.")),
    DepRule(id: "allarme_spento", blocker: "allarme_tuya.device_id", when: true,
            blocked: notifyPaths(channel: "allarme"),
            short: L("la centrale d'allarme non è configurata"),
            reason: L("Senza i dati della centrale (identificativo, indirizzo e chiave locale, pagina «Allarme (centrale)») la centrale non si può comandare: le caselle «Allarme» delle telecamere non hanno effetto (si possono preparare)."),
            computed: { root in !alertChannelConfigured("allarme", root) }, locks: false),
    DepRule(id: "azioni_spente", blocker: "azioni_tuya.azioni", when: true,
            blocked: notifyPaths(channel: "automazioni"),
            short: L("nessuna automazione è pronta"),
            reason: L("Senza almeno un'automazione pronta (pagina «Automazioni») nessun interruttore viene comandato: le caselle «Automazioni» delle telecamere non hanno effetto (si possono preparare)."),
            computed: { root in !alertChannelConfigured("automazioni", root) }, locks: false),
    DepRule(id: "senza_annulla", blocker: "azioni_tuya.annulla_da_telegram", when: false,
            blocked: ["azioni_tuya.pausa_dopo_annulla_minuti"],
            short: L("l'annullamento da Telegram è spento"),
            reason: L("Senza il pulsante \"Annulla e ripristina\" non ci sono annullamenti (quindi nemmeno la pausa dopo un annullamento) e i dispositivi rientrano sempre allo scadere della loro durata senza Telegram.")),
    DepRule(id: "presenza_senza_intrusione", blocker: "simulazione_presenza.luci_su_intrusione", when: false,
            blocked: ["simulazione_presenza.minuti_luci_intrusione"],
            short: L("le luci per l'estraneo sono spente"),
            reason: L("Senza «Luci quando c'è un estraneo» la durata non viene usata.")),
    DepRule(id: "presenza_senza_mattina", blocker: "simulazione_presenza.mattina", when: false,
            blocked: ["simulazione_presenza.mattina_inizio", "simulazione_presenza.mattina_fine"],
            short: L("la simulazione del mattino è spenta"),
            reason: L("Senza la simulazione del mattino le luci si accendono solo la sera: gli orari del mattino non vengono usati.")),
    DepRule(id: "conferma_telegram", blocker: "allarme_tuya.conferma_da_telegram", when: true,
            blocked: ["allarme_tuya.solo_se_centrale_armata", "allarme_tuya.ritardo_secondi"],
            short: L("l'allarme suona solo su conferma da Telegram"),
            reason: L("Con la conferma da Telegram l'SOS parte solo quando qualcuno preme \"Suona allarme\", a prescindere dallo stato della centrale e senza conto alla rovescia.")),
]

// ---------------------------------------------------------------- valutazione

/// Una voce concreta: percorso generico ("telecamera.notifiche.estraneo.telegram") + telecamera (nil se globale).
struct FieldRef: Hashable {
    let path: String
    let cam: UUID?
}

struct DepState {
    /// voce bloccata -> regole attive che la bloccano
    var blocked: [FieldRef: [DepRule]] = [:]
    var activeRules: Set<String> = []     // "id|uuid camera"
}

func cameraList(_ root: JNode) -> [JNode] { (root.child("telecamere") ?? root.child("cameras"))?.children ?? [] }
func cameraName(_ c: JNode) -> String { c.child("nome")?.text ?? c.child("name")?.text ?? L("Telecamera") }

/// Nodo di una voce: "sezione.voce" nel config, "telecamera.voce" nella telecamera data.
func depNode(_ root: JNode, _ path: String, cam: JNode?) -> JNode? {
    let parts = path.split(separator: ".", maxSplits: 1).map(String.init)
    guard parts.count == 2 else { return root.child(path) }
    if parts[0] == "telecamera" { return nestedChild(cam, parts[1]) }
    return nestedChild(root.child(parts[0]), parts[1])
}

/// Espande un percorso bloccato nelle voci concrete (le "*" e le telecamere).
func expand(_ root: JNode, _ path: String, blocker: String, cam: JNode?) -> [FieldRef] {
    let parts = path.split(separator: ".", maxSplits: 1).map(String.init)
    if parts[0] == "telecamera" {
        let cams = cam.map { [$0] } ?? cameraList(root)
        // voci dello schema (notifiche, protezione) anche se il blocco non c'e' ancora: valgono i predefiniti
        return cams.filter { nestedChild($0, parts[1]) != nil || isVirtualCameraField(parts[1]) }.map { FieldRef(path: path, cam: $0.id) }
    }
    if parts.count == 2 && parts[1] == "*" {
        return (root.child(parts[0])?.children ?? [])
            .filter { !$0.key.hasPrefix("_") && parts[0] + "." + $0.key != blocker }
            .map { FieldRef(path: parts[0] + "." + $0.key, cam: nil) }
    }
    return depNode(root, path, cam: nil) == nil ? [] : [FieldRef(path: path, cam: nil)]
}

func evaluateDependencies(_ root: JNode) -> DepState {
    let cams = cameraList(root)
    var state = DepState()
    // punto fisso: una regola e' attiva se il suo blocco ha il valore "quando" e non e' bloccato
    for _ in 0..<10 {
        var next = DepState()
        for r in dependencyRules {
            let scopes: [JNode?] = r.blocker.hasPrefix("telecamera.") ? cams.map { Optional($0) } : [nil]
            for cam in scopes {
                if let c = r.computed {
                    guard c(root) else { continue }
                } else if let b = depNode(root, r.blocker, cam: cam) {
                    guard b.kind == .bool, b.flag == r.when else { continue }
                } else {
                    // voce dello schema non ancora nel file: vale il predefinito
                    guard r.blocker.hasPrefix("telecamera."), let d = virtualCameraFields[String(r.blocker.dropFirst("telecamera.".count))],
                          d == r.when else { continue }
                }
                if state.blocked[FieldRef(path: r.blocker, cam: cam?.id)] != nil { continue }
                next.activeRules.insert(r.id + "|" + (cam?.id.uuidString ?? ""))
                for p in r.blocked {
                    for f in expand(root, p, blocker: r.blocker, cam: cam) { next.blocked[f, default: []].append(r) }
                }
            }
        }
        if Set(next.blocked.keys) == Set(state.blocked.keys) && next.activeRules == state.activeRules { return next }
        state = next
    }
    return state
}

/// Percorso puntato di un nodo dentro gli oggetti di "parent" ("notifiche.estraneo.telegram"); nil se non c'e'.
private func dottedPath(_ node: JNode, in parent: JNode) -> String? {
    for c in parent.children {
        if c === node { return c.key }
        if c.kind == .object, let sub = dottedPath(node, in: c) { return c.key + "." + sub }
    }
    return nil
}

/// Dove sta un nodo nel config: percorso e telecamera (anche dentro i blocchi: "telecamera.protezione.hlc.attivo").
func locate(_ node: JNode, in root: JNode) -> (ref: FieldRef, cam: JNode?)? {
    for s in root.children where s.kind == .object {
        if s.children.contains(where: { $0 === node }) { return (FieldRef(path: s.key + "." + node.key, cam: nil), nil) }
    }
    for c in cameraList(root) {
        if let p = dottedPath(node, in: c) { return (FieldRef(path: "telecamera." + p, cam: c.id), c) }
    }
    if root.children.contains(where: { $0 === node }) { return (FieldRef(path: node.key, cam: nil), nil) }
    return nil
}

/// Nome leggibile di una voce: "Allarme (centrale) › Tempo per annullare prima della sirena".
func refTitle(_ root: JNode, _ f: FieldRef) -> String {
    let parts = f.path.split(separator: ".", maxSplits: 1).map(String.init)
    if parts.count < 2 { return label(f.path) }
    if parts[0] == "telecamera" {
        let name = cameraList(root).first { $0.id == f.cam }.map(cameraName) ?? L("Telecamera")
        return name + " › " + (nestedFieldTitle(parts[1]) ?? shownTitle("telecamera", parts[1]))
    }
    return (sectionTitles[parts[0]] ?? label(parts[0])) + " › " + shownTitle(parts[0], parts[1])
}

/// Elenco compatto: le voci di telecamera uguali su piu' camere in una riga sola.
func refList(_ root: JNode, _ refs: Set<FieldRef>) -> [String] {
    let camOrder = cameraList(root).map(\.id)
    var lines: [String] = []
    var camFields: [String: [UUID]] = [:]
    var bySection: [String: [FieldRef]] = [:]
    for f in refs {
        if f.cam != nil { camFields[f.path, default: []].append(f.cam!) }
        else { bySection[String(f.path.split(separator: ".").first ?? ""), default: []].append(f) }
    }
    // sezione bloccata per intero: una riga sola (dialogo piu' corto)
    for (sec, fs) in bySection {
        let all = root.child(sec)?.children.filter { !$0.key.hasPrefix("_") }.count ?? 0
        if all > 2 && fs.count >= all - 1 {
            lines.append(L("%@: tutta la sezione", sectionTitles[sec] ?? label(sec)))
        } else {
            lines += fs.map { refTitle(root, $0) }
        }
    }
    lines.sort()
    for (path, ids) in camFields.sorted(by: { $0.key < $1.key }) {
        let names = camOrder.filter { ids.contains($0) }.compactMap { id in cameraList(root).first { $0.id == id }.map(cameraName) }
        let rest = String(path.dropFirst("telecamera.".count))
        lines.append((nestedFieldTitle(rest) ?? label(rest)) + " – " + names.joined(separator: ", "))
    }
    return lines.map { "• " + $0 }
}

/// Testo dell'avviso per il cambio di "node" a "value"; nil se non cambia nulla nelle altre voci.
func dependencyChangeMessage(root: JNode, node: JNode, value: Bool) -> (title: String, body: String)? {
    guard node.kind == .bool, let loc = locate(node, in: root) else { return nil }
    let before = evaluateDependencies(root)
    let old = node.flag
    node.flag = value
    let after = evaluateDependencies(root)
    node.flag = old
    let wasBlocked = Set(before.blocked.keys), nowBlocked = Set(after.blocked.keys)
    let newly = nowBlocked.subtracting(wasBlocked), freed = wasBlocked.subtracting(nowBlocked)
    if newly.isEmpty && freed.isEmpty { return nil }

    let who = refTitle(root, loc.ref)
    let title = value ? L("Attivare «%@»?", who) : L("Disattivare «%@»?", who)
    var body: [String] = []
    // prima cosa cambia (le voci), poi il perche': tutte le spiegazioni restano (quella di Telegram dice che
    // l'allarme non puo' piu' chiedere conferma, un'informazione di sicurezza)
    if !newly.isEmpty {
        body.append(L("Queste voci restano impostate come sono ma non avranno più effetto:"))
        body += refList(root, newly)
        var reasons: [String] = []
        for f in newly { for r in after.blocked[f] ?? [] where !reasons.contains(r.reason) { reasons.append(r.reason) } }
        body.append("")
        body.append(L("Perché: %@", reasons.joined(separator: "\n")))
    }
    if !freed.isEmpty {
        if !body.isEmpty { body.append("") }
        body.append(L("Queste voci tornano valide con i valori che avevano:"))
        body += refList(root, freed)
    }
    return (title, body.joined(separator: "\n"))
}

/// Dove si cambia la voce che blocca una regola (pulsante «Vai a» del lucchetto): pagina delle Impostazioni e titolo.
/// Solo per le voci generali: quelle di telecamera stanno nella stessa scheda. nil se la pagina non c'e'.
func blockerPlace(_ r: DepRule, root: JNode) -> (title: String, selection: String)? {
    let parts = r.blocker.split(separator: ".", maxSplits: 1).map(String.init)
    guard parts.count == 2, parts[0] != "telecamera", root.child(parts[0])?.kind == .object else { return nil }
    let page = sectionTitles[parts[0]] ?? label(parts[0])
    if r.computed != nil { return (page, "sec:" + parts[0]) }   // blocco calcolato: la pagina basta
    return (page + " › " + shownTitle(parts[0], parts[1]), "sec:" + parts[0])
}

/// Cambio di una voce sì/no dalle Impostazioni: avvisa se tocca altre voci e chiede conferma.
func confirmDependencyChange(root: JNode, node: JNode, value: Bool, window: NSWindow?) -> Bool {
    guard let msg = dependencyChangeMessage(root: root, node: node, value: value) else { return true }
    let a = NSAlert()
    a.messageText = msg.title
    a.informativeText = msg.body
    a.alertStyle = .informational
    a.addButton(withTitle: value ? L("Attiva", contesto: "pulsante di conferma") : L("Disattiva"))
    a.addButton(withTitle: L("Annulla"))
    return a.runModal() == .alertFirstButtonReturn
}

// ---------------------------------------------------------------- controllo (SentiaVMS --verifica-dipendenze)

/// Controlla che la matrice corrisponda a config.json e stampa gli avvisi che l'utente vedrebbe
/// cambiando ogni voce di blocco (sulla configurazione attuale, senza salvare nulla).
func verifyDependencies(configPath: URL) -> Int32 {
    guard let text = try? String(contentsOf: configPath, encoding: .utf8) else { print("config.json non leggibile"); return 1 }
    var p = JParser(text)
    guard let root = try? p.parse() else { print("config.json non valido"); return 1 }
    var errors: [String] = []
    // indirizzi delle camere: scomposti nelle caselle e ricomposti devono tornare identici
    for c in cameraList(root) {
        let u = c.child("url")?.text ?? ""
        if let a = CameraAddress(url: u), a.url != u { errors.append("indirizzo di \(cameraName(c)) non si ricompone identico") }
        if CameraAddress(url: u) == nil { print("nota: \(cameraName(c)) ha un indirizzo personalizzato (mostrato intero)") }
    }
    let firstCam = cameraList(root).first
    func exists(_ path: String) -> Bool {
        let parts = path.split(separator: ".", maxSplits: 1).map(String.init)
        if parts.count == 2 && parts[1] == "*" { return root.child(parts[0]) != nil }
        // voci dello schema (notifiche / protezione della telecamera): ammesse anche se il blocco non c'e' ancora
        if parts.count == 2, parts[0] == "telecamera", isVirtualCameraField(parts[1]), firstCam != nil { return true }
        return depNode(root, path, cam: firstCam) != nil
    }
    for r in dependencyRules {
        if r.computed != nil { // blocco calcolato: basta che la sezione esista (o che manchi del tutto: regola sempre attiva)
        } else if !exists(r.blocker) { errors.append("\(r.id): voce di blocco inesistente \(r.blocker)") }
        else if let n = depNode(root, r.blocker, cam: firstCam), n.kind != .bool { errors.append("\(r.id): \(r.blocker) non e' una voce si'/no") }
        for b in r.blocked where !exists(b) { errors.append("\(r.id): voce bloccata inesistente \(b)") }
        if r.blocker.hasPrefix("telecamera.") && r.blocked.contains(where: { !$0.hasPrefix("telecamera.") }) {
            errors.append("\(r.id): una voce di telecamera puo' bloccare solo voci della stessa telecamera")
        }
    }
    // cicli: A blocca B e B (direttamente o no) blocca A
    func blocks(_ a: DepRule, _ path: String) -> Bool {
        path != a.blocker && a.blocked.contains { $0 == path || ($0.hasSuffix(".*") && path.hasPrefix(String($0.dropLast(1)))) }
    }
    for a in dependencyRules {
        var seen: Set<String> = [], todo = [a]
        while let r = todo.popLast() {
            for b in dependencyRules where blocks(r, b.blocker) && !seen.contains(b.id) {
                if b.id == a.id { errors.append("ciclo: \(a.id) si blocca da sola attraverso altre regole") }
                seen.insert(b.id); todo.append(b)
            }
        }
    }
    let state = evaluateDependencies(root)
    print("Regole: \(dependencyRules.count). Voci bloccate ora: \(state.blocked.count)")
    for line in refList(root, Set(state.blocked.keys)) { print("  " + line) }
    for r in dependencyRules {
        let cams: [JNode?] = r.blocker.hasPrefix("telecamera.") ? [firstCam] : [nil]
        for cam in cams {
            guard let n = depNode(root, r.blocker, cam: cam), n.kind == .bool else { continue }
            print("\n=== \(r.id): \(refTitle(root, FieldRef(path: r.blocker, cam: cam?.id))) -> \(!n.flag)")
            if let m = dependencyChangeMessage(root: root, node: n, value: !n.flag) {
                print(m.title); print(m.body)
            } else { print("(nessun avviso: non cambia altre voci con la configurazione attuale)") }
        }
    }
    if errors.isEmpty { print("\nMatrice coerente con config.json."); return 0 }
    print("\nERRORI:\n" + errors.joined(separator: "\n"))
    return 1
}
