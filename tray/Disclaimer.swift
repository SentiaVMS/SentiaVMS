// Avvertenze legali e uso responsabile (10/12): DISCLAIMER.md (inglese) e DISCLAIMER.it.md (italiano), alla radice dei
// sorgenti e, nel pacchetto, in Contents/Resources (pacchetto.sh). L'assistente di installazione le mostra in un passo a
// parte (InstallModel.Step.disclaimer) e chiede due spunte distinte: la lettura e l'accettazione, e l'approvazione
// specifica di «nessuna garanzia, limitazione di responsabilita' e manleva». Senza l'accettazione della versione
// attuale la sorveglianza non parte (App.ensureService).
//
// VERSIONE DELLE AVVERTENZE: e' l'impronta SHA-256 dei due file insieme (inglese + italiano), calcolata a ogni avvio.
// Non c'e' nessun numero da alzare a mano: basta cambiare una virgola in uno dei due file e, alla prima apertura della
// versione nuova dell'app, le avvertenze vanno accettate di nuovo (anche da chi aggiorna). Cambiare lingua all'app non
// le richiede di nuovo, perche' l'impronta e' sui due file insieme.
// L'accettazione si registra in <dati>/.avvertenze.json: {impronta, data_testo, accettate, lingua, versione_app}
// (file a parte da .installazione.json, che InstallController.markSetupDone riscrive per intero).
import AppKit
import CryptoKit
import SwiftUI

enum Disclaimer {
    static let files = ["DISCLAIMER.md", "DISCLAIMER.it.md"]
    private static var record: URL { Paths.data(".avvertenze.json") }
    /// Indirizzo pubblico delle avvertenze: ripiego quando i file non si trovano (app costruita a mano senza copiarli).
    static let onlineURL = "https://github.com/SentiaVMS/SentiaVMS/blob/main/DISCLAIMER.md"

    /// Il file: nell'app in Resources; nei sorgenti nella cartella del codice o in quella sopra (copie di prova).
    static func url(_ name: String) -> URL? {
        let dirs = Paths.inApp ? [Paths.resources] : [Paths.code, Paths.code.deletingLastPathComponent(), Paths.resources]
        return dirs.map { $0.appendingPathComponent(name) }.first { FileManager.default.fileExists(atPath: $0.path) }
    }

    /// Impronta dei due file insieme; «senza-file» se non se ne trova nemmeno uno.
    static let fingerprint: String = {
        var data = Data()
        for f in files { if let u = url(f), let d = try? Data(contentsOf: u) { data.append(d); data.append(0) } }
        guard !data.isEmpty else { return "senza-file" }
        return SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }()

    /// Testo nella lingua dell'app: italiano se l'app e' in italiano, altrimenti inglese (la versione che prevale).
    static var text: String {
        let it = currentInterfaceLanguage.hasPrefix("it")
        let order = it ? ["DISCLAIMER.it.md", "DISCLAIMER.md"] : ["DISCLAIMER.md", "DISCLAIMER.it.md"]
        for f in order { if let u = url(f), let t = try? String(contentsOf: u, encoding: .utf8), !t.isEmpty { return t } }
        return L("Le avvertenze legali non si trovano in questa copia dell'app. Leggile qui prima di continuare: %@", onlineURL)
    }

    /// Riga della data («Ultimo aggiornamento: …» / «Last updated: …»), senza gli asterischi.
    static var dateLine: String {
        text.split(separator: "\n").map(String.init).first { $0.hasPrefix("*") && $0.hasSuffix("*") && $0.count < 80 }?
            .trimmingCharacters(in: CharacterSet(charactersIn: "* ")) ?? ""
    }

    private static var saved: [String: Any]? {
        guard let d = try? Data(contentsOf: record) else { return nil }
        return try? JSONSerialization.jsonObject(with: d) as? [String: Any]
    }
    /// Accettate in questa versione del testo?
    static var accepted: Bool { saved?["impronta"] as? String == fingerprint }
    /// Data in cui sono state accettate l'ultima volta (anche una versione precedente), da mostrare.
    static var acceptedOn: String? { saved?["accettate"] as? String }
    /// La sorveglianza non parte finche' l'app installata non ha l'accettazione della versione attuale. Le copie di prova
    /// e lo sviluppo (fuori dall'app) non sono bloccati.
    static var blocking: Bool { Paths.inApp && !accepted }

    static func accept() {
        let v = (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "sviluppo"
        let j: [String: Any] = ["impronta": fingerprint, "data_testo": dateLine, "lingua": currentInterfaceLanguage,
                                "accettate": ISO8601DateFormatter().string(from: Date()), "versione_app": v]
        try? FileManager.default.createDirectory(at: Paths.data, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        if let d = try? JSONSerialization.data(withJSONObject: j, options: [.prettyPrinted, .sortedKeys]) {
            try? d.write(to: record, options: .atomic)
        }
    }

    // MARK: testo in blocchi (titoli, paragrafi, elenchi), per mostrarlo senza una pagina web
    enum Kind { case title, heading, paragraph, bullet }
    struct Block { let kind: Kind; let text: String }

    static func blocks(_ s: String) -> [Block] {
        var out: [Block] = [], para: [String] = []
        func flush() { if !para.isEmpty { out.append(Block(kind: .paragraph, text: para.joined(separator: " "))); para = [] } }
        for raw in s.components(separatedBy: "\n") {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.isEmpty { flush(); continue }
            if line.hasPrefix("# ") { flush(); out.append(Block(kind: .title, text: String(line.dropFirst(2)))) }
            else if line.hasPrefix("## ") { flush(); out.append(Block(kind: .heading, text: String(line.dropFirst(3)))) }
            else if line.hasPrefix("- ") { flush(); out.append(Block(kind: .bullet, text: String(line.dropFirst(2)))) }
            else { para.append(line) }
        }
        flush()
        return out
    }

    /// Grassetto, corsivo e collegamenti del testo (gia' nella sua lingua: mai ripassato dalla traduzione).
    static func inline(_ s: String) -> AttributedString {
        (try? AttributedString(markdown: s, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(s)
    }
}

/// Il testo delle avvertenze, a blocchi.
struct DisclaimerTextView: View {
    let text: String
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(Array(Disclaimer.blocks(text).enumerated()), id: \.offset) { _, b in
                switch b.kind {
                case .title: Text(Disclaimer.inline(b.text)).font(.title3.weight(.semibold))
                case .heading: Text(Disclaimer.inline(b.text)).font(.headline).padding(.top, 6)
                case .paragraph: Text(Disclaimer.inline(b.text)).fixedSize(horizontal: false, vertical: true)
                case .bullet:
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(verbatim: "•")
                        Text(Disclaimer.inline(b.text)).fixedSize(horizontal: false, vertical: true)
                    }.padding(.leading, 8)
                }
            }
        }
        .textSelection(.enabled)
    }
}

/// Aiuto › «Avvertenze legali»: il testo da rileggere quando si vuole, con la data dell'accettazione.
final class DisclaimerWindowController: NSObject, NSWindowDelegate {
    var window: NSWindow?

    func show() {
        if window == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 680, height: 640), styleMask: [.titled, .closable, .resizable],
                             backing: .buffered, defer: false)
            w.title = L("Avvertenze legali")
            w.isReleasedWhenClosed = false
            w.delegate = self
            w.contentViewController = NSHostingController(rootView: DisclaimerWindowView())
            w.center()
            window = w
        }
        NSApp.setActivationPolicy(.regular)
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func windowWillClose(_ n: Notification) { updateActivationPolicy(closing: n.object as? NSWindow) }
}

struct DisclaimerWindowView: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView { DisclaimerTextView(text: Disclaimer.text).padding(24).frame(maxWidth: .infinity, alignment: .leading) }
            Divider()
            HStack {
                if Disclaimer.accepted, let d = Disclaimer.acceptedOn, let date = ISO8601DateFormatter().date(from: d) {
                    Text(verbatim: L("Accettate il %@.", date.formatted(date: .long, time: .shortened))).foregroundStyle(.secondary)
                } else if Paths.inApp {
                    Text("Non ancora accettate in questa versione: te le chiede l'assistente di installazione.").foregroundStyle(.secondary)
                }
                Spacer()
            }
            .padding(.horizontal, 24).padding(.vertical, 12)
        }
        .frame(minWidth: 520, minHeight: 420)
    }
}
