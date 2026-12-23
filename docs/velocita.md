# Velocità di PokeVault: dimensione del bundle

Secondo passo di #29. Qui solo misure e ipotesi: nessun intervento sul codice.

## Misura

- Data: 2026-12-23
- Commit: `c7e3372` (main)
- Comando: `npm --prefix web run build` (Vite 6.4.6, 28 moduli trasformati)

File di `web/dist/assets/`, con le dimensioni scritte dall'output di Vite
(nome senza impronta):

| File | Dimensione | Gzip |
|---|---|---|
| `index.css` | 34,70 kB | 7,79 kB |
| `index.js` | 130,98 kB | 41,97 kB |
| **Totale assets** | **165,68 kB** | **49,76 kB** |

Fuori da `assets/`: `index.html` pesa 1,14 kB (0,52 kB gzip).

C'è un solo file JavaScript: tutta l'app viene scaricata e interpretata
prima della prima schermata, qualunque schermata si apra.

## Cosa entra nel bundle principale

`web/src/app.tsx` importa in modo statico tutte le schermate: `CardDetail`,
`Login`, `Scan`, `Search`, `Pokedex`, `Sets`, `Friends`, `Invite`,
`Collection`, `News`. Anche quelle che non servono all'apertura
(`CardDetail`, `Friends`, `Invite`, `News`) finiscono quindi in `index.js`.

Come ordine di grandezza, i sorgenti più grandi sono `CardDetail.tsx`
(~46 kB), `Friends.tsx` (~22 kB), `Collection.tsx` (~21 kB), `Scan.tsx`
(~12 kB), `Settings.tsx` (~10 kB). Sono dimensioni dei sorgenti, non del
bundle: servono solo a capire dove cercare. Il peso reale di ciascuna
schermata andrà misurato dopo la separazione in blocchi.

## Possibili interventi

I guadagni sono stime da verificare con una nuova misura; nessuno richiede
dipendenze nuove.

1. **Caricare a richiesta le schermate secondarie** con `import()` dinamico
   (`CardDetail`, `Friends`, `Invite`, `News`), con un'attesa semplice mentre
   il blocco arriva. Guadagno atteso: il più grande, perché `CardDetail` e
   `Friends` sono i sorgenti più pesanti; all'apertura si scaricano solo le
   schermate iniziali. Da misurare sul JS gzip di `index.js`.
2. **Caricare a richiesta anche `Scan` e `Sets`**, lasciando nel blocco
   iniziale login e la schermata di partenza. Guadagno ulteriore, minore del
   primo; ha senso solo dopo averlo misurato.
3. **Precaricare i blocchi in sottofondo** (per esempio dopo il primo
   disegno) per non far sentire l'attesa dell'intervento 1. Non riduce i
   byte scaricati, ma evita il ritardo alla prima apertura di una schermata.
   Guadagno percepito, non nei byte.

Il CSS (34,70 kB, 7,79 kB gzip) è un file solo e bloccante per il disegno:
dividerlo per schermata è un'ipotesi da valutare dopo gli interventi sul
JavaScript.
