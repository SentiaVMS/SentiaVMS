import SwiftUI

/// Notifiche per evento (versione 2 delle impostazioni, 2/12, schema di notifiche.py): solo due eventi inviano
/// notifiche, «Telecamera accecata o oscurata» ed «Estraneo nella proprietà», e si decide TUTTO sulla telecamera:
/// `notifiche` {evento: {attivo, pausa_minuti, telegram, alexa, allarme, automazioni}}. «attivo» accende il
/// riconoscimento dell'evento su questa telecamera; solo allora contano canali (Telegram, Alexa), azioni (allarme,
/// automazioni) e pausa. `protezione` {accecamento: {sensibilita}, hlc: {attivo, intensita}}.
/// Il blocco si crea alla prima modifica (aprire una pagina non cambia il file), tutto spento come notifiche.py.

let notifyDefaultPause: [String: Int] = ["accecamento": 10, "estraneo": 2]
/// riga della scheda della telecamera appena sopra la sezione delle aree (pulsante «Disegna le aree»)
let areasAnchorID = "protezione-fine-aree"
/// canali di invio e azioni, separati nella scheda (stesse chiavi di notifyChannels)
let notifySendChannels: [(key: String, title: String)] = [("telegram", "Telegram"), ("alexa", "Alexa")]
let notifyActionChannels: [(key: String, title: String)] = [("allarme", L("Allarme (centrale)")), ("automazioni", L("Automazioni"))]

// ---------------------------------------------------------------- lettura e scrittura

/// Blocco dell'evento sulla telecamera (nil se manca: tutto spento).
func camEventBlock(_ cam: JNode, _ event: String) -> JNode? {
    guard let n = cam.child("notifiche"), n.kind == .object, let e = n.child(event), e.kind == .object else { return nil }
    return e
}

/// L'evento e' attivo (riconosciuto) su questa telecamera.
func camEventOn(_ cam: JNode, _ event: String) -> Bool { camEventBlock(cam, event)?.child("attivo")?.flag ?? false }

/// Canale scelto per l'evento (senza guardare se l'evento e' attivo).
func camChannel(_ cam: JNode, _ event: String, _ channel: String) -> Bool {
    camEventBlock(cam, event)?.child(channel)?.flag ?? false
}

/// Pausa fra due avvisi dell'evento su questa telecamera, in minuti (testo del file o il predefinito).
func camEventPause(_ cam: JNode, _ event: String) -> String {
    camEventBlock(cam, event)?.child("pausa_minuti")?.text ?? String(notifyDefaultPause[event] ?? 5)
}

/// Blocco di un evento con tutte le voci, spente (= notifiche.set_cam_channel / migrate_config: stesso ordine).
func newEventBlock(_ event: String) -> JNode {
    JNode(key: event, kind: .object, children: [JNode(key: "attivo", kind: .bool, flag: false),
                                                JNode(key: "pausa_minuti", kind: .number, text: String(notifyDefaultPause[event] ?? 5))]
          + notifyChannels.map { JNode(key: $0.key, kind: .bool, flag: false) })
}

/// Blocco «notifiche» completo per una telecamera nuova (tutto spento: «partenza pulita»).
func newCameraNotifications() -> JNode {
    JNode(key: "notifiche", kind: .object, children: ["accecamento", "estraneo"].map(newEventBlock))
}

/// Blocco «notifiche» della camera con tutti gli eventi e tutte le voci (le mancanti spente).
@discardableResult func ensureCamNotifications(_ cam: JNode) -> JNode {
    let block: JNode
    if let n = cam.child("notifiche"), n.kind == .object { block = n } else {
        cam.children.removeAll { $0.key == "notifiche" }
        block = JNode(key: "notifiche", kind: .object)
        cam.children.append(block)
    }
    for e in ["accecamento", "estraneo"] {
        guard let ev = block.child(e), ev.kind == .object else {
            block.children.removeAll { $0.key == e }
            block.children.append(newEventBlock(e)); continue
        }
        let def = newEventBlock(e)
        for (i, d) in def.children.enumerated() where ev.child(d.key) == nil { ev.children.insert(d, at: min(i, ev.children.count)) }
    }
    return block
}

/// Scrive una voce si'/no dell'evento («attivo» o un canale).
func setCamChannel(_ cam: JNode, _ event: String, _ channel: String, _ value: Bool) {
    let block = ensureCamNotifications(cam)
    guard let ev = block.child(event) else { return }
    if let n = ev.child(channel), n.kind == .bool { n.flag = value } else { setField(ev, channel, value) }
    ev.objectWillChange.send(); block.objectWillChange.send(); cam.objectWillChange.send()
}

func setCamEventPause(_ cam: JNode, _ event: String, _ text: String) {
    let block = ensureCamNotifications(cam)
    guard let ev = block.child(event), let i = ev.children.firstIndex(where: { $0.key == "pausa_minuti" }) else { return }
    if ev.children[i].kind == .number { ev.children[i].text = text }
    else { ev.children[i] = JNode(key: "pausa_minuti", kind: .number, text: text) }
    ev.objectWillChange.send(); cam.objectWillChange.send()
}

/// La telecamera ha almeno un'area «dentro» disegnata (come elementi.py: tipo esplicito e almeno 3 punti).
func hasInsideArea(_ cam: JNode) -> Bool {
    (cam.child("aree")?.children ?? []).contains { view in
        (view.child("zone")?.children ?? []).contains { $0.child("tipo")?.text == "dentro" && ($0.child("punti")?.children.count ?? 0) >= 3 }
    }
}

// ---------------------------------------------------------------- scheda della telecamera: Notifiche

/// Parti della scheda della telecamera raggiungibili con un pulsante (target «parte:…» della prontezza,
/// SettingsModel.focusPart): id della riga a cui scorrere. In un Form raggruppato scrollTo trova l'id di una riga, non
/// quello di una Section intera. «aree»: ultima riga delle Notifiche, che stanno subito sopra le aree.
let cameraPartAnchors: [String: String] = ["indirizzo": "parte-telecamera", "riconoscimento": "parte-riconoscimento",
                                           "protezione": "parte-protezione", "aree": areasAnchorID,
                                           "avvio_analisi": "parte-regolazioni", "notifiche": "parte-notifiche"]

/// Nella scheda della telecamera alcune frasi della prontezza si dicono piu' corte (siamo gia' nella scheda) e con la
/// stessa parola dell'interruttore («controllo dell'accecamento»).
let inCardIssueText: [String: String] = [
    "senza_aree_dentro": L("manca un'area «dentro» la proprietà"),
]

/// «a, b e c»
func joinedWithAnd(_ items: [String]) -> String {
    items.count <= 1 ? items.joined() : L("%@ e %@", items.dropLast().joined(separator: ", "), items.last!)
}

/// «a e b e c» (tutti con «e», come prima della traduzione)
private func joinedAllWithAnd(_ items: [String]) -> String {
    items.dropFirst().reduce(items.first ?? "") { L("%@ e %@", $0, $1) }
}

/// Come la prontezza (events.inside_areas): conta solo la PRIMA inquadratura delle aree, zona «dentro» con 3 punti.
func firstViewHasInside(_ cam: JNode) -> Bool {
    guard let v = cam.child("aree")?.children.first else { return false }
    return (v.child("zone")?.children ?? []).contains { $0.child("tipo")?.text == "dentro" && ($0.child("punti")?.children.count ?? 0) >= 3 }
}

/// «Solo su evento» con almeno un evento della telecamera scelto (senza eventi l'analisi resta continua, come il servizio).
func analysisOnlyOnEvent(_ cam: JNode) -> Bool {
    guard let aa = cam.child("avvio_analisi"), aa.child("solo_su_evento")?.flag == true, let ev = aa.child("eventi") else { return false }
    switch ev.kind {
    case .array: return ev.children.contains { !$0.text.trimmingCharacters(in: .whitespaces).isEmpty }
    case .string: return !ev.text.trimmingCharacters(in: .whitespaces).isEmpty
    case .object: return !ev.children.isEmpty
    default: return false
    }
}

/// Righe che vanno a capo (i pulsanti «per sistemare» di un evento possono essere piu' di quanti ne stanno in larghezza).
private struct WrapLayout: Layout {
    var spacing: CGFloat = 8
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let w = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, line: CGFloat = 0, maxX: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > 0 && x + s.width > w { y += line + spacing; x = 0; line = 0 }
            x += s.width + spacing; line = max(line, s.height); maxX = max(maxX, x - spacing)
        }
        return CGSize(width: min(maxX, w), height: y + line)
    }
    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, line: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > bounds.minX && x + s.width > bounds.maxX { y += line + spacing; x = bounds.minX; line = 0 }
            v.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(s))
            x += s.width + spacing; line = max(line, s.height)
        }
    }
}

struct NotificationsSection: View {
    @ObservedObject var cam: JNode
    @EnvironmentObject var model: SettingsModel
    let quiet: Set<String>
    /// scorre a una parte della scheda (chiave di cameraPartAnchors; «avvio_analisi» apre anche il gruppo chiuso)
    var goTo: (String) -> Void = { _ in }
    /// «Invia un avviso di prova» (evento Estraneo): in corso / righe dell'esito
    @State private var testBusy = false
    @State private var testLines: [String] = []
    @State private var testOK = true

    var body: some View {
        let deps = evaluateDependencies(model.root)
        let ready = alertReadiness(root: model.root, cam: cam)
        Section {
            ForEach(notifyEvents, id: \.key) { e in eventBlock(e.key, e.title, deps, ready) }
        } header: {
            Text("Notifiche")
        } footer: {
            VStack(alignment: .leading, spacing: 4) {
                Text("Solo questi due eventi inviano notifiche, e solo dalle telecamere dove li attivi. Persone, veicoli e presenze restano registrati per l'analisi forense.")
                Text(alarmSummary(model.root).text)
            }
            .font(.caption).foregroundStyle(.secondary)
        }
    }

    @ViewBuilder func eventBlock(_ ev: String, _ title: String, _ deps: DepState, _ ready: CameraReadiness) -> some View {
        let on = camEventOn(cam, ev)
        let onRules = deps.blocked[FieldRef(path: "telecamera.notifiche.\(ev).attivo", cam: cam.id)] ?? []
        VStack(alignment: .leading, spacing: 6) {
            LabeledContent {
                Toggle(title, isOn: Binding(get: { camEventOn(cam, ev) }, set: { v in
                    guard v != camEventOn(cam, ev) else { return }
                    setCamChannel(cam, ev, "attivo", v)
                    model.objectWillChange.send()
                }))
                .labelsHidden().toggleStyle(.switch)
                .disabled(dependencyLocks(onRules))
                .tint(onRules.isEmpty ? nil : Color.gray)
            } label: {
                HStack(spacing: 6) {
                    Text(title).font(.body.weight(.semibold))
                    InfoButton(text: helpText("telecamera", "notifiche." + ev), title: title)
                }
            }
            Text(ev == "estraneo"
                 ? L("Scatta quando i piedi di una persona confermata entrano in un'area «dentro» disegnata per questa telecamera e non è riconosciuta con sicurezza come familiare (se il riconoscimento è incerto, scatta).")
                 : L("Scatta quando la telecamera viene abbagliata da una luce diretta, coperta o spruzzata, o perde all'improvviso nitidezza."))
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            if on {
                choiceRow(L("Invia su"), notifySendChannels, ev, title, deps)
                choiceRow(L("Fa partire"), notifyActionChannels, ev, title, deps)
                pauseRow(ev)
                readinessLine(ev, ready, deps)
                if ev == "estraneo" { testRow }
            } else {
                Text("Spento: su questa telecamera l'evento non viene riconosciuto e non invia niente.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 2)
        // estraneo e' l'ultima riga, subito sopra le aree: ancora di «Disegna le aree»
        .id(ev == "estraneo" ? areasAnchorID : cameraPartAnchors["notifiche"]!)
    }

    /// Una riga di caselle (canali di invio o azioni) per l'evento.
    @ViewBuilder func choiceRow(_ label: String, _ items: [(key: String, title: String)], _ ev: String, _ title: String, _ deps: DepState) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 16) {
            Text(label).foregroundStyle(.secondary).frame(width: 78, alignment: .leading)
            ForEach(items, id: \.key) { c in
                let rules = (deps.blocked[FieldRef(path: "telecamera.notifiche.\(ev).\(c.key)", cam: cam.id)] ?? [])
                Toggle(c.title, isOn: Binding(get: { camChannel(cam, ev, c.key) }, set: { v in
                    guard v != camChannel(cam, ev, c.key) else { return }
                    setCamChannel(cam, ev, c.key, v)
                    model.objectWillChange.send()
                }))
                .toggleStyle(.checkbox)
                // senza effetto: grigia se scelta o bloccata (la riga sotto dice perche'); una casella non scelta con
                // una regola di preparazione resta normale: si sceglie gia' ora, poi la riga dice cosa manca
                .disabled(dependencyLocks(rules))
                .tint(rules.isEmpty || !(camChannel(cam, ev, c.key) || dependencyLocks(rules)) ? nil : Color.gray)
                .opacity(rules.isEmpty || !(camChannel(cam, ev, c.key) || dependencyLocks(rules)) ? 1 : 0.6)
                .help(rules.isEmpty ? (label == L("Invia su") ? L("Invia «%@» con %@", title, c.title) : L("«%@» fa partire: %@", title, c.title))
                      : dependencyLocks(rules) ? L("Senza effetto perché %@", joinedAllWithAnd(rules.map(\.short)))
                      : L("Senza effetto perché %@: si può scegliere già ora", joinedAllWithAnd(rules.map(\.short))))
            }
            Spacer()
        }
    }

    /// Pausa fra due avvisi dello stesso evento su questa telecamera (notifiche.<evento>.pausa_minuti).
    @ViewBuilder func pauseRow(_ ev: String) -> some View {
        let text = camEventPause(cam, ev)
        HStack(spacing: 6) {
            Text("Pausa fra due avvisi").foregroundStyle(.secondary)
            InfoButton(text: L("Dopo un avviso di questo evento, per questi minuti la stessa telecamera non ne manda un altro dello stesso tipo (l'evento resta comunque nel registro)."), title: L("Pausa fra due avvisi"))
            Spacer()
            TextField("Pausa", text: Binding(get: { camEventPause(cam, ev) }, set: { t in
                setCamEventPause(cam, ev, t.replacingOccurrences(of: ",", with: ".")); model.objectWillChange.send()
            }))
            .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 64).multilineTextAlignment(.trailing).monospacedDigit()
            .foregroundStyle(Double(text) != nil ? Color.primary : Color.red)
            Stepper("", value: Binding(get: { Double(camEventPause(cam, ev)) ?? Double(notifyDefaultPause[ev] ?? 5) }, set: { v in
                setCamEventPause(cam, ev, String(Int(min(max(v, 0), 240).rounded()))); model.objectWillChange.send()
            }), step: 1).labelsHidden()
            Text("minuti").foregroundStyle(.secondary).frame(minWidth: 52, alignment: .leading)
        }
    }

    /// «Invia un avviso di prova» (26/11, l'autore): SOLO Telegram e Alexa scelti per questa telecamera, con la scritta
    /// «PROVA»; mai allarme, automazioni o luci (prova_avviso.py). Spento, con il motivo scritto, senza Telegram/Alexa
    /// scelti o con modifiche non salvate (lo script legge il file salvato).
    @ViewBuilder var testRow: some View {
        let canali = ["telegram", "alexa"].filter { camChannel(cam, "estraneo", $0) }
        let why: String? = canali.isEmpty ? L("Per provarlo scegli Telegram o Alexa qui sopra.")
            : model.dirty ? L("Salva prima le modifiche: la prova usa le impostazioni salvate.") : nil
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Button { sendTest(canali) } label: { Label("Invia un avviso di prova", systemImage: "paperplane") }
                    .controlSize(.small).disabled(why != nil || testBusy)
                    .help("Manda un messaggio di prova solo su Telegram e Alexa scelti per questa telecamera")
                if testBusy { ProgressView().controlSize(.small) }
                if let why { Text(why).font(.caption).foregroundStyle(.secondary) }
            }
            ForEach(testLines, id: \.self) { l in
                Label(l, systemImage: testOK ? "checkmark.circle" : "exclamationmark.triangle.fill")
                    .font(.caption).foregroundStyle(testOK ? Color.secondary : warningColor)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    func sendTest(_ canali: [String]) {
        let name = cam.child("nome")?.text ?? cam.child("name")?.text ?? ""
        let a = NSAlert()
        a.messageText = L("Inviare un avviso di prova per «%@»?", name)
        a.informativeText = L("Arriva solo su %@, con la scritta «PROVA», a chi riceve gli avvisi di questa telecamera. Allarme, automazioni e luci non vengono comandati.",
                              joinedWithAnd(canali.map { readinessChannelTitle[$0] ?? $0 }))
        a.addButton(withTitle: L("Invia la prova"))
        a.addButton(withTitle: L("Annulla"))
        guard a.runModal() == .alertFirstButtonReturn else { return }
        testBusy = true; testLines = []
        runAppScript("prova_avviso.py", [name], timeout: 90) { obj in
            testBusy = false
            let o = obj as? [String: Any]
            testOK = (o?["ok"] as? Bool) ?? false
            let righe = (o?["righe"] as? [String]) ?? []
            testLines = !righe.isEmpty ? righe : [scriptErrorText("prova_avviso.py") ?? L("Prova non riuscita: nessuna risposta.")]
        }
    }

    /// Cosa manca perche' l'evento (attivo) parta, in UNA riga (prontezza = notifiche.py), con un pulsante per ogni
    /// posto da sistemare. Senza canali ne' azioni scelti la prontezza non dice niente: si dice che l'evento si
    /// riconosce senza inviare, e si ricordano le condizioni dell'evento (aree «dentro», seconda verifica, analisi
    /// continua per l'accecamento). «Telecamera spenta» non si ripete: lo dice l'avviso in testa alla scheda.
    @ViewBuilder func readinessLine(_ ev: String, _ ready: CameraReadiness, _ deps: DepState) -> some View {
        let er = ready.events.first { $0.event == ev }
        let chosen = er.map { $0.level != .nonScelto } ?? false
        let issues: [ReadinessIssue] = {
            if let er, chosen { return er.issues.filter { $0.code != "telecamera_spenta" } }
            var codes: [String] = []
            if ev == "estraneo" && !firstViewHasInside(cam) { codes.append("senza_aree_dentro") }
            if ev == "estraneo" && !(model.root.child("verifica_vlm")?.child("attiva")?.flag ?? false) { codes.append("verifica_spenta") }
            if ev == "accecamento" && analysisOnlyOnEvent(cam) { codes.append("solo_su_evento") }
            return codes.map(readinessIssue)
        }()
        let texts = issues.map { inCardIssueText[$0.code] ?? $0.text }
        if let er, er.level == .pronto {
            Label { Text(L("Parte su %@.", joinedWithAnd(er.channels.map { readinessChannelTitle[$0] ?? $0 }))) }
                icon: { Image(systemName: "checkmark.circle.fill").foregroundStyle(.green) }
                .font(.caption).foregroundStyle(.secondary)
        } else {
            VStack(alignment: .leading, spacing: 4) {
                if !chosen {
                    Label("Nessun invio né azione scelti: l'evento si riconosce e finisce nel registro e nell'analisi, senza mandare niente.",
                          systemImage: "info.circle")
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                if !issues.isEmpty {
                    let works = er?.channels.map { readinessChannelTitle[$0] ?? $0 } ?? []
                    let down = (er?.chosen ?? []).filter { !(er?.channels ?? []).contains($0) }.map { readinessChannelTitle[$0] ?? $0 }
                    let why = texts.joined(separator: "; ")
                    let line = !chosen ? L("Non può scattare: %@.", why)
                        : works.isEmpty ? L("Non parte: %@.", why)
                        : L("Parte su %@; non su %@ perché %@.", joinedWithAnd(works), joinedWithAnd(down), why)
                    Label(line, systemImage: "exclamationmark.triangle.fill")
                        .font(chosen ? .callout : .caption).foregroundStyle(warningColor)
                        .fixedSize(horizontal: false, vertical: true)
                    let fixes = fixButtons(ev, issues)
                    if !fixes.isEmpty {
                        WrapLayout {
                            ForEach(fixes, id: \.key) { f in Button(f.title) { f.run() }.controlSize(.small).help(f.help) }
                        }
                    }
                }
            }
        }
    }

    /// Un pulsante per ogni posto da sistemare, senza doppioni.
    func fixButtons(_ ev: String, _ issues: [ReadinessIssue]) -> [(key: String, title: String, help: String, run: () -> Void)] {
        var out: [(key: String, title: String, help: String, run: () -> Void)] = []
        func add(_ key: String, _ title: String, _ help: String, _ run: @escaping () -> Void) {
            if !out.contains(where: { $0.key == key }) { out.append((key, title, help, run)) }
        }
        for i in issues {
            switch i.code {
            case "da_completare":
                add("indirizzo", L("Completa l'indirizzo"), L("Va alla sezione «Telecamera», in cima")) { goTo("indirizzo") }
            case "senza_aree_dentro":
                add("aree", L("Disegna le aree"), L("Va alla sezione «Aree della proprietà», qui sotto")) { goTo("aree") }
            case "solo_su_evento":
                add("avvio_analisi", L("Cambia «Quando analizzare»"), L("Apre «Avvio dell'analisi» in «Altre regolazioni»")) { goTo("avvio_analisi") }
            default:
                // pagine generali (Telegram, Alexa, allarme, automazioni, seconda verifica): solo se esistono nel file
                guard let t = i.target, t.hasPrefix("sec:") else { continue }
                let k = String(t.dropFirst(4))
                guard model.root.child(k)?.kind == .object else { continue }
                let name = sectionTitles[k] ?? label(k)
                add(t, L("Apri «%@»", name), L("Apre la pagina «%@» delle Impostazioni", name)) { model.selection = t }
            }
        }
        return out
    }
}

// ---------------------------------------------------------------- scheda della telecamera: Protezione dell'inquadratura

/// Sensibilita' del controllo dell'accecamento (il controllo si accende con l'evento «Telecamera accecata o oscurata»,
/// sezione «Notifiche») e compensazione delle alte luci (HLC, con il suo interruttore).
struct ProtectionSection: View {
    @ObservedObject var cam: JNode
    @EnvironmentObject var model: SettingsModel
    let quiet: Set<String>
    /// scorre a una parte della scheda (come NotificationsSection.goTo)
    var goTo: (String) -> Void = { _ in }

    var block: JNode? { cam.child("protezione") }
    func part(_ k: String) -> JNode? { block?.child(k) }
    func hlcOn() -> Bool { part("hlc")?.child("attivo")?.flag ?? false }

    /// Crea protezione.<k> se manca ({sensibilita} per l'accecamento, {attivo, intensita} per l'HLC); restituisce
    /// anche se l'ha creato (per toglierlo su «Annulla»).
    func ensure(_ k: String) -> (node: JNode, createdBlock: Bool, createdPart: Bool) {
        var createdBlock = false, createdPart = false
        let b = block ?? {
            createdBlock = true
            let n = JNode(key: "protezione", kind: .object)
            let after = ["filtro_nebbia"].compactMap { k in cam.children.firstIndex { $0.key == k } }.first
            if let i = after { cam.children.insert(n, at: i + 1) } else { cam.children.append(n) }
            return n
        }()
        let valueKey = k == "hlc" ? "intensita" : "sensibilita"
        let p = b.child(k) ?? {
            createdPart = true
            let n = JNode(key: k, kind: .object, children: (k == "hlc" ? [JNode(key: "attivo", kind: .bool, flag: false)] : [])
                          + [JNode(key: valueKey, kind: .number, text: "0.5")])
            b.children.append(n); return n
        }()
        if k == "hlc" && p.child("attivo") == nil { p.children.insert(JNode(key: "attivo", kind: .bool, flag: false), at: 0) }
        if p.child(valueKey) == nil { p.children.append(JNode(key: valueKey, kind: .number, text: "0.5")) }
        return (p, createdBlock, createdPart)
    }

    func setHLC(_ v: Bool) {
        guard v != hlcOn() else { return }
        let r = ensure("hlc")
        guard let flag = r.node.child("attivo") else { return }
        if confirmDependencyChange(root: model.root, node: flag, value: v, window: NSApp.keyWindow) {
            flag.flag = v
        } else {
            // Annulla: il file torna com'era (niente blocchi nuovi lasciati a meta')
            if r.createdBlock { cam.children.removeAll { $0 === block } }
            else if r.createdPart { block?.children.removeAll { $0 === r.node } }
        }
        r.node.objectWillChange.send(); cam.objectWillChange.send(); model.objectWillChange.send()
    }

    func rules(_ path: String) -> [DepRule] {
        evaluateDependencies(model.root).blocked[FieldRef(path: "telecamera." + path, cam: cam.id)] ?? []
    }

    var body: some View {
        Section {
            blinding.id(cameraPartAnchors["protezione"]!)
            hlc
        } header: {
            Text("Protezione dell'inquadratura")
        }
    }

    /// Sensibilita' dell'accecamento: si crea il valore alla prima modifica (0,5 predefinito).
    @ViewBuilder var blinding: some View {
        let on = camEventOn(cam, "accecamento")
        let vr = rules("protezione.accecamento.sensibilita")
        let title = L("Sensibilità del controllo dell'accecamento")
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Text(title).foregroundStyle(vr.isEmpty ? .primary : .secondary)
                InfoButton(text: helpText("protezione", "accecamento"), title: title)
                BlockedBadge(rules: vr.filter { !quiet.contains($0.id) })
            }
            Text(on ? L("Il controllo è acceso dall'evento «Telecamera accecata o oscurata», sezione «Notifiche» più in alto.")
                    : L("Il controllo si accende con l'evento «Telecamera accecata o oscurata», sezione «Notifiche» più in alto."))
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            // il servizio controlla l'accecamento solo con l'analisi continua (events.watch_camera): lo si dice qui
            if on && analysisOnlyOnEvent(cam) {
                HStack(alignment: .firstTextBaseline) {
                    Label("Con «Quando analizzare: Solo su evento» questo controllo non funziona: serve l'analisi continua.",
                          systemImage: "exclamationmark.triangle.fill")
                        .font(.caption).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button("Cambia") { goTo("avvio_analisi") }.controlSize(.small)
                        .help("Apre «Avvio dell'analisi» in «Altre regolazioni»")
                }
            }
            if let spec = sliderSpecs["accecamento.sensibilita"] {
                if let v = part("accecamento")?.child("sensibilita") {
                    LevelSlider(node: v, spec: spec, context: "accecamento", off: !vr.isEmpty, locked: dependencyLocks(vr))
                } else if on {
                    Button("Regola la sensibilità") { _ = ensure("accecamento"); cam.objectWillChange.send(); model.objectWillChange.send() }
                        .controlSize(.small).help("Oggi vale quella consigliata (a metà): crea la voce per cambiarla")
                }
            }
        }
        .padding(.vertical, 2)
    }

    @ViewBuilder var hlc: some View {
        let title = L("Compensazione delle alte luci (HLC)")
        let blocked = rules("protezione.hlc.attivo")
        VStack(alignment: .leading, spacing: 6) {
            LabeledContent {
                Toggle(title, isOn: Binding(get: { hlcOn() }, set: { setHLC($0) })).labelsHidden().toggleStyle(.switch)
                    .disabled(dependencyLocks(blocked)).tint(blocked.isEmpty ? nil : Color.gray)
            } label: {
                HStack(spacing: 6) {
                    Text(title).foregroundStyle(blocked.isEmpty ? .primary : .secondary)
                    InfoButton(text: helpText("protezione", "hlc"), title: title)
                    BlockedBadge(rules: blocked.filter { !quiet.contains($0.id) })
                }
            }
            Text("Solo quando serve, di notte: attenua fari e torce per vedere meglio chi c'è. Le registrazioni non cambiano.")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            if hlcOn(), let v = part("hlc")?.child("intensita"), let spec = sliderSpecs["hlc.intensita"] {
                let vr = rules("protezione.hlc.intensita")
                LevelSlider(node: v, spec: spec, context: "hlc", off: !blocked.isEmpty || !vr.isEmpty,
                            locked: dependencyLocks(blocked) || dependencyLocks(vr))
            }
        }
        .padding(.vertical, 2)
    }
}

// ---------------------------------------------------------------- pagina «Cosa ti avvisa» (in testa a Notifiche e reazioni)

/// Riepilogo di sola lettura: i due eventi che avvisano (si cambiano in «Eventi e spezzoni») e, per ogni telecamera,
/// se l'avviso partirà davvero (prontezza: AlertReadiness.swift = notifiche.py), con i pulsanti per andare dove si
/// sistema. Nessun interruttore qui: ogni scelta resta nella sua pagina (niente doppioni).
struct AlertsOverviewPage: View {
    @EnvironmentObject var model: SettingsModel

    struct Row { let cam: JNode; let name: String; let r: CameraReadiness }

    func rows(_ root: JNode) -> [Row] {
        let cams = cameraList(root).filter { $0.kind == .object }
        return cams.compactMap { c in
            let r = alertReadiness(root: root, cam: c)
            if r.isDetail { return nil }   // l'obiettivo di dettaglio avvisa con il principale
            let n = cameraName(c)
            let name = cameraLens(c) != nil && !lensSiblings(c, in: cams).isEmpty ? cameraBaseName(n) + " · " + lensShortName(c) : n
            return Row(cam: c, name: name, r: r)
        }
    }

    var body: some View {
        let root = model.root
        let s = alertReadinessSummary(root)
        let all = rows(root)
        let on = all.filter { $0.cam.child("attiva")?.flag ?? $0.cam.child("enabled")?.flag ?? true }
        let off = all.filter { !($0.cam.child("attiva")?.flag ?? $0.cam.child("enabled")?.flag ?? true) }
        Form {
            Section {
                Label(s.text, systemImage: s.level == "pronto" ? "checkmark.circle.fill"
                      : s.level == "nessuno" ? "bell.slash" : "exclamationmark.triangle.fill")
                    .font(.callout.weight(.semibold))
                    .foregroundStyle(s.level == "pronto" ? Color.green : s.level == "nessuno" ? Color.secondary : warningColor)
                    .fixedSize(horizontal: false, vertical: true)
                Text("Avvisano solo due eventi, «Estraneo nella proprietà» e «Telecamera accecata o oscurata». Su ogni telecamera si attivano nella sua scheda, sezione «Notifiche», con dove inviarli (Telegram, Alexa) e cosa far partire (Allarme, Automazioni).")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                if !(root.child("programmazioni")?.children.isEmpty ?? true) {
                    Text("Una programmazione in corso può accendere telecamere spente: inviano gli avvisi scelti nella loro scheda.").font(.caption).foregroundStyle(.secondary)
                }
            }
            Section("Telecamere accese") {
                if on.isEmpty {
                    Text("Nessuna telecamera accesa: non arriva nessun avviso. Si accendono dal menu della barra («Telecamere») o da Telegram.")
                        .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                ForEach(on, id: \.cam.id) { row in cameraRow(row, root) }
            }
            if !off.isEmpty {
                Section {
                    ForEach(off, id: \.cam.id) { row in cameraRow(row, root) }
                } header: { Text("Telecamere spente") } footer: {
                    Text("Non avvisano finché non le accendi; le loro scelte restano salvate.").font(.caption).foregroundStyle(.secondary)
                }
            }
        }
        .formStyle(.grouped)
    }

    @ViewBuilder func cameraRow(_ row: Row, _ root: JNode) -> some View {
        let lvl = row.r.level
        let spenta = !(row.cam.child("attiva")?.flag ?? row.cam.child("enabled")?.flag ?? true)
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Image(systemName: lvl == .pronto ? "checkmark.circle.fill" : lvl == .nonScelto || spenta ? "minus.circle" : "exclamationmark.triangle.fill")
                    .foregroundStyle(lvl == .pronto ? Color.green : lvl == .nonScelto || spenta ? Color.secondary : warningColor)
                Button(row.name) { model.selection = "cam:" + row.cam.id.uuidString }
                    .buttonStyle(.link).help("Apri la scheda della telecamera")
                Spacer()
            }
            Text(spenta && lvl == .nonScelto ? L("Spenta, nessun avviso scelto") : row.r.summary)
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            // un pulsante per posto da sistemare (le parti della scheda e la telecamera spenta: la scheda)
            let places = fixPlaces(row, root)
            if !places.isEmpty && !spenta {
                HStack(spacing: 10) {
                    ForEach(places, id: \.selection) { p in
                        // la scheda si apre sulla prima parte da sistemare (SettingsModel.focusPart)
                        Button(p.title) { model.focusPart = p.part; model.selection = p.selection }.controlSize(.small)
                    }
                }
            }
        }
        .padding(.vertical, 2)
    }

    /// Pagine dove si sistemano i problemi della telecamera, senza doppioni; una pagina assente dal file si salta.
    func fixPlaces(_ row: Row, _ root: JNode) -> [(title: String, selection: String, part: String?)] {
        var out: [(title: String, selection: String, part: String?)] = []
        for e in row.r.events {
            for i in e.issues {
                guard let t = i.target else { continue }
                let sel: String, title: String
                if t.hasPrefix("sec:") {
                    let k = String(t.dropFirst(4))
                    guard root.child(k)?.kind == .object else { continue }
                    sel = t; title = L("Apri «%@»", sectionTitles[k] ?? label(k))
                } else if t.hasPrefix("parte:") {
                    sel = "cam:" + row.cam.id.uuidString
                    title = L("Apri la scheda")
                } else { continue }   // «azione:accendi»: la telecamera si accende dal menu o dalla scheda
                if !out.contains(where: { $0.selection == sel }) { out.append((title, sel, i.part)) }
            }
        }
        return out
    }
}
