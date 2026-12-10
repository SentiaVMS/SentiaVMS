# Installazione

## Cosa serve

| | |
|---|---|
| Mac | con processore Apple (M1 o successivi) |
| Memoria | **24 GB o più** con il modello leggero (32 GB per usare anche l'assistente in chat); **96 GB o più** con il modello completo, il più accurato, che ne occupa circa 60 |
| macOS | 14 o successivo |
| Spazio su disco | circa 12 GB per i modelli con il modello leggero, circa 62 GB con quello completo, più le registrazioni |
| Telecamere | almeno una telecamera raggiungibile nella rete di casa (Wi-Fi o cavo) |

Python, le librerie e ffmpeg sono già dentro l'app: non serve installare altro.

## 1. Copia l'app in Applicazioni

Apri `SentiaVMS.dmg`. Nella finestra del disco trovi i passi a vista: trascina l'icona di SentiaVMS sulla cartella
Applicazioni e aspetta che la copia finisca (circa mezzo minuto). Accanto c'è anche una guida illustrata degli stessi
passi da aprire nel browser, in due copie: «Inizia da qui» e «Start here» (stessa guida, in italiano e inglese).


## 2. Il primo avvio: «Apri comunque»

SentiaVMS è gratuita e non ha la firma a pagamento di Apple, quindi **la prima volta macOS la blocca**. Si sblocca una
volta sola:

1. Apri SentiaVMS dalla cartella Applicazioni. Compare un messaggio che dice che non è stato possibile verificarla:
   premi **Fine**.
2. Apri **Impostazioni di Sistema › Privacy e sicurezza**, scorri fino a «Sicurezza» e premi **Apri comunque**
   accanto a «SentiaVMS è stata bloccata…».
3. Riapri SentiaVMS e premi **Apri**.

> [!attenzione] Finché non premi «Apri comunque», riaprire l'app ripropone solo lo stesso messaggio: non serve
> riprovare.

> [!suggerimento] Chi usa il Terminale può saltare questi passi con un solo comando, dopo aver copiato l'app:
> `xattr -dr com.apple.quarantine /Applications/SentiaVMS.app`

## 3. L'assistente di installazione

Al primo avvio si apre l'assistente di installazione. Ti guida in pochi passi, e torna da solo se manca qualcosa.


**Benvenuto.** L'assistente controlla il processore, la memoria e lo spazio libero e ti dice se il Mac va bene.

**Avvertenze legali.** L'assistente mostra le avvertenze legali e uso responsabile: chi decide dove puntano le
telecamere e chi viene riconosciuto sei tu, e sei tu il solo responsabile di usare SentiaVMS nel rispetto della legge.
Per continuare metti due spunte: **Ho letto e accetto le avvertenze** e quella su **nessuna garanzia, limitazione di
responsabilità e manleva**. Finché non le accetti la sorveglianza non parte. Puoi rileggerle quando vuoi dal menu
**Aiuto › Avvertenze legali**.

**Permessi di macOS.** A SentiaVMS serve un solo permesso: vedere le telecamere sulla rete di casa. Premi **Chiedi il
permesso adesso**: macOS mostra una finestra «"SentiaVMS" vorrebbe trovare dispositivi sulle reti locali». Premi
**Consenti** (può comparire due volte, una per l'app e una per la sorveglianza in sottofondo). L'assistente verifica
subito che il permesso funzioni.


> [!nota] Le registrazioni vanno di serie nella cartella **Filmati** (`~/Movies/SentiaVMS`): per scriverci macOS non
> chiede niente. Se più avanti scegli un'altra cartella, per esempio sulla Scrivania o su un disco esterno, macOS
> chiederà il permesso per quella: premi «Consenti».

**Cosa vuoi installare.** Per prima cosa scegli **quale modello usare**. L'assistente guarda memoria, processore e
grafica del Mac e ti dice quale ti consiglia:

- **Modello completo**: il più accurato, riduce molto i falsi allarmi. Occupa circa 60 GB di memoria: serve un Mac che
  ne abbia almeno 96.
- **Modello leggero**: per i Mac con meno memoria (da 24 GB). Funziona bene, ma è meno accurato: può scambiare più
  spesso un animale o un oggetto per una persona. Con questo modello l'assistente in chat ricorda meno, è meno affidabile e richiede un
  Mac con almeno 32 GB.

Puoi cambiare modello quando vuoi da **Impostazioni › Generale** (capitolo «Impostazioni di sistema»). Il
riconoscimento, il modello scelto e il riconoscimento di chi è già passato servono sempre; le altre parti aggiungono funzioni e si possono aggiungere o
togliere più avanti.


| Funzione | A cosa serve |
|---|---|
| Riconoscimento di persone e veicoli | trova persone, veicoli e animali nelle immagini (sempre) |
| Seconda verifica e assistente | controlla ogni rilevamento prima di avvisarti e risponde nella chat (sempre) |
| Riconoscere chi è già passato | riconosce familiari e vicini da corporatura e vestiti (sempre) |
| Veicoli e targhe | riconosce i veicoli che tornano e legge le targhe abbastanza vicine |
| Riconoscimento del volto | riconosce le persone dal volto quando la telecamera è abbastanza vicina |
| Ingrandimento delle immagini | permette all'assistente di ingrandire un particolare di una foto o di un filmato |

**Da dove arrivano i modelli.** I modelli di riconoscimento non sono di SentiaVMS: ognuno ha i suoi autori e le sue
condizioni d'uso, mostrati con il link alla pagina del modello. Per continuare le accetti.


**Scarico i modelli.** Il Mac li scarica direttamente dai loro distributori (in tutto circa 62 GB). Puoi continuare a
usare il Mac; se chiudi o si interrompe il collegamento, la volta dopo riprende da dove era arrivato.

**Tutto pronto.** L'app si apre sulla pagina «Per iniziare».


> [!suggerimento] Per aggiungere o togliere una funzione più avanti: icona di SentiaVMS nella barra dei menu ›
> **Avanzate › Modelli di riconoscimento…**

## Aggiornare e disinstallare

SentiaVMS **si aggiorna da sola, quando lo decidi tu**. All'avvio e poi ogni ora controlla se è uscita una versione
nuova: se c'è, accanto all'icona nella barra dei menu compare un **pallino** e in fondo al menu la voce con la versione
diventa **Aggiornamento disponibile…**. Cliccandola vedi la versione nuova, la tua e cosa cambia in breve; con
**Aggiorna ora** l'app scarica il pacchetto, aspetta che finisca un eventuale evento in corso, si chiude, si
sostituisce e si riapre, con accese le stesse cose di prima. Un messaggio che sparisce da solo conferma
l'aggiornamento.

> [!nota] Durante l'aggiornamento (circa un minuto) le telecamere non vengono analizzate e non partono avvisi: l'app te
> lo ricorda prima di cominciare. Impostazioni, registrazioni, analisi e modelli stanno fuori dall'app e restano dove
> sono. Se qualcosa va storto resta la versione di prima.

Il controllo automatico si spegne in **Impostazioni › Generale › Cerca gli aggiornamenti da sola**; dalla voce del menu
puoi sempre controllare a mano. In alternativa basta sostituire a mano l'app in Applicazioni con quella nuova. Se un
aggiornamento ha bisogno di un permesso o di una configurazione in più, l'assistente di installazione si riapre da solo.
Se un aggiornamento cambia le avvertenze legali, al riavvio l'app te le mostra di nuovo: finché non le accetti la
sorveglianza resta ferma e non partono avvisi.

Per **disinstallare** chiudi SentiaVMS (icona › **Esci da SentiaVMS…**) e sposta l'app nel Cestino. I dati restano in
`~/Library/Application Support/SentiaVMS` e le registrazioni nella loro cartella: cancellali a mano se non ti servono
più.
