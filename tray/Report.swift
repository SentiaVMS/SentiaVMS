import AppKit
import SwiftUI

/// «Segnala un problema…»: l'utente descrive cosa non va e preme «Invia». segnalazione.py prepara un file con i dati
/// per l'analisi (registri, errori con la sequenza delle chiamate, impostazioni senza password e senza nomi) e lo manda
/// al servizio delle segnalazioni, che lo salva in un repository privato. Nessuna pagina web da usare.
final class ReportModel: ObservableObject {
    enum Phase { case describe, sending, sent, failed }
    @Published var what = ""
    @Published var doing = ""
    @Published var attach = true
    @Published var phase = Phase.describe
    @Published var preparing = false
    @Published var code = ""
    @Published var failure = ""
    /// file gia' preparato (anteprima o invio non riuscito): si rimanda lo stesso
    var prepared: [String: Any]?
    private var preparedKey = ""

    private var key: String { "\(what)\u{1}\(doing)\u{1}\(attach)" }
    var canSend: Bool { what.trimmingCharacters(in: .whitespacesAndNewlines).count >= 5 && phase == .describe && !preparing }

    func reset() {
        what = ""; doing = ""; attach = true; phase = .describe; preparing = false
        code = ""; failure = ""; prepared = nil; preparedKey = ""
    }

    private var request: [String: Any] { ["descrizione": what, "passi": doing, "allega": attach] }

    /// «Guarda cosa viene inviato»: prepara il file senza inviarlo e lo mostra nel Finder
    func preview() {
        if let f = prepared?["file"] as? String, preparedKey == key { return reveal(f) }
        preparing = true
        let k = key
        runAppScriptInput("segnalazione.py", ["--crea"], input: request, timeout: 120) { [weak self] r in
            guard let self else { return }
            self.preparing = false
            guard let r, let f = r["file"] as? String else { return }
            self.prepared = r; self.preparedKey = k
            self.reveal(f)
        }
    }

    func reveal(_ f: String) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: f)]) }

    func send() {
        phase = .sending; failure = ""
        let input: [String: Any]
        if let p = prepared, preparedKey == key {
            input = ["file": p["file"] ?? "", "titolo": p["titolo"] ?? "", "corpo": p["corpo"] ?? ""]
        } else { input = request }
        let k = key
        runAppScriptInput("segnalazione.py", ["--invia"], input: input, timeout: 200) { [weak self] r in
            guard let self else { return }
            if let r, r["file"] != nil || r["corpo"] != nil { self.prepared = r; self.preparedKey = k }
            if r?["inviata"] as? Bool == true {
                self.code = r?["codice"] as? String ?? ""
                self.phase = .sent
                return
            }
            switch r?["errore"] as? String {
            case "rete": self.failure = L("Il Mac non riesce a raggiungere il servizio delle segnalazioni. Controlla la connessione a internet e riprova.")
            case "troppe": self.failure = L("Hai inviato diverse segnalazioni in poco tempo. Aspetta un minuto e riprova.")
            default: self.failure = L("Il servizio delle segnalazioni in questo momento non risponde. Riprova più tardi.")
            }
            self.phase = .failed
        }
    }
}

struct ReportView: View {
    @ObservedObject var model: ReportModel
    var close: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Segnala un problema").font(.title2.weight(.semibold))
                Text("Raccontaci cosa non va: la segnalazione arriva a chi sviluppa SentiaVMS, insieme ai dati che servono a capire il problema.")
                    .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            .padding(20)
            Divider()
            Group {
                switch model.phase {
                case .describe: ScrollView { describeStep }
                case .sending: centered {
                    ProgressView()
                    Text("Invio la segnalazione…").foregroundStyle(.secondary)
                }
                case .sent: centered {
                    Image(systemName: "checkmark.circle.fill").font(.system(size: 44)).foregroundStyle(.green)
                    Text("Segnalazione inviata. Grazie!").font(.title3.weight(.semibold))
                    Text("La esamineremo il prima possibile.").foregroundStyle(.secondary)
                    if !model.code.isEmpty {
                        Text("Codice della segnalazione: \(model.code)").font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                    }
                }
                case .failed: centered {
                    Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 40)).foregroundStyle(.orange)
                    Text("La segnalazione non è stata inviata").font(.title3.weight(.semibold))
                    Text(model.failure).foregroundStyle(.secondary).multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true).frame(maxWidth: 460)
                    Text("Quello che hai scritto resta qui: puoi riprovare quando vuoi.").font(.caption).foregroundStyle(.secondary)
                }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            Divider()
            HStack {
                switch model.phase {
                case .describe:
                    Button("Annulla", action: close).keyboardShortcut(.cancelAction)
                    Spacer()
                    Button("Invia") { model.send() }.keyboardShortcut(.defaultAction).disabled(!model.canSend)
                case .sending:
                    Spacer()
                case .sent:
                    Spacer()
                    Button("Chiudi", action: close).keyboardShortcut(.defaultAction)
                case .failed:
                    Button("Chiudi", action: close).keyboardShortcut(.cancelAction)
                    Spacer()
                    Button("Modifica") { model.phase = .describe }
                    Button("Riprova") { model.send() }.keyboardShortcut(.defaultAction)
                }
            }
            .padding(16)
        }
        .frame(width: 620, height: 560)
    }

    private func centered<C: View>(@ViewBuilder _ c: () -> C) -> some View {
        VStack(spacing: 12) { c() }.padding(30).frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var describeStep: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Cosa non funziona?").font(.headline)
            Text("Quello che scrivi qui parte così com'è: non metterci nomi o altri dati personali.")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            TextEditor(text: $model.what).font(.body).frame(height: 110)
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(.quaternary))
            Text("Cosa stavi facendo quando è successo? (facoltativo)").font(.headline)
            TextEditor(text: $model.doing).font(.body).frame(height: 80)
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(.quaternary))
            Toggle(isOn: $model.attach) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Aggiungi i dati per l'analisi")
                    Text("Le ultime righe dei registri, gli errori del programma, la versione dell'app e del Mac e le impostazioni. Password, codici, nomi di telecamere, persone, veicoli e dispositivi, targhe, indirizzi e posizione della casa, il nome del Mac e il tuo nome utente vengono tolti. Nessuna immagine o filmato.")
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            .toggleStyle(.checkbox)
            HStack(spacing: 8) {
                Button("Guarda cosa viene inviato") { model.preview() }.buttonStyle(.link)
                    .disabled(model.what.trimmingCharacters(in: .whitespacesAndNewlines).count < 5 || model.preparing)
                if model.preparing { ProgressView().controlSize(.small) }
            }
            Text("La segnalazione non è pubblica: la legge solo chi sviluppa l'app.")
                .font(.caption).foregroundStyle(.secondary)
        }
        .padding(20)
    }
}

final class ReportController: NSObject, NSWindowDelegate {
    let model = ReportModel()
    var window: NSWindow?

    func show() {
        if window == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 620, height: 560), styleMask: [.titled, .closable],
                             backing: .buffered, defer: false)
            w.title = L("Segnala un problema")
            w.isReleasedWhenClosed = false
            w.delegate = self
            w.contentViewController = NSHostingController(rootView: ReportView(model: model) { [weak self] in self?.window?.close() })
            w.center()
            window = w
        }
        NSApp.setActivationPolicy(.regular)
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func windowWillClose(_ n: Notification) {
        // la prossima segnalazione riparte vuota
        DispatchQueue.main.async { [weak self] in self?.model.reset() }
        updateActivationPolicy(closing: n.object as? NSWindow)
    }
}
