# Vimar By-me Sync — estensione 01851-R1 per Home Assistant

**Relè Vimar e Home Assistant: riallineare lo stato reale, senza inviare nuovamente il comando di accensione o spegnimento.**

Estensione sperimentale di [By-me Sync di tempod, v0.1.0](https://github.com/tempod/byme-sync/tree/v0.1.0), distribuita conservando la licenza MIT originale. Il progetto non è affiliato a Vimar né a Home Assistant. Non è una release ufficiale del progetto di origine.

> **Stato del progetto:** una prova sul bus reale ha riportato 22/22 associazioni con stati coincidenti e zero errori di sincronizzazione. Non è una certificazione di compatibilità universale. La copia pubblica conserva il codice Python della R1 recuperata; non è stata confrontata byte per byte con i file attualmente installati sul sistema reale. Il manifest pubblico modifica soltanto nome, riferimenti e responsabile del repository. La configurazione è dimostrativa, non quella di casa.

## Il problema: cosa succede dopo un riavvio?

Molti relè By-me non espongono uno stato leggibile con una normale richiesta di gruppo KNX. Home Assistant può seguire i comandi sul bus, ma dopo una disconnessione o un riavvio può non conoscere lo stato effettivo.

```mermaid
flowchart LR
    R["Relè fisico: ACCESO"] --> B["Bus By-me / KNX"]
    B -. "Stato non disponibile con lettura di gruppo" .-> H["HA dopo il riavvio: stato non allineato"]
    classDef actual fill:#DDF2E8,stroke:#278064,color:#103C2D
    classDef stale fill:#FBE4E4,stroke:#B94A48,color:#681F1F
    class R actual
    class H stale
```

Il progetto originale interroga direttamente il relè tramite l'indirizzo fisico. La nostra estensione conserva questa idea e aggiunge il supporto 01851.2 e una modalità di aggiornamento locale.

## Come funziona

```mermaid
flowchart TD
    A["Avvio HA / riconnessione KNX / richiesta manuale"] --> Q["PropertyValueRead: oggetto 0, proprietà 202"]
    Q --> D["Relè Vimar: indirizzo fisico e blocco funzionale"]
    D --> R["PropertyValueResponse"]
    R --> V{"Risposta attesa, un byte, valore 0 o 1?"}
    V -->|No| E["Errore: non aggiornare"]
    V -->|Sì| C["Confronta stato fisico e stato HA"]
    C --> M{"Allineamento autorizzato?"}
    M -->|No| L["Solo rapporto di lettura"]
    M -->|Sì| G{"Versioni, entità, dispositivo e gruppo compatibili?"}
    G -->|No| E
    G -->|Sì| U["Aggiornamento locale XKNX se necessario"]
    U --> F["Controllo dello stato HA"]
    classDef good fill:#DDF2E8,stroke:#278064,color:#103C2D
    classDef bad fill:#FBE4E4,stroke:#B94A48,color:#681F1F
    classDef read fill:#E0F0FA,stroke:#3583B0,color:#153B57
    class U,F good
    class E bad
    class Q,R,C,L read
```

### Originale e R1 a confronto

| Funzione | Originale v0.1.0 | Estensione 01851-R1 |
|---|---|---|
| Interrogazione diretta del relè | Sì | Sì |
| Formula per relè a muro | Sì | Sì |
| Indici dedicati al DIN 01851.2 | No | Sì |
| Valore letto | Primo byte | Solo un byte binario valido |
| Allineamento | Servizi turn_on/off | Aggiornamento locale XKNX |
| Allineamento predefinito | Attivo | Disattivato |
| Controllo gruppo e compatibilità | Non specifico per allineamento locale | Obbligatorio prima dell'allineamento |

**Nessun comando KNX di accensione o spegnimento è inviato direttamente dall'allineamento R1.** Restano le richieste di lettura sul bus. Una modifica dello stato di HA può comunque attivare altre automazioni, le quali potrebbero inviare comandi: verificare tali dipendenze prima di abilitare l'allineamento.

## La scoperta: non tutti i relè usano gli stessi indici

| Blocco funzionale | Relè a muro: `(FB - 1) × 4 + 1` | DIN 01851.2: `FB` |
| :---: | :---: | :---: |
| FB1 | 1 | 1 |
| FB2 | 5 | 2 |
| FB3 | 9 | 3 |
| FB4 | 13 | 4 |

```mermaid
flowchart LR
    P["PropertyValueRead<br/>Oggetto 0 / proprietà 202"] --> M{"Modello"}
    M --> A["Muro<br/>Indice 1, 5, 9, 13…"]
    M --> B["DIN 01851.2<br/>Indice 1, 2, 3, 4"]
    A --> R["Risposta binaria"]
    B --> R
    R --> O["0x00 = OFF"]
    R --> I["0x01 = ON"]
    R --> X["Altro valore: rifiuta"]
    classDef good fill:#DDF2E8,stroke:#278064,color:#103C2D
    classDef bad fill:#FBE4E4,stroke:#B94A48,color:#681F1F
    class O,I good
    class X bad
```

La formula e l'interpretazione devono essere qualificate sul proprio modello e sul proprio canale. Il lettore R1 rifiuta risposte non binarie, modelli sconosciuti e blocchi fuori dai limiti previsti.

## File: cosa servono?

| File | Funzione |
|---|---|
| `custom_components/byme_sync/reader.py` | Lettura proprietà KNX, selezione indice, correlazione risposta e decodifica |
| `custom_components/byme_sync/__init__.py` | Configurazione, gestione collegamento, servizi, allineamento locale e controlli |
| `custom_components/byme_sync/services.yaml` | Definizioni delle azioni Home Assistant |
| `custom_components/byme_sync/manifest.json` | Metadati della distribuzione, dipendenza KNX e versione di base |
| `esempi/byme_sync.yaml` | Due associazioni inventate, inizialmente in sola lettura |
| `esempi/configuration.yaml` | Esempio di inclusione YAML |
| `docs/VERIFICHE.md` | Riscontri reali, limiti e controlli pubblici |
| `LICENSE` | Licenza MIT originale e attribuzione a tempod |
| `SHA256SUMS.txt` | Integrità dei file pubblici |

## Compatibilità e installazione prudente

| Componente | Riferimento |
|---|---|
| Base By-me Sync | 0.1.0 |
| Revisione del codice | 01851-R1 |
| Home Assistant Core | 2026.11.0 |
| XKNX | 4.1.0 |
| Integrazione KNX | Già operativa |

L'allineamento locale usa API interne di HA/XKNX e richiede esattamente le versioni sopra; su altre versioni il codice lo rifiuta. La compatibilità delle sole letture con altre versioni non è attestata.

1. Salvare la configurazione e l'eventuale integrazione esistente fuori da `custom_components`. Non sovrascrivere l'installazione funzionante senza backup.
2. Copiare la cartella `custom_components/byme_sync` nella cartella omonima di HA. Il dominio è lo stesso dell'originale: **non installare le due versioni in parallelo**. Gli aggiornamenti del Marketplace possono sovrascrivere la modifica locale; non aggiornare alla cieca.
3. Adattare l'esempio YAML con i propri indirizzi fisici, blocchi, gruppi ed entità KNX. Non usare gli indirizzi inventati dell'esempio. Iniziare con `allinea: false`. Aggiungere la chiave di inclusione solo se non esiste già.
4. Controllare la configurazione e riavviare HA. Eseguire `byme_sync.leggi` su un solo relè e confrontare con lo stato fisico. Verificare anche la posizione opposta con un normale comando dell'impianto, se appropriato.
5. Eseguire `byme_sync.aggiorna` ancora in sola lettura; confrontare ciascun risultato. Solo dopo esito positivo, valutare un test locale su una singola entità non critica, controllando automazioni e monitor KNX.
6. Abilitare `allinea: true` soltanto dopo aver qualificato tutte le associazioni e aver verificato il comportamento reale. In caso di risultato inatteso fermarsi; ripristinare il backup se necessario.

## Come si configurano le associazioni?

```yaml
allinea: false
tentativi: 0
carichi:
  - entita: light.rele_muro_esempio
    indirizzo: "2.1.10"
    blocco: 3
    modello: "muro"
    gruppo: "2/1/10"
  - entita: switch.rele_din_esempio
    indirizzo: "2.1.20"
    blocco: 2
    modello: "01851.2"
    gruppo: "2/1/20"
```

Gli indirizzi sono inventati. `indirizzo` è quello del dispositivo che contiene il relè, non necessariamente del pulsante; `blocco` è il suo blocco funzionale. `gruppo` è l'indirizzo di comando effettivo dell'entità KNX; è obbligatorio per l'allineamento locale. Il progetto EasyTool e il monitor KNX aiutano a identificare tali dati. Il progetto originale mette a disposizione anche un [estrattore delle associazioni EasyTool](https://github.com/tempod/byme-sync/tree/v0.1.0/strumenti). Non pubblicare il database personale.

| Azione | Funzione |
|---|---|
| `byme_sync.leggi` | Legge un singolo canale; parametri indirizzo, blocco e modello facoltativo |
| `byme_sync.aggiorna` | Legge le associazioni configurate; può limitarsi alle entity_id indicate |
| `applica_locale: true` | Test locale di aggiornamento: richiede una sola entità esplicita, anche con allinea disattivato |

Con `allinea: false` e senza `applica_locale`, la procedura legge e confronta soltanto. Con `allinea: true` anche le richieste manuali possono aggiornare lo stato. Il controllo del collegamento ogni 30 secondi non è un polling periodico dei relè: serve a riagganciarsi a un'eventuale nuova istanza KNX.

## Collaudo e limiti

| Riscontro storico | Risultato |
|---|---:|
| Associazioni nella prova reale | 22 |
| Stati coincidenti al termine | 22/22 |
| Errori di sincronizzazione riportati | 0 |

Il risultato storico non implica che ogni canale sia stato provato in entrambe le posizioni o che non esistano altri avvisi nei log. In particolare, nei log reali è presente un avviso di operazione bloccante nel loop HA durante la lettura della versione XKNX. La R1 pubblica conserva tale codice; non viene dichiarato risolto. Si escludono dimmer e dispositivi multifunzione non qualificati, switch con reset automatico o risposta a lettura, gruppi condivisi non verificati e controllo carichi. Nessuna prova automatica in condizioni di sovraccarico.

La [documentazione delle verifiche](docs/VERIFICHE.md) distingue il collaudo storico dalle verifiche offline del pacchetto pubblico.

## Crediti e altri progetti

Il progetto originale è [tempod/byme-sync](https://github.com/tempod/byme-sync); copyright e licenza MIT originali sono conservati. Questa distribuzione deriva dalla versione 0.1.0 con modifiche 01851-R1. Non include le icone originali, archivi di backup, firmware, log, database EasyTool o configurazioni domestiche. Per problemi specifici della R1 utilizzare le segnalazioni di questo repository, non quelle del progetto originale.

Per la gestione dei termostati: [Vimar-ByMe-Climate-HomeAssistant](https://github.com/nicolaERTT/Vimar-ByMe-Climate-HomeAssistant).
