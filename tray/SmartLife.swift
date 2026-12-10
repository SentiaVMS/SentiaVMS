import SwiftUI

/// Collegamento al canale Smart Life (smartlife.py): stato, accesso con QR code da inquadrare con l'app, scollega.
/// Il codice utente e' in config (smart_life.codice_utente) e va salvato prima dell'accesso.
struct SmartLifePanel: View {
    @EnvironmentObject var model: SettingsModel
    @State private var state: [String: Any] = [:]
    @State private var checking = false
    @State private var qr: NSImage?
    @State private var logging = false
    @State private var process: Process?
    @State private var message: String?

    var linked: Bool { (state["collegato"] as? Bool) ?? false }
    var hasLogin: Bool { (state["accesso"] as? Bool) ?? false }

    var statusText: String {
        if checking { return L("Verifica del collegamento…") }
        if state.isEmpty { return L("Stato non letto.") }
        if (state["codice_utente"] as? Bool) == false { return L("Inserisci il codice utente e salva, poi premi \"Collega con QR code\".") }
        if !hasLogin { return L("Non collegato: premi \"Collega con QR code\" e inquadralo con l'app Smart Life.") }
        if linked {
            let cams = (state["camere"] as? [String]) ?? []
            return L("Collegato: %@ dispositivi nel tuo account", "\(state["dispositivi"] ?? 0)") + (cams.isEmpty ? "." : L("; camere: %@.", cams.joined(separator: ", ")))
        }
        return L("Accesso fatto ma il cloud non risponde: %@. Se persiste, ricollega con il QR code.", (state["errore"] as? String) ?? L("errore sconosciuto"))
    }

    var body: some View {
        Section {
            Label(statusText, systemImage: linked ? "checkmark.circle" : "exclamationmark.triangle")
                .font(.caption).foregroundStyle(linked ? Color.secondary : Color.orange)
            HStack {
                Button { startLogin() } label: { Label(hasLogin ? L("Ricollega con QR code") : L("Collega con QR code"), systemImage: "qrcode") }
                    .disabled(logging || checking)
                Button("Verifica collegamento") { refresh() }.disabled(logging || checking)
                if hasLogin {
                    Button("Scollega", role: .destructive) { run(["--scollega"]) { text in parse(text) } }
                        .disabled(logging || checking)
                }
                if checking { ProgressView().controlSize(.small) }
            }
        } header: { Text("Collegamento") } footer: {
            Text("L'accesso si fa una volta sola: le credenziali si rinnovano da sole. Il servizio di sorveglianza non usa Smart Life: serve solo per provare gli eventi delle telecamere. Se il collegamento si perde, qui si ricollega con il QR code.")
                .font(.caption).foregroundStyle(.secondary)
        }
        .onAppear { refresh() }
        .sheet(isPresented: $logging) { qrSheet }
        .alert("Smart Life", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) {
            Button("OK", role: .cancel) { message = nil }
        } message: { Text(message ?? "") }
    }

    var qrSheet: some View {
        VStack(spacing: 14) {
            Text("Collega Smart Life").font(.headline)
            if let qr {
                Image(nsImage: qr).interpolation(.none).resizable().frame(width: 260, height: 260)
                Text("Apri l'app Smart Life, tocca l'icona di scansione in alto a destra e inquadra questo codice, poi conferma l'accesso nell'app.")
                    .font(.callout).multilineTextAlignment(.center).frame(width: 300)
            } else {
                ProgressView()
                Text("Richiesta del QR code…").font(.callout)
            }
            Button("Annulla") {
                process?.terminate(); logging = false
                // interrotto prima della fine: il QR code scritto da smartlife.py non resta nella cartella del programma
                try? FileManager.default.removeItem(at: Paths.data("smartlife_qr.png"))
            }
        }
        .padding(24)
    }

    func refresh() {
        checking = true
        run(["--stato"]) { text in checking = false; parse(text) }
    }

    func parse(_ text: String) {
        let line = text.split(separator: "\n").last(where: { $0.hasPrefix("{") }).map(String.init) ?? ""
        if let d = line.data(using: .utf8), let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] {
            state = o
        } else if !text.isEmpty {
            message = text
        }
    }

    func startLogin() {
        if model.dirty {
            // smartlife.py legge il codice utente dal file: serve salvare, ma tutte le modifiche in sospeso vanno con lui
            let a = NSAlert()
            a.messageText = L("Ci sono modifiche non salvate")
            a.informativeText = L("Per collegare Smart Life le salvo tutte, anche quelle delle altre pagine.")
            a.addButton(withTitle: L("Salva e collega"))
            a.addButton(withTitle: L("Annulla"))
            guard a.runModal() == .alertFirstButtonReturn else { return }
            do { try model.save() } catch { message = "\(error)"; return }
        }
        qr = nil
        logging = true
        let p = Process()
        p.executableURL = Paths.python
        p.arguments = ["-I", Paths.script("smartlife.py").path, "--accesso"]
        let out = Pipe()
        p.standardOutput = out; p.standardError = out
        process = p
        DispatchQueue.global().async {
            do { try p.run() } catch {
                DispatchQueue.main.async { logging = false; message = "\(error)" }
                return
            }
            var result = ""
            var buffer = ""
            let h = out.fileHandleForReading
            while true {
                let chunk = h.availableData
                if chunk.isEmpty { break }
                buffer += String(decoding: chunk, as: UTF8.self)
                while let r = buffer.range(of: "\n") {
                    let line = String(buffer[..<r.lowerBound]); buffer.removeSubrange(..<r.upperBound)
                    if line.hasPrefix("QR "), let img = NSImage(contentsOfFile: String(line.dropFirst(3))) {
                        DispatchQueue.main.async { qr = img }
                    } else if line == "OK" || line.hasPrefix("ERRORE") {
                        result = line
                    }
                }
            }
            p.waitUntilExit()
            DispatchQueue.main.async {
                logging = false
                if result == "OK" {
                    message = L("Smart Life collegato.")
                } else if !result.isEmpty {
                    message = String(result.dropFirst(7))
                }
                refresh()
            }
        }
    }

    func run(_ args: [String], done: @escaping (String) -> Void) {
        DispatchQueue.global().async {
            let p = Process()
            p.executableURL = Paths.python
            p.arguments = ["-I", Paths.script("smartlife.py").path] + args
            let out = Pipe()
            p.standardOutput = out; p.standardError = out
            var text = ""
            do {
                try p.run()
                text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                p.waitUntilExit()
            } catch { text = "\(error)" }
            DispatchQueue.main.async { done(text) }
        }
    }
}
