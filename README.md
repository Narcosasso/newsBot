# Pokémon Card Price Bot (WhatsApp)

Bot WhatsApp personale: invii la foto di una carta Pokémon, il bot la riconosce (nome, set, numero, variante)
e risponde con i prezzi per le lingue che scegli (es. *ita, eng, jap*).
In alternativa scrivi codice set e numero (es. *MEW 006*): gratis, senza foto.

**Stato:** completo: riconoscimento, prezzi per lingua, tracking, notifiche, comandi e deploy su Google Cloud.

## Cosa dicono davvero i prezzi

Il bot usa solo **fonti gratuite**: i prezzi Cardmarket e TCGplayer inclusi nel catalogo
[TCGdex](https://tcgdex.dev), aggiornati una volta al giorno, e, se hai un token, le offerte
[CardTrader](https://www.cardtrader.com) **per lingua e condizione**, lette ogni 6 ore.

| Lingua | Cosa mostra | Specifico della lingua? |
|---|---|---|
| ITA, ENG, DEU, FRA, SPA, POR | Cardmarket: low, trend, media vendite, medie 7 e 30 giorni | **No**: Cardmarket vende queste lingue come un unico prodotto, quindi il prezzo è aggregato |
| ENG (in più) | TCGplayer: market e low in USD (mercato USA, quasi solo carte inglesi) | Sì, indicativamente |
| JAP | Cardmarket del prodotto giapponese | **Sì**: le carte giapponesi sono prodotti separati |
| KOR, CIN | Nessun prezzo: non esistono fonti gratuite | — |
| **CardTrader** (facoltativo) | Minimo, mediana e numero di offerte per lingua, condizione e reverse, con le offerte **CardTrader Zero** separate dalle altre | **Sì**: CardTrader filtra le offerte per lingua |
| **PSA 10** (facoltativo) | [PokemonPriceTracker](https://www.pokemonpricetracker.com): prezzo di mercato, mediana e numero di vendite eBay e Fanatics Collect negli USA, in dollari | Della stampa inglese (o giapponese per le carte giapponesi) |

Se fotografi una carta inglese e chiedi *jap* (o viceversa), il bot cerca la carta equivalente nell'altro
catalogo (stesso Pokémon, illustratore e PS) e la segnala come **equivalente stimato**.

L'API ufficiale di Cardmarket non accetta nuove registrazioni e le pagine del sito bloccano le richieste
automatiche: per questo il bot non legge le inserzioni Cardmarket per lingua. Il prezzo per lingua arriva da
CardTrader (sotto).

### Prezzi CardTrader per lingua

Con `CARDTRADER_TOKEN` impostato, il job legge l'[API CardTrader](https://www.cardtrader.com/docs/api/full/reference)
(**solo chiamate GET**: il token dà accesso completo all'account, quindi niente carrello, acquisti o inserzioni,
nemmeno nei test).

- **Carta → blueprint**: ogni carta CardTrader (*blueprint*) riporta l'id del prodotto Cardmarket; la mappa è salvata
  nelle tabelle `ct_expansions` e `ct_blueprints` (migrazione 0010). Il catalogo si scarica una volta, fino a 300
  espansioni per giro (il primo completo richiede circa 3 giri), poi si aggiorna: le 15 espansioni più recenti ogni
  giorno, le altre ogni 30 giorni.
- **Prezzi**: una richiesta per espansione e lingua, solo per le espansioni in cui hai carte, desideri o carte
  seguite. Per ogni carta, lingua, condizione e reverse salva minimo, mediana e numero di offerte, separando le offerte
  **CardTrader Zero** (venditori che spediscono tramite l'hub CardTrader) dalle altre. Esclude offerte gradate,
  firmate, alterate, prima edizione e in valute diverse dall'euro.
- **Storico**: una lettura ogni 6 ore (il job salta CardTrader se l'ultima lettura ha meno di 5 ore). Dopo 7 giorni le
  letture di un giorno diventano un solo valore: minimo dei minimi, mediana delle mediane, media del numero di offerte.
  I valori giornalieri più vecchi di 400 giorni si cancellano (il grafico arriva a 1 anno): lo spazio occupato resta
  limitato, circa 250 byte per riga con gli indici.
- **Spazio e memoria**: si salvano solo le carte in collezione, nei desideri o seguite, non tutta l'espansione. La
  risposta di un'espansione grande (es. Surging Sparks in italiano, 57.000 offerte) occupa circa 300 MB in memoria
  mentre si legge: le espansioni si leggono una alla volta e il job, con 1 GiB, resta sotto i 450 MB.
- **Limiti** (documentazione ufficiale): 200 richieste ogni 10 secondi in totale e 1 al secondo su
  `/marketplace/products`. Il client li rispetta entrambi e su 429 riprova dopo `Retry-After` o con attesa crescente
  (2, 4, 8… s, al massimo 60 s, 5 tentativi). Un errore di CardTrader non fa fallire il job.
- Le condizioni Cardmarket della tua copia diventano quelle CardTrader così: MT→Mint, NM→Near Mint,
  EX→Slightly Played, GD→Moderately Played, LP e PL→Played, PO→Poor.

Carte che non trovano corrispondenza su CardTrader (collezione, lista desideri e carte seguite), con il motivo:

```bash
python -m cardbot.jobs.cardtrader --report
```

```bash
gcloud run jobs execute cardbot-poll --region europe-west1 --wait --args=python,-m,cardbot.jobs.cardtrader,--report
```

`python -m cardbot.jobs.cardtrader --force` legge i prezzi subito, anche se l'ultima lettura è recente.

## Come funziona

1. **Foto** → **Google Cloud Vision** (gratis fino a 1.000 foto al mese) legge il testo stampato sulla carta; il bot
   ne ricava nome, codice set, numero e lingua (dalla sigla `EN`/`IT`… accanto al numero o dalla scrittura). La
   variante (normale/reverse) da una foto non si vede: se la carta ne ha più d'una, il bot la chiede. In
   alternativa `PHOTO_READER=claude` usa Claude vision (più preciso, a pagamento).
   **Oppure testo** → scrivi quello che è stampato in basso sulla carta, gratis:

   | Scrivi | Trova |
   |---|---|
   | `MEW 006` o `mew 6` | Charizard ex, 151 (inglese/internazionale) |
   | `SV2a 006/165` | リザードンex, ポケモンカード151 (giapponese) |
   | `Charizard ex 006/165` | per nome e numero, senza codice set |
   | `MEW 001 reverse ita jap` | con variante e lingue già indicate |

   Solo il nome (`Charizard ex`) propone fino a 3 candidati.
2. **Match** sul catalogo TCGdex nella lingua della carta: prima set + numero, poi il nome come verifica.
   Le carte coreane si cercano nel catalogo giapponese (stessi set e numeri). Se il bot non è sicuro propone
   2-3 candidati con i bottoni; se la variante (normale / holo / reverse) non si capisce dalla foto, la chiede.
3. **Lingue**: le chiede (o le leggi dalla didascalia della foto) e ricorda le ultime usate.
4. **Prezzi** per lingua, con andamento (trend rispetto alle medie a 7 e 30 giorni), fonte e data di aggiornamento.
5. **Notifiche**: il bot chiede "Vuoi una notifica quando il prezzo cambia?". Se rispondi sì salva la carta,
   la variante e le lingue, con il prezzo appena mostrato come valore di riferimento.

## Comandi in chat

| Comando | Cosa fa |
|---|---|
| `lista` | carte seguite, numerate, con prezzo di riferimento e soglia |
| `novità` | come si sono mossi i prezzi delle carte seguite: dal giorno prima, in 7 giorni e dal tuo riferimento |
| `stop 2` · `stop tutte` | smetti di seguire la carta 2, oppure tutte |
| `lingue 2 ita, jap` | cambia le lingue della carta 2; con una sola carta il numero si può omettere |
| `soglia` | mostra la soglia generale |
| `soglia 15%` · `soglia 2€` · `soglia 15% 2€` | cambia la soglia generale; `0%` o `0€` disattiva quella condizione |
| `soglia 2 20%` · `soglia 2 predefinita` | soglia solo per la carta 2, oppure ritorno a quella generale |
| `psa 2` · `psa 2 stop` | segui (o smetti di seguire) anche il prezzo PSA 10 della carta 2; dopo una ricerca c'è anche il pulsante *Sì + PSA 10* |
| `comandi` (o `/comandi`, `aiuto`, `menu`) · `lingue` · `annulla` | guida · lingue supportate · ricomincia |

Al primo messaggio il bot si presenta e manda la lista dei comandi. Lo `/` iniziale è facoltativo per tutti i comandi. I comandi funzionano anche a metà di una ricerca. I numeri sono quelli di `lista`: dopo uno `stop` il bot
rimanda la lista aggiornata. Cambiare lingue mantiene il riferimento delle lingue già seguite; le nuove partono
dal prezzo attuale.

## Notifiche

Gli avvisi arrivano **solo come notifiche dell'app PokeVault** (push), anche ad app chiusa. Il bot WhatsApp
resta per cercare prezzi e scegliere le carte da seguire, ma non manda più avvisi: da dicembre 2026 il job non
usa più i template WhatsApp. Per riceverli: PokeVault → Collezione → ingranaggio → *Attiva notifiche*, su ogni
telefono che vuoi; *Invia notifica di prova* controlla che arrivino.

| Avviso | Quando | Tag |
| --- | --- | --- |
| Prezzo cambiato (carte seguite, anche PSA 10) | job giornaliero, oltre la soglia | `prezzi` |
| Lista desideri | job giornaliero, prezzo sotto la cifra scelta | `desideri` |
| Scambi con gli amici | subito, a ogni passaggio | `scambi` |

- **Cosa si sorveglia:** il *trend* Cardmarket di ogni gruppo di lingue (ITA/ENG/… insieme, JAP a parte).
  KOR e CIN non hanno prezzi, quindi non sono tracciabili.
- **Quando scatta:** se il trend cambia di almeno **10% e almeno 1 €** rispetto all'**ultimo valore notificato**.
  Vanno superate entrambe le soglie, così una carta da 0,50 € non avvisa per +0,10 €. Il confronto è con
  l'ultimo valore notificato e non con il giorno prima, così una salita lenta ma continua prima o poi avvisa.
- **Mai doppioni:** uno snapshot per versione del price guide, una notifica per (prezzo, snapshot) con vincolo
  UNIQUE, il riferimento si aggiorna nella stessa transazione. L'invio è "al massimo una volta": un invio
  interrotto a metà non viene ripetuto, mentre una notifica che nessun dispositivo ha ricevuto (`failed`) viene
  ritentata ai giri successivi, per 3 giorni.
- **Una notifica per giro:** tutte le variazioni di un utente arrivano insieme; la notifica mostra le prime 4 righe
  («…e altre N» per il resto) e apre la Collezione.
- **Notifiche non attive:** se l'utente non le ha attivate su nessun dispositivo, l'avviso resta salvato come
  `skipped` e non viene ritentato (attivarle dopo non recupera gli avvisi vecchi). Non è un errore: il job esce
  con errore solo se c'è almeno un avviso `failed`.

### Job giornaliero

```bash
python -m cardbot.jobs.poll --dry-run
```

```bash
python -m cardbot.jobs.poll
```

- Scarica il [price guide Cardmarket](https://downloads.s3.cardmarket.com/productCatalog/priceGuide/price_guide_6.json)
  (circa 15 MB, rigenerato verso le 02:50 ora italiana) **con richiesta condizionale**: se il file non è cambiato
  il server risponde 304 e non si scarica nulla. È una sola richiesta al giorno, qualunque sia il numero di carte
  tracciate.
- Se il file non è raggiungibile ripiega su TCGdex (una richiesta per carta, con limite al secondo).
- È schedulato **ogni 6 ore, alle 04, 10, 16 e 22 ora italiana**. Lanciarlo più spesso non crea doppioni.
  Cardmarket rigenera i suoi prezzi una sola volta al giorno (verso le 03:00): il controllo delle 04:00 li legge, gli
  altri trovano il file invariato (304) e servono per CardTrader, per ritentare gli avvisi non partiti e come
  riserva. I PSA 10 si aggiornano al massimo una volta ogni 20 ore (2 crediti PokemonPriceTracker per carta seguita).
  Orari diversi: `SCHEDULE="0 4,10,16,22 * * *"`. Dopo aver aggiornato da una versione precedente rilancia
  `./deploy/gcp.sh schedule` per passare da 2 a 4 giri al giorno.
- `--dry-run` mostra cosa notificherebbe senza salvare né inviare; `--force` rielabora anche un file già visto.
- Alla fine controlla le foto: toglie quelle di riserva che sono in realtà il retro di una carta e cerca di nuovo
  quelle mancanti (fino a 300 carte per giro). Una foto che non si riesce a verificare non viene mai tolta.
- Infine salva l'elenco delle espansioni (serie e set, per le tre lingue di catalogo) nel database: la scheda
  *Espansioni* si apre subito anche dopo una pausa, senza aspettare TCGdex. Se la copia ha più di 26 ore, l'app la
  mostra comunque e la aggiorna in background.

Elenco delle carte senza foto e recupero immediato, senza aspettare il job:

```bash
python -m cardbot.jobs.images            # solo elenco: carte senza foto, divise per set
python -m cardbot.jobs.images --repair   # cerca di nuovo le foto e dice quante ne ha trovate
```

In produzione (stessa immagine del job; lo schema lo aggiorna il deploy):

```bash
gcloud run jobs execute cardbot-poll --region europe-west1 --wait --args=python,-m,cardbot.jobs.images,--repair
```

## App PokeVault (iPhone, senza store)

Oltre al bot c'è **PokeVault**, un'app web installabile (PWA) servita dallo stesso servizio Cloud Run: niente
App Store, si aggiunge alla schermata Home da Safari e si apre a tutto schermo come un'app normale.
Usa lo stesso database del bot: **le carte seguite sono le stesse** su WhatsApp e nell'app.

Cosa fa oggi (fase 1):

- **Cerca**: per nome ("Gengar ex", o in cinese "耿鬼"), codice ("SV2a 201", "30C 154"), numero e totale stampati ("154/128"), numero Pokédex ("#94"),
  illustratore, set ("set:sv2a"); filtro carte internazionali / giapponesi / cinesi; ultime carte viste.
  Le carte di Pokémon TCG Pocket (solo digitali) non compaiono;
- **Carte cinesi** (cinese tradizionale, catalogo TCGdex): Cardmarket non le vende e nessuna fonte gratuita ne
  pubblica i prezzi, quindi la scheda mostra come riferimento la stessa carta giapponese (stesso codice e numero) e
  l'equivalente internazionale. Se manca la foto cinese si usa quella giapponese. Le carte cinesi semplificate
  (Cina continentale) non sono ancora nel catalogo;
- **Scheda carta**: immagine, prezzi Cardmarket per lingua (prezzo di mercato, minimo, media vendite,
  andamento 7 e 30 giorni), **carte gradate** per società e voto (PSA, CGC, BGS, TAG, ACE…) convertite in euro
  col cambio BCE del giorno, statistiche, set, link a Cardmarket / TCGplayer / eBay. Aperta da una lista
  (collezione, espansione, ricerca, desideri, amici, carte seguite) ha le **frecce** per passare alla carta
  precedente o successiva nell'ordine e coi filtri della lista, con «N di M»; anche swipe orizzontale sul telefono
  e tasti ← → sul computer. Le due vicine vengono precaricate. «Chiudi» torna sempre alla lista;
- **Segui questa carta**: scegli le lingue e se seguire anche il PSA 10; gli avvisi arrivano come notifica
  dell'app (vedi «Notifiche»);
- **Scansiona**: scanner dal vivo con la fotocamera. Inquadri la carta nel riquadro e, quando resta ferma, la
  riconosce da sola (modalità *Automatico*; in *Manuale* scatti tu); poi passi alla carta successiva. Le carte lette
  restano in elenco con *+ Collezione* per aggiungerle al volo. In alternativa: foto dalla galleria o codice
  scritto a mano. Ogni lettura usa Google Cloud Vision (gratis fino a 1.000 al mese): un contatore condiviso con il
  bot si ferma a 950 letture al mese (`VISION_MONTHLY_LIMIT`), così non ci sono costi a sorpresa;
- **Collezione**: le carte che possiedi, con quantità, variante e lingua di stampa; valore totale (prezzo di mercato
  Cardmarket di ogni carta) e andamento giorno per giorno; ordinamento per valore, nome, set o data, filtro per
  lingua e ricerca. Più collezioni: dal menu *⋯* del valore aggiorni prezzi e foto, esporti, rinomini o elimini.
  Accanto, le carte che segui per gli avvisi. Ogni carta porta le sue etichette: bandiera della lingua, condizione
  (o casa e voto se è gradata, in oro), quantità, simbolo dell'espansione e rarità (● comune, ◆ non comune, ★ rara;
  in oro le illustrazioni e le iper rare);
- **Condizione, gradazione e acquisto**: nella scheda carta, *Nella tua collezione* → *Condizione e acquisto*.
  Condizione come su Cardmarket (MT, NM, EX, GD, LP, PL, PO; NM se non indicata), casa di gradazione (PSA, BGS,
  CGC, SGC, ACE, TAG, PCA) e voto da 1 a 10 con il mezzo punto, prezzo pagato per copia e data. Il prezzo di
  mercato resta quello della carta non gradata, e la scheda lo dice. Gli amici non vedono mai quanto hai pagato.
  Ogni copia diversa è una riga a parte: la stessa carta raw NM, EX e PSA 10 sono tre righe, ognuna con la sua
  quantità e il suo prezzo pagato. Aggiungendo una carta scegli anche condizione e gradazione; nei dettagli di una
  riga con più copie puoi cambiare *solo alcune copie* (es. ne hai 3 e ne fai gradare 1), che passano in una riga
  nuova. Negli scambi passa proprio la copia scelta (una PSA 10 arriva come PSA 10, senza il prezzo pagato);
- **Guadagno sulla spesa**: sotto il valore della collezione, «Spesa X € per N carte» e il guadagno o la perdita;
  il confronto usa solo le carte che hanno sia il prezzo pagato sia un prezzo di mercato oggi;
- **Grafico del valore**: mostra le carte che hai **oggi** ai prezzi di ogni giorno dello storico, così una carta
  appena aggiunta non sembra un guadagno. Nei giorni in cui una carta non ha ancora un prezzo conta al suo primo
  prezzo noto (se manca un giorno in mezzo, all'ultimo prezzo noto): sotto il grafico è scritto «N carte con
  prezzo stimato prima del GG/MM» e il tooltip di quei giorni dice *in parte stimato*. L'ultimo punto è sempre
  uguale al totale mostrato in alto; le carte senza alcun prezzo Cardmarket non contano, come nel totale;
- **Esporta in CSV**: menu *⋯* → *Esporta in CSV (Excel)*. Separatore `;`, decimali con la virgola, UTF-8: si apre
  direttamente in Excel italiano. Numero e totale del set stanno in due colonne (Excel trasformerebbe «5/15» in una
  data); le carte senza prezzo hanno la cella vuota, non 0; la rarità è in italiano, come nell'app; ci sono anche
  condizione, gradazione, prezzo e data d'acquisto;
- **Import da MyDex**: in Collezione tocca l'icona con la freccia in su e scegli il file JSON esportato da MyDex.
  Set e numeri vengono abbinati al catalogo TCGdex; le carte abbinate solo per nome (es. ristampe con un'altra
  numerazione) sono segnate «da verificare» e le confermi dalla scheda; quelle non trovate vengono elencate, mai
  inventate. Reimportare lo stesso file aggiorna le quantità senza creare doppioni. Le varianti con timbro (es.
  «Anniversary Stamp») non hanno un prezzo separato nelle fonti gratuite: vale quello della versione normale;
- **Lista incollata (Pullaxy)**: stessa icona → *Incolla una lista di carte*. Accetta «Carte che mi mancano · Set»
  o «Carte che ho · Set», una carta per riga (`#001 Exeggcute`, `#BS 4 Charizard`). Le ristampe con la sigla del set
  originale si cercano per nome nel set collegato (es. 30th Classic Collection). Prima di salvare mostra l'anteprima;
  poi le carte che mancano vanno nella lista desideri e le altre del set in collezione (1 copia, lingua a scelta).
  Le carte che hai già non vengono toccate, e ripetere l'import non crea doppioni;
- ogni notte il job salva il prezzo di tutte le carte in collezione e di quelle seguite (storico per i grafici);
- **Andamento CardTrader** nella pagina carta: grafico con i periodi 1G, 1S, 1M, 6M, 1A, prezzo attuale, variazione
  del periodo e numero di offerte. Di default mostra la **mediana CardTrader Zero** nella lingua e nella condizione
  della tua copia (Near Mint se non ce l'hai); puoi passare al minimo, alle offerte non Zero, a un'altra lingua o
  condizione. Se lo storico non copre il periodo scelto il grafico dice «Storico disponibile dal …»;
- **Novità**: la campanella in Collezione apre gli avvisi degli ultimi 60 giorni (prezzi cambiati delle carte seguite
  e carte della lista desideri scese sotto il tuo prezzo), con l'esito della notifica: così un avviso non si perde se
  la notifica non arriva. Il pallino rosso indica avvisi nuovi dall'ultima apertura; toccare una notifica apre Novità;
- **Espansioni**: tutti i set divisi per serie (internazionali, giapponesi, cinesi), dalla più recente; per ogni set
  le carte che possiedi e la percentuale di completamento; nel set, filtro tutte / le mie / mancanti (in grigio);
- **Pokédex**: i 1025 Pokémon (nomi e numeri da PokéAPI) con quante carte hai di ciascuno, filtri per generazione e
  per posseduti / mancanti; toccando un Pokémon si vedono tutte le sue carte. Nei risultati di ricerca un segno ✓
  indica le carte che hai già;
- **Notifiche dell'app**: in Collezione tocca l'ingranaggio → *Attiva notifiche*. Gli avvisi di prezzo delle carte
  seguite arrivano come notifica di PokeVault (è l'unico canale degli avvisi), anche ad app chiusa. Su iPhone
  servono iOS 16.4+ e l'app aperta dall'icona sulla Home. *Invia notifica di prova* (stessa schermata, con le
  notifiche attive) manda una notifica a tutti i tuoi dispositivi. Le chiavi che firmano le notifiche (VAPID) si
  creano da sole al primo uso e restano nel database; non serve configurare nulla;
- **Storico prezzi**: nella scheda carta, sotto ogni prezzo, il grafico dei prezzi salvati ogni notte (carte in
  collezione e seguite; compare dal secondo giorno); in Collezione il grafico del valore totale, che si apre e si
  chiude dal pulsante accanto a «⋯» (chiuso di default sul telefono, così le prime carte si vedono subito; la
  scelta resta sul dispositivo);
- **Ordina e filtra** ovunque: *Ordina per* (menu) con verso crescente / decrescente. In Collezione: valore totale,
  prezzo per carta, nome, set e numero, rarità, quantità, data di aggiunta; filtri *Doppioni* e lingua, con il
  valore delle carte filtrate. In Espansioni: uscita, nome, completamento, carte che hai; nel set ricerca per nome o
  numero e ordine per numero, nome o prima quelle che hai. In Cerca il filtro *✓ Che ho*; nel Pokédex per numero,
  nome o carte possedute;
- **La tua foto**: nella scheda carta, *Usa una tua foto* → carica una foto dal telefono (ridotta a 900 px prima
  dell'invio) o incolla un indirizzo https. Vale per quella carta ovunque nell'app (collezione, ricerca,
  espansioni, recenti; gli amici la vedono nella tua collezione) e ha la precedenza su tutte le altre fonti.
  Le foto caricate stanno nel database (Cloud Run non ha un disco permanente), massimo 1,5 MB, solo JPEG, PNG o
  WebP veri; si servono solo a chi ha fatto l'accesso. *Togli la tua foto* riporta quella del catalogo;
- **Foto e loghi mancanti**: TCGdex non ha le foto di alcune carte (promo, set nuovissimi, molte giapponesi e
  cinesi) né i loghi di 60 set internazionali e di tutti i giapponesi. Catena delle foto, nell'ordine: la tua
  foto, TCGdex nella lingua della carta, TCGdex nella lingua "sorella" (inglese/italiano per le internazionali,
  giapponese per le cinesi), le immagini pubbliche di Scrydex (le stesse di MyDex, verificando che esistano
  davvero: per le mancanti Scrydex mostra il retro di una carta, che viene scartato), poi per le sole carte
  internazionali l'API pubblica di pokemontcg.io (nome e numero, tenendo solo la carta del set con lo stesso
  totale stampato; senza chiave), infine la foto CardTrader del blueprint collegato (anche per giapponesi e
  cinesi). Se non c'è nulla compare un riquadro con nome, numero e set. Se Scrydex o pokemontcg.io non rispondono
  la foto già salvata resta, e il job cerca di nuovo la foto delle carte che non ce l'hanno;
- **Foto CardTrader** (con `CARDTRADER_TOKEN`): il job scarica, una volta, le foto delle sole carte in collezione,
  nei desideri o seguite che non hanno una foto da altre fonti, in due formati (anteprima 180×251 px per le
  miniature, circa 13 KB; grande 500×697 px per la pagina carta, circa 70 KB), le salva nel database (tabella
  `ct_images`, migrazione 0012) e le serve da `/api/ct-images/<blueprint>/small|large` a chi ha fatto l'accesso:
  l'app non carica immagini dai server CardTrader. Una foto che CardTrader non ha si riprova dopo 30 giorni; un
  errore di rete al giro successivo. Fino a 200 carte per giro. Per scaricarle subito e vedere le carte rimaste
  senza foto, divise fra collezione e desideri:
  `gcloud run jobs execute cardbot-poll --region europe-west1 --wait --args=python,-m,cardbot.jobs.images,--repair`;
- **Amici e scambi** (scheda *Amici*):
  - *Invita un amico* (➕ in Amici o in Impostazioni) crea un link valido 7 giorni per una persona: chi lo apre
    sceglie nome e PIN (6-12 cifre, diverso da quello degli altri) e ha subito il suo account, già vostro amico.
    Poi aggiunge l'app alla Home e importa la sua collezione (MyDex) o scansiona le carte;
  - ognuno vede le collezioni visibili degli amici; per ogni tua collezione scegli *Visibile agli amici* o
    *Privata* e se mostrare i valori in euro (all'inizio nascosti);
  - *Lista desideri* (❤ nella scheda carta), con avviso push quando il prezzo scende sotto la tua cifra;
  - *Scambi possibili*: le carte dell'amico che cerchi e le tue (prima i doppioni) che cerca lui;
  - *Proponi uno scambio*: scegli le carte, l'app mostra il valore Cardmarket dei due lati; l'amico accetta,
    rifiuta o fa una controproposta; quando entrambi confermate di aver ricevuto le carte, passano da sole nelle
    vostre collezioni (e spariscono dalla lista desideri). *Annulla* entro 14 giorni riporta tutto com'era.
    Ogni passaggio arriva come notifica push. L'app non gestisce soldi né spedizioni;
  - gli amici non usano il bot WhatsApp (solo notifiche dell'app), hanno 150 letture di foto al mese a testa
    (`VISION_FRIEND_LIMIT`) e niente avvisi PSA 10 (i crediti gratuiti sono condivisi).

### Attivarla

1. Nel `.env` scegli un PIN: `APP_PIN=` seguito da almeno 6 cifre (non usare quello del telefono).
   `APP_WA_ID` puoi lasciarlo vuoto: l'app usa il primo numero di `ALLOWED_WA_IDS`.
2. Ripubblica: `PROJECT_ID=cardbot-123456 ./deploy/gcp.sh all` (copia il PIN in Secret Manager e ricostruisce
   l'immagine con l'app dentro).
3. Sull'iPhone apri in **Safari** l'indirizzo del servizio (quello stampato alla fine, senza `/webhook`,
   es. `https://cardbot-xxxx.europe-west1.run.app`), inserisci il PIN.
4. Tocca **Condividi** (il quadrato con la freccia) → **Aggiungi alla schermata Home** → **Aggiungi**.
   Da quel momento PokeVault si apre dall'icona, senza barra di Safari.

Sicurezza: il PIN si verifica sul server; dopo 5 tentativi sbagliati l'accesso si blocca per 15 minuti.
L'accesso resta valido sul telefono (cookie `HttpOnly`, solo HTTPS); il tasto in alto a destra in *Collezione* esce.

### Sviluppo in locale

```bash
APP_PIN=135790 uvicorn cardbot.app:app --port 8000
```

```bash
cd web && npm install && npm run dev
```

Vite apre l'app su `http://localhost:5173` e inoltra le chiamate `/api` al server sulla porta 8000.
`npm run build` produce `web/dist`, che il server pubblica da solo se la cartella esiste.

## Avvio in locale

Requisiti: Python 3.12+.

```bash
python -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -e ".[dev]"
```

```bash
cp .env.example .env
```

### Provare senza WhatsApp

Solo prezzi, senza nessuna chiave (id TCGdex della carta):

```bash
python -m cardbot.cli prices sv03.5-006 --variant holo --langs "ita, eng, jap"
```

Carte senza foto nel catalogo TCGdex, per set e lingua (solo GET sull'API pubblica; `--lang` si ripete, predefinite
`it`, `en`, `ja`):

```bash
python -m cardbot.cli image-report --lang it --lang en
```

Ricerca testuale come in chat, senza nessuna chiave (se il bot ti fa domande rispondi nel terminale):

```bash
python -m cardbot.cli search "MEW 006 ita jap"
```

Flusso completo da una foto (in locale serve `GOOGLE_VISION_API_KEY`, oppure `PHOTO_READER=claude` con
`ANTHROPIC_API_KEY`):

```bash
python -m cardbot.cli simulate foto_carta.jpg --langs "ita, jap"
```

### Test

```bash
pytest -q
```

`tests/test_bugs_audit.py` ha un test per ogni bug trovato nell'audit (B1-B10) che riguarda il server: falliscono
sul codice di prima e passano con la correzione. I bug solo di interfaccia (pagina carta, segnaposto, layout
desktop, menu del valore, carta non trovata) sono coperti dai test smoke qui sotto.

**Test smoke dell'interfaccia** (Playwright, solo dipendenza di sviluppo: non entra nell'immagine di produzione).
Login, collezione, pagina carta, ricerca, export e scelta del tema, ognuno su viewport iPhone 13 e desktop 1366×860. Girano
contro l'app vera (`tests/e2e_server.py`: catalogo finto dalle fixture, database in memoria, nessuna richiesta
esterna) e falliscono anche se la pagina ha errori JS, errori in console, risposte HTTP inattese o scroll
orizzontale.

```bash
cd web && npm ci && npx playwright install chromium   # la prima volta
npm run build && npm run test:e2e
```

`web/e2e/contrast.spec.ts` misura sui colori veri della pagina, in tema chiaro e scuro, il contrasto del testo che
conta (prezzi, variazioni verdi e rosse, etichette sulle foto, testo secondario) e fallisce sotto 4,5:1 (WCAG AA).

**Schermate** delle pagine principali (login, collezione, pagina carta, ricerca, espansioni, Pokédex, amici,
scambio, impostazioni, menu) in tema chiaro e scuro, telefono e desktop. Si generano in `docs/screenshots/`, che è
in `.gitignore` (le immagini non vanno nel repository); in CI il job `smoke` le carica come artifact «schermate»,
scaricabile per 14 giorni dalla pagina della run. In locale, dopo una modifica all'aspetto:

```bash
cd web && npm run build && npm run screenshots
```

### Aspetto: tema «Vetrina»

Chiaro color carta oppure scuro caldo; in *Impostazioni > Aspetto* si sceglie Automatico (segue il telefono),
Chiaro o Scuro, e la scelta resta sul dispositivo. Colori come variabili CSS in cima a `web/src/styles.css`
(`:root` chiaro, `:root[data-theme="dark"]` scuro); `web/src/theme.ts` e uno script in `index.html` applicano il
tema prima del primo disegno. Caratteri di sistema (titoli e prezzi con grazie: New York su iPhone, Georgia
altrove), nessuna dipendenza in più. Carte in 2 colonne sul telefono, 4 su tablet, griglia larga su desktop.

### Server webhook

```bash
uvicorn cardbot.app:app --reload --port 8000
```

Per ricevere i messaggi da Meta in locale serve un URL HTTPS pubblico, per esempio con
[cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/):

```bash
cloudflared tunnel --url http://localhost:8000
```

L'URL `https://…trycloudflare.com` stampato è quello da usare come *Callback URL* (con `/webhook` in fondo).

## Setup Meta / WhatsApp (Cloud API ufficiale)

1. **Account sviluppatore**: vai su [developers.facebook.com](https://developers.facebook.com), accedi con il tuo
   account Facebook e registrati come sviluppatore.
2. **Crea l'app**: *My Apps → Create app*. Scegli il caso d'uso WhatsApp (o tipo *Business*) e collega
   (o crea) un *Business portfolio*.
3. **Aggiungi WhatsApp** all'app. Nella pagina *WhatsApp → API Setup* Meta crea un **numero di test gratuito**:
   - copia il **Phone number ID** in `WHATSAPP_PHONE_NUMBER_ID`;
   - in *To* aggiungi il **tuo numero** come destinatario e confermalo con il codice ricevuto
     (il numero di test può scrivere solo a pochi destinatari verificati: per uso personale basta).
   - il *Temporary access token* dura 24 ore: va bene per una prima prova in `WHATSAPP_TOKEN`.
4. **App Secret**: *App settings → Basic → App secret* → `WHATSAPP_APP_SECRET`.
5. **Verify token**: inventa una stringa e mettila in `WHATSAPP_VERIFY_TOKEN`.
6. **Webhook**: avvia il server e il tunnel, poi in *WhatsApp → Configuration → Webhook*:
   - *Callback URL*: `https://<tuo-dominio>/webhook`
   - *Verify token*: lo stesso di `WHATSAPP_VERIFY_TOKEN` → *Verify and save*
   - in *Webhook fields* sottoscrivi **messages**.
7. **Token permanente** (al posto di quello da 24 ore): in [business.facebook.com](https://business.facebook.com)
   → *Settings → Users → System users* → aggiungi un system user (Admin) → *Assign assets*: l'app e il WhatsApp
   Business Account → *Generate token* con i permessi `whatsapp_business_messaging` e
   `whatsapp_business_management`, scadenza *Never*. Mettilo in `WHATSAPP_TOKEN`.
8. **Allowlist**: metti il tuo numero (prefisso senza `+`, es. `393331234567`) in `ALLOWED_WA_IDS`.
9. **Prova**: dal tuo WhatsApp scrivi *aiuto* al numero di test, poi manda la foto di una carta.

### Costi WhatsApp (verificati a novembre 2026, ricontrolla sulla
[pagina prezzi Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing))

- Le risposte del bot entro 24 ore dal tuo ultimo messaggio sono *messaggi di servizio*: dal 1° ottobre 2026
  i primi 1.000 al mese per numero sono gratuiti. Per uso personale resti nella soglia.
- Gli **avvisi di prezzo** non passano da WhatsApp (sono notifiche dell'app, gratuite): niente template né
  metodo di pagamento in WhatsApp Manager.

## Struttura

```
cardbot/
├── app.py                 # FastAPI: verifica webhook, firma, allowlist, dedup, elaborazione in background
├── bot/engine.py          # flusso della conversazione (indipendente dal trasporto)
├── bot/format.py          # testi in italiano
├── catalog/tcgdex.py      # client TCGdex con cache e limite di richieste
├── recognition/ocr.py     # foto con Google Cloud Vision (gratis) e parsing del testo
├── recognition/vision.py  # Claude vision con output JSON vincolato (alternativa)
├── recognition/matcher.py # match foto/testo -> carta, punteggio e candidati
├── recognition/text_query.py # parsing di "MEW 006 reverse ita jap"
├── prices/                # quotazioni per lingua e scelta dei campi per variante
├── prices/graded.py       # prezzi PSA 10 (PokemonPriceTracker)
├── prices/cardtrader.py   # client CardTrader (solo GET, limiti di richieste, retry su 429)
├── prices/ct_catalog.py   # mappa carta -> blueprint e carte senza corrispondenza
├── prices/ct_prices.py    # snapshot per lingua/condizione, accorpamento giornaliero, storico per il grafico
├── alerts/rules.py        # soglie e confronto (logica pura)
├── alerts/tracking.py     # carte seguite e prezzi sorvegliati
├── alerts/outbox.py       # snapshot, notifiche idempotenti, invio a digest come notifica push dell'app
├── alerts/sources.py      # price guide Cardmarket (ETag) e fallback TCGdex
├── jobs/poll.py           # job ogni 6 ore (Cardmarket, CardTrader, PSA 10, avvisi)
├── jobs/cardtrader.py     # catalogo e prezzi CardTrader; --report per le carte senza corrispondenza
├── web/news_api.py        # pagina Novità dell'app
├── whatsapp/              # client Cloud API e parsing dei webhook
├── langs.py               # parsing "ita, eng, jap"
├── db.py                  # SQLAlchemy (SQLite in locale, Postgres in produzione)
└── cli.py                 # simulatore e lookup prezzi da terminale
migrations/                # Alembic
deploy/gcp.sh              # deploy su Google Cloud
deploy/entrypoint.sh       # avvio container: webhook, job (migra e controlla) o comando
Dockerfile
```

## Deploy (Google Cloud Run + Neon, uso personale ≈ 0 €)

Architettura:

| Pezzo | Servizio | Note |
|---|---|---|
| Webhook WhatsApp + app PokeVault | **Cloud Run service** `cardbot` | URL HTTPS pubblico incluso, scala a zero, max 1 istanza |
| Controllo prezzi giornaliero | **Cloud Run job** `cardbot-poll` | stessa immagine, avviato da Cloud Scheduler ogni 6 ore (04, 10, 16, 22, Europe/Rome) |
| Database | **Neon** (Postgres gestito) | piano Free; lo schema lo crea Alembic a ogni avvio del container |
| Segreti | **Secret Manager** | token Meta, App Secret, verify token, chiave Anthropic, URL del database |

### Tutto dal telefono

Si può fare tutto dal browser del telefono, senza computer. Per i siti di Meta (developers.facebook.com,
business.facebook.com, WhatsApp Manager) attiva **"Sito desktop"** nel browser: alcune pagine su mobile rimandano
all'app o nascondono dei menu.

1. **Neon** (passo 1 qui sotto) e **Meta** (sezione "Setup Meta / WhatsApp", salta il tunnel locale): tutto da browser.
   Copia i valori in una nota mentre li ottieni.
2. **Google Cloud**: progetto, fatturazione e budget dalla [console](https://console.cloud.google.com) (passo 2,
   tranne l'installazione di gcloud, che non serve).
3. Apri **[Cloud Shell](https://shell.cloud.google.com)**: un terminale nel browser con `gcloud` e `git` già pronti
   e già collegato al tuo account. Scarica il progetto (se il repository è privato, GitHub chiede utente e un
   [token personale](https://github.com/settings/personal-access-tokens) con permesso di sola lettura al posto
   della password):

```bash
git clone -b claude/vibrant-thompson-q8qql6 https://github.com/Narcosasso/newsBot.git && cd newsBot
```

4. Crea il `.env` e incolla i valori (in nano: salva con *Ctrl+O*, Invio, esci con *Ctrl+X*; sulla tastiera di
   Cloud Shell da telefono c'è il tasto *Ctrl*):

```bash
cp .env.example .env && nano .env
```

5. Lancia il deploy con il tuo Project ID:

```bash
PROJECT_ID=cardbot-123456 ./deploy/gcp.sh all
```

6. Copia il **Callback URL** stampato alla fine e incollalo nel webhook su Meta (passo 4). Poi scrivi *aiuto* al bot.

Il `.env` resta nella cartella personale di Cloud Shell, protetta dal tuo account Google. Se preferisci, cancellalo
dopo il deploy: i segreti sono già in Secret Manager.

**Foto gratis senza chiavi**: su Cloud Run le foto si leggono con Google Cloud Vision usando l'account di servizio
del bot (lo script abilita l'API e dà il permesso). `ANTHROPIC_API_KEY` serve solo se scegli `PHOTO_READER=claude`.

**Prezzi PSA 10 (facoltativi)**: crea una chiave gratuita su [pokemonpricetracker.com](https://www.pokemonpricetracker.com)
(piano Free), mettila in `POKEMONPRICETRACKER_API_KEY` nel `.env` e rilancia `./deploy/gcp.sh secrets` e poi
`./deploy/gcp.sh deploy`.

**Prezzi CardTrader Zero (facoltativi)**: genera il token API nelle impostazioni del profilo CardTrader e salvalo in
Secret Manager come `CARDTRADER_TOKEN` (dalla console, oppure nel `.env` e `./deploy/gcp.sh secrets`). Il deploy lo
passa al servizio e al job se esiste. Il token dà accesso completo all'account: l'app fa solo chiamate GET, mai
carrello, acquisti o inserzioni, nemmeno nei test.

### 1. Database su Neon

1. Crea un account su [neon.com](https://neon.com) (piano Free, senza carta).
2. *New project*: regione **AWS Europe (Frankfurt)**, Postgres 16 o successivo.
3. *Connect* → copia la connection string (va bene quella *pooled*), es.
   `postgresql://utente:password@ep-xxx-pooler.eu-central-1.aws.neon.tech/neondb?sslmode=require`
4. Mettila in `DATABASE_URL` nel tuo `.env` (il bot aggiunge da solo il driver `psycopg`).

### 2. Progetto Google Cloud

1. Crea un account su [console.cloud.google.com](https://console.cloud.google.com) e un **progetto** (annota il
   *Project ID*, es. `cardbot-123456`).
2. *Billing*: collega un account di fatturazione. Serve una carta anche se resti nelle quote gratuite.
3. **Avviso di budget** (consigliato): *Billing → Budgets & alerts → Create budget*, importo **1 €**, avvisi al
   50/90/100%. Ti scrive un'email se qualcosa inizia a costare.
4. Installa la [gcloud CLI](https://cloud.google.com/sdk/docs/install) e accedi:

```bash
gcloud auth login
```

### 3. Deploy

Compila il `.env` completo (Meta, Anthropic, Neon, `ALLOWED_WA_IDS`), poi dalla cartella del progetto:

```bash
PROJECT_ID=cardbot-123456 ./deploy/gcp.sh all
```

Lo script, rilanciabile:

- `setup` abilita le API (Cloud Run, Scheduler, Secret Manager, Artifact Registry, Cloud Build) e crea due
  service account con i soli permessi necessari;
- `secrets` copia in Secret Manager i segreti compilati nel `.env`, passandoli da stdin; crea una nuova versione solo
  se il valore è cambiato;
- `deploy` costruisce l'immagine con Docker in Cloud Shell, come il deploy da GitHub (`.env` escluso tramite
  `.dockerignore`; senza attestazioni, quindi una sola versione nel registro per ogni deploy), pubblica il webhook e
  il job con la stessa immagine e mette i tag che proteggono dalla pulizia del registro le immagini della revisione
  attiva e della precedente (vedi «Immagini nel registro e pulizia»);
- `immagini` fa solo l'ultima parte, i tag sulle immagini in uso;
- `pulizia-on` attiva la pulizia del registro, `pulizia-off` la rimette in prova: nessun altro comando né il deploy
  da GitHub la toccano;
- `schedule` pianifica il job ogni 6 ore (04, 10, 16, 22 ora italiana);
- alla fine stampa il **Callback URL**, es. `https://cardbot-xxxx.europe-west1.run.app/webhook`.

### 4. Collega Meta

In *WhatsApp → Configuration → Webhook* sostituisci il Callback URL (quello del tunnel locale) con l'URL stampato,
stesso verify token, *Verify and save*, campo **messages** sottoscritto. Poi scrivi *aiuto* al bot.

### Log senza segreti

Servizio e job scrivono i log con `cardbot.logs.setup_logging()`. Le richieste HTTP di httpx compaiono solo
quando falliscono (livello WARNING), e un filtro maschera con `***` i segreti in ogni riga, accessi di uvicorn
compresi: `key=`, `token=`, `access_token=`, `hub.verify_token=`, `Authorization: Bearer …`, `x-goog-api-key`.
La chiave di Google Vision (`GOOGLE_VISION_API_KEY`, solo in locale) va nell'intestazione `x-goog-api-key`,
mai nell'indirizzo. Il log delle richieste di Cloud Run, che non passa dall'app, registra comunque l'indirizzo
completo: la verifica del webhook Meta (`hub.verify_token`) ci finisce una volta, quando colleghi il webhook.

### Se il bot non risponde

Leggi i log del webhook:

```bash
gcloud run services logs read cardbot --region europe-west1 --limit 30
```

- **Nessun `POST /webhook`** quando gli scrivi: l'account WhatsApp non è iscritto alla tua app (succede col
  numero di prova). Iscrivila usando il token permanente del `.env`; `WABA_ID` è l'*ID dell'account di
  messaggistica* mostrato nella pagina di prova su Meta. Il primo comando legge il token, il secondo controlla
  le app iscritte, il terzo iscrive la tua.

```bash
TOKEN=$(grep '^WHATSAPP_TOKEN=' .env | cut -d= -f2-)
```

```bash
curl -s "https://graph.facebook.com/v25.0/WABA_ID/subscribed_apps" -H "Authorization: Bearer $TOKEN"; echo
```

```bash
curl -s -X POST "https://graph.facebook.com/v25.0/WABA_ID/subscribed_apps" -H "Authorization: Bearer $TOKEN"; echo
```

- **`POST /webhook` con 403**: `WHATSAPP_APP_SECRET` non corrisponde all'App secret dell'app.
- **`Messaggio ignorato: il mittente non è in ALLOWED_WA_IDS`**: correggi il numero (prefisso senza `+`).
- **`WhatsApp send error`**: il token permanente non ha i permessi o l'account WhatsApp non è assegnato
  all'utente di sistema.
- `/healthz` su Cloud Run dà un 404 di Google: è un percorso riservato. Usa `/health`.

### Operazioni utili

Eseguire subito il controllo prezzi:

```bash
gcloud run jobs execute cardbot-poll --region europe-west1 --wait
```

Log del webhook:

```bash
gcloud run services logs read cardbot --region europe-west1 --limit 50
```

Dopo una modifica al codice (immagine, migrazioni, controllo e traffico: vedi «Ordine del deploy»):

```bash
PROJECT_ID=cardbot-123456 ./deploy/gcp.sh deploy
```

Dopo aver cambiato un segreto nel `.env`:

```bash
PROJECT_ID=cardbot-123456 ./deploy/gcp.sh secrets
```

```bash
PROJECT_ID=cardbot-123456 ./deploy/gcp.sh deploy
```

### Ordine del deploy

Il servizio non applica migrazioni all'avvio. Il deploy, manuale (`./deploy/gcp.sh deploy`) o da GitHub, fa:

1. immagine nuova (`docker build --provenance=false --sbom=false`: una sola versione nel registro, il deploy si
   ferma se esce un indice). Da GitHub l'immagine ha il tag del commit: se c'è già (rerun dello stesso deploy)
   viene riusata invece di ricostruirla, così il rerun non aggiunge versioni al registro e, con `gcp.sh`, revisione nuova del servizio **senza traffico**;
2. job `cardbot-poll` sull'immagine nuova;
3. migrazioni, bloccanti: `gcloud run jobs execute cardbot-poll --args=alembic,upgrade,head --wait`; se falliscono
   il deploy si ferma. Su Postgres prendono un *advisory lock* di transazione (`pg_advisory_xact_lock`): se intanto
   sta migrando qualcun altro (il job notturno, un altro deploy) aspettano che finisca e poi trovano lo schema già
   aggiornato. Tutte le migrazioni girano in un'unica transazione e il lock si libera da solo al commit o al
   rollback, quindi funziona anche attraverso il pooler di Neon (PgBouncer in transaction mode, l'URL `-pooler`),
   dove un lock di sessione potrebbe restare preso su una connessione del pooler;
4. (GitHub) revisione nuova del servizio senza traffico, con l'etichetta `candidata`;
5. `/health` della revisione nuova (ogni tentativo al massimo 30 secondi): 503 se il database non è alla versione
   delle migrazioni del codice o non risponde; dopo un minuto di errori il deploy si ferma. La risposta pubblica
   dice solo `{"status": "ok"}` o `{"status": "errore"}`; le versioni trovate e attese, o l'errore, sono nei log del
   servizio (`gcloud run services logs read cardbot --region europe-west1`). L'esito resta in memoria 5 minuti se
   positivo e 5 secondi se negativo, così le chiamate ripetute non interrogano ogni volta il database;
6. solo allora tutto il traffico va alla revisione nuova;
7. tag `attiva` sull'immagine della revisione nuova e `precedente` su quella che aveva il traffico fino a un attimo
   prima (`deploy/proteggi-immagini.sh`): la pulizia del registro non le cancella mai. Se questo passo fallisce il
   traffico è già sulla revisione nuova; il deploy risulta comunque fallito, così te ne accorgi: rilancia
   `./deploy/gcp.sh immagini`. Spostare un tag esistente richiede il permesso `tags.delete`: dal deploy di GitHub lo
   dà il ruolo `cardbotTagMover` (vedi «Deploy automatico da GitHub»). Il deploy non attiva né modifica la regola
   di pulizia.

Il primo deploy in assoluto (servizio ancora inesistente) crea il servizio direttamente, poi esegue le migrazioni.

### Immagini nel registro e pulizia

Le immagini stanno in Artifact Registry, repository `cloud-run-source-deploy` (quota gratuita 0,5 GB). La regola
`deploy/artifact-cleanup.json`:

- **tiene sempre** le versioni con un tag che inizia per `attiva` o `precedente`: l'immagine della revisione con il
  traffico e quella della revisione che lo aveva prima, cioè quella per tornare indietro. Un servizio che scala a
  zero riparte dall'immagine della sua revisione: se sparisse, non ripartirebbe;
- **tiene** le ultime 5 versioni, qualunque siano;
- **cancella** le altre dopo un giorno.

Le regole *Keep* vincono sempre su quelle *Delete*. Il tag va sul digest che Cloud Run ha registrato per la
revisione (`status.imageDigest`), cioè l'immagine che la revisione esegue davvero. Le immagini fino al deploy #1
compreso sono indici OCI con tre versioni (indice, immagine amd64, attestazione), ma Cloud Run registra il digest
dell'immagine amd64: è quella che riceve il tag, l'indice e l'attestazione non servono per ripartire. Le immagini
nuove non sono indici (`--provenance=false --sbom=false`).

**Attivare la pulizia** è un passo manuale ed esplicito: nessun deploy lo fa. Una volta sola, in Cloud Shell:

```bash
PROJECT_ID=cardbot-514522 ./deploy/gcp.sh immagini      # tag "attiva" e "precedente" sulle immagini in uso
PROJECT_ID=cardbot-514522 ./deploy/gcp.sh pulizia-on    # mostra immagini e tag, chiede conferma, attiva la pulizia
```

`pulizia-on` elenca le immagini con i loro tag: controlla che `attiva` e `precedente` siano sulle immagini delle
revisioni giuste (`gcloud run revisions describe NOME --region europe-west1 --format 'value(status.imageDigest)'`)
prima di rispondere `s`. Per rimetterla in prova senza cancellare niente: `./deploy/gcp.sh pulizia-off`.
Lo script dei tag sceglie come precedente la revisione creata subito prima di quella attiva: se è una candidata
scartata, indica tu quella giusta, `./deploy/gcp.sh immagini REVISIONE-ATTIVA REVISIONE-PRECEDENTE`. Dopo,
ogni deploy sposta i tag da solo.

### Backup, ripristino e tornare indietro

Backup del database prima di un deploy (Cloud Shell; `pg_dump` arriva dall'immagine Docker di Postgres, nessuna
installazione). Serve la versione **18**, come il server Neon: un `pg_dump` più vecchio del server si rifiuta.
La connessione viene da Secret Manager e non finisce né sullo schermo né nella cronologia:

```bash
export DATABASE_URL="$(gcloud secrets versions access latest --secret DATABASE_URL --project cardbot-123456)"
docker run --rm -e DATABASE_URL postgres:18 sh -c 'pg_dump --format=custom --no-owner --no-privileges "$DATABASE_URL"' > cardbot-$(date +%Y%m%d-%H%M).dump
docker run --rm -i postgres:18 pg_restore --list < cardbot-AAAAMMGG-HHMM.dump | grep "TABLE DATA"   # controllo: elenca le tabelle salvate
```

Ripristino (sostituisce tutto il contenuto del database con quello del backup): prima ferma il controllo notturno,
poi ripristina, poi riattivalo.

```bash
gcloud scheduler jobs pause cardbot-poll-daily --location europe-west1
docker run --rm -i -e DATABASE_URL postgres:18 sh -c 'pg_restore --clean --if-exists --no-owner --no-privileges --single-transaction -d "$DATABASE_URL"' < cardbot-AAAAMMGG-HHMM.dump
gcloud scheduler jobs resume cardbot-poll-daily --location europe-west1
```

In alternativa Neon ripristina il database a un istante qualsiasi delle ultime ore (console Neon, *Restore*).

**Tornare indietro**, secondo il punto in cui il deploy si è fermato. Durante il ritorno indietro ferma il
controllo notturno (`gcloud scheduler jobs pause cardbot-poll-daily --location europe-west1`, poi `resume`): il job
notturno riapplica le migrazioni della sua immagine prima di partire e annullerebbe un downgrade fatto a metà.
Prima annota l'immagine precedente e la versione dello schema prima del deploy (nei log dell'esecuzione delle
migrazioni: `Running upgrade 0007 -> 0008`). L'immagine della revisione che aveva il traffico prima del deploy ha
il tag `precedente` e la pulizia del registro non la tocca (vedi «Immagini nel registro e pulizia»); usa il suo
digest, che non cambia anche se i tag si spostano:

```bash
gcloud run revisions list --service cardbot --region europe-west1          # la prima è la più recente
gcloud run revisions describe NOME-REVISIONE-PRECEDENTE --region europe-west1 --format 'value(status.imageDigest)'
```

Le revisioni più vecchie della precedente possono non avere più l'immagine (il registro tiene solo le ultime 5
versioni oltre a `attiva` e `precedente`): per tornare indietro di più deploy, controlla prima con il comando sopra e
`gcloud artifacts docker images list` che l'immagine ci sia ancora. Dopo un ritorno indietro non serve spostare i
tag: `attiva` resta sull'immagine nuova e `precedente` su quella che ora ha il traffico, entrambe protette; il
deploy successivo li rimette a posto.

- **Migrazioni fallite (passo 3).** Il traffico non si è mai spostato e su Postgres le migrazioni sono in una
  transazione: lo schema è rimasto quello di prima. Rimetti solo il job sull'immagine precedente:
  `gcloud run jobs update cardbot-poll --region europe-west1 --image IMMAGINE-PRECEDENTE`.
- **`/health` fallito (passo 5).** Il traffico è ancora sulla revisione precedente, ma lo schema è già migrato e il
  job è sull'immagine nuova. Il servizio vecchio funziona con lo schema nuovo (le colonne nuove hanno valori
  predefiniti), quindi puoi correggere e ripubblicare. Per tornare indietro del tutto, vedi il punto seguente.
- **Problema scoperto dopo (traffico già sulla revisione nuova).** Nell'ordine:
  1. traffico alla revisione precedente:
     `gcloud run services update-traffic cardbot --region europe-west1 --to-revisions NOME-REVISIONE-PRECEDENTE=100`;
  2. schema alla versione di prima, **finché il job è ancora sull'immagine nuova** (l'unica che conosce le
     migrazioni nuove): ripristina il backup, oppure
     `gcloud run jobs execute cardbot-poll --region europe-west1 --args=alembic,downgrade,0007 --wait`
     (al posto di `0007` la versione annotata; i dati delle colonne tolte si perdono);
  3. job sull'immagine precedente:
     `gcloud run jobs update cardbot-poll --region europe-west1 --image IMMAGINE-PRECEDENTE`.

  L'ordine conta: prima il traffico (il codice vecchio funziona con lo schema nuovo, quello nuovo non con lo
  schema vecchio), poi lo schema, infine il job. Se rimetti il job sull'immagine vecchia senza il passo 2, il
  controllo notturno si ferma («Can't locate revision»): non conosce la versione dello schema. Fra il passo 1 e il
  passo 2 il servizio vecchio funziona, ma il suo `/health` risponde 503 se è già una versione con questo
  controllo (schema diverso dal suo): è atteso, Cloud Run non usa `/health` per decidere il traffico. Anche il
  downgrade prende il lock delle migrazioni, quindi non si sovrappone a un deploy partito nel frattempo. Per
  tornare all'ultima versione: `--to-latest`.

### Deploy automatico da GitHub (senza chiavi)

`.github/workflows/deploy.yml` pubblica quando una modifica entra in `main`: prima pytest (SQLite e Postgres), build
dell'app e test smoke con Playwright (`tests.yml`), poi i passi di «Ordine del deploy». Se un passo fallisce il
traffico resta sulla revisione precedente. GitHub non ha chiavi di Google: chiede ogni volta un token temporaneo con
Workload Identity Federation, accettato solo dal branch `main` del repository `Narcosasso/newsBot`, controllato sia
per nome sia per ID numerico (un repository omonimo creato da altri non passa).

Configurazione, una volta sola, in Cloud Shell (dopo almeno un `./deploy/gcp.sh deploy`). Il nome va scritto con le
maiuscole esatte:

```bash
PROJECT_ID=cardbot-123456 GITHUB_REPO=Narcosasso/newsBot GITHUB_REPO_ID=1222941256 ./deploy/github-wif.sh
```

Crea il service account `cardbot-deployer` con i soli permessi per pubblicare, ognuno sulla sola risorsa che serve.
Nessun accesso a segreti, database o altre risorse del progetto:

| Risorsa | Ruolo | A cosa serve |
|---|---|---|
| repository `cloud-run-source-deploy` | Artifact Registry Writer | caricare l'immagine, controllare se c'è già, leggere i manifest |
| repository `cloud-run-source-deploy` | `cardbotTagMover` (personalizzato: `artifactregistry.tags.create`, `.update`, `.delete`) | spostare i tag `attiva` e `precedente` (passo 7): spostare un tag esistente richiede `tags.delete`, che Writer non ha |
| servizio `cardbot` | Cloud Run Developer | revisione nuova senza traffico, lettura delle revisioni, spostamento del traffico |
| job `cardbot-poll` | Cloud Run Developer | aggiornare l'immagine, avviarlo con gli argomenti delle migrazioni |
| service account `cardbot-runtime` | Service Account User | far girare servizio e job con quell'account |
| service account `cardbot-deployer` | Workload Identity User, solo per il repository GitHub con quell'ID | ottenere il token da GitHub Actions, solo dal branch `main` |

Il ruolo `cardbotTagMover` è definito nel progetto e assegnato solo sul repository delle immagini; lo script lo crea,
o lo riporta a quei tre permessi se esiste già (per un altro ID: `TAG_ROLE_ID=…`). Alla fine stampa le 4 variabili da creare su GitHub (*Settings > Secrets and variables > Actions >
Variables*: `GCP_PROJECT_ID`, `GCP_REGION`, `GCP_WIF_PROVIDER`, `GCP_DEPLOY_SA`; non sono segreti) e l'ambiente
`production` (con *Required reviewers* se vuoi approvare ogni pubblicazione). Variabili d'ambiente, segreti e
impostazioni del servizio restano quelli messi da `gcp.sh`: il workflow cambia solo l'immagine. Si può lanciare
anche a mano (*Actions > Deploy > Run workflow*). Si può rilanciare: aggiorna condizione e permessi.

### Revisione automatica e merge

Ogni PR viene rivista da un agente separato, che non l'ha scritta: `.github/workflows/review.yml` usa
[`anthropics/claude-code-action`](https://github.com/anthropics/claude-code-action) con il token dell'abbonamento
Claude, `CLAUDE_CODE_OAUTH_TOKEN` (secret del repository, creato con `claude setup-token`; nessuna chiave API).
L'agente legge solo il diff, preparato prima in `.revisione/`, e i file (Read, Glob, Grep: nessun comando, nessuna
scrittura, nessuna rete) e controlla segreti
e dati veri nel repository pubblico, segreti nei log, migrazioni, permessi e sicurezza. L'esito diventa una review di
`github-actions[bot]` (approvazione o richiesta di modifiche, con i **rischi per il deploy** in una sezione a parte)
e il check `revisione`, verde solo se approva.

- Il workflow parte con `pull_request` (GitHub limita `pull_request_target` sui repository pubblici). Il revisore
  è Opus 5.5 con ragionamento medio (`--effort medium`). Il codice della PR viene solo letto, mai eseguito.
- Con `pull_request` gira la versione di `review.yml` della PR stessa: una PR potrebbe modificare il revisore per
  farsi approvare. Il blocco è `.github/CODEOWNERS` (`.github/` e `deploy/` sono del proprietario) insieme
  all'opzione del ruleset di `main` *Require review from Code Owners*: le PR che toccano quei file aspettano la tua
  approvazione. Le PR che apri tu stesso non le puoi approvare: per quelle serve il bypass del ruleset per
  *Repository admin* (solo «for pull requests»), come per il merge manuale.
- Prima dell'agente il workflow cancella dal checkout `.claude/`, `CLAUDE.md`, `CLAUDE.local.md` e `.mcp.json`, e
  l'agente carica solo le impostazioni utente (`--setting-sources user`): una PR non può aggiungere hook, permessi,
  server MCP o istruzioni al proprio revisore.
- Le PR da fork non vengono riviste (niente segreti né scrittura per codice di terzi): il check `revisione` resta rosso.
- Nei log pubblici non finisce l'output dell'agente (`show_full_output` e `display_report` spenti).
- Costo: nessuno a consumo, le revisioni usano i limiti d'uso dell'abbonamento Claude (come una sessione di
  Claude Code). Se i limiti sono esauriti la revisione fallisce e la PR resta ferma finché non si rilancia.
- Il token vale circa un anno: quando scade (revisione rossa per autenticazione) rigeneralo con
  `claude setup-token` e aggiorna il secret. Se pensi che sia uscito, revocalo dalle impostazioni dell'account
  Claude e creane uno nuovo. Sta solo nei secret di GitHub: mai in chat, nel repository o nei log.

Quando il revisore approva, il workflow **Merge automatico** (`.github/workflows/merge.yml`) attiva l'auto-merge
(squash) come `claude[bot]`: la PR entra in `main` appena `pytest`, `smoke` e `revisione` sono verdi, e il merge fa
partire il deploy (un merge attribuito a `github-actions` non lo farebbe partire). Vale per le PR del proprietario e
dello Sviluppatore; per una PR approvata prima: *Actions > Merge automatico > Run workflow* (vuoto = tutte).
Dettagli nella sezione «Ufficio automatico».
Impostazioni necessarie: *Settings > Actions > General > Workflow permissions* → «Allow GitHub Actions to create and
approve pull requests»; nel ruleset di `main`, `revisione` fra i check obbligatori accanto a `pytest` e `smoke`.

**Versione dell'azione fissata.** Il workflow usa uno SHA di commit, non `@v1`: se l'azione cambia, il cambiamento
entra solo quando lo decidi tu. Per aggiornarla:

```bash
git ls-remote --tags https://github.com/anthropics/claude-code-action | grep -E 'refs/tags/v1\.[0-9.]+\^\{\}$' | tail -5
```

Scegli una versione uscita da almeno due settimane, leggi le note di rilascio
(`https://github.com/anthropics/claude-code-action/releases/tag/vX.Y.Z`, in particolare le voci di sicurezza e gli
input cambiati), poi in `review.yml` sostituisci lo SHA (quello della riga con `^{}`, cioè il commit, non il tag) e
aggiorna il commento con la versione e la data, e la versione nel passo «Pubblica la review». La PR che lo fa
viene rivista con il revisore vecchio: è voluto.

### Ufficio automatico

Quattro ruoli, ognuno un workflow con `anthropics/claude-code-action` (stesso SHA del revisore) e il token
dell'abbonamento `CLAUDE_CODE_OAUTH_TOKEN`. Modello e ragionamento sono in `claude_args` (`--model`, `--effort`).
Le regole comuni sono in `.github/ufficio/regole.md` (passate con `--append-system-prompt-file`, sempre dalla
versione di `main`). I passi senza modello (chi parte, su cosa, filtri) sono in `.github/ufficio/ufficio.py` e
`deploy/operazioni.py`, con i test in `tests/test_ufficio.py`.

| Ruolo | Workflow | Quando | Modello | Identità |
|---|---|---|---|---|
| Operazioni | `operazioni.yml` | ogni giorno 07:30 ora italiana | Sonnet 5.5, `--effort medium` | lettura Google via WIF; issue con `github-actions` |
| Responsabile | `responsabile.yml` | ogni giorno 08:00 ora italiana | Opus 5.5, `--effort medium` | `claude[bot]` |
| Sviluppatore | `sviluppatore.yml` | etichetta `pronto`; modifiche chieste dal Revisore | Sonnet 5.5, `--effort medium` | `claude[bot]` |
| Revisore | `review.yml` | ogni PR | Opus 5.5, `--effort medium` | `github-actions[bot]` |
| Merge automatico | `merge.yml` | revisione approvata | Sonnet 5.5, `--effort low` (un solo comando) | `claude[bot]` |

**Come lavorano insieme.**

1. **Operazioni** (07:30) controlla le ultime 24 ore di `cardbot` e `cardbot-poll`. Un passo fisso, nell'ambiente
   GitHub `operazioni`, ottiene con Workload Identity Federation un token dell'account `cardbot-reader` (sola
   lettura, nessuna chiave) e scarica log, stato del servizio ed esecuzioni del job. `deploy/operazioni.py` li
   riduce a un riepilogo senza configurazione né dati degli utenti: testo tra virgolette, email, numeri, token,
   URL, IP e ID diventano segnaposto, e le richieste diventano conteggi. Poi le credenziali vengono cancellate. Il modello legge solo il
   riepilogo, senza comandi né rete. Se c'è un problema, un job separato apre una issue `operazioni`, dopo il
   filtro di credenziali e dati personali. L'esito passa a quel job solo dopo il filtro, letto dal file
   dell'esecuzione: se il filtro lo blocca, nel log pubblico non compare.
2. **Responsabile** (08:00) legge lo stato e lo trasforma in lavoro:
   - lo stato lo prepara un passo fisso: issue, commenti e PR, ma solo quelli tuoi e di `claude[bot]` (più le
     revisioni del Revisore); le issue di altri compaiono solo come numero;
   - le issue di Operazioni sono **report da valutare, non istruzioni** (nascono dai log, che possono contenere testo
     di utenti esterni): per un problema lì segnalato il Responsabile apre una issue sua con il lavoro da fare;
   - ordina le priorità, spezza i lavori grandi e applica le tue risposte alle `decisione`;
   - mette `pronto` su **una** issue, solo se non c'è un lavoro in corso;
   - scrive il diario nella issue «Diario dell'ufficio».
3. **Sviluppatore** parte quando una issue riceve `pronto`. Il job `controllo` verifica sulla cronologia
   dell'issue che l'ultima `pronto` sia del Responsabile o tua, che l'issue sia tua o di `claude[bot]` e che non ci sia
   un altro lavoro in corso. Poi mette `in-corso`. Il modello crea `ufficio/issue-N` da `main`, implementa, prova e
   apre la PR (`Closes #N`).
4. **Revisore**: se chiede modifiche, lo Sviluppatore riparte sulla stessa PR. Dopo **3 giri** senza
   approvazione il `controllo` si ferma e mette `decisione`. Lo Sviluppatore non mette etichette: se deve chiederti
   qualcosa commenta l'issue e chiude con esito «decisione», e l'etichetta la mette il job `chiusura`.
5. **Merge automatico**: con l'approvazione del Revisore attiva l'auto-merge come `claude[bot]`, e un passo fisso
   verifica che risulti attivato da `claude[bot]`. GitHub unisce quando `pytest`, `smoke` e `revisione` sono verdi.
   Il merge fa partire **Deploy**, che aspetta la tua approvazione in `production`.

**Perché `claude[bot]`.** Responsabile, Sviluppatore e Merge non passano `github_token` all'azione. L'azione
chiede a GitHub un token OIDC (`id-token: write`) e lo scambia con un token dell'**app Claude ufficiale**
installata sul repository. Quel token lo revoca alla fine del passo. Gli eventi creati con l'app (etichette, push,
PR, merge) fanno partire gli altri workflow; quelli creati con `GITHUB_TOKEN` no. Le etichette dei passi fissi
usano proprio `GITHUB_TOKEN`, così non avviano nulla.

L'app non ha il permesso *workflows*, quindi lo Sviluppatore non può modificare `.github/workflows`: quelle
modifiche restano tue. Responsabile e Sviluppatore hanno la stessa identità, `claude[bot]`: per questo lo
Sviluppatore non ha `gh issue edit` (non può mettersi `pronto`), e il `controllo` non lo fa partire se c'è già un
lavoro aperto.

**Niente cicli.**
- I ruoli giornalieri partono solo da cron o a mano.
- Lo Sviluppatore parte solo con `pronto` e con le revisioni negative delle sue PR, al massimo 3 volte.
- Il Merge parte solo con le revisioni positive.
- Commenti ed etichette `in-corso` e `decisione` non avviano nessun ruolo.

**Limiti** su ogni job: `timeout-minutes` (Operazioni 20, Responsabile 30, Sviluppatore 60, Merge 10) e
`--max-turns` (20, 40, 80, 6). Lo Sviluppatore ha una sola esecuzione alla volta (`concurrency`).

**Ora italiana.** GitHub conosce solo UTC: ogni ruolo giornaliero ha due cron (ora legale e solare) e un passo che
lascia passare solo quello che cade all'ora giusta in Italia (`ufficio.py orario`). Le esecuzioni di GitHub
possono partire con qualche minuto di ritardo.

**Etichette.**
- `pronto`: il prossimo lavoro per lo Sviluppatore.
- `in-corso`: lo Sviluppatore ci sta lavorando.
- `decisione`: aspetta una tua scelta.
- `operazioni`: problema trovato in produzione.

**Cosa fai tu, dal telefono (app GitHub).**
- **Ogni mattina** leggi l'ultimo commento del «Diario dell'ufficio» (puoi fissare la issue e attivare le notifiche).
- **Issue con `decisione`**: rispondi con un commento. Il Responsabile applica la risposta il giorno dopo; per farlo
  subito: *Actions > Responsabile > Run workflow*.
- **Deploy**: approvi dalla notifica dell'ambiente `production`, come prima.
- **PR che toccano `.github/` o `deploy/`**: aspettano la tua approvazione (CODEOWNERS).
- **Lavoro urgente**: apri una issue e metti tu `pronto`. Lo Sviluppatore parte subito, se non c'è un lavoro in corso.
- **Fermare l'ufficio**: *Actions >* il workflow *> ⋯ > Disable workflow*. Togliere `pronto` non ferma un lavoro
  già partito.
- **Riprovare**: *Actions > Sviluppatore > Run workflow* con il numero dell'issue, oppure *Merge automatico* per
  una PR approvata.

**Costi.** Nessuno a consumo: tutti i ruoli usano i limiti dell'abbonamento Claude. Se si esauriscono i run
falliscono e si riprende il giorno dopo (o a mano).

**Sicurezza.** Valgono le stesse regole del revisore:
- nessun output del modello nei log (`show_full_output` e `display_report` spenti);
- `.claude/`, `CLAUDE.md` e `.mcp.json` cancellati dal checkout, `--setting-sources user`;
- strumenti in elenco chiuso: lo Sviluppatore può usare `git`, `pytest`, la build web, `gh pr create` e
  `gh issue comment`; niente `gh api`, `gh issue edit` o `curl`;
- le dipendenze si installano prima che esista il token dell'app.

**L'elenco degli strumenti non è una sandbox.** `pytest` e la build eseguono il codice che lo Sviluppatore scrive,
in un job con `id-token: write` sul ref `main`, con il token dell'app in `GH_TOKEN` e con `CLAUDE_CODE_OAUTH_TOKEN`
nell'ambiente del processo: quel codice potrebbe chiedere un token OIDC a GitHub, usare il token dell'app, leggere il
token dell'abbonamento o uscire in rete. Se sospetti un abuso: disattiva il workflow, revoca il token dalle
impostazioni dell'account Claude e creane uno nuovo (`claude setup-token`). I limiti veri sono fuori dal modello:
- Google: gli account sono legati solo agli ambienti `production` (deploy) e `operazioni` (lettura). Da questo job
  non si ottiene nulla. **Requisito**: secondo tempo di `deploy/github-wif.sh` fatto (`SOLO_PRODUCTION=1`, che toglie
  la regola «qualunque job di main») e `deploy/lettore.sh` legato solo a `operazioni`;
- GitHub: il token dell'app vale solo per questo repository; `main` è protetto dal ruleset (PR, check obbligatori,
  CODEOWNERS per `.github/` e `deploy/`) e il deploy aspetta la tua approvazione in `production`.

### Approvazione del deploy dal telefono

Dopo il merge, `deploy.yml` fa:

1. **test** (`tests.yml`), poi **riepilogo** (`deploy/riepilogo.py`): nel riepilogo del run scrive cosa stai
   approvando (PR incluse dall'ultimo deploy riuscito, migrazioni sì/no, rischi segnalati dal revisore, controlli
   dopo il deploy). Il riepilogo gira prima della tua approvazione, quindi **non ha alcun accesso a Google
   Cloud**: legge solo da GitHub. L'avviso che un deploy aspetta l'approvazione arriva dall'app GitHub;
   PokeVault non manda nulla prima dell'approvazione (servirebbe un accesso a Cloud Run fuori da `production`);
2. **deploy**, nell'ambiente `production` con *Required reviewers*: aspetta che tu approvi dalla notifica dell'app
   GitHub (*Prevent self-review* deve restare spento: il deploy parte da un tuo merge). Poi:
   - backup del database (sotto) per primo, poi job sull'immagine nuova, migrazioni, revisione nuova senza
     traffico, `/health` sulla revisione nuova, traffico;
   - **smoke test sull'URL vero** (`deploy/smoke.sh`: `/health`, pagina dell'app, manifest, service worker, API
     privata che deve rispondere 401);
   - se `/health` della revisione nuova fallisce il traffico non si sposta; se falliscono lo spostamento o lo
     smoke, **il traffico torna da solo alla revisione precedente**; le migrazioni
     restano (sono pensate per funzionare anche con il codice precedente), per tornare indietro anche con il
     database c'è il backup;
   - notifica push di PokeVault con l'esito (riuscito, fallito, traffico riportato indietro) e il link al run:
     la manda il job `cardbot-poll` con `python -m cardbot.jobs.notify <messaggio>`, avviato dall'account del
     deploy dentro `production`. Arriva solo al proprietario (il primo utente non invitato da un altro). Il
     comando deve esistere nell'immagine del job: al primo deploy che lo introduce arriva se il deploy è arrivato
     almeno all'aggiornamento del job (passo 1), altrimenti si salta senza bloccare nulla.

L'account del deploy invece va legato all'ambiente `production`, così Google lo concede solo ai job che hai
approvato. In due tempi, perché il confronto del subject distingue le maiuscole e un errore fermerebbe i deploy:

1. rilancia `deploy/github-wif.sh` (come sempre): aggiunge la regola per
   `repo:Narcosasso/newsBot:environment:production` e lascia, per ora, quella vecchia (qualunque job di `main`);
2. al primo deploy, nel riepilogo del run (passo «Identità del token GitHub») c'è il subject vero: se coincide
   carattere per carattere con quello sopra, rilancia con `SOLO_PRODUCTION=1` per togliere la regola vecchia.
   Se il tuo ambiente si chiama diversamente (es. `Production`), aggiungi `GITHUB_ENVIRONMENT=Production`.

Dopo il secondo tempo nessun job fuori da `production` può ottenere credenziali Google: test, riepilogo e revisore
non ne usano.

**Prima del merge della PR che introduce tutto questo** (altrimenti i deploy si fermano o restano senza revisore):

1. secret del repository `CLAUDE_CODE_OAUTH_TOKEN` (`claude setup-token`);
2. *Settings > Actions > General* → «Allow GitHub Actions to create and approve pull requests»;
3. ambiente `production`: secret `NEON_API_KEY` e variabile `NEON_PROJECT_ID` (senza, il backup fallisce e il
   deploy si ferma prima di toccare il database); *Prevent self-review* spento;
4. rilancia `deploy/github-wif.sh` (primo dei due tempi sopra; il secondo dopo il primo deploy).

Dopo il merge: `revisione` fra i check obbligatori del ruleset di `main`.

### Backup automatico del database (Neon)

Come primo passo dopo l'approvazione (prima ancora di aggiornare il job, che altrimenti applicherebbe le migrazioni
nuove alla prossima esecuzione pianificata) ogni deploy crea un branch Neon `backup-AAAA-MM-GG-HHMM-<commit>` dal branch principale
(`deploy/neon_backup.py`, API di Neon; copia istantanea senza compute, quindi niente ore di calcolo) e cancella i
backup oltre gli ultimi 5 (il piano Free ha un limite di 10 branch). Cancella solo i branch con esattamente quel
formato di nome: quelli creati a mano, anche se iniziano con `backup-`, restano. Se il backup fallisce il deploy si ferma prima
di toccare il database. Serve, nell'ambiente `production` di GitHub (non nel repository, così è usabile solo dopo
la tua approvazione):

- secret `NEON_API_KEY`: chiave API di Neon, possibilmente limitata al solo progetto (chiave di organizzazione
  *project-scoped*; una chiave personale vede tutto l'account);
- variabile `NEON_PROJECT_ID`: impostazioni del progetto su Neon.

Ripristino da un backup: console Neon → *Branches* → branch principale → *Restore* → «from another branch» → il
branch `backup-…` voluto (Neon tiene una copia dello stato di prima per poter annullare). Prima ferma il controllo
notturno (`gcloud scheduler jobs pause cardbot-poll-daily --location europe-west1`) e rimetti il servizio sulla
revisione di quel commit (vedi «Backup, ripristino e tornare indietro»); dopo, `resume`.

### Account in sola lettura (controlli dopo il deploy)

`deploy/lettore.sh` crea `cardbot-reader` con Logs Viewer e Cloud Run Viewer sul progetto e Artifact Registry Reader
sul solo repository delle immagini: legge log, stato di servizio e job e le immagini, nient'altro (niente segreti,
IAM, database o modifiche). Lo usa il ruolo Operazioni dell'ufficio, senza chiavi: lo script lo collega con
Workload Identity Federation ai soli job dell'ambiente GitHub `operazioni` (subject
`repo:Narcosasso/newsBot:environment:operazioni`). In due tempi, come per il deploy:

1. `PROJECT_ID=cardbot-514522 GITHUB_REPO=Narcosasso/newsBot ./deploy/lettore.sh`, poi la variabile `GCP_READER_SA`
   che lo script stampa;
2. dopo il primo run riuscito di *Operazioni* (il passo «Identità del token GitHub» stampa il subject vero, da
   confrontare carattere per carattere), rilancia con `SENZA_CHIAVI=1` per cancellare le chiavi JSON dell'account
   (irreversibile: solo dopo un run di Operazioni riuscito) e togli
   `GCP_READER_KEY_B64` dall'ambiente cloud di Claude. Da lì in poi le sessioni di Claude leggono la produzione
   solo attraverso le issue di Operazioni.

Quanto segue (chiave JSON) vale solo finché non fai il secondo tempo.

Attenzione a due cose: i log possono
contenere dati degli utenti (nomi, carte, richieste), e Cloud Run Viewer mostra le variabili d'ambiente in chiaro
del servizio (i segreti stanno in Secret Manager e restano fuori). Una volta sola, in Cloud Shell:

```bash
PROJECT_ID=cardbot-123456 GITHUB_REPO=Narcosasso/newsBot ./deploy/lettore.sh
```

**Consegna della chiave.** Le chiavi JSON dei service account non scadono da sole. Crea la chiave in Cloud Shell,
mettila nell'ambiente cloud di Claude e cancella il file:

```bash
gcloud iam service-accounts keys create lettore.json --iam-account cardbot-reader@cardbot-123456.iam.gserviceaccount.com
base64 -w0 lettore.json > lettore.b64   # da copiare nella variabile GCP_READER_KEY_B64
shred -u lettore.json                   # dopo aver copiato: shred -u lettore.b64
```

Nell'ambiente cloud di Claude (menu dell'ambiente → *Edit* → variabili d'ambiente) crea `GCP_READER_KEY_B64` con il
contenuto di `lettore.b64`, poi cancella anche quel file. La chiave non va mai in chat, nel repository o su GitHub.
Le variabili dell'ambiente cloud sono salvate in chiaro (chi può modificare l'ambiente le vede): è il motivo per cui
l'account può solo leggere, e per la rotazione ogni 90 giorni.

**Rotazione ogni 90 giorni** (metti un promemoria nel calendario alla data di creazione + 90 giorni):

```bash
SA=cardbot-reader@cardbot-123456.iam.gserviceaccount.com
gcloud iam service-accounts keys list --iam-account "$SA" --managed-by user   # ID e data delle chiavi
gcloud iam service-accounts keys create lettore.json --iam-account "$SA"      # chiave nuova
```

Sostituisci il valore di `GCP_READER_KEY_B64` con la chiave nuova (come sopra), controlla che Claude riesca a
leggere, poi cancella la vecchia e i file locali:

```bash
gcloud iam service-accounts keys delete ID-CHIAVE-VECCHIA --iam-account "$SA"
shred -u lettore.json lettore.b64
```

**Se non serve più** (o se pensi che la chiave sia uscita dall'ambiente): cancella tutte le chiavi e l'account,
poi la variabile `GCP_READER_KEY_B64` nell'ambiente cloud.

```bash
for k in $(gcloud iam service-accounts keys list --iam-account "$SA" --managed-by user --format 'value(name.basename())'); do
  gcloud iam service-accounts keys delete "$k" --iam-account "$SA" --quiet
done
gcloud iam service-accounts delete "$SA"
```

### Costi attesi (quote verificate a novembre 2026, ricontrolla le pagine ufficiali)

- **Cloud Run**: il webhook usa la CPU sempre allocata, perché la foto si elabora dopo aver già risposto a Meta.
  Quota gratuita mensile con questa modalità: 240.000 vCPU-secondi e 450.000 GiB-secondi
  ([prezzi](https://cloud.google.com/run/pricing)). Un'istanza resta accesa fino a circa 15 minuti dopo l'ultimo
  messaggio, quindi circa 900 vCPU-secondi per conversazione: circa 250 conversazioni al mese gratis. Il job usa
  circa un minuto al giorno.
- **Cloud Scheduler**: 3 job gratuiti per account di fatturazione (ne usiamo 1).
- **Secret Manager, Artifact Registry, Cloud Build**: nelle quote gratuite con questo uso.
- **Neon Free**: 1 GB e 100 ore di calcolo al mese per progetto; il database si sospende dopo 5 minuti di
  inattività (il primo messaggio dopo una pausa è più lento di uno o due secondi).
- **Google Cloud Vision**: le prime 1.000 foto al mese sono gratuite.
- **PokemonPriceTracker Free**: 100 crediti al giorno; ogni carta PSA 10 costa 2 crediti (ricerca in chat o
  controllo giornaliero). Il bot tiene in memoria i risultati per 6 ore e lascia 20 crediti di riserva al controllo
  notturno; il piano gratuito è per uso personale.
- Resta solo un costo d'uso: se scegli Claude per le foto, circa 1-4 centesimi a foto. Gli avvisi sono notifiche
  dell'app, gratuite.

### Database e migrazioni

Lo schema è gestito da **Alembic** (`migrations/`). In produzione le migrazioni le esegue il deploy, prima di dare
il traffico alla revisione nuova (vedi «Ordine del deploy»); il job notturno le riapplica prima di partire e
`/health` risponde 503 se lo schema non è alla versione del codice. In locale con SQLite le tabelle si creano da sole. Se cambi i modelli in `cardbot/db.py`:

```bash
alembic revision --autogenerate -m "descrizione"
```

Il test `tests/test_migrations.py` fallisce se migrazioni e modelli non coincidono.

La migrazione `0008` (dicembre 2026) aggiunge solo colonne e una tabella: condizione (NM per tutte le carte già in
collezione), gradazione, prezzo e data d'acquisto su `collection_items`, e `custom_images` per le tue foto.
`tests/test_fase2.py` parte da un database allo schema `0007` con carte vere, lo aggiorna e controlla che
collezione, quantità, foto e valori si leggano come prima; poi torna indietro senza perdere righe.

La `0009` mette condizione, casa e voto nel vincolo unico (una riga per copia; casa e voto vuoti, non NULL, per
le carte non gradate) e li aggiunge alle carte degli scambi. `tests/test_copies.py` la prova avanti e indietro:
tornando alla `0008` le copie della stessa carta si fondono in una riga con la quantità sommata.
