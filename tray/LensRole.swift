import AppKit
import SwiftUI

// Ruolo degli obiettivi di una telecamera a piu' obiettivi (26/11, richiesta dell'autore; servizio: dettaglio.py).
// Un obiettivo «principale» fa l'analisi; l'altro diventa da solo «dettaglio»: nessuna analisi propria, a ogni evento
// del principale registra uno spezzone con gli stessi secondi prima e dopo (EVENTS/DETTAGLIO). Senza ruolo i due
// obiettivi sono indipendenti, come due telecamere separate. Nel file: voce «ruolo» dell'obiettivo.

let lensRoles: [(key: String, title: String)] = [("", L("Indipendente")), ("principale", L("Principale")), ("dettaglio", L("Dettaglio"))]

func lensRole(_ cam: JNode) -> String {
    let r = cam.child("ruolo")?.text ?? ""
    return ["principale", "dettaglio"].contains(r) ? r : ""
}

/// Gli altri obiettivi della stessa telecamera fisica.
func lensSiblings(_ cam: JNode, in cams: [JNode]) -> [JNode] {
    guard cameraLens(cam) != nil else { return [] }
    let base = cameraBaseName(cam.child("nome")?.text ?? "")
    return cams.filter { $0 !== cam && cameraLens($0) != nil && cameraBaseName($0.child("nome")?.text ?? "") == base }
}

/// Obiettivo di dettaglio con un principale nella stessa telecamera: il principale (che fa l'analisi), altrimenti nil.
func detailPrincipal(_ cam: JNode, in cams: [JNode]) -> JNode? {
    guard lensRole(cam) == "dettaglio" else { return nil }
    return lensSiblings(cam, in: cams).first { lensRole($0) == "principale" }
}

func setLensRole(_ cam: JNode, _ role: String) {
    if role.isEmpty {
        cam.children.removeAll { $0.key == "ruolo" }
    } else if let n = cam.child("ruolo"), n.kind == .string {
        n.text = role
    } else {
        cam.children.removeAll { $0.key == "ruolo" }
        let n = JNode(key: "ruolo", kind: .string, text: role)
        let after = ["posizione", "url", "nome"].compactMap { k in cam.children.firstIndex { $0.key == k } }.first
        if let i = after { cam.children.insert(n, at: i + 1) } else { cam.children.append(n) }
    }
    cam.objectWillChange.send()
}

/// Nome breve di un obiettivo per i testi: «Inferiore · teleobiettivo motorizzato».
func lensShortName(_ c: JNode) -> String {
    guard let l = cameraLens(c) else { return cameraName(c) }
    return (l.word.isEmpty ? l.name.replacingOccurrences(of: "Obiettivo ", with: "") : l.word).capitalized
}

struct LensRoleSection: View {
    @ObservedObject var cam: JNode
    @EnvironmentObject var model: SettingsModel
    var cams: [JNode] { model.cameras?.children ?? [] }

    var body: some View {
        let sib = lensSiblings(cam, in: cams)
        if !sib.isEmpty {
            Section {
                Picker(selection: Binding(get: { lensRole(cam) }, set: { apply($0, sib) })) {
                    ForEach(lensRoles, id: \.key) { Text($0.title).tag($0.key) }
                } label: {
                    HStack(spacing: 6) {
                        Text("Compito dell'obiettivo")
                        InfoButton(text: L("Principale: l'obiettivo che analizza le immagini (persone, veicoli, accecamento). L'altro diventa da solo «dettaglio»: non analizza, ma a ogni evento del principale registra anche lui uno spezzone, con gli stessi secondi prima e dopo. Utile con un obiettivo grandangolare che vede tutta la scena e un teleobiettivo puntato su un passaggio obbligato (cancello, porta): il volto e la targa vengono più grandi e servono all'analisi forense. Indipendente: i due obiettivi funzionano come due telecamere separate."), title: L("Compito dell'obiettivo"))
                    }
                }
                .pickerStyle(.segmented)
                Text(explanation(sib)).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            } header: { Text("Obiettivi") }
        }
    }

    func explanation(_ sib: [JNode]) -> String {
        let other = sib.map(lensShortName).joined(separator: ", ")
        switch lensRole(cam) {
        case "principale":
            return L("Questo obiettivo fa l'analisi. A ogni evento registra anche uno spezzone di dettaglio dall'obiettivo %@, con gli stessi secondi prima e dopo (cartella DETTAGLIO accanto agli eventi). Con «Estraneo nella proprietà» su Telegram arriva anche il dettaglio.", other)
        case "dettaglio":
            if detailPrincipal(cam, in: cams) != nil {
                return L("Lascialo puntato su un passaggio obbligato (cancello, porta): volto e targa vengono più grandi.")
            }
            return L("Nessun obiettivo principale in questa telecamera: scegli «Principale» sull'altro obiettivo, altrimenti questo funziona come indipendente.")
        default:
            return L("I due obiettivi funzionano come due telecamere separate, ognuno con le sue impostazioni.")
        }
    }

    func apply(_ role: String, _ sib: [JNode]) {
        setLensRole(cam, role)
        switch role {
        case "principale": sib.forEach { setLensRole($0, "dettaglio") }
        case "dettaglio": if sib.count == 1 { setLensRole(sib[0], "principale") }
        default: sib.forEach { setLensRole($0, "") }
        }
        model.objectWillChange.send()
    }
}

/// Avviso in testa alla scheda dell'obiettivo di dettaglio: le sezioni dell'analisi non si mostrano (le fa il
/// principale); il pulsante apre la scheda del principale.
struct DetailLensBanner: View {
    let principal: JNode
    @EnvironmentObject var model: SettingsModel
    var body: some View {
        Section {
            Label("Obiettivo di dettaglio: nessuna analisi propria. Riconoscimento, protezione, aree e notifiche si impostano sull'obiettivo \(lensShortName(principal)), che fa l'analisi per tutta la telecamera; questo registra uno spezzone a ogni suo evento.",
                  systemImage: "scope")
                .font(.callout).foregroundStyle(.secondary)
            HStack {
                Spacer()
                Button("Apri l'obiettivo \(lensShortName(principal))") { model.selection = "cam:" + principal.id.uuidString }
            }
        }
    }
}
