# Verifiche e limiti

- Archivio R1 recuperato: integrità ZIP e tutti i 15 hash originali verificati; l'archivio base incorporato coincide con la copia originale recuperata.
- I quattro file di codice/metadati della base originale corrispondono agli identificativi Git della release upstream v0.1.0. Licenza MIT recuperata dalla stessa release.
- I tre file `reader.py`, `__init__.py`, `services.yaml` sono copiati senza modifiche dalla R1. Il manifest cambia esclusivamente nome, responsabile e URL del repository.
- Prova storica sul sistema reale: 22 associazioni, 22 stati coincidenti, 0 errori di sincronizzazione riportati. Non è una prova esaustiva per tutti i dispositivi né una verifica dell'identità dei file attualmente installati.
- I log del sistema attestano l'avvio della revisione 01851-R1, con allineamento attivato. Mostrano inoltre avvisi di operazioni bloccanti durante `importlib.metadata.version("xknx")` nel metodo `_local_target`. Il problema resta aperto nella R1. Non vengono distribuiti i log reali.
- Il pacchetto pubblico è stato controllato per sintassi Python, struttura YAML/JSON e prove sintetiche delle funzioni di indice/decodifica. Nessun nuovo test reale Home Assistant/KNX è stato eseguito.
- I due indirizzi e le due entità degli esempi sono inventati; il file YAML operativo è escluso. Il codice non contiene la mappa dell'impianto.
