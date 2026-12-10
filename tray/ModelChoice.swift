import AppKit
import SwiftUI

// Scelta del modello (10/12, richiesta dell'autore): la seconda verifica e l'assistente possono usare il modello completo
// (piu' accurato, per Mac con molta memoria) o quello leggero (per Mac piu' piccoli). La voce e' `generale.modello`
// («grande» di serie, «piccolo»); cosa vuol dire ogni scelta sta in modelli.json. Si cambia qui (Impostazioni ›
// Generale) e nell'assistente di installazione. Qui il cambio vale SUBITO (scarica_modelli.py --scegli scrive la voce,
// il programma cambia modello da solo, senza riavvii): per questo non passa da «Salva», e con altre modifiche non
// salvate chiede prima di salvarle. Al cambio si chiede se liberare lo spazio del modello non piu' usato (--elimina):
// tolto, per riusarlo va riscaricato; tenuto, si torna indietro senza scaricare niente. Un modello non ancora scaricato
// non si puo' scegliere: il pulsante apre l'assistente, che lo scarica e poi lo sceglie. Il riquadro «Il tuo Mac»
// consiglia il modello in base a memoria, processore e grafica (scarica_modelli.py --stato).

struct ModelChoiceSection: View {
    @EnvironmentObject var model: SettingsModel
    @State private var choices: [InstallChoice] = []
    @State private var advice = MacAdvice()
    @State private var current = ""
    @State private var memoryGB = 0
    @State private var busy = false
    @State private var note: String?
    @State private var missing: InstallChoice?

    private func load() {
        runAppScript("scarica_modelli.py", ["--stato"], timeout: 60) { obj in
            guard let d = obj as? [String: Any] else { return }
            memoryGB = d["memoria_gb"] as? Int ?? 0
            choices = InstallChoice.list(d)
            advice = MacAdvice(d)
            current = d["scelta"] as? String ?? ""
        }
    }

    private func pick(_ c: InstallChoice) {
        guard c.memoryOK, c.id != current, !busy else { return }
        note = nil
        guard c.installed else { missing = c; return }
        missing = nil
        if model.dirty { note = L("Prima salva (o annulla) le modifiche in sospeso: il cambio di modello vale subito."); return }
        let old = choices.first { $0.id == current }
        let a = NSAlert()
        a.messageText = L("Passare a «%@»?", c.title)
        a.informativeText = L("Il cambio vale subito, senza riavviare niente: il modello nuovo si carica al primo evento o alla prima chat. Tutte le altre impostazioni restano uguali.")
            + (old.map { "\n\n" + L("«%@» non servirà più e occupa %@ sul disco. Se liberi lo spazio, per tornare a usarlo andrà scaricato di nuovo; se lo tieni potrai tornare indietro quando vuoi senza scaricare niente.", $0.title, installSize($0.bytes)) } ?? "")
        a.addButton(withTitle: L("Passa e tieni l'altro modello"))
        if old != nil { a.addButton(withTitle: L("Passa e libera spazio")) }
        a.addButton(withTitle: L("Annulla"))
        let r = a.runModal()
        let free = old != nil && r == .alertSecondButtonReturn
        guard r == .alertFirstButtonReturn || free else { return }
        busy = true
        runAppScript("scarica_modelli.py", ["--scegli", c.id], timeout: 60) { obj in
            let d = obj as? [String: Any]
            if d?["scelta"] as? String == nil {
                busy = false
                note = d?["errore"] as? String ?? scriptErrorText("scarica_modelli.py") ?? L("Non riesco a salvare la scelta del modello.")
                return
            }
            current = c.id
            guard free, let o = old else { busy = false; note = L("Ora SentiaVMS usa «%@».", c.title); load(); return }
            runAppScript("scarica_modelli.py", ["--elimina", o.id], timeout: 300) { obj in
                busy = false
                let e = obj as? [String: Any]
                note = (e?["errore"] as? String)
                    ?? L("Ora SentiaVMS usa «%@». Spazio liberato: %@.", c.title, installSize((e?["byte"] as? NSNumber)?.int64Value ?? 0))
                load()
            }
        }
    }

    var body: some View {
        if choices.count > 1 {
            Section {
                MacAdviceBox(advice: advice)
                ForEach(choices) { c in
                    let on = current == c.id
                    Button { pick(c) } label: {
                        HStack(alignment: .top, spacing: 10) {
                            Image(systemName: on ? "largecircle.fill.circle" : "circle")
                                .foregroundStyle(c.memoryOK ? Color.accentColor : Color.secondary)
                            VStack(alignment: .leading, spacing: 2) {
                                HStack {
                                    Text(verbatim: c.title)
                                    if advice.choice == c.id {
                                        Text("consigliato per questo Mac").font(.caption).padding(.horizontal, 6).padding(.vertical, 1)
                                            .background(Capsule().fill(Color.accentColor.opacity(0.25)))
                                    }
                                    Spacer()
                                    Text(on ? L("in uso") : c.installed ? L("già su questo Mac") : L("da scaricare: %@", installSize(c.bytes)))
                                        .font(.caption).foregroundStyle(.secondary)
                                }
                                Text(verbatim: c.text).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                                if !c.memoryOK {
                                    Text(L("Serve un Mac con almeno %lld GB di memoria: questo ne ha %lld.", c.memoryMac, memoryGB))
                                        .font(.caption).foregroundStyle(warningColor)
                                }
                            }
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain).disabled(!c.memoryOK || busy)
                }
                if let m = missing {
                    HStack {
                        Text(L("«%@» non è su questo Mac: va scaricato (%@). Finito il download SentiaVMS passa da sola a quel modello.", m.title, installSize(m.bytes)))
                            .font(.caption).fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        Button("Scarica…") {
                            (NSApp.delegate as? App)?.openInstallFor(choice: m.id)
                            missing = nil
                        }
                    }
                }
                if busy { ProgressView().controlSize(.small) }
                if let n = note { Text(verbatim: n).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
            } header: {
                HStack(spacing: 6) {
                    Text("Modello")
                    InfoButton(text: helpTexts["modello_scelta"], title: L("Modello"))
                }
            }
            .onAppear(perform: load)
            .onReceive(NotificationCenter.default.publisher(for: NSWindow.didBecomeKeyNotification)) { _ in if !busy { load() } }
        } else {
            Color.clear.frame(height: 0).onAppear(perform: load)
        }
    }
}
