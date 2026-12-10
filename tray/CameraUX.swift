import SwiftUI

/// Analisi UX 20/11: barra laterale a gruppi (A2), stato delle sezioni (M3), riepiloghi di cosa succede quando una
/// telecamera vede una persona (A3, M10; dal 26/11 notifiche per evento, NotificationsUI.swift) e avviso unico per la
/// telecamera spenta (M1).

// ---------------------------------------------------------------- barra laterale

struct SidebarGroup { let title: String; let keys: [String] }

/// Ordine fisso dei gruppi; le sezioni non elencate vanno in fondo, nel gruppo «Avanzate».
let sidebarGroups: [SidebarGroup] = [
    // «avvisi» = pagina di riepilogo «Cosa ti avvisa» (NotificationsUI.swift), non una sezione del file
    SidebarGroup(title: L("Notifiche e reazioni"), keys: ["avvisi", "programmazioni", "notifiche_telegram", "notifiche_alexa", "allarme_tuya", "azioni_tuya", "simulazione_presenza"]),
    // 26/11 (l'autore): il vecchio gruppo «Riconoscimento» diviso in due; Smart Life (non usato) in fondo, in «Avanzate»
    SidebarGroup(title: L("Analisi forense"), keys: ["indagine", "veicoli", "eventi", "persone_note"]),
    SidebarGroup(title: L("Precisione (per esperti)"), keys: ["riconoscimento", "verifica_vlm", "oggetto_fisso", "filtro_sfocati"]),
    SidebarGroup(title: L("Collegamenti"), keys: ["tuya", "shelly"]),
    SidebarGroup(title: L("Sistema"), keys: ["prestazioni", "spazio", "generale", "mcp", "log"]),
    SidebarGroup(title: sidebarAdvancedGroup, keys: ["smart_life"]),
]
/// Ultimo gruppo della barra laterale: vi finiscono anche le sezioni del file non elencate (prima «Altro»).
let sidebarAdvancedGroup = L("Avanzate")

/// Un valore (anche annidato) ancora da compilare: contiene «INSERISCI».
func hasPlaceholder(_ n: JNode) -> Bool { (n.kind == .string && n.text.contains("INSERISCI")) || n.children.contains(where: hasPlaceholder) }

/// Etichetta di stato a destra nella barra laterale: "spento", "prova", "da completare" (nil = niente da segnalare).
/// «da completare» e' la stessa parola della barra dei menu, delle Programmazioni e della Live view.
func sectionBadge(_ node: JNode) -> (text: String, color: Color)? {
    if node.key == "smart_life" { return (L("non usato"), .secondary) }
    if node.key == "notifiche_alexa", node.child("account")?.children.isEmpty ?? true { return (L("da configurare"), .secondary) }
    // versione 2 (2/12): canali senza interruttore; «da configurare» finche' mancano i dati (quelli con INSERISCI: sotto)
    if node.key == "notifiche_telegram", !hasPlaceholder(node), !telegramCommandsOn(JNode(kind: .object, children: [node])) {
        return (L("da configurare"), .secondary)
    }
    if let on = node.child("attivo") ?? node.child("attiva"), !on.flag { return (L("spento"), .secondary) }
    if node.key == "allarme_tuya", node.child("modalita_prova")?.flag == true { return (L("prova"), warningColor) }
    if hasPlaceholder(node) { return (L("da completare"), warningColor) }
    return nil
}

/// Stato di una telecamera (o obiettivo) nella barra laterale, a parole: l'icona da sola non basta.
/// Con root: «non avvisa» se e' accesa, ha avvisi scelti ma nessuno puo' partire (stessa logica della prontezza);
/// «mancano le aree» se «Estraneo» e' scelto ma manca un'area «dentro».
func cameraBadge(_ cam: JNode, root: JNode? = nil) -> (text: String, color: Color)? {
    if hasPlaceholder(cam) { return ("da completare", warningColor) }
    if !(cam.child("attiva")?.flag ?? cam.child("enabled")?.flag ?? true) { return ("spenta", .secondary) }
    if let root {
        let r = alertReadiness(root: root, cam: cam)
        // «mancano le aree»: l'avviso Estraneo scelto non puo' scattare (lo stato piu' frequente dopo l'aggiunta);
        // «non avvisa» se nessun avviso scelto puo' partire per altri motivi
        let est = r.events.first { $0.event == "estraneo" && $0.level != .nonScelto }
        let areasOnly = r.events.filter { $0.level == .fermo }.allSatisfy { $0.issues.map(\.code) == ["senza_aree_dentro"] }
        if r.level == .fermo && !areasOnly { return ("non avvisa", warningColor) }
        if est?.issues.contains(where: { $0.code == "senza_aree_dentro" }) == true { return ("mancano le aree", warningColor) }
    }
    return nil
}

struct SidebarRow: View {
    @ObservedObject var node: JNode
    var body: some View {
        HStack {
            Label(sectionTitles[node.key] ?? label(node.key), systemImage: sectionIcons[node.key] ?? "square.grid.2x2")
                .lineLimit(2)   // i titoli lunghi vanno a capo invece di essere tagliati
            Spacer()
            if let b = sectionBadge(node) { StatusTag(text: b.text, color: b.color) }
        }
        .help(sectionTitles[node.key] ?? label(node.key))   // titolo intero se la barra lo taglia
    }
}

/// Stato a parole nella barra laterale; quello da sistemare (colore degli avvisi) con il triangolo: il significato non
/// dipende dal solo colore.
struct StatusTag: View {
    let text: String
    let color: Color
    /// le parole di cameraBadge restano in italiano (Settings.swift le confronta): si traducono solo qui, dove si mostrano
    static func shown(_ t: String) -> String {
        switch t {
        case "da completare": return L("da completare")
        case "spenta": return L("spenta")
        case "non avvisa": return L("non avvisa")
        case "mancano le aree": return L("mancano le aree")
        default: return t
        }
    }
    var body: some View {
        let text = StatusTag.shown(self.text)
        if color == warningColor {
            Label(text, systemImage: "exclamationmark.triangle.fill").labelStyle(.titleAndIcon)
                .font(.caption2.weight(.medium)).foregroundStyle(color)
        } else {
            Text(text).font(.caption2.weight(.medium)).foregroundStyle(color)
        }
    }
}

// ---------------------------------------------------------------- riepiloghi

/// Comportamento effettivo dell'allarme in una frase (M10): usato in testa alla sezione e nella scheda camera.
/// Versione 2 (2/12): nessun interruttore generale; la centrale si comanda dalle telecamere con «Allarme» scelto.
func alarmSummary(_ root: JNode) -> (text: String, level: Int) {   // level: 0 non configurato, 1 prova, 2 vero
    guard let a = root.child("allarme_tuya"), alertChannelConfigured("allarme", root) else {
        return (L("Centrale d'allarme non configurata: non viene mai comandata."), 0)
    }
    var how: String
    if (a.child("conferma_da_telegram")?.flag ?? false) && alertChannelConfigured("telegram", root) {
        how = L("suona solo se qualcuno preme «Suona allarme» su Telegram")
    } else {
        let d = a.child("ritardo_secondi")?.text ?? "45"
        how = (a.child("solo_se_centrale_armata")?.flag ?? true) ? L("SOS dopo %@ s se nessuno annulla, solo con la centrale armata", d)
            : L("SOS dopo %@ s se nessuno annulla", d)
    }
    if a.child("modalita_prova")?.flag ?? true {
        return (L("IN PROVA: la sirena non suona (%@, ma senza SOS).", how), 1)
    }
    return (L("Allarme VERO: %@.", how), 2)
}

func telegramSummary(_ root: JNode) -> String {
    guard let t = root.child("notifiche_telegram"), alertChannelConfigured("telegram", root) else { return L("Telegram non è configurato.") }
    let n = t.child("utenti")?.children.filter { !TelegramUsersField.userName($0).isEmpty }.count ?? 0
    return n == 1 ? L("Avvisi degli eventi a 1 persona.") : L("Avvisi degli eventi a %lld persone.", n)
}

func alexaSummary(_ root: JNode) -> String {
    guard let a = root.child("notifiche_alexa"), alertChannelConfigured("alexa", root) else { return L("Nessun account Alexa con un Echo collegato.") }
    let n = (a.child("account")?.children ?? []).reduce(0) { $0 + ($1.child("dispositivi")?.children.count ?? 0) }
    let photo = a.child("mostra_foto")?.flag ?? true
    return photo ? L("Annuncio su %lld Echo, con la foto sugli Echo Show.", n) : L("Annuncio su %lld Echo, solo a voce.", n)
}

func actionsSummary(_ root: JNode) -> String {
    let a = root.child("azioni_tuya")
    let names = (a?.child("azioni")?.children ?? []).filter { $0.child("attiva")?.flag ?? true }.compactMap { $0.child("dispositivo")?.text }
    return names.isEmpty ? L("Nessun dispositivo scelto.") : L("Comanda: %@.", names.joined(separator: ", "))
}

// ---------------------------------------------------------------- dove agisce un canale (pagine dei canali)

/// Problemi del canale stesso: li dice gia' la pagina del canale e non si ripetono per ogni telecamera
/// («nessun destinatario vede questa telecamera» invece riguarda la singola telecamera: si mostra).
private let channelOwnIssues: Set<String> = ["telegram_spento", "alexa_spenta", "allarme_spento",
                                             "allarme_senza_conferma", "allarme_in_prova", "automazioni_spente"]

/// Su quali telecamere ed eventi agisce un canale (telegram / alexa / allarme / automazioni), con la stessa logica
/// della prontezza degli avvisi (AlertReadiness.swift = notifiche.py: contano solo gli eventi attivi sulla telecamera).
/// used: telecamere accese con la casella, ognuna con gli eventi («Estraneo», «Accecamento (non scatta: …)»);
/// idle: telecamere spente o da completare che hanno la casella.
func channelUsageData(_ root: JNode, _ channel: String) -> (used: [(cam: JNode, text: String)], idle: [String]) {
    var used: [(JNode, String)] = [], idle: [String] = []
    for cam in cameraList(root) {
        let r = alertReadiness(root: root, cam: cam)
        if r.isDetail { continue }
        let evs = r.events.filter { $0.chosen.contains(channel) }
        if evs.isEmpty { continue }
        let codes = Set(evs.flatMap { $0.issues.map(\.code) })
        if codes.contains("telecamera_spenta") || codes.contains("da_completare") { idle.append(r.name); continue }
        let parts = evs.map { e -> String in
            let short = readinessEventShort[e.event] ?? e.event
            if e.channels.contains(channel) { return short }
            // motivo dell'evento (non del canale, che la pagina dice gia')
            let why = e.issues.first { !channelOwnIssues.contains($0.code) }
            return why.map { L("%@: non scatta, %@", short, $0.text) } ?? short
        }
        used.append((cam, parts.joined(separator: ", ")))
    }
    return (used, idle)
}

/// La stessa informazione in una frase (per chi non mostra i pulsanti delle telecamere).
func channelUsage(_ root: JNode, _ channel: String) -> String {
    let d = channelUsageData(root, channel)
    let title = readinessChannelTitle[channel] ?? channel
    var out: [String] = []
    if d.used.isEmpty {
        out.append(L("Nessuna telecamera accesa ha la casella «%@» in un evento attivo: non partirà niente. Si sceglie nella scheda di ogni telecamera, sezione «Notifiche».", title))
    } else {
        out.append(L("Telecamere con la casella «%@»: %@.", title, d.used.map { "\(cameraName($0.cam)) (\($0.text))" }.joined(separator: "; ")))
    }
    if !d.idle.isEmpty { out.append(L("Scelta anche su telecamere spente o da completare: %@.", d.idle.joined(separator: ", "))) }
    return out.joined(separator: " ")
}

/// Elenco «Telecamere con la casella …» in testa alle pagine Telegram, Allarme e Automazioni: il nome della
/// telecamera apre la sua scheda.
struct ChannelUsageView: View {
    let channel: String
    @EnvironmentObject var model: SettingsModel
    var body: some View {
        let d = channelUsageData(model.root, channel)
        let title = readinessChannelTitle[channel] ?? channel
        VStack(alignment: .leading, spacing: 3) {
            if d.used.isEmpty {
                Label("Nessuna telecamera accesa ha la casella «\(title)» in un evento attivo: non partirà niente. Si sceglie nella scheda di ogni telecamera, sezione «Notifiche».",
                      systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
            } else {
                Text("Telecamere con la casella «\(title)»:").foregroundStyle(.secondary)
                ForEach(d.used, id: \.cam.id) { u in
                    HStack(alignment: .firstTextBaseline, spacing: 4) {
                        Button(cameraName(u.cam)) { model.selection = "cam:" + u.cam.id.uuidString }
                            .buttonStyle(.link)
                            .help("Apri la scheda della telecamera")
                        Text("· " + u.text).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            if !d.idle.isEmpty {
                Text(L("Scelta anche su telecamere spente o da completare: %@.", d.idle.joined(separator: ", ")))
                    .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .font(.callout)
    }
}

/// Riga colorata in testa alla sezione Allarme (M10).
struct AlarmBanner: View {
    @EnvironmentObject var model: SettingsModel
    var body: some View {
        let s = alarmSummary(model.root)
        Label(s.text, systemImage: s.level == 2 ? "bell.and.waves.left.and.right.fill" : s.level == 1 ? "testtube.2" : "bell.slash")
            .font(.callout.weight(.semibold))
            .foregroundStyle(s.level == 2 ? Color.red : s.level == 1 ? warningColor : Color.secondary)
            .padding(.vertical, 2)
    }
}

// ---------------------------------------------------------------- scheda della telecamera

/// Avviso unico in testa alla scheda quando la telecamera è spenta (M1), con il pulsante per accenderla (nel file: vale
/// quando salvi).
struct CameraOffBanner: View {
    @ObservedObject var active: JNode
    /// obiettivo di dettaglio: il principale che fa l'analisi (dettaglio.py: gli spezzoni di dettaglio seguono il
    /// principale a prescindere da «attiva»; «attiva» del dettaglio decide solo la sua registrazione continua)
    var principal: JNode? = nil
    @EnvironmentObject var model: SettingsModel
    var body: some View {
        if !active.flag {
            Section {
                HStack(alignment: .firstTextBaseline) {
                    Label(principal.map { L("Obiettivo spento: niente registrazione continua da questo obiettivo. Gli spezzoni di dettaglio a ogni evento dell'obiettivo %@ si registrano lo stesso.", lensShortName($0)) }
                          ?? L("Telecamera spenta: non registra, non analizza e non avvisa. Puoi preparare le impostazioni qui sotto: valgono quando la accendi. Resta visibile nella Live view."),
                          systemImage: "video.slash")
                        .font(.callout).foregroundStyle(.secondary)
                    Spacer()
                    Button("Accendi") {
                        if confirmDependencyChange(root: model.root, node: active, value: true, window: NSApp.keyWindow) {
                            active.flag = true
                        }
                        model.objectWillChange.send()
                    }
                }
            }
        }
    }
}

/// Riepilogo in testa alla scheda (26/11, revisione UX): questa telecamera ti avvisera' davvero? Solo lo stato, in una
/// riga (prontezza = notifiche.py): cosa manca e i pulsanti per sistemarlo stanno subito sotto, nella riga di ogni
/// evento delle Notifiche (niente doppioni). Telecamera spenta: non si mostra, lo dice gia' l'avviso.
struct CameraAlertSummary: View {
    @ObservedObject var cam: JNode
    @EnvironmentObject var model: SettingsModel
    /// Il programma e' in funzione? (nil = non ancora letto). La prontezza guarda solo il file: con il programma
    /// spento nessun avviso parte, e la scheda lo dice. Letto fuori dal body, ogni 5 s.
    @State private var running: Bool?
    var body: some View {
        let r = alertReadiness(root: model.root, cam: cam)
        if !r.isDetail { content(r) }   // obiettivo di dettaglio: avvisa con il principale (la scheda non lo mostra)
    }
    @ViewBuilder func content(_ r: CameraReadiness) -> some View {
        let chosen = r.events.filter { $0.level != .nonScelto }
        let works = chosen.filter { !$0.channels.isEmpty }.map {
            L("%@ su %@", readinessEventShort[$0.event] ?? $0.event, joinedWithAnd($0.channels.map { readinessChannelTitle[$0] ?? $0 }))
        }
        let codes = Set(chosen.flatMap { $0.issues.map(\.code) }).subtracting(["telecamera_spenta"])
        let n = codes.count == 1 ? L("1 cosa da sistemare, indicata") : L("%lld cose da sistemare, indicate", codes.count)
        let (text, icon, color): (String, String, Color) =
            chosen.isEmpty ? (L("Nessun avviso scelto: questa telecamera non ti avvisa. Gli eventi si attivano qui sotto, in «Notifiche», con dove inviarli."), "bell.slash", .secondary)
            : r.level == .pronto ? (L("Pronta: ti avvisa per %@.", works.joined(separator: "; ")), "checkmark.circle.fill", .green)
            : works.isEmpty ? (L("Non ti avvisa ancora: %@ qui sotto in «Notifiche».", n), "exclamationmark.triangle.fill", warningColor)
            : (L("Avvisa in parte (%@): %@ qui sotto in «Notifiche».", works.joined(separator: "; "), n), "exclamationmark.triangle.fill", warningColor)
        Section {
            Label { Text(text).foregroundStyle(color == .green ? Color.primary : color).fixedSize(horizontal: false, vertical: true) }
                icon: { Image(systemName: icon).foregroundStyle(color) }
                .font(.callout.weight(.semibold))
            if running == false && !works.isEmpty {
                Label("La sorveglianza non è in funzione in questo momento: per ora non arriva nessun avviso.", systemImage: "pause.circle.fill")
                    .font(.caption).foregroundStyle(warningColor)
            }
        } header: { Text("Avvisi da questa telecamera") }
        .task {
            while !Task.isCancelled {
                running = await Task.detached { serviceRunning() }.value
                try? await Task.sleep(nanoseconds: 5_000_000_000)
            }
        }
    }
}

// La vecchia sezione «Quando vede una persona» (un interruttore per reazione) e' diventata «Notifiche» per evento:
// NotificationsSection in NotificationsUI.swift (26/11).

// ---------------------------------------------------------------- aggiunta e prova di una telecamera (M7)

/// "Prova collegamento": un fotogramma dall'indirizzo RTSP (anche non salvato), in miniatura, o l'errore di ffmpeg.
/// Per le EZVIZ anche i campi Indirizzo IP e Codice di verifica, validi per entrambi gli obiettivi.
struct CameraTestRow: View {
    @ObservedObject var cam: JNode
    @EnvironmentObject var model: SettingsModel
    @State private var image: NSImage?
    @State private var error: String?
    @State private var testing = false

    var url: String { cam.child("url")?.text ?? "" }
    var isEzviz: Bool { url.contains("/Streaming/Channels/") }
    var incomplete: Bool { url.contains("INSERISCI") || url.count < 10 }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Button { test() } label: { Label("Prova collegamento", systemImage: "play.rectangle") }
                    .disabled(testing || incomplete)
                    .help(incomplete ? L("Completa indirizzo IP e codice (o password) per provare") : L("Prende un fotogramma dalla telecamera"))
                if testing { ProgressView().controlSize(.small); Text("Collegamento alla telecamera…").font(.caption).foregroundStyle(.secondary) }
                Spacer()
            }
            if incomplete && !testing {
                // pulsante grigio: si dice cosa manca (principio 2)
                Text("Completa l'indirizzo IP e il codice (o la password) qui sopra per provare il collegamento.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if let image {
                Image(nsImage: image).resizable().aspectRatio(contentMode: .fit).frame(maxWidth: 360)
                    .clipShape(RoundedRectangle(cornerRadius: 6))
                Label("Collegamento riuscito.", systemImage: "checkmark.circle").font(.caption).foregroundStyle(.green)
            }
            if let error {
                Label(error, systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(warningColor)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .onChange(of: url) { _, _ in image = nil; error = nil }
    }

    func test() {
        testing = true; image = nil; error = nil
        testCameraURL(url, model: recognizeModel(cam)) { img, err, _ in
            testing = false; image = img; error = err
        }
    }
}

/// Prova di collegamento: un fotogramma dall'indirizzo con ffmpeg (15 s al massimo). completion(immagine, errore
/// leggibile, risoluzione "2880x1616"). La password non compare mai nei messaggi.
func testCameraURL(_ u: String, model: CameraModel?, completion: @escaping (NSImage?, String?, String) -> Void) {
    let out = FileManager.default.temporaryDirectory.appendingPathComponent("camere_prova_\(UUID().uuidString).jpg")
    DispatchQueue.global().async {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: ffmpegPath())
        p.arguments = ["-hide_banner", "-loglevel", "info", "-rtsp_transport", "tcp", "-timeout", "8000000",
                       "-i", u, "-frames:v", "1", "-vf", "scale=640:-2", "-y", out.path]
        let err = Pipe(); p.standardError = err; p.standardOutput = FileHandle.nullDevice
        var msg = ""
        do {
            try p.run()
            let killer = DispatchWorkItem { if p.isRunning { p.terminate() } }
            DispatchQueue.global().asyncAfter(deadline: .now() + 15, execute: killer)
            msg = String(decoding: err.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
            p.waitUntilExit(); killer.cancel()
        } catch { msg = "\(error)" }
        let img = NSImage(contentsOf: out)
        try? FileManager.default.removeItem(at: out)
        // risoluzione dalla riga "Video: hevc ..., 2880x1616"
        var res = ""
        if let r = msg.range(of: #"Video: [^\n]*?(\d{3,5}x\d{3,5})"#, options: .regularExpression),
           let rr = msg[r].range(of: #"\d{3,5}x\d{3,5}"#, options: .regularExpression) { res = String(msg[r][rr]) }
        let lines = msg.split(separator: "\n").map(String.init).filter { !$0.hasPrefix("  ") && !$0.contains("Stream #") }
        let last = maskedURL(lines.last ?? "").masked.replacingOccurrences(of: u, with: maskedURL(u).masked)
        let low = msg.lowercased()
        var error: String?
        if img == nil {
            let host = CameraAddress(url: u).map { CameraAddress.blank($0.host) } ?? ""
            let others = (model.flatMap { m in cameraBrands.first { $0.id == m.brand }?.models.count } ?? 1) > 1
            let steps = model.map { $0.fromCatalog && !$0.setupSteps.isEmpty } ?? false
            if low.contains("401") || low.contains("unauthorized") {
                error = model?.isEzviz == true ? L("La telecamera ha rifiutato il codice di verifica.")
                    : { if case .userAndPassword = model?.auth { return L("La telecamera ha rifiutato utente o password: controlla di usare quelli della telecamera (non quelli dell'account dell'app).") } else { return L("La telecamera ha rifiutato la password.") } }()
            } else if low.contains("connection refused") {
                error = model?.id == "tuya.interna" ? L("La telecamera risponde ma il video è chiuso: accendi ONVIF nell'app Smart Life.")
                    : model?.isEzviz == true ? L("La telecamera risponde ma il video è chiuso: accendi RTSP nell'app EZVIZ (Impostazioni servizio locale).")
                    : steps ? L("La telecamera risponde ma il video è chiuso su questa porta: accendi il video in rete (RTSP) nell'app o nella pagina web della telecamera.")
                    : L("La telecamera rifiuta il collegamento su questa porta.")
            } else if low.contains("404") || low.contains("not found") || low.contains("invalid data") {
                error = others ? L("La telecamera risponde ma non a questo indirizzo: prova un altro modello della stessa marca.")
                    : L("La telecamera risponde ma non a questo indirizzo: il modello potrebbe essere diverso da quello scelto.")
            } else if low.contains("no route") {
                // «No route to host» e' anche il permesso «Rete locale» di macOS negato (successo al primo avvio)
                error = L("Il Mac non raggiunge %@. Controlla che la telecamera sia accesa e in rete e che l'indirizzo IP sia giusto; se lo è, in Impostazioni di Sistema › Privacy e sicurezza › Rete locale controlla che SentiaVMS sia permesso.", host.isEmpty ? L("questo indirizzo") : host)
            } else if low.contains("timed out") || p.terminationReason == .uncaughtSignal || last.isEmpty {
                error = L("Nessuna risposta da %@: controlla che la telecamera sia accesa e collegata alla stessa rete del Mac.", host.isEmpty ? L("questo indirizzo") : host)
            } else {
                error = L("Collegamento non riuscito: %@", last)
            }
        }
        DispatchQueue.main.async { completion(img, error, res) }
    }
}

// ---------------------------------------------------------------- stato dei collegamenti (M3)

/// Ultimo esito per tipo, valido 5 minuti: cambiando pagina non si rilancia lo script a ogni visita.
private var connectionChecks: [String: (date: Date, ok: Bool, text: String)] = [:]

/// Dopo un salvataggio (o un file cambiato da fuori) gli esiti vecchi non valgono: collegamenti.py legge il file.
func resetConnectionChecks() { connectionChecks.removeAll(); telegramCheck = nil }

/// Riga "Collegamento" per Tuya Cloud, Shelly Cloud e centrale d'allarme (collegamenti.py, sola lettura).
/// La centrale si verifica solo col pulsante: il servizio la legge gia' e una seconda connessione non serve.
struct ConnectionStatusRow: View {
    let kind: String          // tuya / shelly / centrale
    var central: JNode? = nil // allarme_tuya: scelta della centrale nella stessa sezione
    @State private var text: String?
    @State private var ok = false
    @State private var busy = false

    var body: some View {
        Section {
            HStack(alignment: .firstTextBaseline) {
                if busy {
                    ProgressView().controlSize(.small)
                    Text("Verifica…").font(.callout).foregroundStyle(.secondary)
                } else if let text {
                    Label(text, systemImage: ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                        .font(.callout).foregroundStyle(ok ? Color.green : warningColor)
                } else {
                    Text("Stato non ancora verificato.").font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                Button("Verifica") { check() }.disabled(busy)
            }
            if let central { CentralePicker(section: central) }
        } header: { kind == "centrale" ? Text("Centrale") : Text("Collegamento") }
        .onAppear {
            guard text == nil && !busy else { return }
            if let c = connectionChecks[kind], Date().timeIntervalSince(c.date) < 300 { ok = c.ok; text = c.text }
            else if kind != "centrale" { check() }
        }
    }

    func check() {
        busy = true
        DispatchQueue.global().async {
            let p = Process()
            p.executableURL = Paths.python
            p.arguments = ["-I", Paths.script("collegamenti.py").path, "--" + kind]
            let out = Pipe(), err = Pipe(); p.standardOutput = out; p.standardError = err
            var s = "", e = ""
            do {
                try p.run()
                // stderr letto in parallelo: con molto testo lo script si fermerebbe ad aspettare
                var errData = Data()
                let g = DispatchGroup(); g.enter()
                DispatchQueue.global().async { errData = err.fileHandleForReading.readDataToEndOfFile(); g.leave() }
                s = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                g.wait(); p.waitUntilExit()
                e = String(decoding: errData, as: UTF8.self)
            } catch { s = "" }
            let line = s.split(separator: "\n").last(where: { $0.hasPrefix("{") }).map(String.init) ?? ""
            let o = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any]
            DispatchQueue.main.async {
                busy = false
                ok = (o?["ok"] as? Bool) ?? false
                text = (o?["testo"] as? String) ?? friendlyScriptError(e)
                connectionChecks[kind] = (Date(), ok, text ?? "")
            }
        }
    }
}

/// Verifica del bot Telegram (26/11, voce A048): stesso aspetto di ConnectionStatusRow. `telegram.py --verifica` legge
/// il bot (getMe) e quali destinatari sono collegati, senza inviare messaggi. Solo col pulsante (come la centrale):
/// il programma in funzione sta gia' parlando col bot. Legge le impostazioni salvate.
struct TelegramVerifyRow: View {
    @EnvironmentObject var model: SettingsModel
    @State private var text: String?
    @State private var lines: [String] = []
    @State private var ok = false
    @State private var busy = false

    var body: some View {
        Section {
            HStack(alignment: .firstTextBaseline) {
                if busy {
                    ProgressView().controlSize(.small)
                    Text("Verifica…").font(.callout).foregroundStyle(.secondary)
                } else if let text {
                    Label(text, systemImage: ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                        .font(.callout).foregroundStyle(ok ? Color.green : warningColor)
                } else {
                    Text("Stato non ancora verificato.").font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                Button("Verifica") { check() }.disabled(busy || model.dirty)
            }
            ForEach(lines, id: \.self) { Text($0).font(.caption).foregroundStyle(.secondary) }
            if model.dirty {
                Text("Salva prima le modifiche: la verifica usa le impostazioni salvate.").font(.caption).foregroundStyle(.secondary)
            }
        } header: { Text("Collegamento") }
        .onAppear {
            guard text == nil, let c = telegramCheck, Date().timeIntervalSince(c.date) < 300 else { return }
            ok = c.ok; text = c.text; lines = c.lines
        }
    }

    func check() {
        busy = true
        runAppScript("telegram.py", ["--verifica"], timeout: 60) { obj in
            busy = false
            let o = obj as? [String: Any]
            ok = (o?["ok"] as? Bool) ?? false
            lines = (o?["righe"] as? [String]) ?? []
            if let o {
                let bot = (o["bot"] as? String).map { $0.hasPrefix("@") ? $0 : "@" + $0 }
                text = ok ? (bot.map { L("Bot %@ raggiungibile", $0) } ?? L("Bot raggiungibile"))
                    : (o["errore"] as? String) ?? L("Bot non raggiungibile.")
            } else {
                text = scriptErrorText("telegram.py") ?? L("Nessuna risposta.")
            }
            telegramCheck = (Date(), ok, text ?? "", lines)
        }
    }
}
private var telegramCheck: (date: Date, ok: Bool, text: String, lines: [String])?

/// Errore di uno script dell'app in parole semplici, con il dettaglio tecnico dopo «Dettagli:» (ultima riga utile
/// dello stderr, mai le righe del traceback «File "…"»). Vuoto = «Nessuna risposta.»
func friendlyScriptError(_ stderr: String) -> String {
    let last = stderr.components(separatedBy: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        .last { !$0.isEmpty && !$0.hasPrefix("File \"") && !$0.hasPrefix("Traceback") } ?? ""
    if last.isEmpty { return L("Nessuna risposta.") }
    let low = last.lowercased()
    let what: String
    if low.contains("modulenotfounderror") || low.contains("no module named") {
        what = L("Il programma non è installato del tutto: va reinstallato.")
    } else if low.contains("database is locked") {
        what = L("L'archivio è occupato da un'altra operazione: riprova fra qualche secondo.")
    } else if low.contains("timed out") || low.contains("timeout") || low.contains("tempo scaduto") {
        what = L("L'operazione ci ha messo troppo: riprova.")
    } else if low.contains("urlerror") || low.contains("connection") || low.contains("name or service not known")
                || low.contains("nodename nor servname") || low.contains("network is unreachable") {
        what = L("Nessuna connessione: controlla Internet o la rete di casa, poi riprova.")
    } else {
        what = L("Controllo non riuscito.")
    }
    return what + "\n" + L("Dettagli: %@", last)
}

// ---------------------------------------------------------------- campi a scelta (M6)

/// Elenco di telecamere (comandi del bot, telecamere dell'analisi giornaliera): caselle con le telecamere del config
/// invece dei nomi scritti a mano. Una casella per telecamera fisica: gli obiettivi della stessa camera si scelgono
/// insieme (come nella barra laterale), nel file restano i nomi degli obiettivi.
struct CameraChecklist: View {
    @ObservedObject var node: JNode
    var context = "notifiche_telegram"
    /// solo le telecamere indicate come esterne (piu' quelle gia' scelte)
    var onlyOutdoor = false
    @EnvironmentObject var model: SettingsModel
    var chosen: [String] { node.children.map(\.text) }
    /// (titolo della casella, nomi nel file)
    var entries: [(title: String, names: [String])] {
        let cams = model.cameras?.children ?? []
        let list = onlyOutdoor
            ? cams.filter { $0.child("posizione")?.text == "esterna" || chosen.contains($0.child("nome")?.text ?? "") } : cams
        var out: [(title: String, names: [String])] = []
        for c in list {
            guard let n = c.child("nome")?.text else { continue }
            let lenses = cameraLens(c) != nil && !lensSiblings(c, in: cams).isEmpty
            let title = lenses ? cameraBaseName(n) : n
            if let i = out.firstIndex(where: { $0.title == title }) { out[i].names.append(n) } else { out.append((title, [n])) }
        }
        return out
    }
    var hasOutdoor: Bool { (model.cameras?.children ?? []).contains { $0.child("posizione")?.text == "esterna" } }
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                Text(fieldTitle(context, node.key))
                InfoButton(text: helpText(context, node.key), title: fieldTitle(context, node.key))
            }
            let shown = entries
            ForEach(shown, id: \.title) { e in
                Toggle(e.names.count > 1 ? L("%@ (%lld obiettivi)", e.title, e.names.count) : e.title,
                       isOn: Binding(get: { e.names.allSatisfy { chosen.contains($0) } }, set: { on in
                    if on { for n in e.names where !chosen.contains(n) { node.children.append(JNode(kind: .string, text: n)) } }
                    else { node.children.removeAll { e.names.contains($0.text) } }
                    node.objectWillChange.send()
                }))
                .toggleStyle(.checkbox)
            }
            if onlyOutdoor {
                Text(hasOutdoor ? L("Compaiono solo le telecamere indicate come «Esterna» nella loro scheda (Posizione).")
                     : L("Nessuna telecamera è indicata come esterna: scegli «Esterna» nella scheda della telecamera (Posizione)."))
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            let known = Set(shown.flatMap(\.names))
            let unknown = chosen.filter { !known.contains($0) }
            if !unknown.isEmpty {
                Label(L("Nomi non più presenti: %@", unknown.joined(separator: ", ")), systemImage: "exclamationmark.triangle.fill")
                    .font(.caption).foregroundStyle(warningColor)
            }
        }
    }
}
