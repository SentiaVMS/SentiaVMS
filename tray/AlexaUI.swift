import SwiftUI

/// Notifiche Alexa: schermata della sezione (vuota -> "Configura Alexa", altrimenti riepilogo degli account) e
/// procedura guidata per aggiungere un account. Ogni account e' un blocco in notifiche_alexa.account:
/// {nome, token, dispositivi: [{id, nome}], cloudflare_r2: {...}} (cloudflare_r2 assente = solo voce).

// runAppScriptInput (script con un JSON sull'ingresso standard) e' in AddCamera.swift, accanto a runAppScript:
// stessa lettura di stdout e stderr, stesso lastScriptErrors / scriptErrorText.

/// JNode -> oggetto JSON semplice (per passarlo agli script).
func plainJSON(_ n: JNode) -> Any {
    switch n.kind {
    case .object: return Dictionary(uniqueKeysWithValues: n.children.map { ($0.key, plainJSON($0)) })
    case .array: return n.children.map(plainJSON)
    case .bool: return n.flag
    case .number: return Double(n.text) ?? 0
    case .string: return n.text
    case .null: return NSNull()
    }
}

struct Speaker: Identifiable, Hashable { let id: String; let name: String }

func speakerNodes(_ list: [Speaker]) -> [JNode] {
    list.map { JNode(kind: .object, children: [JNode(key: "id", kind: .string, text: $0.id), JNode(key: "nome", kind: .string, text: $0.name)]) }
}

func fetchSpeakers(token: String, done: @escaping (Result<[Speaker], String>) -> Void) {
    runAppScriptInput("alexa.py", ["--dispositivi"], input: ["token": token]) { d in
        if (d?["ok"] as? Bool) == true {
            let l = (d?["dispositivi"] as? [[String: Any]] ?? []).map { Speaker(id: $0["id"] as? String ?? "", name: $0["nome"] as? String ?? "") }
            done(.success(l))
        } else {
            done(.failure((d?["errore"] as? String).map { "Voice Monkey: " + $0 } ?? L("Voice Monkey non risponde. Controlla la connessione e riprova.")))
        }
    }
}

extension String: Error {}

private func lastFour(_ s: String) -> String { s.count > 4 ? "••••" + s.suffix(4) : "••••" }

// ---------------------------------------------------------------- schermata della sezione

struct AlexaSection: View {
    @ObservedObject var node: JNode           // notifiche_alexa
    @EnvironmentObject var model: SettingsModel
    @State private var wizard = CommandLine.arguments.contains("--alexa-procedura")   // solo per le prove
    @State private var deleting: JNode?
    @State private var editing: JNode?          // account riaperto nella procedura per modificarlo
    @State private var message: String?

    var accounts: [JNode] { node.child("account")?.children ?? [] }
    // solo per le prove: --alexa-modifica apre la procedura sul primo account
    func testHook() { if CommandLine.arguments.contains("--alexa-modifica") { editing = accounts.first } }

    var body: some View {
        Form {
            if accounts.isEmpty {
                Section {
                    VStack(spacing: 12) {
                        Image(systemName: "hifispeaker.2").font(.system(size: 40)).foregroundStyle(.secondary)
                        Text("Alexa annuncia sugli Echo i due eventi che inviano notifiche («Estraneo nella proprietà» e «Telecamera accecata o oscurata») e mostra la foto sugli Echo Show.")
                            .multilineTextAlignment(.center).foregroundStyle(.secondary)
                        Button("Configura Alexa…") { wizard = true }.buttonStyle(.borderedProminent).controlSize(.large)
                    }
                    .frame(maxWidth: .infinity).padding(.vertical, 24)
                }
            } else {
                Section {
                    if let intro = sectionIntros["notifiche_alexa"] { NoteView(text: intro) }
                    AlexaCameraUsage()
                }
                ForEach(accounts) { acc in
                    AlexaAccountCard(acc: acc, onTest: test, onDelete: { deleting = acc }, onEdit: { editing = acc })
                }
                Section {
                    Button { wizard = true } label: { Label("Aggiungi un account Alexa…", systemImage: "plus.circle") }
                        .buttonStyle(.borderless)
                }
                // frasi vere dei due eventi (notifiche_alexa.frasi, lette da events.py); la vecchia «frase» resta nel
                // file ma non si mostra: il servizio la userebbe solo per annunci senza frase propria, che oggi non ci sono
                Section("Cosa dice Alexa") {
                    ForEach(readinessEvents, id: \.self) { ev in AlexaPhraseField(section: node, event: ev) }
                }
                Section("Annuncio") {
                    // solo_persone_confermate non conta piu' (26/11): non si mostra
                    ForEach(["mostra_foto", "secondi_a_schermo", "intervallo_minimo_secondi"], id: \.self) { k in
                        if let n = node.child(k) { FieldView(node: n, context: "notifiche_alexa") }
                    }
                }
                AdvancedFields(nodes: ["minuti_link", "minuti_conservazione_foto"].compactMap { node.child($0) }, context: "notifiche_alexa")
            }
        }
        .formStyle(.grouped)
        .onAppear { testHook() }
        .sheet(isPresented: $wizard) { AlexaWizard(section: node).environmentObject(model) }
        .sheet(item: $editing) { acc in AlexaWizard(section: node, editing: acc).environmentObject(model) }
        .confirmationDialog("Eliminare «\(deleting?.child("nome")?.text ?? "")»?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } })) {
            Button("Elimina", role: .destructive) {
                if let d = deleting, let list = node.child("account") {
                    list.children.removeAll { $0.id == d.id }
                    list.objectWillChange.send(); node.objectWillChange.send(); model.objectWillChange.send()
                }
                deleting = nil
            }
        } message: {
            Text("Questi Echo non riceveranno più gli annunci. Codice di Voice Monkey e dati dello spazio foto vengono tolti dalle impostazioni (gli account su Voice Monkey e Cloudflare restano).")
        }
        .alert("Prova", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) {
            Button("OK", role: .cancel) { message = nil }
        } message: { Text(message ?? "") }
    }

    func test(_ acc: JNode, done: @escaping () -> Void) {
        runAppScriptInput("alexa.py", ["--prova-account"], input: ["account": plainJSON(acc)]) { d in
            done()
            message = (d?["righe"] as? [String])?.joined(separator: "\n") ?? L("Prova non riuscita.")
        }
    }
}

/// Un account Alexa: nome ed Echo modificabili sul posto; codice e spazio foto solo da vedere (si cambiano con
/// «Modifica…», che riapre la procedura gia' compilata).
struct AlexaAccountCard: View {
    @ObservedObject var acc: JNode
    let onTest: (JNode, @escaping () -> Void) -> Void
    let onDelete: () -> Void
    var onEdit: () -> Void = {}
    @State private var picking = false
    @State private var testing = false

    var echoNames: String {
        let n = (acc.child("dispositivi")?.children ?? []).map { $0.child("nome")?.text ?? $0.child("id")?.text ?? $0.text }
        return n.isEmpty ? L("nessuno") : n.joined(separator: ", ")
    }
    var photo: String {
        guard let r = acc.child("cloudflare_r2") else { return L("No, solo voce") }
        return L("Sì · Cloudflare R2, spazio «%@»", r.child("bucket")?.text ?? "")
    }

    var body: some View {
        Section {
            LabeledContent("Nome") {
                TextField("", text: Binding(get: { acc.child("nome")?.text ?? "" }, set: { setField(acc, "nome", $0); acc.objectWillChange.send() }))
                    .multilineTextAlignment(.trailing)
            }
            LabeledContent("Echo") {
                HStack {
                    Text(echoNames).foregroundStyle(.secondary).multilineTextAlignment(.trailing)
                    Button("Cambia…") { picking = true }.buttonStyle(.borderless)
                        .popover(isPresented: $picking, arrowEdge: .trailing) { EchoPicker(acc: acc).padding(14).frame(width: 320) }
                }
            }
            LabeledContent("Voice Monkey") { Text("Codice salvato · \(lastFour(acc.child("token")?.text ?? ""))").foregroundStyle(.secondary) }
            LabeledContent("Foto sugli Echo Show") { Text(photo).foregroundStyle(.secondary) }
            AlexaVerifyRow(acc: acc)
            HStack {
                // resta spento fino alla risposta: due pressioni farebbero due annunci sugli Echo
                Button { testing = true; onTest(acc) { testing = false } } label: {
                    Label("Prova", systemImage: "speaker.wave.2")
                }
                .disabled(testing)
                if testing {
                    ProgressView().controlSize(.small)
                    Text("Invio l'annuncio…").font(.caption).foregroundStyle(.secondary)
                }
                Button { onEdit() } label: { Label("Modifica…", systemImage: "pencil") }
                Spacer()
                Button(role: .destructive) { onDelete() } label: { Label("Elimina…", systemImage: "trash") }.foregroundStyle(.red)
            }
            .buttonStyle(.borderless)
        } header: {
            Text(acc.child("nome")?.text.isEmpty == false ? acc.child("nome")!.text : L("Account Alexa"))
        }
    }
}

/// Esito delle ultime verifiche per codice di Voice Monkey (come connectionChecks di Tuya e Shelly: 5 minuti).
private var alexaChecks: [String: (date: Date, ok: Bool, text: String)] = [:]

/// Errore di alexa.py --dispositivi in parole semplici.
func alexaVerifyError(_ e: String?) -> String {
    guard let e, !e.isEmpty else { return L("Voice Monkey non risponde: controlla la connessione a Internet e riprova.") }
    if e.contains("codice non valido") { return L("Il codice di Voice Monkey non è più valido: rifallo con «Modifica…».") }
    if e.contains("HTTP") { return L("Voice Monkey non risponde in questo momento: riprova fra qualche minuto.") }
    if e.contains("urlopen") || e.contains("timed out") || e.contains("Errno") {
        return L("Voice Monkey non risponde: controlla la connessione a Internet e riprova.")
    }
    return "Voice Monkey: " + e
}

/// «Verifica» dell'account, con l'aspetto del collegamento di Tuya e Shelly: legge gli Echo dell'account (la stessa
/// lettura della procedura, nessun annuncio) e dice quanti ne trova e se quelli scelti ci sono ancora.
struct AlexaVerifyRow: View {
    @ObservedObject var acc: JNode
    @State private var text: String?
    @State private var ok = false
    @State private var busy = false
    var token: String { acc.child("token")?.text ?? "" }

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            if busy {
                ProgressView().controlSize(.small)
                Text("Verifica…").font(.callout).foregroundStyle(.secondary)
            } else if let text {
                Label(text, systemImage: ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                    .font(.callout).foregroundStyle(ok ? Color.green : warningColor)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                Text("Collegamento non ancora verificato.").font(.callout).foregroundStyle(.secondary)
            }
            Spacer()
            Button("Verifica") { check() }.disabled(busy)
        }
        .onAppear {
            guard text == nil && !busy else { return }
            if let c = alexaChecks[token], Date().timeIntervalSince(c.date) < 300 { ok = c.ok; text = c.text } else { check() }
        }
    }

    func check() {
        busy = true
        let tok = token
        let chosen = (acc.child("dispositivi")?.children ?? []).compactMap { $0.child("id")?.text }
        runAppScriptInput("alexa.py", ["--dispositivi"], input: ["token": tok]) { d in
            busy = false
            if (d?["ok"] as? Bool) == true {
                let ids = Set((d?["dispositivi"] as? [[String: Any]] ?? []).compactMap { $0["id"] as? String })
                let missing = chosen.filter { !ids.contains($0) }.count
                ok = !ids.isEmpty && missing == 0
                text = ids.isEmpty ? L("Collegato, ma su Voice Monkey non c'è nessun Echo.")
                    : missing == 0 ? L("Collegato: %lld Echo", ids.count)
                    : missing == 1 ? L("Collegato: %lld Echo · 1 Echo scelto non c'è più (usa «Cambia…»)", ids.count)
                    : L("Collegato: %lld Echo · %lld Echo scelti non ci sono più (usa «Cambia…»)", ids.count, missing)
            } else {
                ok = false
                // errore di Voice Monkey in parole semplici; se lo script stesso non parte, il suo messaggio
                text = (d?["errore"] as? String).map(alexaVerifyError) ?? scriptErrorText("alexa.py") ?? alexaVerifyError(nil)
            }
            alexaChecks[tok] = (Date(), ok, text ?? "")
        }
    }
}

/// Scelta degli Echo di un account (letti da Voice Monkey col codice salvato).
struct EchoPicker: View {
    @ObservedObject var acc: JNode
    @State private var list: [Speaker] = []
    @State private var state = "carico"
    var chosen: Set<String> { Set((acc.child("dispositivi")?.children ?? []).compactMap { $0.child("id")?.text }) }
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Echo che ricevono l'annuncio").font(.headline)
            if state == "carico" { HStack { ProgressView().controlSize(.small); Text("Leggo gli Echo…").font(.callout) } }
            else if !state.isEmpty { Text(state).font(.callout).foregroundStyle(.orange) }
            ForEach(list) { s in
                Toggle(s.name, isOn: Binding(get: { chosen.contains(s.id) }, set: { on in
                    var ids = chosen; if on { ids.insert(s.id) } else { ids.remove(s.id) }
                    let keep = list.filter { ids.contains($0.id) }
                    if let d = acc.child("dispositivi") { d.children = speakerNodes(keep); d.objectWillChange.send() }
                    acc.objectWillChange.send()
                }))
            }
        }
        .onAppear {
            fetchSpeakers(token: acc.child("token")?.text ?? "") { r in
                switch r { case .success(let l): list = l; state = l.isEmpty ? L("Nessun Echo su Voice Monkey.") : ""
                           case .failure(let e): state = e }
            }
        }
    }
}

/// Su quali telecamere ed eventi agiscono gli annunci (stessa lettura della prontezza degli avvisi); il nome della
/// telecamera apre la sua scheda. Mostra le impostazioni normali (non una programmazione in corso).
private struct AlexaCameraUsage: View {
    @EnvironmentObject var model: SettingsModel
    static let eventTitle = ["estraneo": L("Estraneo nella proprietà"), "accecamento": L("Telecamera accecata o oscurata")]

    var rows: [(cam: JNode, events: [String], off: Bool)] {
        (model.cameras?.children ?? []).compactMap { c in
            let r = alertReadiness(root: model.root, cam: c)
            if r.isDetail { return nil }   // obiettivo di dettaglio: valgono gli avvisi del principale
            let evs = r.events.filter { $0.chosen.contains("alexa") }
            if evs.isEmpty { return nil }
            return (c, evs.map(\.event), evs.contains { $0.issues.contains { $0.code == "telecamera_spenta" } })
        }
    }

    func label(_ cam: JNode, _ events: [String], _ off: Bool) -> String {
        let evs: [String] = events.map { readinessEventShort[$0] ?? $0 }
        let name: String = cam.child("nome")?.text ?? ""
        let s = name + " (" + evs.joined(separator: ", ") + ")"
        return off ? L("%@ · spenta", s) : s
    }

    var body: some View {
        let list = rows
        if list.isEmpty {
            Label {
                Text("Nessuna telecamera ha la casella «Alexa» in un evento attivo: non partirà nessun annuncio. Si sceglie nella scheda di ogni telecamera, sezione «Notifiche».")
                    .fixedSize(horizontal: false, vertical: true)
            } icon: { Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(warningColor) }
            .font(.callout)
        } else {
            VStack(alignment: .leading, spacing: 4) {
                Text("Usata da:").font(.callout).foregroundStyle(.secondary)
                ForEach(list, id: \.cam.id) { r in
                    Button {
                        model.selection = "cam:" + r.cam.id.uuidString
                    } label: {
                        Text(label(r.cam, r.events, r.off))
                    }
                    .buttonStyle(.link).font(.callout)
                }
            }
        }
    }
}

// ---------------------------------------------------------------- procedura guidata

/// Passi della procedura: uno per compito, ciascuno con le sue istruzioni. I passi di Cloudflare ci sono solo se
/// serve uno spazio foto nuovo.
enum AlexaStep: Hashable {
    case vmAccount, vmSkill, vmSpeakers, vmRoutine, vmToken, echo, photo, cfAccount, cfBucket, cfToken, cfAccountId, cfPublic, done
    var part: String {
        switch self {
        case .vmAccount, .vmSkill, .vmSpeakers, .vmRoutine, .vmToken: return "Voice Monkey"
        case .echo: return "Echo"
        case .photo, .cfAccount, .cfBucket, .cfToken, .cfAccountId, .cfPublic: return L("Foto")
        case .done: return L("Fatto")
        }
    }
}

struct AlexaWizard: View {
    @ObservedObject var section: JNode
    /// account da modificare: la procedura parte gia' compilata, senza i passi di creazione degli account
    var editing: JNode? = nil
    @EnvironmentObject var model: SettingsModel
    @Environment(\.dismiss) private var dismiss

    @State private var index = 0
    @State private var token = ""
    @State private var busy = false
    @State private var error: String?
    @State private var speakers: [Speaker] = []
    @State private var chosen: Set<String> = []
    @State private var name = ""
    @State private var photo = true
    @State private var reuseFrom: JNode? = nil
    @State private var r2 = ["account_id": "", "access_key_id": "", "secret_access_key": "", "bucket": "sentiavms-foto", "indirizzo_pubblico": ""]
    @State private var cams: Set<String> = []
    @State private var testText: String?
    @State private var r2Pending = false   // R2 non ancora pronto da Cloudflare: si puo' continuare lo stesso
    @State private var errorStep: AlexaStep?   // passo da correggere dopo un errore di Cloudflare
    @State private var confirmQuit = false
    @State private var readFailed = false   // in modifica: Voice Monkey non ha risposto al passo del codice

    var existing: [JNode] { section.child("account")?.children ?? [] }
    var withPhoto: [JNode] { existing.filter { $0.child("cloudflare_r2") != nil && $0.id != editing?.id } }
    /// spazi foto riusabili senza ripassare da Cloudflare: in modifica prima quello dell'account stesso
    var reusable: [JNode] { (editing.flatMap { $0.child("cloudflare_r2") != nil ? [$0] : nil } ?? []) + withPhoto }
    /// passi di Cloudflare per uno spazio nuovo (in modifica l'account Cloudflare c'e' gia' se lo spazio c'era)
    var cloudflareSteps: Int { editing?.child("cloudflare_r2") != nil ? 4 : 5 }
    /// in modifica, codice invariato e Echo gia' salvati: si puo' andare avanti anche se Voice Monkey non risponde
    var canKeepSaved: Bool {
        readFailed && editing != nil && !speakers.isEmpty
            && token.trimmingCharacters(in: .whitespaces) == startToken.trimmingCharacters(in: .whitespaces)
    }
    var cameraNames: [String] { model.cameras?.children.compactMap { $0.child("nome")?.text } ?? [] }

    var steps: [AlexaStep] {
        if editing != nil {
            var s: [AlexaStep] = [.vmToken, .echo, .photo]
            // account «solo voce» che accende ora la foto: serve anche il passo per creare l'account Cloudflare
            if photo && reuseFrom == nil { s += (editing?.child("cloudflare_r2") == nil ? [.cfAccount] : []) + [.cfBucket, .cfToken, .cfAccountId, .cfPublic] }
            return s + [.done]
        }
        var s: [AlexaStep] = [.vmAccount, .vmSkill, .vmSpeakers, .vmRoutine, .vmToken, .echo, .photo]
        if photo && reuseFrom == nil { s += [.cfAccount, .cfBucket, .cfToken, .cfAccountId, .cfPublic] }
        return s + [.done]
    }
    var step: AlexaStep { steps[min(index, steps.count - 1)] }
    var parts: [String] { ["Voice Monkey", "Echo", L("Foto"), L("Fatto")] }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 6) {
                Text(editing != nil ? L("Modifica «%@»", editing?.child("nome")?.text ?? "") : existing.isEmpty ? L("Configura Alexa") : L("Aggiungi un account Alexa"))
                    .font(.title2.weight(.semibold))
                HStack(spacing: 6) {
                    ForEach(Array(parts.enumerated()), id: \.offset) { i, t in
                        Text(t).font(.callout.weight(step.part == t ? .bold : .regular)).foregroundStyle(step.part == t ? .primary : .secondary)
                        if i < parts.count - 1 { Text("›").foregroundStyle(.secondary) }
                    }
                    Spacer()
                    Text(L("Passo %lld di %lld", index + 1, steps.count)).font(.caption).foregroundStyle(.secondary)
                }
                ProgressView(value: Double(index + 1), total: Double(steps.count)).tint(.accentColor)
            }
            .padding(20)
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    content
                    if let error { Label(error, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.orange).font(.callout) }
                    if let s = errorStep, let i = steps.firstIndex(of: s) {
                        Button("Torna al passo «\(stepTitle(s))»") { error = nil; errorStep = nil; r2Pending = false; index = i }.disabled(busy)
                    }
                }
                .padding(20).frame(maxWidth: .infinity, alignment: .leading)
            }
            Divider()
            HStack {
                Button("Annulla") { if typedSomething { confirmQuit = true } else { dismiss() } }
                    .keyboardShortcut(.cancelAction).disabled(busy)
                // perche' «Avanti» e' grigio
                if !busy, step != .done, let r = blockReason {
                    Text(r).font(.caption).foregroundStyle(.secondary).lineLimit(2).fixedSize(horizontal: false, vertical: true)
                }
                Spacer()
                if busy { ProgressView().controlSize(.small) }
                if index > 0 { Button("Indietro") { error = nil; errorStep = nil; r2Pending = false; readFailed = false; index -= 1 }.disabled(busy) }
                if step == .vmToken && canKeepSaved {
                    Button("Continua con gli Echo salvati") { error = nil; readFailed = false; index += 1 }.disabled(busy)
                }
                if step == .cfPublic && r2Pending {
                    Button("Continua comunque") { error = nil; errorStep = nil; r2["indirizzo_pubblico"] = normalizedPublic(r2["indirizzo_pubblico"] ?? ""); index += 1 }.disabled(busy)
                }
                if step != .done {
                    Button("Avanti") { next() }.buttonStyle(.borderedProminent).disabled(busy || !canGoOn).keyboardShortcut(.defaultAction)
                } else {
                    Button(finishLabel) { finish() }.buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction)
                }
            }
            .padding(16)
        }
        .frame(width: 600, height: 580)
        .confirmationDialog("Uscire dalla procedura?", isPresented: $confirmQuit) {
            Button("Esci", role: .destructive) { dismiss() }
            Button("Resta", role: .cancel) {}
        } message: {
            Text("I codici inseriti finora andranno persi.")
        }
        .onAppear {
            name = existing.isEmpty ? L("Casa") : "Alexa \(existing.count + 1)"
            reuseFrom = withPhoto.first
            // account nuovo: si parte da «Solo voce, per ora» (la foto si sceglie al passo o si aggiunge dopo con «Modifica…»)
            if editing == nil { photo = false }
            if let e = editing {
                loadForEditing(e)
            } else if existing.isEmpty {
                // primo account: si propongono le telecamere che avvisano gia' su Telegram
                cams = Set(model.cameras?.children.filter { camChannel($0, "estraneo", "telegram") || camChannel($0, "accecamento", "telegram") }.compactMap { $0.child("nome")?.text } ?? [])
            } else {
                // altri account: la scelta delle telecamere vale per tutti, si parte da quella attuale
                cams = Set(model.cameras?.children.filter { camChannel($0, "estraneo", "alexa") || camChannel($0, "accecamento", "alexa") }.compactMap { $0.child("nome")?.text } ?? [])
            }
            // solo per le prove: --alexa-procedura N apre il passo N (spazio foto nuovo) con Echo di esempio
            if let i = CommandLine.arguments.firstIndex(of: "--alexa-procedura"), let n = Int(CommandLine.arguments[safe: i + 1] ?? "") {
                speakers = [Speaker(id: "echo-show-cucina", name: "Echo Show cucina"), Speaker(id: "echo-show-sala", name: "Echo Show sala"),
                            Speaker(id: "echo-dot-camera", name: "Echo Dot camera")]
                chosen = ["echo-show-cucina", "echo-show-sala"]; token = "prova"; photo = true; reuseFrom = nil; index = max(0, n - 1)
            }
        }
    }

    var canGoOn: Bool {
        func f(_ k: String) -> Bool { !(r2[k] ?? "").trimmingCharacters(in: .whitespaces).isEmpty }
        switch step {
        case .vmToken: return !token.trimmingCharacters(in: .whitespaces).isEmpty
        case .echo: return !chosen.isEmpty && !name.trimmingCharacters(in: .whitespaces).isEmpty
        case .cfBucket: return f("bucket")
        case .cfToken: return f("access_key_id") && f("secret_access_key")
        case .cfAccountId: return f("account_id")
        case .cfPublic: return normalizedPublic(r2["indirizzo_pubblico"] ?? "").hasPrefix("https://")
        default: return true
        }
    }

    /// Cosa manca per «Avanti» (nil se si puo' andare avanti).
    var blockReason: String? {
        if canGoOn { return nil }
        func f(_ k: String) -> Bool { !(r2[k] ?? "").trimmingCharacters(in: .whitespaces).isEmpty }
        switch step {
        case .vmToken: return L("Incolla il codice per continuare.")
        case .echo:
            if speakers.isEmpty { return nil }   // lo spiega gia' il passo, con «Rileggi gli Echo»
            return chosen.isEmpty ? L("Spunta almeno un Echo.") : L("Dai un nome all'account.")
        case .cfBucket: return L("Scrivi il nome dello spazio.")
        case .cfToken: return L("Servono tutti e due i codici della chiave.")
        case .cfAccountId: return L("Incolla l'Account ID.")
        case .cfPublic: return f("indirizzo_pubblico") ? L("L'indirizzo deve iniziare con https://pub-.") : L("Incolla l'indirizzo pubblico.")
        default: return nil
        }
    }

    /// L'indirizzo pubblico incollato senza «https://» (o con «http://») si completa da solo: alexa.py usa solo https.
    func normalizedPublic(_ s: String) -> String {
        let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        if t.isEmpty { return t }
        if t.lowercased().hasPrefix("http://") { return "https://" + t.dropFirst(7) }
        return t.contains("://") ? t : "https://" + t
    }

    /// Etichetta del pulsante finale (citata anche nell'ultimo passo).
    var finishLabel: String { editing != nil ? L("Salva le modifiche") : existing.isEmpty ? L("Attiva") : L("Aggiungi") }

    /// Codice e chiavi come all'apertura della procedura (dall'account modificato, altrimenti vuoti).
    var startToken: String { editing?.child("token")?.text ?? "" }
    var startR2: [String: String] {
        var d = ["account_id": "", "access_key_id": "", "secret_access_key": "", "bucket": "sentiavms-foto", "indirizzo_pubblico": ""]
        if let r = editing?.child("cloudflare_r2") { for k in d.keys { d[k] = r.child(k)?.text ?? d[k] } }
        return d
    }
    /// «Annulla» chiede conferma solo se andrebbero persi codici o chiavi inseriti qui.
    var typedSomething: Bool { token != startToken || r2 != startR2 }

    func stepTitle(_ s: AlexaStep) -> String {
        switch s {
        case .cfBucket: return L("Crea lo spazio per le foto")
        case .cfToken: return L("Crea la chiave d'accesso")
        case .cfAccountId: return L("Copia l'Account ID")
        default: return L("Accendi l'indirizzo pubblico")
        }
    }

    // ------------------------------------------------------------ contenuto dei passi

    @ViewBuilder var content: some View {
        switch step {
        case .vmAccount:
            page(L("Crea l'account Voice Monkey"),
                 intro: L("Voice Monkey è un servizio gratuito che permette a questa app di far parlare i tuoi Echo. Il piano gratuito basta per iniziare: 200 annunci al mese (ogni Echo conta come un annuncio)."),
                 items: [L("Premi «Apri Voice Monkey» e scegli «Sign up». Puoi registrarti anche con il tuo account Amazon."),
                         L("Completa la registrazione, poi torna qui e premi «Avanti».")],
                 links: [(L("Apri Voice Monkey"), "https://voicemonkey.io")])
        case .vmSkill:
            page(L("Collega Voice Monkey ad Alexa"),
                 intro: L("Alexa deve conoscere Voice Monkey: si fa attivando la sua skill."),
                 items: [L("Premi «Apri la skill»: si apre la pagina della skill Voice Monkey (sul telefono puoi cercarla nell'app Alexa › Altro › Skill e giochi)."),
                         L("Premi «Abilita» o «Attiva»."),
                         L("Quando te lo chiede, accedi con lo stesso account Voice Monkey creato prima: così i due account si collegano."),
                         L("Se Alexa propone di cercare nuovi dispositivi, accetta.")],
                 links: [(L("Apri la skill"), "https://skills-store.amazon.com/deeplink/dp/B08C6Z4C3R")])
        case .vmSpeakers:
            page(L("Crea un altoparlante per ogni Echo"),
                 intro: L("Su Voice Monkey ogni Echo che deve annunciare è un «altoparlante» (Speaker)."),
                 items: [L("Premi «Apri Speakers»."),
                         L("Premi «Add New Speaker»."),
                         L("Scrivi un nome che riconosci, solo lettere, numeri e spazi (per esempio «Echo Show cucina»), e premi «Create Speaker»."),
                         L("Ripeti per ogni Echo che deve annunciare. Puoi aggiungere anche un Echo senza schermo: dirà solo la frase.")],
                 links: [(L("Apri Speakers"), "https://app.voicemonkey.io/speakers")])
        case .vmRoutine:
            page(L("Collega ogni altoparlante al suo Echo"),
                 intro: L("Serve una routine nell'app Alexa per ogni Echo: dice ad Alexa quale Echo deve parlare."),
                 items: [L("Nell'app Alexa sul telefono apri Altro › Routine e premi «+»."),
                         L("«Quando succede questo»: Casa intelligente › Alexa Voice Monkey v3 › VM Speakers › l'altoparlante creato prima."),
                         L("«Aggiungi azione»: Skill › Voice Monkey. Non scrivere un comando personalizzato."),
                         L("«Da»: scegli l'Echo fisico che deve parlare, poi salva la routine."),
                         L("Ripeti per ogni Echo, cambiando solo l'altoparlante e il «Da»."),
                         L("Prova: sulla pagina Speakers premi «Test» accanto a ogni altoparlante. L'Echo deve parlare entro un paio di secondi.")],
                 links: [(L("Guida di Voice Monkey"), "https://voicemonkey.io/docs/getting-started/add-device.html"),
                         (L("Apri Speakers"), "https://app.voicemonkey.io/speakers")])
        case .vmToken where editing != nil:
            page(L("Codice di Voice Monkey"),
                 intro: L("Il codice è già inserito. Cambialo solo se ne hai creato uno nuovo su Voice Monkey; altrimenti premi «Avanti» per rileggere i tuoi Echo (se Voice Monkey non risponde puoi continuare con quelli salvati)."),
                 items: [], links: [(L("Apri API Tokens"), "https://app.voicemonkey.io/tokens")])
            SecureField("Incolla qui il codice", text: $token).textFieldStyle(.roundedBorder)
        case .vmToken:
            page(L("Copia il codice di Voice Monkey"),
                 intro: L("Con questo codice l'app può mandare gli annunci. Resta salvato solo su questo Mac."),
                 items: [L("Premi «Apri API Tokens»."),
                         L("Copia il codice (il «token») e incollalo qui sotto."),
                         L("Premi «Avanti»: l'app legge gli Echo che hai aggiunto.")],
                 links: [(L("Apri API Tokens"), "https://app.voicemonkey.io/tokens")])
            SecureField("Incolla qui il codice", text: $token).textFieldStyle(.roundedBorder)
        case .echo:
            page(L("Scegli gli Echo"), intro: L("Questi sono gli altoparlanti trovati sul tuo account Voice Monkey. Spunta quelli che devono annunciare."), items: [], links: [])
            if speakers.isEmpty {
                Label {
                    Text("Nessun altoparlante su Voice Monkey: crealo nella pagina Speakers, poi premi «Rileggi gli Echo».")
                        .fixedSize(horizontal: false, vertical: true)
                } icon: { Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(warningColor) }
                HStack(spacing: 10) {
                    Button { NSWorkspace.shared.open(URL(string: "https://app.voicemonkey.io/speakers")!) } label: {
                        Label("Apri Speakers", systemImage: "arrow.up.right.square")
                    }
                    Button { reloadSpeakers() } label: { Label("Rileggi gli Echo", systemImage: "arrow.clockwise") }.disabled(busy)
                }
            }
            ForEach(speakers) { s in
                Toggle(s.name, isOn: Binding(get: { chosen.contains(s.id) }, set: { if $0 { chosen.insert(s.id) } else { chosen.remove(s.id) } }))
            }
            LabeledContent("Nome di questo account Alexa") { TextField("", text: $name).textFieldStyle(.roundedBorder).frame(width: 200) }
                .padding(.top, 6)
            Text("Il nome ti serve solo per riconoscerlo nelle impostazioni (per esempio «Casa» o il nome di chi lo usa).")
                .font(.caption).foregroundStyle(.secondary)
        case .photo:
            page(L("Foto sugli Echo Show"),
                 intro: L("Gli Echo Show possono mostrare la foto della persona col riquadro rosso, la stessa che arriva su Telegram. Per farla vedere all'Echo, la foto va su uno spazio internet tuo (Cloudflare R2, gratuito) con un nome casuale; le foto più vecchie di un'ora si cancellano al primo annuncio successivo e, al più tardi, dopo un giorno con la regola dello spazio."),
                 items: [], links: [])
            // scelta esplicita (prima un interruttore acceso): chi vuole solo la voce arriva subito alla prova
            Picker("", selection: $photo) {
                Text(reusable.isEmpty ? L("Anche la foto sugli Echo Show (%lld passi in più su Cloudflare, gratuito)", cloudflareSteps) : L("Anche la foto sugli Echo Show")).tag(true)
                Text(editing != nil ? L("Solo voce") : L("Solo voce, per ora (la foto si aggiunge dopo con «Modifica…»)")).tag(false)
            }
            .pickerStyle(.radioGroup).labelsHidden()
            if photo && !reusable.isEmpty {
                Text("Spazio per le foto").font(.headline).padding(.top, 4)
                Picker("", selection: Binding(get: { reuseFrom?.id }, set: { id in reuseFrom = reusable.first { $0.id == id } })) {
                    ForEach(reusable) { a in
                        Text(a.id == editing?.id ? L("Tieni lo spazio attuale («%@»)", a.child("cloudflare_r2")?.child("bucket")?.text ?? "")
                                                 : L("Usa lo stesso spazio di «%@»", a.child("nome")?.text ?? "")).tag(Optional(a.id))
                    }
                    Text(editing?.child("cloudflare_r2") != nil ? L("Cambia i dati dello spazio (nei prossimi passi)")
                                                                 : L("Usa un altro spazio (lo configuriamo nei prossimi passi)")).tag(Optional<UUID>.none)
                }
                .pickerStyle(.radioGroup).labelsHidden()
            } else if photo {
                Text("Nei prossimi passi creiamo lo spazio su Cloudflare.").font(.callout).foregroundStyle(.secondary)
            } else {
                Text("Gli Echo diranno solo la frase.").font(.callout).foregroundStyle(.secondary)
            }
        case .cfAccount:
            page(L("Crea l'account Cloudflare e attiva R2"),
                 intro: L("Cloudflare R2 è lo spazio internet gratuito dove l'Echo Show va a prendere la foto."),
                 items: [L("Premi «Apri Cloudflare» e registrati (basta un'email)."),
                         L("Nel menu a sinistra apri «R2 Object Storage» e attivalo."),
                         L("Cloudflare può chiedere una carta: con le foto delle telecamere resti nel piano gratuito.")],
                 links: [(L("Apri Cloudflare"), "https://dash.cloudflare.com/sign-up")])
        case .cfBucket:
            page(L("Crea lo spazio per le foto"),
                 intro: L("Su R2 lo spazio si chiama «bucket»."),
                 items: [L("In R2 premi «Create bucket»."),
                         L("Come nome scrivi sentiavms-foto (oppure un altro nome: in quel caso scrivilo qui sotto)."),
                         L("Lascia il resto com'è e premi «Create bucket»."),
                         L("Consigliato: nelle «Settings» del bucket, in «Object lifecycle rules», aggiungi una regola che cancella gli oggetti dopo 1 giorno (toglie anche l'ultima foto se non arrivano altri annunci).")],
                 links: [(L("Apri R2"), "https://dash.cloudflare.com/?to=/:account/r2/overview")])
            field(L("Nome dello spazio"), "bucket")
        case .cfToken:
            page(L("Crea la chiave d'accesso"),
                 intro: L("La chiave permette all'app di mettere e togliere foto solo in questo spazio, e in nient'altro del tuo account."),
                 items: [L("Torna su R2 › Overview e, accanto ad «API Tokens», premi «Manage»."),
                         L("Premi «Create Account API token»."),
                         L("In «Permissions» scegli «Object Read & Write»."),
                         L("In «Specify bucket(s)» scegli solo lo spazio creato prima (sentiavms-foto)."),
                         L("Crea la chiave e copia subito «Access Key ID» e «Secret Access Key» qui sotto: la seconda non si potrà più rivedere.")],
                 links: [(L("Guida di Cloudflare"), "https://developers.cloudflare.com/r2/api/tokens/")])
            field("Access Key ID", "access_key_id")
            field("Secret Access Key", "secret_access_key", secret: true)
        case .cfAccountId:
            page(L("Copia l'Account ID"),
                 intro: L("È l'identificativo del tuo account Cloudflare: serve a trovare il tuo spazio."),
                 items: [L("Nella pagina R2 › Overview, a destra in «Account Details», trovi «Account ID»."),
                         L("Copialo qui sotto e premi «Avanti».")],
                 links: [(L("Dove trovo l'Account ID"), "https://developers.cloudflare.com/fundamentals/account/find-account-and-zone-ids/")])
            field("Account ID", "account_id")
        case .cfPublic:
            page(L("Accendi l'indirizzo pubblico"),
                 intro: L("Gli Echo Show non riescono ad aprire i link protetti di Cloudflare: serve l'indirizzo pubblico dello spazio. Resta sicuro: ogni foto ha un nome casuale impossibile da indovinare, l'elenco dello spazio non si vede e le foto si cancellano dopo un'ora."),
                 items: [L("Apri lo spazio sentiavms-foto › «Settings»."),
                         L("In «Public Development URL» premi «Enable», scrivi allow e premi «Allow»."),
                         L("Copia l'indirizzo che compare (inizia con https://pub- e finisce con .r2.dev) e incollalo qui sotto."),
                         L("Premi «Avanti»: l'app carica una foto di prova, controlla che si apra e la cancella.")],
                 links: [(L("Apri lo spazio"), "https://dash.cloudflare.com/?to=/:account/r2/overview")])
            field(L("Indirizzo pubblico"), "indirizzo_pubblico")
        case .done:
            page(L("«%@» è pronto", name), intro: nil, items: [], links: [])
            Text(L("Echo: %@", speakers.filter { chosen.contains($0.id) }.map(\.name).joined(separator: ", "))).foregroundStyle(.secondary)
            Text(L("Foto: %@", photo ? (reuseFrom.map { $0.id == editing?.id ? L("sì, nello spazio attuale") : L("sì, nello stesso spazio di «%@»", $0.child("nome")?.text ?? "") } ?? L("sì, sugli Echo Show")) : L("no, solo voce")))
                .foregroundStyle(.secondary)
            Text("Telecamere che annunciano (vale per tutti gli account Alexa)").font(.headline).padding(.top, 6)
            ForEach(cameraNames, id: \.self) { c in
                Toggle(c, isOn: Binding(get: { cams.contains(c) }, set: { if $0 { cams.insert(c) } else { cams.remove(c) } }))
            }
            Text("Annunciano gli eventi attivi nella scheda di ogni telecamera (sezione «Notifiche»): un evento spento non annuncia niente.")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                Button { sendTest() } label: { Label("Invia annuncio di prova", systemImage: "speaker.wave.2") }.disabled(busy)
                if let testText { Text(testText).font(.callout).foregroundStyle(.secondary) }
            }
            .padding(.top, 6)
            Text("Premi «\(finishLabel)», poi «Salva» in basso nella finestra delle impostazioni.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    /// Titolo, frase introduttiva, istruzioni numerate e pulsanti per aprire le pagine.
    @ViewBuilder func page(_ title: String, intro: String?, items: [String], links: [(String, String)]) -> some View {
        Text(title).font(.title3.weight(.semibold))
        if let intro { Text(intro).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
        if !items.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(Array(items.enumerated()), id: \.offset) { i, t in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text("\(i + 1)").font(.callout.weight(.bold)).foregroundStyle(.secondary).frame(width: 16, alignment: .trailing)
                        Text(t).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
        if !links.isEmpty {
            HStack(spacing: 10) {
                ForEach(links, id: \.1) { l in
                    Button { NSWorkspace.shared.open(URL(string: l.1)!) } label: { Label(l.0, systemImage: "arrow.up.right.square") }
                }
            }
        }
    }

    func field(_ label: String, _ key: String, secret: Bool = false) -> some View {
        let b = Binding(get: { r2[key] ?? "" }, set: { r2[key] = $0 })
        return LabeledContent(label) {
            Group { if secret { SecureField("", text: b) } else { TextField("", text: b) } }
                .textFieldStyle(.roundedBorder).frame(width: 320)
        }
    }

    // ------------------------------------------------------------ azioni

    func next() {
        error = nil; errorStep = nil
        switch step {
        case .vmToken:
            busy = true
            fetchSpeakers(token: token.trimmingCharacters(in: .whitespaces)) { r in
                busy = false
                switch r {
                case .success(let l): readFailed = false; applySpeakers(l); index += 1
                case .failure(let e): error = e; readFailed = true
                }
            }
        case .cfPublic:
            busy = true
            r2["indirizzo_pubblico"] = normalizedPublic(r2["indirizzo_pubblico"] ?? "")
            runAppScriptInput("alexa.py", ["--verifica-r2"], input: r2.mapValues { $0.trimmingCharacters(in: .whitespaces) }) { d in
                busy = false
                if (d?["ok"] as? Bool) == true { r2Pending = false; index += 1 }
                else if (d?["in_attesa"] as? Bool) == true {
                    r2Pending = true
                    error = L("Cloudflare non ha ancora attivato l'accesso al tuo spazio: succede quando R2 è appena stato attivato e può richiedere da qualche minuto a qualche ora. Puoi riprovare più tardi con «Avanti», oppure «Continua comunque»: gli annunci partono subito a voce e la foto comparirà da sola quando Cloudflare sarà pronto.")
                } else {
                    r2Pending = false
                    // errori riconosciuti da alexa.py: frase che dice gia' quale passo correggere
                    if let msg = d?["errore"] as? String, let p = d?["passo"] as? String {
                        error = msg
                        errorStep = ["chiave": .cfToken, "spazio": .cfBucket, "account_id": .cfAccountId][p]
                    } else {
                        error = L("Cloudflare R2: %@ Controlla i dati dei passi precedenti.", (d?["errore"] as? String) ?? L("non risponde."))
                    }
                }
            }
        default:
            index += 1
        }
    }

    /// Echo letti da Voice Monkey: in modifica si tengono quelli gia' scelti (se ancora presenti), altrimenti tutti.
    func applySpeakers(_ l: [Speaker]) {
        let keep = chosen.intersection(l.map(\.id))
        speakers = l; chosen = (editing != nil && !keep.isEmpty) ? keep : Set(l.map(\.id))
    }

    /// «Rileggi gli Echo» dal passo degli Echo, senza cambiare passo.
    func reloadSpeakers() {
        busy = true; error = nil
        fetchSpeakers(token: token.trimmingCharacters(in: .whitespaces)) { r in
            busy = false
            switch r {
            case .success(let l): applySpeakers(l)
            case .failure(let e): error = e
            }
        }
    }

    func accountNode() -> JNode {
        var kids = [JNode(key: "nome", kind: .string, text: name.trimmingCharacters(in: .whitespaces)),
                    JNode(key: "token", kind: .string, text: token.trimmingCharacters(in: .whitespaces)),
                    JNode(key: "dispositivi", kind: .array, children: speakerNodes(speakers.filter { chosen.contains($0.id) }))]
        if photo {
            if let src = reuseFrom?.child("cloudflare_r2") { kids.append(src.copy()) }
            else {
                kids.append(JNode(key: "cloudflare_r2", kind: .object, children: ["account_id", "access_key_id", "secret_access_key", "bucket", "indirizzo_pubblico"].map {
                    JNode(key: $0, kind: .string, text: $0 == "indirizzo_pubblico" ? normalizedPublic(r2[$0] ?? "") : (r2[$0] ?? "").trimmingCharacters(in: .whitespaces))
                }))
            }
        }
        return JNode(kind: .object, children: kids)
    }

    func sendTest() {
        busy = true; testText = L("Invio…")
        runAppScriptInput("alexa.py", ["--prova-account"], input: ["account": plainJSON(accountNode())]) { d in
            busy = false
            testText = (d?["righe"] as? [String])?.joined(separator: " ") ?? L("Prova non riuscita.")
        }
    }

    /// Procedura riaperta su un account esistente: tutti i campi gia' compilati.
    func loadForEditing(_ e: JNode) {
        name = e.child("nome")?.text ?? name
        token = e.child("token")?.text ?? ""
        let devs = (e.child("dispositivi")?.children ?? []).map {
            Speaker(id: $0.child("id")?.text ?? $0.text, name: $0.child("nome")?.text ?? $0.child("id")?.text ?? $0.text)
        }
        speakers = devs; chosen = Set(devs.map(\.id))
        if let r = e.child("cloudflare_r2") {
            // si tiene lo spazio attuale (niente passi di Cloudflare); «Cambia i dati dello spazio» li riapre compilati
            photo = true; reuseFrom = e
            for k in r2.keys { r2[k] = r.child(k)?.text ?? r2[k] }
        } else { photo = false; reuseFrom = withPhoto.first }
        cams = Set(model.cameras?.children.filter { camChannel($0, "estraneo", "alexa") || camChannel($0, "accecamento", "alexa") }.compactMap { $0.child("nome")?.text } ?? [])
    }

    func finish() {
        let list: JNode
        if let l = section.child("account") { list = l } else { list = JNode(key: "account", kind: .array); section.children.append(list) }
        let first = list.children.isEmpty
        if let e = editing, let i = list.children.firstIndex(where: { $0.id == e.id }) {
            list.children[i] = accountNode()          // stessa posizione, dati nuovi
        } else {
            list.children.append(accountNode())
        }
        // la scelta vale per la telecamera (tutti gli account): si scrive solo dove cambia
        for c in model.cameras?.children ?? [] {
            let n = c.child("nome")?.text ?? ""
            let want = cams.contains(n)
            // canale Alexa dei due eventi che notificano (26/11): blocco «notifiche» della camera
            for ev in ["estraneo", "accecamento"] where camChannel(c, ev, "alexa") != want { setCamChannel(c, ev, "alexa", want) }
        }
        list.objectWillChange.send(); section.objectWillChange.send(); model.objectWillChange.send()
        dismiss()
    }
}


// ---------------------------------------------------------------- frasi dell'annuncio

/// Frasi di base dei due eventi: le stesse che events.py usa quando notifiche_alexa.frasi manca (da tenere uguali).
let alexaPhraseDefaults = ["estraneo": "Attenzione: estraneo nella proprietà, {camera}, alle {ora}",
                           "accecamento": "Attenzione: telecamera {camera} accecata alle {ora}"]
/// Inizio usato se l'utente svuota il campo.
private let alexaPhraseStarts = ["estraneo": "Attenzione: estraneo nella proprietà", "accecamento": "Attenzione: telecamera accecata"]
private let alexaPhraseTitles = ["estraneo": L("Estraneo nella proprietà"), "accecamento": L("Telecamera accecata o oscurata")]

/// Frase di un evento (notifiche_alexa.frasi.<evento>), composta senza segnaposto a vista: l'inizio scritto
/// dall'utente + ", <telecamera>" + ", alle <ora>" a scelta. Nel config resta la stringa con {camera} e {ora}.
/// Finche' non si tocca, l'anteprima mostra la frase com'e' (anche con la telecamera in mezzo, come quella di base
/// dell'accecamento); modificandola, la telecamera va dopo l'inizio. `frasi` nasce alla prima modifica.
struct AlexaPhraseField: View {
    @ObservedObject var section: JNode      // notifiche_alexa
    let event: String
    @EnvironmentObject var model: SettingsModel

    /// come events.py: stringa vuota o assente = frase di base
    var text: String {
        let t = section.child("frasi")?.child(event)?.text ?? ""
        // vuota o uguale a quella di base italiana: la frase di base nella lingua dell'app (come alexa.event_phrase)
        return t.isEmpty || t == alexaPhraseDefaults[event] ? L(alexaPhraseDefaults[event] ?? "") : t
    }
    var withCamera: Bool { text.contains("{camera}") }
    var withTime: Bool { text.contains("{ora}") }
    var base: String {
        var t = text
        for p in [", {camera},", ", {camera}", " da {camera}", L(", alle {ora}"), L(" alle {ora}"), ", alle {ora}", " alle {ora}",
                  "{camera}", "{ora}"] {
            t = t.replacingOccurrences(of: p, with: "")
        }
        while t.contains("  ") { t = t.replacingOccurrences(of: "  ", with: " ") }
        return t.trimmingCharacters(in: .whitespaces)
    }
    func compose(_ b: String, _ cam: Bool, _ time: Bool) {
        let typed = b.trimmingCharacters(in: .whitespaces)
        let start = typed.isEmpty ? L(alexaPhraseStarts[event] ?? "Attenzione") : typed
        write(start + (cam ? ", {camera}" : "") + (time ? (cam ? L(", alle {ora}") : L(" alle {ora}")) : ""))
    }
    func write(_ t: String) {
        section.objectWillChange.send()      // ridisegna interruttori e anteprima (il campo osserva la sezione)
        let frasi: JNode
        if let f = section.child("frasi"), f.kind == .object { frasi = f } else {
            // nasce con le due frasi di base, cosi' l'altro evento continua a dire quello che diceva
            section.children.removeAll { $0.key == "frasi" }
            frasi = JNode(key: "frasi", kind: .object, children: ["estraneo", "accecamento"].map {
                JNode(key: $0, kind: .string, text: alexaPhraseDefaults[$0] ?? "")
            })
            section.children.append(frasi)
            model.objectWillChange.send()
        }
        if let n = frasi.child(event), n.kind == .string { n.text = t } else {
            frasi.children.removeAll { $0.key == event }
            frasi.children.append(JNode(key: event, kind: .string, text: t))
            model.objectWillChange.send()
        }
    }
    var sampleCamera: String {
        model.cameras?.children.first { camChannel($0, event, "alexa") }?.child("nome")?.text
            ?? model.cameras?.children.first?.child("nome")?.text ?? L("giardino")
    }
    var preview: String {
        let f = DateFormatter(); f.dateFormat = "HH:mm"
        return text.replacingOccurrences(of: "{camera}", with: sampleCamera).replacingOccurrences(of: "{ora}", with: f.string(from: Date()))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            LabeledContent(alexaPhraseTitles[event] ?? event) {
                TextField("", text: Binding(get: { base }, set: { compose($0, withCamera, withTime) }),
                          prompt: Text(L(alexaPhraseStarts[event] ?? "")))
                    .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 280)
            }
            HStack(spacing: 18) {
                Toggle("Dì quale telecamera", isOn: Binding(get: { withCamera }, set: { compose(base, $0, withTime) }))
                Toggle("Dì l'ora", isOn: Binding(get: { withTime }, set: { compose(base, withCamera, $0) }))
            }
            .toggleStyle(.checkbox).frame(maxWidth: .infinity, alignment: .trailing)
            Label("Alexa dirà: «\(preview)»", systemImage: "quote.bubble").font(.callout).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 2)
    }
}
