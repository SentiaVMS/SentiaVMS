[English](README.md) | **Italiano**

# SentiaVMS

**Videosorveglianza di casa che gira tutta sul tuo Mac.** SentiaVMS legge le telecamere dalla rete di casa,
riconosce persone, veicoli e animali con modelli di intelligenza artificiale eseguiti sul Mac e ti avvisa solo
quando serve: un estraneo dentro la proprietà, o una telecamera accecata. Il riconoscimento avviene sul Mac e nulla
viene inviato al progetto o al cloud di un produttore. Foto e spezzoni escono dal Mac solo negli avvisi che configuri
tu (Telegram, Alexa). Nessun abbonamento.

L'app e il manuale sono in italiano e in inglese: la lingua si sceglie in Impostazioni › Generale › Lingua.

🌐 **[Sito](https://sentiavms.github.io/it/)** ·
📘 **[Manuale utente (PDF)](manuale/SentiaVMS_Manuale.pdf)** ([English](manuale/en/SentiaVMS_Manual.pdf)) ·
⬇️ **[Scarica SentiaVMS](../../releases)** ·
🐞 [Segnala un problema](#problemi-e-segnalazioni) · 💛 [Sostieni il progetto](#sostenere-il-progetto)

> ⚖️ **Prima di usare SentiaVMS leggi le [Avvertenze legali e uso responsabile](DISCLAIMER.it.md): sei tu il solo
> responsabile di usarlo nel rispetto della legge.**

![Come funziona SentiaVMS: dalle telecamere agli avvisi, tutto sul Mac](manuale/illustrazioni/come_funziona.png)

## Cosa fa

| | |
|---|---|
| **Telecamere in rete locale** | RTSP e ONVIF di oltre 40 marche (Hikvision, Dahua, Reolink, TP-Link Tapo, EZVIZ, Tuya / Smart Life, Foscam, Imou, Axis…), senza passare dal cloud del produttore. Ricerca automatica delle telecamere in rete. |
| **Avvisi solo per ciò che conta** | «Estraneo nella proprietà»: una persona confermata da una seconda verifica, dentro un'area che disegni tu, e non riconosciuta come familiare. «Telecamera accecata o oscurata». |
| **Dove arrivano** | Telegram (foto, filmato e pulsanti), annunci sugli Echo di Alexa, centrale d'allarme Tuya, automazioni con luci e prese Tuya e Shelly. |
| **Impara chi è di casa** | Familiari, vicini, veicoli (anche dalla targa) e animali che classifichi non fanno più scattare avvisi inutili. Prima di classificare persone esterne alla famiglia leggi le [avvertenze](DISCLAIMER.it.md#riconoscere-le-persone-volti-aspetto-nomi-e-abitudini). |
| **Analisi forense** | Archivio di persone, veicoli, animali e oggetti; abitudini e giornate fuori dal solito; spezzoni da conservare. |
| **Assistente** | Una chat nell'app, che gira tutta sul tuo Mac. Chiedi di eventi, persone e veicoli e risponde con tabelle, grafici, immagini e filmati. Chiedigli di aprire una pagina («apri la pagina delle persone») e la apre. Tienilo di lato a qualsiasi pagina con il pulsante **Assistente**: sa cosa stai guardando, quindi puoi dire «accendi questa telecamera» o «alza questa soglia». Può anche classificare, accendere e spegnere telecamere e cambiare impostazioni al posto tuo, e conosce il manuale. |
| **Simulazione di presenza** | Luci Shelly accese e spente la sera, in modo diverso ogni giorno. |
| **Server MCP** | Collega Claude o un altro assistente AI ai dati della sorveglianza, con permessi che scegli tu. |

## Cosa serve

| | |
|---|---|
| Mac | Processore Apple (M1 o successivi) |
| Memoria | **24 GB o più** con il modello leggero (32 GB per usare anche l'assistente in chat); **96 GB o più** con il modello completo, il più accurato, che ne occupa circa 60 |
| macOS | 14 o successivo |
| Spazio su disco | Circa 12 GB per i modelli con il modello leggero, circa 62 GB con quello completo, più le registrazioni |
| Telecamere | Almeno una telecamera IP raggiungibile nella rete di casa (RTSP / ONVIF) |

## Installazione

1. Scarica `SentiaVMS.dmg` dalla pagina [Releases](../../releases), aprilo e trascina SentiaVMS nella cartella
   Applicazioni (dentro c'è anche «Inizia da qui», la guida illustrata di questi passi, in italiano e in inglese).
   Aspetta che la copia finisca.
2. Apri SentiaVMS. **La prima volta macOS la blocca**: SentiaVMS è gratuita e non ha la firma a pagamento di Apple.
   Premi «Fine», poi Impostazioni di Sistema › Privacy e sicurezza › **Apri comunque**. Riapri SentiaVMS e premi
   «Apri». Si fa una volta sola.
3. L'assistente di installazione controlla il Mac, chiede l'unico permesso necessario (vedere le telecamere sulla rete
   di casa) e scarica i modelli di riconoscimento (circa 12 GB con il modello leggero, circa 62 GB con quello completo) direttamente dai loro distributori. Il download si
   può interrompere e riprendere.
4. Si apre la pagina «Per iniziare»: aggiungi la prima telecamera, disegna l'area da sorvegliare e collega Telegram.

Per chi usa il Terminale, al posto del passo 2:

```bash
xattr -dr com.apple.quarantine /Applications/SentiaVMS.app
```

Python, le librerie e ffmpeg sono già dentro l'app. L'app **si aggiorna da sola**: quando esce una versione nuova
compare un pallino sulla sua icona e con un clic la installi; impostazioni, registrazioni, analisi e modelli restano
dove sono.

## Manuale utente

Il **[manuale utente](manuale/SentiaVMS_Manuale.pdf)** (PDF con le schermate dell'app; in inglese:
[SentiaVMS_Manual.pdf](manuale/en/SentiaVMS_Manual.pdf)) spiega tutto passo per passo:

1. Benvenuto e come funziona · 2. Installazione · 3. Primi passi · 4. Telecamere (aggiungere, marche, aree «dentro» e
   «fuori», obiettivi) · 5. Avvisi e canali (Telegram, Alexa, centrale, automazioni, programmazioni) · 6. Live view ·
   7. Eventi e registrazioni · 8. Analisi forense · 9. Assistente · 10. Simulazione di presenza · 11. Impostazioni di
   sistema · 12. Il bot di Telegram · 13. Server MCP · 14. Problemi e segnalazioni · 15. Glossario

Nell'app lo apri da **Aiuto › Manuale utente** (⌘?), nella lingua dell'app, e l'assistente lo consulta da
solo quando gli chiedi come si fa qualcosa.

## Privacy

- Il riconoscimento avviene sul Mac e nulla viene inviato al progetto o al cloud di un produttore. Registrazioni,
  archivi e chat restano sul Mac; i modelli girano in locale.
- Foto e spezzoni escono dal Mac solo negli avvisi che configuri tu (Telegram, Alexa). Le altre cose escono solo se
  le scegli tu: i comandi ai dispositivi Shelly (dal cloud Shelly), la lettura degli elenchi dei dispositivi dai cloud
  Tuya e Shelly, e le segnalazioni di problemi che invii (senza immagini, password, nomi o indirizzi).
- L'app controlla su GitHub se c'è una versione nuova (si spegne in Impostazioni › Generale) e scarica gli
  aggiornamenti da GitHub e i modelli di riconoscimento dai loro distributori. Questi servizi vedono il tuo indirizzo
  IP; il progetto non riceve niente da questi collegamenti.
- Di più nelle [Avvertenze legali e uso responsabile](DISCLAIMER.it.md#cosa-esce-dal-tuo-mac-e-la-condivisione-con-altre-persone).
- Impostazioni e dati stanno in `~/Library/Application Support/SentiaVMS` e nella cartella delle registrazioni
  (di serie `~/Movies/SentiaVMS`), mai nel pacchetto né in questo repository.

## Problemi e segnalazioni

Il capitolo «Problemi e segnalazioni» del [manuale](manuale/SentiaVMS_Manuale.pdf) raccoglie i casi più comuni. Se
qualcosa non funziona, mandaci una segnalazione **direttamente dall'app**: icona di SentiaVMS › Avanzate › **Segnala
un problema…** (o menu Aiuto). Non servono account: la segnalazione arriva con i dati utili all'analisi, dopo aver
tolto password, codici, nomi e indirizzi, e puoi vedere esattamente cosa viene inviato prima di premere «Invia». Non scrivere nomi o altri dati personali nella descrizione: viene inviata così come la
scrivi.

## Modelli e licenze

Il codice di SentiaVMS è distribuito con licenza [Apache 2.0](LICENSE).

I modelli **non** fanno parte di SentiaVMS e non sono coperti da questa licenza: ognuno ha i suoi autori e le sue
condizioni, elencati in [MODELLI.md](MODELLI.md) e mostrati dall'assistente prima del download. Alcuni (volto e
riconoscimento dall'aspetto) sono concessi dai loro autori solo per ricerca e uso non commerciale. Il riconoscimento
dall'aspetto è necessario al funzionamento (senza, SentiaVMS non può riconoscere chi è già passato): puoi usare
SentiaVMS solo se accetti quelle condizioni. Il riconoscimento del volto è facoltativo.

## Responsabilità

**Prima di usare SentiaVMS leggi le [Avvertenze legali e uso responsabile](DISCLAIMER.it.md): sei tu il solo
responsabile di usarlo nel rispetto della legge.** SentiaVMS è offerto così com'è, senza garanzie, e non è un impianto
d'allarme certificato.

## Dai sorgenti

Chi preferisce può costruire l'app da sé: i passi sono in [COMPILARE.md](COMPILARE.md). Il manuale si rigenera dai
testi in `manuale/testi` con `python3 manuale/crea_manuale.py` (vedi [manuale/LEGGIMI.md](manuale/LEGGIMI.md)).

## Sostenere il progetto

SentiaVMS è gratuito. Se ti è utile e vuoi ringraziare, puoi fare una donazione dal pulsante **Sponsor** in cima
alla pagina.
