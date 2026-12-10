import SwiftUI

/// Filtro nebbia della telecamera (telecamere[i].filtro_nebbia: modalita automatico | acceso | spento, sensibilita 0..1).
/// Il blocco si crea alla prima modifica (senza blocco il servizio usa automatico, 0,5).
struct FogSection: View {
    @ObservedObject var cam: JNode
    @EnvironmentObject var model: SettingsModel
    /// cursore senza blocco nel file: mostra il valore in vigore (0,5) e alla prima modifica crea il blocco
    /// (aprire la scheda non deve scrivere niente, se no compaiono «modifiche non salvate»)
    @StateObject private var loose = JNode(key: "sensibilita", kind: .number, text: "0.5")

    var block: JNode? { cam.child("filtro_nebbia") }

    func ensure() -> JNode {
        if let b = block { return b }
        let b = JNode(key: "filtro_nebbia", kind: .object, children: [
            JNode(key: "modalita", kind: .string, text: "automatico"),
            JNode(key: "sensibilita", kind: .number, text: "0.5")])
        if let i = cam.children.firstIndex(where: { ["giorni_conservazione", "riconoscimento_persone"].contains($0.key) }) {
            cam.children.insert(b, at: i + 1)
        } else { cam.children.append(b) }
        cam.objectWillChange.send(); model.objectWillChange.send()
        return b
    }

    var mode: Binding<String> {
        Binding(get: { block?.child("modalita")?.text ?? "automatico" },
                set: { v in
                    let m = ensure().child("modalita") ?? { let n = JNode(key: "modalita", kind: .string, text: v); ensure().children.append(n); return n }()
                    m.text = v; model.objectWillChange.send()
                })
    }

    var body: some View {
        Section {
            LabeledContent {
                Picker("Filtro nebbia", selection: mode) {
                    Text("Automatico").tag("automatico")
                    Text("Acceso").tag("acceso")
                    Text("Spento").tag("spento")
                }
                .pickerStyle(.segmented).labelsHidden().fixedSize()
            } label: {
                HStack(spacing: 6) { Text("Quando usarlo"); InfoButton(text: helpText("filtro_nebbia", "modalita"), title: L("Filtro nebbia")) }
            }
            if mode.wrappedValue != "spento" {
                if let s = block?.child("sensibilita") {
                    LevelSlider(node: s, spec: sliderSpecs["filtro_nebbia.sensibilita"]!, context: "filtro_nebbia")
                } else {
                    LevelSlider(node: loose, spec: sliderSpecs["filtro_nebbia.sensibilita"]!, context: "filtro_nebbia")
                        .onChange(of: loose.text) { _, v in
                            guard Double(v.replacingOccurrences(of: ",", with: ".")) != 0.5 else { return }
                            let b = ensure()
                            if let n = b.child("sensibilita") { n.text = v } else { b.children.append(JNode(key: "sensibilita", kind: .number, text: v)) }
                            loose.text = "0.5"
                            cam.objectWillChange.send(); model.objectWillChange.send()
                        }
                }
            }
        } header: {
            Text("Filtro nebbia")
        } footer: {
            Text(mode.wrappedValue == "automatico"
                 ? L("Si accende da solo quando c'è nebbia e si spegne quando l'immagine torna limpida.")
                 : mode.wrappedValue == "acceso" ? L("Sempre attivo: utile in una serata di nebbia fitta.")
                 : L("Mai attivo: la nebbia può causare falsi allarmi."))
                .font(.caption).foregroundStyle(.secondary)
        }
    }
}
