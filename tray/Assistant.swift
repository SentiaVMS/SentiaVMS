import AppKit
import AVKit
import Charts
import SwiftUI

/// Pagina «Assistente» (3/12, richiesta dell'autore): una chat con un agente (assistente.py, Qwen4 35B-A3B in locale) che
/// usa il server MCP dell'app per rispondere con analisi, ricerche, grafici, immagini e video.
/// L'agente e' un processo a parte (avviato alla prima apertura della pagina, chiuso con l'app); il modello si carica
/// solo per rispondere e si scarica da solo dopo l'inattivita' (GPU libera per la sorveglianza).

// ---------------------------------------------------------------- dati

struct ChatTool: Identifiable {
    let id = UUID()
    var name: String
    var args: String
    var state: String
    var seconds: Double?
    var summary: String
}

struct ChatEntry: Identifiable {
    let id = UUID()
    var role: String              // utente | assistente | errore | riassunto | ripresa
    var text: String
    var thinking: String = ""
    var tools: [ChatTool] = []
    var time: String = ""
}

struct ChatSummary: Identifiable {
    let id: String
    let title: String
    let updated: String
}

final class AssistantController: ObservableObject {
    @Published var conversations: [ChatSummary] = []
    @Published var current: String?
    /// conversazione conclusa (chat terminata): si rilegge, ma l'assistente non la ricorda piu'
    @Published var currentClosed = false
    /// conversazione vecchia scelta dalla barra a sinistra: «Avvia chat» la riprende invece di partire da zero
    @Published var pickedFromSidebar = false
    @Published var entries: [ChatEntry] = []
    @Published var live: ChatEntry?
    @Published var busy = false
    @Published var status = "" { didSet { if status != oldValue { statusSince = Date() } } }
    /// da quando la riga di stato dice la stessa cosa (per i secondi che scorrono mentre l'assistente lavora)
    @Published var statusSince = Date()
    /// modello dell'assistente: spento (finche' non si preme «Avvia chat»), caricamento, acceso
    @Published var modelState = "spento"
    @Published var idleMinutes = 10
    @Published var modelInstalled = true
    @Published var draft = ""
    /// Avviso del profilo del modello in uso (modello leggero: risposte meno affidabili); vuoto = niente.
    @Published var notice = ""

    private var proc: Process?
    private var input: FileHandle?
    private var buffer = Data()

    var folder: URL { Paths.data("assistente") }
    func mediaURL(_ conv: String, _ ref: Int) -> URL { folder.appendingPathComponent("media/\(conv)/\(ref).jpg") }

    // ------------------------------------------------ processo

    func ensureProcess() {
        if let p = proc, p.isRunning { return }
        let p = Process()
        p.executableURL = Paths.python
        p.arguments = ["-I", Paths.script("assistente.py").path]
        let out = Pipe(), inp = Pipe()
        p.standardOutput = out
        p.standardInput = inp
        p.standardError = FileHandle(forWritingAtPath: "/dev/null")
        out.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            if d.isEmpty { h.readabilityHandler = nil; return }
            DispatchQueue.main.async { self?.consume(d) }
        }
        p.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                guard let self else { return }
                if self.busy { self.finishWithError(L("L'assistente si è chiuso durante la risposta.")) }
                self.modelState = "spento"
            }
        }
        do {
            try p.run()
            _ = fcntl(inp.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
            proc = p
            input = inp.fileHandleForWriting
        } catch {
            status = L("Assistente non avviato: %@", error.localizedDescription)
        }
    }

    func stopProcess() {
        send(["azione": "chiudi"])
        try? input?.close()
        let p = proc
        DispatchQueue.global().asyncAfter(deadline: .now() + 15) { if p?.isRunning == true { p?.terminate() } }
        proc = nil
        input = nil
    }

    private func send(_ obj: [String: Any]) {
        guard let input, let d = try? JSONSerialization.data(withJSONObject: obj) else { return }
        try? input.write(contentsOf: d + Data("\n".utf8))
    }

    private func consume(_ d: Data) {
        buffer.append(d)
        while let nl = buffer.firstIndex(of: 0x0A) {
            let line = buffer[buffer.startIndex..<nl]
            buffer.removeSubrange(buffer.startIndex...nl)
            if let o = try? JSONSerialization.jsonObject(with: line) as? [String: Any] { handle(o) }
        }
    }

    private func handle(_ e: [String: Any]) {
        switch e["evento"] as? String {
        case "pronto":
            modelInstalled = e["modello_installato"] as? Bool ?? true
            if let m = (e["minuti_inattivita"] as? NSNumber)?.intValue { idleMinutes = m }
        case "modello":
            modelState = e["stato"] as? String ?? "spento"
            status = modelState == "caricamento" ? L("Carico il modello in memoria (può volerci un minuto)…") : (e["testo"] as? String ?? "")
            if modelState == "spento" && busy { busy = false; live = nil; reloadCurrent() }
        case "inattivita":
            if let m = (e["minuti"] as? NSNumber)?.intValue { idleMinutes = m }
        case "stato":
            status = e["testo"] as? String ?? ""
        case "profilo":
            notice = e["avviso"] as? String ?? ""
        case "apri":
            let ok = (NSApp.delegate as? App)?.main.openFromChat(e["pagina"] as? String ?? "", camera: e["telecamera"] as? String ?? "") ?? false
            send(["azione": "aperta", "ok": ok])
        case "pensiero":
            if busy { status = L("Sta ragionando…") }
            live?.thinking += e["delta"] as? String ?? ""
        case "testo":
            // la riga di stato resta finché lavora: anche quando prepara in silenzio il prossimo passo si vede che è vivo
            if busy { status = L("Scrive la risposta…") }
            live?.text += e["delta"] as? String ?? ""
        case "testo_in_pensiero":
            // il modello stava ancora ragionando: il testo arrivato finora va nel ragionamento
            live?.thinking += e["testo"] as? String ?? ""
            live?.text = ""
        case "strumento":
            let name = e["nome"] as? String ?? ""
            let args = (e["argomenti"]).flatMap { try? JSONSerialization.data(withJSONObject: $0, options: [.sortedKeys]) }
                .map { String(decoding: $0, as: UTF8.self) } ?? ""
            let state = e["stato"] as? String ?? ""
            if state == "in corso" {
                if !(live?.text.isEmpty ?? true) { live?.text += "\n\n" }
                if !(live?.thinking.isEmpty ?? true) { live?.thinking += "\n\n" }
                live?.tools.append(ChatTool(name: name, args: args, state: state, summary: ""))
                status = L("Uso «%@»…", name)
            } else if let i = live?.tools.lastIndex(where: { $0.name == name && $0.state == "in corso" }) {
                live?.tools[i].state = state
                live?.tools[i].seconds = e["secondi"] as? Double
                live?.tools[i].summary = e["sintesi"] as? String ?? ""
            }
        case "riassunto":
            entries.append(ChatEntry(role: "riassunto", text: e["testo"] as? String ?? ""))
        case "ripresa":
            if let id = e["conversazione"] as? String, id == current {
                currentClosed = false
                // la domanda appena inviata resta in fondo: la riga della ripresa va prima
                let q = entries.last?.role == "utente" ? entries.removeLast() : nil
                entries.append(ChatEntry(role: "ripresa", text: ""))
                if let q { entries.append(q) }
            }
        case "conversazione_chiusa":
            if let id = e["conversazione"] as? String, id == current { currentClosed = true }
        case "fine":
            busy = false
            status = ""
            live = nil
            reloadCurrent()
            loadList()
        case "errore":
            finishWithError(e["testo"] as? String ?? L("errore"))
        default: break
        }
    }

    private func finishWithError(_ text: String) {
        busy = false
        status = ""
        if let l = live, !(l.text.isEmpty && l.tools.isEmpty) { entries.append(l) }
        live = nil
        entries.append(ChatEntry(role: "errore", text: text))
    }

    // ------------------------------------------------ conversazioni

    func pageEntered() {
        ensureProcess()
        loadList()
        // si parte sempre da una conversazione nuova; le vecchie si riaprono dalla barra a sinistra
        // (solo per le prove e le schermate del manuale: --assistente-apri ID riapre quella conversazione)
        if current == nil, let i = CommandLine.arguments.firstIndex(of: "--assistente-apri"), i + 1 < CommandLine.arguments.count {
            current = CommandLine.arguments[i + 1]
        }
        reloadCurrent()
    }

    func loadList() {
        let dir = folder.appendingPathComponent("conversazioni")
        let files = (try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil)) ?? []
        conversations = files.filter { $0.pathExtension == "json" && !$0.lastPathComponent.hasPrefix("prova-") }.compactMap { f in
            guard let d = try? Data(contentsOf: f), let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return nil }
            return ChatSummary(id: o["id"] as? String ?? f.deletingPathExtension().lastPathComponent,
                               title: (o["titolo"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? L("Nuova conversazione"),
                               updated: o["aggiornata"] as? String ?? o["creata"] as? String ?? "")
        }.sorted { $0.updated > $1.updated }
    }

    func reloadCurrent() {
        guard let c = current else { entries = []; currentClosed = false; return }
        let f = folder.appendingPathComponent("conversazioni/\(c).json")
        guard let d = try? Data(contentsOf: f), let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
              let voci = o["voci"] as? [[String: Any]] else { entries = []; currentClosed = false; return }
        currentClosed = o["chiusa"] as? Bool ?? false
        entries = voci.map { v in
            let tools = (v["strumenti"] as? [[String: Any]] ?? []).map { t in
                ChatTool(name: t["nome"] as? String ?? "",
                         args: (t["argomenti"]).flatMap { try? JSONSerialization.data(withJSONObject: $0, options: [.sortedKeys]) }
                            .map { String(decoding: $0, as: UTF8.self) } ?? "",
                         state: t["stato"] as? String ?? "", seconds: t["secondi"] as? Double, summary: t["sintesi"] as? String ?? "")
            }
            return ChatEntry(role: v["ruolo"] as? String ?? "assistente", text: v["testo"] as? String ?? "",
                             thinking: v["pensiero"] as? String ?? "", tools: tools, time: v["ora"] as? String ?? "")
        }
    }

    /// Nuova conversazione: quella in corso si chiude e l'assistente la dimentica (ogni chat parte da zero).
    func newConversation() {
        guard !busy else { return }
        send(["azione": "nuova"])
        pickedFromSidebar = false
        current = nil
        currentClosed = false
        entries = []
    }

    func open(_ id: String) {
        guard !busy else { return }
        if id != current { pickedFromSidebar = true }
        current = id
        reloadCurrent()
    }

    func delete(_ id: String) {
        guard !busy else { return }
        let fm = FileManager.default
        for u in [folder.appendingPathComponent("conversazioni/\(id).json"), folder.appendingPathComponent("media/\(id)")]
            where fm.fileExists(atPath: u.path) {
            try? fm.trashItem(at: u, resultingItemURL: nil)
        }
        if current == id { current = nil; entries = [] }
        loadList()
    }

    func ask() {
        let q = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty, !busy, modelState == "acceso" else { return }
        ensureProcess()
        if current == nil {
            let f = DateFormatter(); f.dateFormat = "yyyyMMdd-HHmmss"
            current = "c\(f.string(from: Date()))-\(Int.random(in: 1000...9999))"
        }
        pickedFromSidebar = false
        let tf = DateFormatter(); tf.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        entries.append(ChatEntry(role: "utente", text: q, time: tf.string(from: Date())))
        live = ChatEntry(role: "assistente", text: "")
        busy = true
        status = L("Invio la domanda…")
        draft = ""
        send(["azione": "chiedi", "conversazione": current!, "testo": q,
              "pagina": (NSApp.delegate as? App)?.main.chatContext() ?? ""])
    }

    func stop() { send(["azione": "ferma"]); status = L("Mi fermo…") }

    /// «Avvia chat»: solo ora il modello va in memoria.
    func startChat() {
        ensureProcess()
        // conversazione vecchia scelta dalla barra: si riprende quella; altrimenti (anche quella appena terminata)
        // si parte da zero
        if !busy && !pickedFromSidebar { current = nil; currentClosed = false; entries = [] }
        modelState = "caricamento"
        send(["azione": "avvia"])
    }

    /// «Termina chat»: modello scaricato subito (anche durante una risposta, che si interrompe).
    func endChat() { send(["azione": "termina"]) }

    func setIdle(_ m: Int) { idleMinutes = m; send(["azione": "inattivita", "minuti": m]) }
}

// ---------------------------------------------------------------- vista

struct AssistantView: View {
    @ObservedObject var model: AssistantController
    /// Colonna a destra di un'altra pagina (aperta dalla chat): solo la conversazione, con «apri intera» e «chiudi».
    var column = false
    @FocusState private var inputFocused: Bool

    var body: some View {
        if column { columnBody } else { pageBody }
    }

    private var columnBody: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Label("Assistente", systemImage: "bubble.left.and.text.bubble.right").font(.headline)
                Spacer()
                Button { (NSApp.delegate as? App)?.main.pick(.assistant) } label: { Label("Pagina intera", systemImage: "arrow.up.left.and.arrow.down.right").labelStyle(.titleAndIcon) }
                    .controlSize(.small).help("Torna alla chat a pagina intera, nella sua pagina «Assistente»")
                Button {
                    (NSApp.delegate as? App)?.main.chatColumn = false
                    model.endChat()
                } label: { Image(systemName: "xmark.circle.fill") }
                    .buttonStyle(.borderless).help("Chiudi la colonna e termina la chat: il modello esce dalla memoria")
            }
            .padding(.horizontal, 12).padding(.vertical, 9)
            Divider()
            chat
        }
        .background(Color(nsColor: .windowBackgroundColor))
    }

    private var pageBody: some View {
        HSplitView {
            sidebar.frame(minWidth: 200, idealWidth: 240, maxWidth: 320)
            chat.frame(minWidth: 520)
        }
        .navigationTitle("Assistente")
        .toolbar {
            ToolbarItem {
                Menu {
                    ForEach([5, 10, 15, 20, 30, 60], id: \.self) { m in
                        Button { model.setIdle(m) } label: {
                            if m == model.idleMinutes { Label(L("%lld minuti", m), systemImage: "checkmark") } else { Text(L("%lld minuti", m)) }
                        }
                    }
                } label: { Label("Termina dopo \(model.idleMinutes) min", systemImage: "timer") }
                .labelStyle(.titleAndIcon)
                .help("Dopo quanto tempo senza domande la chat si termina da sola e il modello esce dalla memoria")
            }
            ToolbarItem {
                Button { model.endChat() } label: { Label("Termina chat", systemImage: "stop.circle").labelStyle(.titleAndIcon) }
                    .disabled(model.modelState == "spento")
                    .help("Scarica subito il modello: memoria e GPU tornano libere")
            }
        }
    }

    private var sidebar: some View {
        VStack(spacing: 0) {
            Button { model.newConversation(); inputFocused = true } label: {
                Label("Nuova conversazione", systemImage: "square.and.pencil").frame(maxWidth: .infinity, alignment: .leading)
            }
            .buttonStyle(.borderless).padding(10).disabled(model.busy)
            List(selection: Binding(get: { model.current }, set: { if let id = $0 { model.open(id) } })) {
                ForEach(model.conversations) { c in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(c.title).lineLimit(2)
                        Text(shortDate(c.updated)).font(.caption).foregroundStyle(.secondary)
                    }
                    .tag(c.id)
                    .contextMenu { Button("Sposta nel Cestino", role: .destructive) { model.delete(c.id) } }
                }
            }
            .listStyle(.sidebar)
        }
    }

    private var chat: some View {
        VStack(spacing: 0) {
            banners
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 18) {
                        if model.entries.isEmpty && model.live == nil { welcome }
                        ForEach(model.entries) { e in EntryView(entry: e, conv: model.current ?? "", model: model) }
                        if let l = model.live { EntryView(entry: l, conv: model.current ?? "", model: model, streaming: true) }
                        Color.clear.frame(height: 1).id("fondo")
                    }
                    .padding(column ? 12 : 20)
                    .frame(maxWidth: 980)
                    .frame(maxWidth: .infinity)
                }
                .onChange(of: model.entries.count) { _, _ in withAnimation { proxy.scrollTo("fondo", anchor: .bottom) } }
                .onChange(of: model.live?.text.count ?? 0) { _, _ in proxy.scrollTo("fondo", anchor: .bottom) }
                .onChange(of: model.live?.tools.count ?? 0) { _, _ in proxy.scrollTo("fondo", anchor: .bottom) }
                .onChange(of: model.live?.thinking.count ?? 0) { _, _ in proxy.scrollTo("fondo", anchor: .bottom) }
            }
            Divider()
            if !model.status.isEmpty {
                HStack(spacing: 8) {
                    if model.busy { ProgressView().controlSize(.small) }
                    Text(model.status).font(.caption).foregroundStyle(.secondary)
                    if model.busy {
                        TimelineView(.periodic(from: model.statusSince, by: 1)) { ctx in
                            let s = max(0, Int(ctx.date.timeIntervalSince(model.statusSince)))
                            if s >= 3 {
                                Text(s < 60 ? "\(s) s" : "\(s / 60) min \(s % 60) s")
                                    .font(.caption.monospacedDigit()).foregroundStyle(.tertiary)
                            }
                            if s >= 60 {
                                Text("Con molti dati può volerci qualche minuto.").font(.caption).foregroundStyle(.tertiary)
                            }
                        }
                    }
                    Spacer()
                }
                .padding(.horizontal, 16).padding(.top, 8)
            }
            if model.modelState != "acceso" {
                VStack(spacing: 6) {
                    Button { model.startChat() } label: {
                        Label(model.modelState == "caricamento" ? L("Avvio della chat…") : L("Avvia chat"), systemImage: "play.circle.fill")
                            .font(.title3).padding(.horizontal, 18).padding(.vertical, 6)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(model.modelState == "caricamento" || !model.modelInstalled)
                    Text(model.currentClosed && model.pickedFromSidebar
                         ? L("Con «Avvia chat» riprendi questa conversazione da dove eri rimasto. L'assistente si spegne da solo dopo %lld minuti senza domande, o con «Termina chat».", model.idleMinutes)
                         : L("L'assistente si prepara solo quando premi «Avvia chat» e si spegne da solo dopo %lld minuti senza domande, o con «Termina chat». Ogni nuova chat parte da zero.", model.idleMinutes))
                        .font(.caption).foregroundStyle(.secondary).multilineTextAlignment(.center)
                }
                .frame(maxWidth: .infinity)
                .padding(14)
            } else {
            if model.currentClosed {
                Label("Conversazione di prima: scrivendo la riprendi da dove eri rimasto.", systemImage: "arrow.uturn.forward")
                    .font(.caption).foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 16).padding(.top, 8)
            }
            HStack(alignment: .bottom, spacing: 10) {
                TextField("Chiedi qualcosa su telecamere, eventi, persone, veicoli…", text: $model.draft, axis: .vertical)
                    .textFieldStyle(.plain)
                    .lineLimit(1...8)
                    .focused($inputFocused)
                    .onSubmit { model.ask() }
                    .padding(10)
                    .background(RoundedRectangle(cornerRadius: 10).fill(Color(nsColor: .textBackgroundColor)))
                    .overlay(RoundedRectangle(cornerRadius: 10).stroke(Color(nsColor: .separatorColor)))
                if model.busy {
                    Button { model.stop() } label: { Image(systemName: "stop.circle.fill").font(.title) }
                        .buttonStyle(.borderless).help("Ferma la risposta")
                } else {
                    Button { model.ask() } label: { Image(systemName: "arrow.up.circle.fill").font(.title) }
                        .buttonStyle(.borderless).keyboardShortcut(.return, modifiers: .command)
                        .disabled(model.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        .help("Invia (Invio; ⌥Invio per andare a capo)")
                }
            }
            .padding(14)
            }
        }
        .onAppear { inputFocused = true }
    }

    @ViewBuilder private var banners: some View {
        if !model.modelInstalled {
            Label("Il modello dell'assistente non è ancora installato: si installa con l'aggiornamento dell'app.",
                  systemImage: "exclamationmark.triangle").foregroundStyle(warningColor).padding(10)
        }
        if !model.notice.isEmpty, model.modelState == "acceso" {
            Label(model.notice, systemImage: "info.circle").font(.caption).foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 14).padding(.vertical, 8)
                .background(warningColor.opacity(0.12))
        }
    }

    private var welcome: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Assistente di SentiaVMS").font(.title2.bold())
            Text("Fai domande sui dati della sorveglianza: l'assistente consulta i dati dell'app, guarda foto e fotogrammi e risponde con analisi, tabelle, grafici, immagini e video. Gira tutto su questo Mac.")
                .foregroundStyle(.secondary)
            Text("Per esempio:").font(.headline).padding(.top, 6)
            ForEach([L("Quanti eventi con persone ci sono stati negli ultimi 7 giorni, per telecamera? Fammi un grafico."),
                     L("Mostrami cosa è successo ieri sera dopo le 20 sulle telecamere esterne."),
                     L("Quali veicoli tornano più spesso e a che ore?"),
                     L("Come sono le abitudini dei vicini nell'ultima settimana?")], id: \.self) { q in
                Button { model.draft = q; inputFocused = true } label: {
                    Text(q).frame(maxWidth: .infinity, alignment: .leading)
                }
                .buttonStyle(.bordered)
            }
        }
        .padding(.top, 30)
    }
}

/// Un messaggio della chat.
struct EntryView: View {
    let entry: ChatEntry
    let conv: String
    @ObservedObject var model: AssistantController
    var streaming = false

    @ViewBuilder private var toolList: some View {
        VStack(alignment: .leading, spacing: 6) {
                                ForEach(entry.tools) { t in
                                    HStack(alignment: .top) {
                                        Image(systemName: t.state == "ok" ? "checkmark.circle" : t.state == "errore" ? "xmark.circle" : "clock")
                                            .foregroundStyle(t.state == "errore" ? warningColor : .secondary)
                                        VStack(alignment: .leading, spacing: 1) {
                                            Text(t.name).font(.callout.monospaced())
                                            if !t.args.isEmpty && t.args != "{}" {
                                                Text(t.args).font(.caption.monospaced()).foregroundStyle(.secondary).lineLimit(3)
                                            }
                                        }
                                        Spacer()
                                        if let s = t.seconds { Text(String(format: "%.1f s", s)).font(.caption).foregroundStyle(.secondary) }
                                    }
                                }
                            }
    }

    var body: some View {
        switch entry.role {
        case "utente":
            HStack {
                Spacer(minLength: 80)
                Text(entry.text).textSelection(.enabled)
                    .padding(12)
                    .background(RoundedRectangle(cornerRadius: 12).fill(Color.accentColor.opacity(0.18)))
            }
        case "errore":
            Label(entry.text, systemImage: "exclamationmark.triangle").foregroundStyle(warningColor)
        case "ripresa":
            HStack(spacing: 8) {
                VStack { Divider() }
                Text(L("Conversazione ripresa") + (entry.time.isEmpty ? "" : " · " + shortDate(entry.time)))
                    .font(.caption).foregroundStyle(.secondary).fixedSize()
                VStack { Divider() }
            }
        case "riassunto":
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 8) {
                    VStack { Divider() }
                    Text("La parte precedente è stata riassunta per poter continuare")
                        .font(.caption).foregroundStyle(.secondary).fixedSize()
                    VStack { Divider() }
                }
                DisclosureGroup("Cosa ricorda l'assistente") {
                    Text(entry.text).font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .font(.caption)
            }
        default:
            VStack(alignment: .leading, spacing: 10) {
                if streaming && !entry.thinking.isEmpty {
                    // mentre lavora: il ragionamento si vede scorrere (solo da leggere, non entra nella conversazione)
                    LiveThinking(text: entry.thinking)
                } else if !entry.thinking.isEmpty {
                    DisclosureGroup("Ragionamento") {
                        Text(entry.thinking).font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .font(.caption)
                }
                if !entry.tools.isEmpty {
                    DisclosureGroup("Strumenti usati (\(entry.tools.count))") {
                        // 5/12 (l'autore): con tante righe la voce aperta diventava lunghissima: oltre 6 strumenti
                        // l'elenco ha un'altezza fissa e una barra di scorrimento verticale
                        if entry.tools.count > 6 {
                            ScrollView(.vertical) {
                                toolList
                                    .padding(.trailing, 12)
                            }
                            .frame(height: 230)
                            .padding(.top, 4)
                        } else {
                            toolList
                                .padding(.top, 4)
                        }
                    }
                    .font(.caption)
                }
                ForEach(Array(segments(entry.text).enumerated()), id: \.offset) { _, s in
                    SegmentView(segment: s, conv: conv, model: model)
                }
                if streaming && entry.text.isEmpty && entry.tools.isEmpty {
                    ProgressView().controlSize(.small)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// Ragionamento in diretta: le ultime righe, in grigio, che scorrono mentre l'assistente lavora.
struct LiveThinking: View {
    let text: String
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Sta ragionando…", systemImage: "brain").font(.caption.bold()).foregroundStyle(.secondary)
            // 5/12 (l'autore): il testo nuovo entra dal basso e le righe vecchie salgono e sfumano in alto (prima il testo
            // ricominciava da un punto diverso a ogni aggiornamento e sembrava scorrere di lato)
            Text(tail).font(.callout).italic().foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, minHeight: 0, maxHeight: 120, alignment: .bottomLeading)
                .clipped()
                .mask(LinearGradient(stops: [.init(color: .clear, location: 0), .init(color: .black.opacity(0.35), location: 0.25),
                                             .init(color: .black, location: 0.55)],
                                     startPoint: .top, endPoint: .bottom))
                .animation(.easeOut(duration: 0.2), value: text.count / 40)
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.08)))
    }
    /// Solo la coda (abbondante: le righe in alto sono comunque nascoste): taglio a inizio riga, cosi' il testo
    /// visibile non si ri-impagina quando arriva il seguito.
    private var tail: String {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard t.count > 2500 else { return t }
        let s = t.suffix(2500)
        if let nl = s.firstIndex(where: { $0 == "\n" || $0 == "." }) { return String(s[s.index(after: nl)...]) }
        return String(s)
    }
}

// ---------------------------------------------------------------- contenuto della risposta

enum ChatSegment {
    case text(String)
    case chart(String)
    case image(String)
    case video(String)
}

/// Testo diviso nei blocchi ```grafico / ```immagine / ```video (anche mentre arriva: un blocco non chiuso resta testo).
func segments(_ text: String) -> [ChatSegment] {
    var out: [ChatSegment] = []
    var rest = Substring(text)
    while let r = rest.range(of: "```") {
        let before = String(rest[..<r.lowerBound])
        let after = rest[r.upperBound...]
        guard let nl = after.firstIndex(of: "\n") else { break }
        let lang = after[..<nl].trimmingCharacters(in: .whitespaces).lowercased()
        let body = after[after.index(after: nl)...]
        guard let end = body.range(of: "```") else { break }
        let content = String(body[..<end.lowerBound])
        if !before.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { out.append(.text(before)) }
        switch lang {
        case "grafico", "chart": out.append(.chart(content))
        case "immagine", "image": out.append(.image(content))
        case "video": out.append(.video(content))
        default: out.append(.text("```\(lang)\n\(content)```"))
        }
        rest = body[end.upperBound...]
    }
    if !rest.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { out.append(.text(String(rest))) }
    return out
}

struct SegmentView: View {
    let segment: ChatSegment
    let conv: String
    @ObservedObject var model: AssistantController

    var body: some View {
        switch segment {
        case .text(let t): MarkdownBlock(text: t)
        case .chart(let j): ChartBlock(json: j)
        case .image(let j): ImageBlock(json: j, conv: conv, model: model)
        case .video(let j): VideoBlock(json: j)
        }
    }
}

/// Numeri e date dei grafici nella lingua dell'app (italiano come prima; inglese britannico per l'inglese).
private var chatLocale: Locale { Locale(identifier: currentInterfaceLanguage == "it" ? "it_IT" : "en_GB") }

private func jsonObject(_ s: String) -> [String: Any]? {
    (try? JSONSerialization.jsonObject(with: Data(s.utf8))) as? [String: Any]
}

/// File delle registrazioni / dell'analisi indicato dall'assistente: solo dentro quelle cartelle.
func chatMediaFile(_ p: String) -> URL? {
    let root = recordingsRoot().standardizedFileURL.resolvingSymlinksInPath()
    var u = p.hasPrefix("/") ? URL(fileURLWithPath: p) : root.appendingPathComponent(p)
    u = u.standardizedFileURL.resolvingSymlinksInPath()
    var roots = [root.path]
    if let r = readConfigRoot(), let a = r.child("cartella_analisi")?.text, !a.isEmpty {
        roots.append(URL(fileURLWithPath: (a as NSString).expandingTildeInPath).standardizedFileURL.resolvingSymlinksInPath().path)
    }
    guard roots.contains(where: { u.path == $0 || u.path.hasPrefix($0 + "/") }),
          FileManager.default.fileExists(atPath: u.path) else { return nil }
    return u
}

/// Markdown semplice: titoli, elenchi, tabelle, testo con grassetto/corsivo/codice.
struct MarkdownBlock: View {
    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(blocks().enumerated()), id: \.offset) { _, b in b }
        }
        .textSelection(.enabled)
    }

    private func inline(_ s: String) -> Text {
        if let a = try? AttributedString(markdown: s, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)) {
            return Text(a)
        }
        return Text(s)
    }

    private func blocks() -> [AnyView] {
        var out: [AnyView] = []
        let lines = text.components(separatedBy: "\n")
        var i = 0
        var para: [String] = []
        func flush() {
            if !para.isEmpty { out.append(AnyView(inline(para.joined(separator: "\n")).fixedSize(horizontal: false, vertical: true))) }
            para = []
        }
        while i < lines.count {
            let l = lines[i]
            let t = l.trimmingCharacters(in: .whitespaces)
            if t.hasPrefix("|") {
                flush()
                var rows: [[String]] = []
                while i < lines.count, lines[i].trimmingCharacters(in: .whitespaces).hasPrefix("|") {
                    let cells = lines[i].trimmingCharacters(in: .whitespaces).trimmingCharacters(in: CharacterSet(charactersIn: "|"))
                        .components(separatedBy: "|").map { $0.trimmingCharacters(in: .whitespaces) }
                    if !cells.allSatisfy({ $0.allSatisfy { "-: ".contains($0) } }) { rows.append(cells) }
                    i += 1
                }
                out.append(AnyView(TableBlock(rows: rows)))
                continue
            }
            if t.hasPrefix("#") {
                flush()
                let level = t.prefix(while: { $0 == "#" }).count
                out.append(AnyView(inline(String(t.drop(while: { $0 == "#" })).trimmingCharacters(in: .whitespaces))
                    .font(level <= 1 ? .title2.bold() : level == 2 ? .title3.bold() : .headline).padding(.top, 4)))
            } else if t.isEmpty {
                flush()
            } else if t.hasPrefix("- ") || t.hasPrefix("* ") || t.range(of: #"^\d+[.)] "#, options: .regularExpression) != nil {
                flush()
                let bullet = t.hasPrefix("- ") || t.hasPrefix("* ") ? "•" : String(t.prefix(while: { $0.isNumber })) + "."
                let body = t.hasPrefix("- ") || t.hasPrefix("* ") ? String(t.dropFirst(2))
                    : String(t.drop(while: { $0.isNumber }).dropFirst(2))
                let indent = CGFloat(l.prefix(while: { $0 == " " }).count / 2) * 14
                out.append(AnyView(HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(bullet).foregroundStyle(.secondary)
                    inline(body).fixedSize(horizontal: false, vertical: true)
                }.padding(.leading, indent)))
            } else if t.hasPrefix("```") {
                flush()
                var code: [String] = []
                i += 1
                while i < lines.count, !lines[i].trimmingCharacters(in: .whitespaces).hasPrefix("```") { code.append(lines[i]); i += 1 }
                out.append(AnyView(Text(code.joined(separator: "\n")).font(.callout.monospaced())
                    .padding(8).frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color(nsColor: .textBackgroundColor)))))
            } else {
                para.append(l)
            }
            i += 1
        }
        flush()
        return out
    }
}

struct TableBlock: View {
    let rows: [[String]]
    var body: some View {
        let n = rows.map(\.count).max() ?? 0
        ScrollView(.horizontal) {
            Grid(alignment: .leading, horizontalSpacing: 14, verticalSpacing: 6) {
                ForEach(Array(rows.enumerated()), id: \.offset) { r, row in
                    GridRow {
                        ForEach(0..<n, id: \.self) { c in
                            let s = c < row.count ? row[c] : ""
                            Text((try? AttributedString(markdown: s)) ?? AttributedString(s))
                                .fontWeight(r == 0 ? .semibold : .regular)
                        }
                    }
                    if r == 0 { Divider() }
                }
            }
            .padding(10)
        }
        .background(RoundedRectangle(cornerRadius: 8).fill(Color(nsColor: .textBackgroundColor)))
    }
}

/// Grafico dai dati dell'assistente: {"tipo", "titolo", "x", "y", "serie": [{"nome", "punti": [[x, y], …]}]}.
/// Colori fissi per serie (tavolozza verificata per il daltonismo, chiara e scura), linee sottili con area sfumata,
/// interruzioni dove mancano dati, animazione d'ingresso, valori al passaggio del mouse, legenda che accende e spegne
/// le serie, riepilogo sotto il titolo, media e massimo indicati, vista a tabella, scorrimento con molti dati.
struct ChartBlock: View {
    let json: String
    @Environment(\.colorScheme) private var scheme
    @State private var selLabel: String?
    @State private var selDate: Date?
    @State private var selAngle: Double?
    @State private var hidden: Set<String> = []
    @State private var progress: Double = 0
    @State private var showTable = false

    struct Point: Identifiable {
        let id = UUID()
        let series: String
        let label: String
        let date: Date?
        let y: Double
        var key = ""        // serie + tratto: una linea si interrompe dove mancano dati
        var alone = false   // tratto di un solo punto: si disegna il punto
    }

    struct Series: Identifiable {
        var id: String { name }
        let name: String
        let color: Color
        var points: [Point]
        var total: Double { points.reduce(0) { $0 + $1.y } }
    }

    private static let light = [0x2a78d6, 0xeb6834, 0x1baf7a, 0xeda100, 0xe87ba4, 0x008300, 0x6250d6, 0xe34948]
    private static let dark = [0x3987e5, 0xd95926, 0x199e70, 0xc98500, 0xd55181, 0x0ca30c, 0x9085e9, 0xe66767]

    private func slot(_ i: Int) -> Color {
        guard i < 8 else { return Color.gray }   // oltre l'ottava serie niente colori inventati
        let v = (scheme == .dark ? Self.dark : Self.light)[i]
        return Color(red: Double((v >> 16) & 0xff) / 255, green: Double((v >> 8) & 0xff) / 255, blue: Double(v & 0xff) / 255)
    }

    private static func date(_ s: String) -> Date? {
        for f in ["yyyy-MM-dd'T'HH:mm:ss", "yyyy-MM-dd'T'HH:mm", "yyyy-MM-dd HH:mm", "yyyy-MM-dd"] {
            let df = DateFormatter(); df.locale = Locale(identifier: "en_US_POSIX"); df.dateFormat = f
            if let d = df.date(from: s) { return d }
        }
        return nil
    }

    private static func number(_ v: Double) -> String {
        let f = NumberFormatter(); f.locale = chatLocale; f.numberStyle = .decimal
        f.maximumFractionDigits = v.rounded() == v ? 0 : (abs(v) < 10 ? 2 : 1)
        return f.string(from: NSNumber(value: v)) ?? "\(v)"
    }

    private static func compact(_ v: Double) -> String {
        if abs(v) >= 1_000_000 { return number((v / 100_000).rounded() / 10) + " " + L("Mln") }
        if abs(v) >= 10_000 { return number((v / 100).rounded() / 10) + "k" }
        return number(v)
    }

    private static func dayText(_ d: Date, withTime: Bool) -> String {
        let f = DateFormatter(); f.locale = chatLocale
        f.dateFormat = withTime ? "EEE d MMM, HH:mm" : "EEEE d MMMM"
        return f.string(from: d)
    }

    private static func shortText(_ p: Point, withTime: Bool) -> String {
        guard let d = p.date else { return p.label }
        let f = DateFormatter(); f.locale = chatLocale
        f.dateFormat = withTime ? "d MMM HH:mm" : "d MMM"
        return f.string(from: d)
    }

    // MARK: dati

    private struct Parsed {
        let o: [String: Any]
        let kind: String
        let series: [Series]
        let useDates: Bool
        let withTime: Bool
        let xName: String
        let yName: String
    }

    private func parse() -> Parsed? {
        guard let o = jsonObject(json) else { return nil }
        let kind = (o["tipo"] as? String ?? "barre").lowercased()
        var series: [Series] = []
        for (i, s) in (o["serie"] as? [[String: Any]] ?? []).enumerated() {
            let name = s["nome"] as? String ?? ""
            let pts: [Point] = (s["punti"] as? [Any] ?? []).compactMap { p in
                var x: Any?, y: Any?
                if let a = p as? [Any], a.count >= 2 { x = a[0]; y = a[1] }
                else if let d = p as? [String: Any] { x = d["x"]; y = d["y"] }
                guard let yv = (y as? NSNumber)?.doubleValue ?? Double("\(y ?? "")") else { return nil }
                let label = x.map { "\($0)" } ?? ""
                return Point(series: name, label: label, date: Self.date(label), y: yv)
            }
            series.append(Series(name: name, color: slot(i), points: pts))
        }
        let all = series.flatMap(\.points)
        let useDates = kind != "barre" && kind != "torta" && !all.isEmpty && all.allSatisfy { $0.date != nil }
        // tratti: con le date, un salto molto piu' lungo del passo abituale interrompe la linea
        if useDates {
            let dates = Array(Set(all.compactMap(\.date))).sorted()
            let steps = zip(dates.dropFirst(), dates).map { $0.timeIntervalSince($1) }.sorted()
            let step = steps.isEmpty ? 0 : steps[steps.count / 2]
            for k in series.indices {
                var pts = series[k].points.sorted { $0.date! < $1.date! }
                var seg = 0
                for j in pts.indices {
                    if j > 0, step > 0, pts[j].date!.timeIntervalSince(pts[j - 1].date!) > step * 1.8 { seg += 1 }
                    pts[j].key = "\(series[k].name)#\(seg)"
                }
                for j in pts.indices {
                    let before = j > 0 && pts[j - 1].key == pts[j].key
                    let after = j + 1 < pts.count && pts[j + 1].key == pts[j].key
                    pts[j].alone = !before && !after
                }
                series[k].points = pts
            }
        } else {
            for k in series.indices { for j in series[k].points.indices { series[k].points[j].key = series[k].name } }
        }
        return Parsed(o: o, kind: kind, series: series, useDates: useDates,
                      withTime: all.contains { $0.label.count > 10 },
                      xName: o["x"] as? String ?? (useDates ? L("data") : L("voce")),
                      yName: o["y"] as? String ?? L("valore"))
    }

    // MARK: vista

    var body: some View {
        if let d = parse() {
            let visible = d.series.filter { !hidden.contains($0.name) }
            VStack(alignment: .leading, spacing: 10) {
                header(d, visible)
                if showTable {
                    table(d)
                } else {
                    Group {
                        if d.kind == "torta" { pie(d) }
                        else if d.useDates { dateChart(d, visible) }
                        else { labelChart(d, visible) }
                    }
                    .frame(height: 270)
                    .environment(\.locale, chatLocale)
                    if d.kind != "torta" && d.series.count > 1 { legend(d) }
                }
            }
            .padding(14)
            .background(RoundedRectangle(cornerRadius: 12).fill(Color(nsColor: .textBackgroundColor)))
            .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(Color.primary.opacity(0.08)))
            .onAppear { withAnimation(.easeOut(duration: 0.8)) { progress = 1 } }
        } else {
            Text("(grafico non leggibile)").foregroundStyle(.secondary)
        }
    }

    /// Titolo, riepilogo in parole e pulsante grafico/tabella.
    private func header(_ d: Parsed, _ visible: [Series]) -> some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 3) {
                if let t = d.o["titolo"] as? String { Text(t).font(.headline) }
                if let s = summary(d, visible) { Text(s).font(.callout).foregroundStyle(.secondary) }
            }
            Spacer()
            Button {
                withAnimation(.easeInOut(duration: 0.2)) { showTable.toggle() }
            } label: {
                Image(systemName: showTable ? "chart.xyaxis.line" : "tablecells")
                    .font(.system(size: 13))
                    .frame(width: 26, height: 22)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color.primary.opacity(0.06)))
            }
            .buttonStyle(.plain)
            .help(showTable ? L("Mostra il grafico") : L("Mostra i dati in tabella"))
        }
    }

    private func summary(_ d: Parsed, _ visible: [Series]) -> String? {
        let pts = d.kind == "torta" ? d.series.flatMap(\.points).filter { !hidden.contains($0.label) } : visible.flatMap(\.points)
        guard !pts.isEmpty else { return nil }
        if d.kind == "torta" { return L("Totale %@", Self.number(pts.reduce(0) { $0 + $1.y })) }
        guard visible.count == 1, let s = visible.first, let top = s.points.max(by: { $0.y < $1.y }) else { return nil }
        let mean = s.total / Double(s.points.count)
        var parts = [L("Totale %@", Self.number(s.total)), L("media %@", Self.number((mean * 10).rounded() / 10)),
                     L("massimo %@ (%@)", Self.number(top.y), Self.shortText(top, withTime: d.withTime))]
        if d.useDates, s.points.count >= 2 {
            let last = s.points[s.points.count - 1].y, prev = s.points[s.points.count - 2].y
            if prev != 0 {
                let ch = (last - prev) / abs(prev) * 100
                parts.append(L("ultimo %@", (ch >= 0 ? "▲ " : "▼ ") + Self.number(abs(ch.rounded())) + "%"))
            }
        }
        return parts.joined(separator: " · ")
    }

    /// Legenda: pallino, nome e totale; un clic spegne o riaccende la serie (resta sempre almeno una serie).
    private func legend(_ d: Parsed) -> some View {
        FlowRow(spacing: 8) {
            ForEach(d.series) { s in
                let off = hidden.contains(s.name)
                Button {
                    withAnimation(.easeInOut(duration: 0.25)) {
                        if off { hidden.remove(s.name) }
                        else if hidden.count + 1 < d.series.count { hidden.insert(s.name) }
                    }
                } label: {
                    HStack(spacing: 6) {
                        Circle().fill(off ? Color.secondary.opacity(0.4) : s.color).frame(width: 8, height: 8)
                        Text(s.name).font(.callout)
                        Text(Self.number(s.total)).font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                    }
                    .padding(.horizontal, 9).padding(.vertical, 4)
                    .background(Capsule().fill(Color.primary.opacity(off ? 0.02 : 0.05)))
                    .opacity(off ? 0.5 : 1)
                }
                .buttonStyle(.plain)
                .help(off ? L("Mostra «%@»", s.name) : L("Nascondi «%@»", s.name))
            }
        }
    }

    /// Riquadro del valore sotto il mouse: titolo e una riga per serie col suo colore.
    private func tooltip(_ title: String, _ rows: [(String, Color, Double)], showNames: Bool) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            ForEach(rows.indices, id: \.self) { i in
                HStack(spacing: 6) {
                    Circle().fill(rows[i].1).frame(width: 7, height: 7)
                    if showNames { Text(rows[i].0).font(.callout) }
                    Spacer(minLength: 10)
                    Text(Self.number(rows[i].2)).font(.callout.monospacedDigit().weight(.semibold))
                }
            }
        }
        .padding(.horizontal, 10).padding(.vertical, 8)
        .frame(minWidth: showNames ? 160 : 80)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Color.primary.opacity(0.1)))
        .shadow(color: .black.opacity(0.15), radius: 8, y: 3)
    }

    private var gridColor: Color { Color.primary.opacity(scheme == .dark ? 0.12 : 0.09) }

    // MARK: asse a date

    private func dateChart(_ d: Parsed, _ visible: [Series]) -> some View {
        let all = visible.flatMap(\.points)
        let dates = Array(Set(all.compactMap(\.date))).sorted()
        let near: Date? = selDate.flatMap { s in dates.min { abs($0.timeIntervalSince(s)) < abs($1.timeIntervalSince(s)) } }
        let rows = near.map { n in visible.compactMap { s in s.points.first { $0.date == n }.map { (s.name, s.color, $0.y) } } } ?? []
        let area = d.kind == "area" || (d.kind != "punti" && visible.count <= 2)
        let single = visible.count == 1 ? visible.first : nil
        let mean = single.map { $0.total / Double(max($0.points.count, 1)) }
        let span = (dates.last ?? Date()).timeIntervalSince(dates.first ?? Date())
        return Chart {
            ForEach(visible) { s in dateSeries(s, d: d, area: area) }
            if let m = mean, near == nil { meanRule(m, d: d) }
            if near == nil, visible.count <= 2 {
                ForEach(visible) { s in
                    if let last = s.points.last {
                        PointMark(x: .value(d.xName, last.date!), y: .value(d.yName, last.y * progress))
                            .foregroundStyle(s.color).symbolSize(45)
                            .annotation(position: endBelow(s, visible) ? .bottom : .top, spacing: 4) {
                                Text(Self.number(last.y)).font(.caption.monospacedDigit().weight(.semibold))
                                    .foregroundStyle(.secondary)
                            }
                    }
                }
            }
            if let n = near {
                RuleMark(x: .value(d.xName, n))
                    .foregroundStyle(Color.primary.opacity(0.25))
                    .lineStyle(StrokeStyle(lineWidth: 1))
                    .annotation(position: .top, spacing: 4,
                                overflowResolution: .init(x: .fit(to: .chart), y: .fit(to: .chart))) {
                        tooltip(Self.dayText(n, withTime: d.withTime), rows, showNames: visible.count > 1)
                    }
                ForEach(visible) { s in
                    if let p = s.points.first(where: { $0.date == n }) {
                        PointMark(x: .value(d.xName, n), y: .value(d.yName, p.y))
                            .foregroundStyle(Color(nsColor: .textBackgroundColor)).symbolSize(150)
                        PointMark(x: .value(d.xName, n), y: .value(d.yName, p.y))
                            .foregroundStyle(s.color).symbolSize(60)
                    }
                }
            }
        }
        .chartXSelection(value: $selDate)
        .chartLegend(.hidden)
        .chartYAxis { yAxis() }
        .chartXAxis {
            AxisMarks(values: .automatic(desiredCount: 6)) { _ in
                AxisTick(length: 3).foregroundStyle(gridColor)
                AxisValueLabel(format: d.withTime && span < 3 * 86_400
                               ? .dateTime.hour().minute() : .dateTime.day().month(.abbreviated))
            }
        }
        .chartScrollableAxes(dates.count > 90 ? .horizontal : [])
        .chartXVisibleDomain(length: dates.count > 90 ? span * 60 / Double(dates.count) : max(span, 1))
        .chartYAxisLabel(d.yName)
        .chartXAxisLabel(d.xName)
        .animation(.easeOut(duration: 0.12), value: near)
    }

    /// Valore finale della serie piu' bassa sotto il punto quando i due valori finali sono vicini (niente scritte sovrapposte).
    private func endBelow(_ s: Series, _ visible: [Series]) -> Bool {
        guard visible.count == 2, let a = visible[0].points.last?.y, let b = visible[1].points.last?.y else { return false }
        let top = visible.flatMap(\.points).map(\.y).max() ?? 1
        let mine = s.points.last?.y ?? 0
        return abs(a - b) < top * 0.2 && mine == min(a, b) && a != b
    }

    @ChartContentBuilder
    private func dateSeries(_ s: Series, d: Parsed, area: Bool) -> some ChartContent {
        ForEach(s.points) { p in
            let xv = PlottableValue.value(d.xName, p.date!)
            let yv = PlottableValue.value(d.yName, p.y * progress)
            if area {
                AreaMark(x: xv, y: yv, series: .value("tratto", p.key), stacking: .unstacked)
                    .interpolationMethod(.monotone)
                    .foregroundStyle(LinearGradient(colors: [s.color.opacity(d.kind == "area" ? 0.35 : 0.18),
                                                             s.color.opacity(0.01)],
                                                    startPoint: .top, endPoint: .bottom))
            }
            if d.kind != "punti" {
                LineMark(x: xv, y: yv, series: .value("tratto", p.key))
                    .interpolationMethod(.monotone)
                    .foregroundStyle(s.color)
                    .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
            }
            if d.kind == "punti" || p.alone {
                PointMark(x: xv, y: yv).foregroundStyle(s.color).symbolSize(40)
            }
        }
    }

    @ChartContentBuilder
    private func meanRule(_ m: Double, d: Parsed) -> some ChartContent {
        RuleMark(y: .value(d.yName, m * progress))
            .foregroundStyle(Color.secondary.opacity(0.55))
            .lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 4]))
            .annotation(position: .top, alignment: .leading, spacing: 2) {
                Text(L("media %@", Self.number((m * 10).rounded() / 10))).font(.caption2).foregroundStyle(.secondary)
            }
    }

    private func yAxis() -> some AxisContent {
        AxisMarks(position: .leading, values: .automatic(desiredCount: 4)) { v in
            AxisGridLine(stroke: StrokeStyle(lineWidth: 1)).foregroundStyle(gridColor)
            AxisValueLabel {
                if let x = v.as(Double.self) { Text(Self.compact(x)).font(.caption).foregroundStyle(.secondary) }
            }
        }
    }

    // MARK: asse a voci

    private func labelChart(_ d: Parsed, _ visible: [Series]) -> some View {
        var labels: [String] = []
        for p in d.series.flatMap(\.points) where !labels.contains(p.label) { labels.append(p.label) }
        let rows = selLabel.map { l in visible.compactMap { s in s.points.first { $0.label == l }.map { (s.name, s.color, $0.y) } } } ?? []
        let single = visible.count == 1 ? visible.first : nil
        let mean = single.map { $0.total / Double(max($0.points.count, 1)) }
        let top = single?.points.max(by: { $0.y < $1.y })
        let bars = d.kind != "linee" && d.kind != "area" && d.kind != "punti"
        return Chart {
            ForEach(visible) { s in labelSeries(s, d: d, bars: bars, multi: visible.count > 1, top: selLabel == nil ? top?.id : nil) }
            if let m = mean, selLabel == nil { meanRule(m, d: d) }
            if let l = selLabel, !rows.isEmpty {
                RuleMark(x: .value(d.xName, l))
                    .foregroundStyle(bars ? Color.primary.opacity(0.05) : Color.primary.opacity(0.25))
                    .lineStyle(StrokeStyle(lineWidth: bars ? 28 : 1))
                    .annotation(position: .top, spacing: 4,
                                overflowResolution: .init(x: .fit(to: .chart), y: .fit(to: .chart))) {
                        tooltip(l, rows, showNames: visible.count > 1)
                    }
            }
        }
        .chartXSelection(value: $selLabel)
        .chartLegend(.hidden)
        .chartYAxis { yAxis() }
        .chartXAxis {
            AxisMarks { _ in AxisValueLabel().foregroundStyle(Color.secondary) }
        }
        .chartScrollableAxes(labels.count > 30 ? .horizontal : [])
        .chartXVisibleDomain(length: labels.count > 30 ? 24 : max(labels.count, 1))
        .chartYAxisLabel(d.yName)
        .chartXAxisLabel(d.xName)
        .animation(.easeOut(duration: 0.15), value: selLabel)
    }

    @ChartContentBuilder
    private func labelSeries(_ s: Series, d: Parsed, bars: Bool, multi: Bool, top: UUID?) -> some ChartContent {
        ForEach(s.points) { (p: Point) in
            if bars { barMark(p, s: s, d: d, multi: multi, top: top) }
            else { lineMarks(p, s: s, d: d, multi: multi) }
        }
    }

    @ChartContentBuilder
    private func barMark(_ p: Point, s: Series, d: Parsed, multi: Bool, top: UUID?) -> some ChartContent {
        let dim = selLabel != nil && selLabel != p.label
        let grad = LinearGradient(colors: [s.color, s.color.opacity(0.78)], startPoint: .top, endPoint: .bottom)
        BarMark(x: .value(d.xName, p.label), y: .value(d.yName, p.y * progress), width: .ratio(multi ? 0.8 : 0.62))
            .position(by: .value("serie", s.name), span: .ratio(1))
            .foregroundStyle(grad)
            .clipShape(UnevenRoundedRectangle(topLeadingRadius: 4, topTrailingRadius: 4))
            .opacity(dim ? 0.4 : 1)
            .annotation(position: .top, spacing: 3) {
                if p.id == top {
                    Text(Self.number(p.y)).font(.caption.monospacedDigit().weight(.semibold)).foregroundStyle(.secondary)
                }
            }
    }

    @ChartContentBuilder
    private func lineMarks(_ p: Point, s: Series, d: Parsed, multi: Bool) -> some ChartContent {
        let xv = PlottableValue.value(d.xName, p.label)
        let yv = PlottableValue.value(d.yName, p.y * progress)
        if d.kind == "area" || (!multi && d.kind == "linee") {
            AreaMark(x: xv, y: yv, series: .value("serie", s.name), stacking: .unstacked)
                .interpolationMethod(.monotone)
                .foregroundStyle(LinearGradient(colors: [s.color.opacity(d.kind == "area" ? 0.35 : 0.18), s.color.opacity(0.01)],
                                                startPoint: .top, endPoint: .bottom))
        }
        if d.kind != "punti" {
            LineMark(x: xv, y: yv, series: .value("serie", s.name))
                .interpolationMethod(.monotone)
                .foregroundStyle(s.color)
                .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
        }
        PointMark(x: xv, y: yv)
            .foregroundStyle(s.color)
            .symbolSize(selLabel == p.label ? 70 : (d.kind == "punti" ? 40 : 0))
    }

    // MARK: torta

    private func pie(_ d: Parsed) -> some View {
        let all = d.series.flatMap(\.points)
        let colors = Dictionary(all.enumerated().map { ($1.label, slot($0)) }, uniquingKeysWith: { a, _ in a })
        let pts = all.filter { !hidden.contains($0.label) }
        let total = pts.reduce(0) { $0 + $1.y }
        var acc = 0.0
        let ranges: [(Point, ClosedRange<Double>)] = pts.map { p in
            defer { acc += p.y }
            return (p, acc...(acc + p.y))
        }
        let hit = selAngle.flatMap { a in ranges.first { $0.1.contains(a) }?.0 }
        return HStack(spacing: 20) {
            Chart(pts) { p in
                SectorMark(angle: .value(d.yName, p.y), innerRadius: .ratio(0.6),
                           outerRadius: .ratio(hit?.id == p.id ? 1 : 0.92), angularInset: 1.5)
                    .cornerRadius(4)
                    .foregroundStyle(colors[p.label] ?? .gray)
                    .opacity(hit == nil || hit?.id == p.id ? 1 : 0.35)
            }
            .chartAngleSelection(value: $selAngle)
            .chartLegend(.hidden)
            .chartBackground { proxy in
                GeometryReader { geo in
                    if let f = proxy.plotFrame {
                        let r = geo[f]
                        VStack(spacing: 2) {
                            Text(hit?.label ?? L("Totale")).font(.caption).foregroundStyle(.secondary)
                                .lineLimit(2).multilineTextAlignment(.center).minimumScaleFactor(0.8)
                            Text(Self.number(hit?.y ?? total)).font(.title2.weight(.semibold).monospacedDigit())
                            if let h = hit, total > 0 {
                                Text(Self.number((h.y / total * 1000).rounded() / 10) + "%").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                        .frame(width: r.width * 0.42)
                        .position(x: r.midX, y: r.midY)
                    }
                }
            }
            .scaleEffect(0.85 + 0.15 * progress)
            .opacity(progress)
            .rotationEffect(.degrees(-30 * (1 - progress)))
            .animation(.easeOut(duration: 0.15), value: hit?.id)
            VStack(alignment: .leading, spacing: 8) {
                ForEach(all) { p in
                    let off = hidden.contains(p.label)
                    Button {
                        withAnimation(.easeInOut(duration: 0.25)) {
                            if off { hidden.remove(p.label) } else if pts.count > 1 { hidden.insert(p.label) }
                        }
                    } label: {
                        HStack(spacing: 8) {
                            RoundedRectangle(cornerRadius: 2).fill(off ? Color.secondary.opacity(0.4) : (colors[p.label] ?? .gray))
                                .frame(width: 10, height: 10)
                            Text(p.label).font(.callout)
                            Spacer(minLength: 12)
                            Text(off || total == 0 ? "—" : Self.number((p.y / total * 1000).rounded() / 10) + "%")
                                .font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                        }
                        .opacity(off ? 0.5 : (hit == nil || hit?.id == p.id ? 1 : 0.5))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help(off ? L("Mostra «%@»", p.label) : L("Nascondi «%@»", p.label))
                }
            }
            .frame(maxWidth: 240)
        }
    }

    // MARK: tabella

    private func table(_ d: Parsed) -> some View {
        var labels: [String] = []
        for p in d.series.flatMap(\.points) where !labels.contains(p.label) { labels.append(p.label) }
        let multi = d.series.count > 1
        return ScrollView {
            Grid(alignment: .leading, horizontalSpacing: 18, verticalSpacing: 6) {
                GridRow {
                    Text(d.xName.capitalized).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                    ForEach(d.series) { s in
                        Text(multi ? s.name : d.yName.capitalized).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                            .gridColumnAlignment(.trailing)
                    }
                }
                Divider()
                ForEach(labels, id: \.self) { l in
                    GridRow {
                        let p0 = d.series.lazy.flatMap(\.points).first { $0.label == l }
                        Text(p0.map { Self.shortText($0, withTime: d.withTime) } ?? l).font(.callout)
                        ForEach(d.series) { s in
                            Text(s.points.first { $0.label == l }.map { Self.number($0.y) } ?? "—")
                                .font(.callout.monospacedDigit())
                        }
                    }
                }
                Divider()
                GridRow {
                    Text("Totale").font(.callout.weight(.semibold))
                    ForEach(d.series) { s in Text(Self.number(s.total)).font(.callout.monospacedDigit().weight(.semibold)) }
                }
            }
            .padding(.vertical, 4)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(maxHeight: 300)
    }
}

/// Riga che va a capo: per le voci della legenda.
struct FlowRow: Layout {
    var spacing: CGFloat = 8
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let w = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, line: CGFloat = 0, widest: CGFloat = 0
        for s in subviews {
            let z = s.sizeThatFits(.unspecified)
            if x > 0, x + z.width > w { y += line + spacing; x = 0; line = 0 }
            x += z.width + spacing; line = max(line, z.height); widest = max(widest, x - spacing)
        }
        return CGSize(width: min(widest, w), height: y + line)
    }
    func placeSubviews(in b: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = b.minX, y = b.minY, line: CGFloat = 0
        for s in subviews {
            let z = s.sizeThatFits(.unspecified)
            if x > b.minX, x + z.width > b.maxX { y += line + spacing; x = b.minX; line = 0 }
            s.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(z))
            x += z.width + spacing; line = max(line, z.height)
        }
    }
}

struct ImageBlock: View {
    let json: String
    let conv: String
    @ObservedObject var model: AssistantController

    var body: some View {
        let o = jsonObject(json) ?? [:]
        let url: URL? = {
            if let r = (o["rif"] as? NSNumber)?.intValue {
                let u = model.mediaURL(conv, r)
                return FileManager.default.fileExists(atPath: u.path) ? u : nil
            }
            if let p = o["percorso"] as? String { return chatMediaFile(p) }
            return nil
        }()
        VStack(alignment: .leading, spacing: 4) {
            if let url, let img = NSImage(contentsOf: url) {
                Image(nsImage: img).resizable().scaledToFit().frame(maxWidth: 720, maxHeight: 460)
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                    .onTapGesture(count: 2) { NSWorkspace.shared.open(url) }
                    .help("Doppio clic: apri l'immagine")
            } else {
                Label("Immagine non disponibile (forse già ruotata)", systemImage: "photo").foregroundStyle(.secondary)
            }
            if let d = o["didascalia"] as? String { Text(d).font(.caption).foregroundStyle(.secondary) }
        }
    }
}

struct VideoBlock: View {
    let json: String
    @State private var player: AVPlayer?

    var body: some View {
        let o = jsonObject(json) ?? [:]
        let url = (o["percorso"] as? String).flatMap(chatMediaFile)
        VStack(alignment: .leading, spacing: 4) {
            if let url {
                VideoPlayer(player: player)
                    .frame(maxWidth: 720).frame(height: 405)
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                    .onAppear {
                        let p = AVPlayer(url: url)
                        if let s = (o["secondo"] as? NSNumber)?.doubleValue, s > 0 {
                            p.seek(to: CMTime(seconds: s, preferredTimescale: 600))
                        }
                        player = p
                    }
                    .onDisappear { player?.pause() }
                HStack {
                    if let d = o["didascalia"] as? String { Text(d).font(.caption).foregroundStyle(.secondary) }
                    Spacer()
                    Button("Apri in QuickTime") { NSWorkspace.shared.open(url) }.buttonStyle(.link).font(.caption)
                }
            } else {
                Label("Video non disponibile (forse già ruotato)", systemImage: "film").foregroundStyle(.secondary)
            }
        }
    }
}

private func shortDate(_ iso: String) -> String {
    guard iso.count >= 16 else { return iso }
    let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"
    let day = String(iso.prefix(10)), time = String(iso.dropFirst(11).prefix(5))
    return day == f.string(from: Date()) ? L("oggi %@", time) : "\(day.suffix(2))/\(day.dropFirst(5).prefix(2)) \(time)"
}
