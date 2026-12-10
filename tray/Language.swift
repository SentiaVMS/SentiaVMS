//  Language.swift — lingua dell'interfaccia (multilingua).
//
//  - I testi italiani scritti nel codice sono le CHIAVI: l'italiano resta identico e una traduzione mancante si
//    mostra in italiano.
//  - Le traduzioni stanno nel catalogo `lingue/<lingua>.json` (italiano -> lingua), da cui `lingue/genera.py` scrive
//    `Resources/<lingua>.lproj/Localizable.strings` nel pacchetto. Lo stesso catalogo serve al programma Python
//    (`lingua.py`, funzione `t`).
//  - SwiftUI traduce da solo le scritte fisse (`Text("Salva")`, anche con valori dentro: la chiave diventa
//    "Tieni %lld giorni"). I testi passati come variabile (titoli dati a una funzione, voci dei menu AppKit, avvisi)
//    vanno avvolti in `L(...)`.
//  - Impostazione: Generale › «Lingua» = voce `generale.lingua` del config: "sistema" (come il Mac, predefinita),
//    "it" o "en". Vale dalla prossima apertura dell'app; il programma la legge a ogni messaggio.
//  - Prova: aprire l'app con `-AppleLanguages "(en)" -NSShowNonLocalizedStrings YES`: le scritte senza traduzione
//    compaiono in MAIUSCOLO.

import Foundation

/// Testo tradotto nella lingua dell'app (chiave = il testo italiano).
func L(_ s: String) -> String { NSLocalizedString(s, comment: "") }

/// Testo tradotto con valori dentro, come SwiftUI: la chiave ha i segnaposto (%lld per i numeri interi, %@ per i
/// testi), es. `L("Analisi forense… (%lld da classificare)", n)`.
func L(_ s: String, _ args: CVarArg...) -> String { String(format: NSLocalizedString(s, comment: ""), arguments: args) }

/// Stessa parola italiana con due significati (es. «Annulla» = Undo nel menu Modifica, Cancel nei pulsanti): la
/// chiave e' "testo|contesto"; senza traduzione resta il testo italiano.
func L(_ s: String, contesto: String) -> String {
    let k = s + "|" + contesto
    let v = NSLocalizedString(k, comment: "")
    return v == k ? s : v
}

/// Lingue dell'interfaccia: codice e nome scritto nella sua lingua.
let interfaceLanguages: [(code: String, name: String)] = [("it", "Italiano"), ("en", "English")]

/// Voce del config: "sistema", "it" o "en".
func languageSetting(_ root: JNode?) -> String {
    let v = root?.child("generale")?.child("lingua")?.text ?? ""
    return interfaceLanguages.contains { $0.code == v } ? v : "sistema"
}

/// All'avvio, prima di qualsiasi testo: la lingua scelta vale per questa apertura, solo in memoria (dominio degli
/// argomenti: niente scritto nelle preferenze, cosi' una copia di prova con la stessa identita' non cambia la lingua
/// dell'app vera). Un `-AppleLanguages` da riga di comando (prove, catture del manuale) resta piu' forte. "Come il
/// Mac" non tocca niente: decide macOS, e per una lingua non disponibile si usa l'inglese (lingua di riserva del
/// pacchetto).
func applyLanguageSetting() {
    let v = languageSetting(readConfigRoot())
    var args = UserDefaults.standard.volatileDomain(forName: UserDefaults.argumentDomain)
    guard v != "sistema", args["AppleLanguages"] == nil else { return }
    args["AppleLanguages"] = [v]
    UserDefaults.standard.setVolatileDomain(args, forName: UserDefaults.argumentDomain)
}

/// Lingua con cui l'app sta mostrando i testi in questa apertura.
var currentInterfaceLanguage: String { Bundle.main.preferredLocalizations.first ?? "it" }
