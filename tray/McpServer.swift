import SwiftUI
import Security

/// Pagina «Server MCP» (Impostazioni › Sistema, 3/12, richiesta dell'autore): l'app pilotabile e interrogabile da un
/// assistente AI. Il server gira nel programma (server_mcp.py) e segue da solo la sezione `server_mcp` del file:
/// «Salva» basta, nessuna ripartenza. Qui: acceso/spento, cosa puo' fare chi si collega, da dove, codice di accesso,
/// come collegare Claude Code / Claude Desktop, stato e ultime richieste (<dati>/.mcp_stato.json).

let mcpDefaultPort = 47812

/// Codice di accesso nuovo: 32 byte casuali in base64 per indirizzi.
func newMcpToken() -> String {
    var bytes = [UInt8](repeating: 0, count: 32)
    _ = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
    return Data(bytes).base64EncodedString()
        .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
}

/// Il server MCP e' acceso nel file (per la barra laterale).
func mcpEnabled(_ root: JNode?) -> Bool { root?.child("server_mcp")?.child("attivo")?.flag ?? false }

private struct McpLevel { let key: String; let title: String; let line: String }
private let mcpLevels = [
    McpLevel(key: "lettura", title: L("Solo leggere"),
             line: L("Stato, telecamere, eventi, foto, spezzoni, archivio, analisi e database in sola lettura. Non cambia niente.")),
    McpLevel(key: "comandi", title: L("Leggere e comandare"),
             line: L("Anche quello che fai dalla barra, dal bot e dall'Analisi forense: accendere e spegnere le telecamere, simulazione di presenza, programmazioni, movimento delle telecamere, screenshot e clip, classificazioni, messaggi Telegram.")),
    McpLevel(key: "completo", title: L("Tutto, anche le impostazioni"),
             line: L("Anche cambiare le impostazioni come con «Salva» (telecamere, notifiche, regole). Mai il server MCP stesso né le cartelle.")),
]

struct McpServerPage: View {
    @EnvironmentObject var model: SettingsModel
    @State private var status: [String: Any] = [:]
    @State private var tools: [String: [[String: Any]]] = [:]
    @State private var reveal = false
    @State private var copied: String?
    @State private var confirmNewToken = false
    private let timer = Timer.publish(every: 2, on: .main, in: .common).autoconnect()

    private var section: JNode? { model.root.child("server_mcp") }

    /// Sezione nel file, creata con i valori iniziali la prima volta.
    private func ensureSection() -> JNode {
        let root = model.root
        if let s = root.child("server_mcp"), s.kind == .object { return s }
        let s = JNode(key: "server_mcp", kind: .object)
        setField(s, "attivo", false)
        setField(s, "accesso", "locale")
        setField(s, "porta", mcpDefaultPort)
        setField(s, "permessi", "lettura")
        setField(s, "consenti_allarme_e_automazioni", false)
        setField(s, "token", newMcpToken())
        root.children.append(s)
        return s
    }

    private func set(_ key: String, _ value: Any) {
        let s = ensureSection()
        setField(s, key, value)
        if key == "attivo", (value as? Bool) == true, (s.child("token")?.text ?? "").isEmpty { setField(s, "token", newMcpToken()) }
        s.objectWillChange.send(); model.root.objectWillChange.send(); model.objectWillChange.send()
    }

    private var on: Bool { section?.child("attivo")?.flag ?? false }
    private var level: String { section?.child("permessi")?.text ?? "lettura" }
    private var network: Bool { (section?.child("accesso")?.text ?? "locale") == "rete" }
    private var port: Int { Int(section?.child("porta")?.text ?? "") ?? mcpDefaultPort }
    private var token: String { section?.child("token")?.text ?? "" }
    private var alarm: Bool { section?.child("consenti_allarme_e_automazioni")?.flag ?? false }

    private var bridgeCommand: String {
        "claude mcp add --scope user SentiaVMS -- \"\(Paths.python.path)\" -I \"\(Paths.script("mcp_ponte.py").path)\""
    }
    private var httpCommand: String {
        "claude mcp add --scope user --transport http SentiaVMS http://127.0.0.1:\(port)/mcp --header \"Authorization: Bearer \(token)\""
    }
    private var desktopJSON: String {
        """
        {
          "mcpServers": {
            "SentiaVMS": {
              "command": "\(Paths.python.path)",
              "args": ["-I", "\(Paths.script("mcp_ponte.py").path)"]
            }
          }
        }
        """
    }

    var body: some View {
        Form {
            Section {
                NoteView(text: L("Un assistente AI (per esempio Claude) può collegarsi a SentiaVMS con il protocollo MCP: interrogare telecamere, eventi, registrazioni e archivio per fare analisi, e — se lo permetti — comandare il programma. Il server c'è solo mentre l'app è aperta. Le modifiche valgono da «Salva», senza riavvii.\n\nL'assistente della chat di SentiaVMS non ha bisogno di questo interruttore: mentre la chat è avviata ha un accesso tutto suo, solo su questo Mac, e può fare tutto ciò che il server permette. L'interruttore e i permessi qui sotto valgono solo per le altre app."))
            }
            Section {
                Toggle(isOn: Binding(get: { on }, set: { set("attivo", $0) })) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Attiva il server MCP")
                        Text(on ? (network ? L("Chi ha il codice di accesso può collegarsi (anche dalla rete di casa).") : L("Chi ha il codice di accesso può collegarsi (solo da questo Mac)."))
                                : L("Spento: nessuna app esterna può collegarsi (la chat di SentiaVMS funziona lo stesso)."))
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                statusRow
            }
            Section("Cosa può fare chi si collega") {
                Picker("Permessi", selection: Binding(get: { level }, set: { set("permessi", $0) })) {
                    ForEach(mcpLevels, id: \.key) { Text($0.title).tag($0.key) }
                }
                .pickerStyle(.radioGroup).labelsHidden()
                if let l = mcpLevels.first(where: { $0.key == level }) {
                    Text(l.line).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                Toggle(isOn: Binding(get: { alarm }, set: { set("consenti_allarme_e_automazioni", $0) })) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Può cambiare allarme, automazioni e destinatari Telegram")
                        Text(level == "completo"
                             ? L("Spento: le impostazioni che decidono la centrale d'allarme, le automazioni e chi riceve i messaggi restano come le hai messe tu.")
                             : L("Vale solo con «Tutto, anche le impostazioni»."))
                            .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
                .disabled(level != "completo")
                Label("In nessun caso l'assistente può comandare la centrale d'allarme o i dispositivi delle automazioni: non esistono strumenti per farlo.", systemImage: "lock.shield")
                    .font(.caption).foregroundStyle(.secondary)
                if level != "lettura" {
                    Label("Le classificazioni fatte da un assistente contano come le tue: entrano fra le immagini con cui il sistema riconosce persone e veicoli.", systemImage: "exclamationmark.triangle")
                        .font(.caption).foregroundStyle(warningColor)
                }
                toolsList
            }
            Section("Da dove") {
                Picker("Accesso", selection: Binding(get: { network ? "rete" : "locale" }, set: { set("accesso", $0) })) {
                    Text("Solo da questo Mac").tag("locale")
                    Text("Anche dalla rete di casa").tag("rete")
                }
                if network {
                    Label("Dalla rete di casa il traffico non è cifrato: chiunque sia sulla rete e conosca il codice di accesso può usarlo. Tienilo solo se ti serve da un altro computer.", systemImage: "exclamationmark.triangle")
                        .font(.caption).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                }
                HStack {
                    Text("Porta")
                    Spacer()
                    TextField("", value: Binding(get: { port }, set: { set("porta", min(max($0, 1024), 65535)) }),
                              format: .number.grouping(.never))
                        .frame(width: 80).multilineTextAlignment(.trailing)
                }
                HStack {
                    Text("Codice di accesso")
                    Spacer()
                    Text(token.isEmpty ? "—" : (reveal ? token : String(repeating: "•", count: 16)))
                        .font(.callout.monospaced()).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                        .textSelection(.enabled)
                    Button(reveal ? L("Nascondi") : L("Mostra")) { reveal.toggle() }.disabled(token.isEmpty)
                    Button("Copia") { copy(token, "codice") }.disabled(token.isEmpty)
                    Button("Rigenera…") { confirmNewToken = true }
                }
                Text("Il ponte per Claude legge il codice da solo; serve scriverlo solo nei client che si collegano all'indirizzo.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if on { connectSection }
            if let recent = status["ultime"] as? [[String: Any]], !recent.isEmpty {
                Section("Ultime richieste") {
                    ForEach(Array(recent.prefix(12).enumerated()), id: \.offset) { _, r in
                        HStack {
                            Image(systemName: (r["esito"] as? String) == "ok" ? "checkmark.circle" : "xmark.circle")
                                .foregroundStyle((r["esito"] as? String) == "ok" ? Color.green : warningColor)
                            Text(r["strumento"] as? String ?? "").font(.callout.monospaced())
                            Spacer()
                            Text(shortTime(r["t"] as? String)).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
        .formStyle(.grouped)
        .onAppear { readStatus(); loadTools() }
        .onReceive(timer) { _ in readStatus() }
        .confirmationDialog("Rigenerare il codice di accesso?", isPresented: $confirmNewToken) {
            Button("Rigenera") { set("token", newMcpToken()); reveal = false }
            Button("Annulla", role: .cancel) {}
        } message: {
            Text("Dopo «Salva» il codice vecchio non vale più: i client collegati all'indirizzo vanno aggiornati con quello nuovo. Il ponte per Claude non va cambiato.")
        }
    }

    @ViewBuilder private var statusRow: some View {
        let listening = status["in_ascolto"] as? Bool ?? false
        let err = status["errore"] as? String
        let savedOn = mcpEnabled(readConfigRoot())
        if let err, !err.isEmpty {
            Label(err, systemImage: "exclamationmark.triangle").foregroundStyle(warningColor)
        } else if listening, let addr = status["indirizzo"] as? String {
            Label(L("In ascolto su %@ · permessi: %@", addr.replacingOccurrences(of: "0.0.0.0", with: L("rete di casa, porta")), mcpLevels.first { $0.key == (status["permessi"] as? String ?? "") }?.title ?? ""),
                  systemImage: "dot.radiowaves.left.and.right").foregroundStyle(.green)
        } else if on && !savedOn {
            Label("Premi «Salva» per accenderlo.", systemImage: "info.circle").foregroundStyle(.secondary)
        } else if on {
            Label("Non in ascolto: il programma lo accende entro pochi secondi dal salvataggio (deve essere aperta l'app).", systemImage: "hourglass")
                .foregroundStyle(.secondary)
        }
    }

    @ViewBuilder private var connectSection: some View {
        Section("Come collegare un assistente") {
            snippet(L("Claude Code (consigliato)"), L("Esegui nel Terminale. Usa il ponte dell'app: il codice di accesso non va scritto da nessuna parte."), bridgeCommand, "ponte")
            snippet("Claude Desktop", L("Aggiungi a ~/Library/Application Support/Claude/claude_desktop_config.json (dentro «mcpServers», se ce ne sono già altri) e riapri Claude."), desktopJSON, "desktop")
            snippet(L("Altri client (indirizzo HTTP)"), L("MCP «streamable HTTP» con il codice di accesso nell'intestazione Authorization. Contiene il codice: non condividerlo."), httpCommand, "http")
        }
    }

    private func snippet(_ title: String, _ line: String, _ text: String, _ id: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(title).font(.headline)
                Spacer()
                Button(copied == id ? L("Copiato") : L("Copia")) { copy(text, id) }
            }
            Text(line).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            Text(id == "http" && !reveal ? text.replacingOccurrences(of: token, with: "•••") : text)
                .font(.caption.monospaced()).textSelection(.enabled)
                .padding(8).frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 6).fill(Color(nsColor: .textBackgroundColor)))
        }
        .padding(.vertical, 2)
    }

    @ViewBuilder private var toolsList: some View {
        let order = ["lettura", "comandi", "completo"]
        let allowed = order.prefix(through: order.firstIndex(of: level) ?? 0)
        let shown = allowed.flatMap { tools[$0] ?? [] }
        if !shown.isEmpty {
            DisclosureGroup("Strumenti disponibili all'assistente (\(shown.count))") {
                ForEach(Array(shown.enumerated()), id: \.offset) { _, t in
                    VStack(alignment: .leading, spacing: 1) {
                        Text(t["nome"] as? String ?? "").font(.callout.monospaced())
                        Text(t["descrizione"] as? String ?? "").font(.caption).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .padding(.vertical, 2)
                }
            }
        }
    }

    private func copy(_ s: String, _ id: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(s, forType: .string)
        copied = id
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { if copied == id { copied = nil } }
    }

    private func readStatus() {
        guard let d = try? Data(contentsOf: Paths.data(".mcp_stato.json")),
              let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { status = [:]; return }
        // stato di un programma che non gira piu': niente «in ascolto»
        if let pid = o["pid"] as? Int, kill(pid_t(pid), 0) != 0 { status = ["ultime": o["ultime"] ?? []]; return }
        status = o
    }

    private func loadTools() {
        runAppScript("server_mcp.py", ["--strumenti"], timeout: 30) { obj in
            if let o = obj as? [String: [[String: Any]]] { tools = o }
        }
    }

    private func shortTime(_ iso: String?) -> String {
        guard let iso, iso.count >= 19 else { return "" }
        let day = String(iso.prefix(10)), time = String(iso.dropFirst(11).prefix(8))
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"
        return day == f.string(from: Date()) ? time : "\(day) \(time)"
    }
}
