---
name: medit-music
description: Compose, arrange and check music in medit using notes and render measurements when audio playback is unavailable.
---

## Comporre senza ascolto diretto

Per composizione, arrangiamento e mix, parti da project_info. Identifica metro, tonalità, sezioni e ruolo in primo piano. Segui il riferimento dell'utente. Distingui sempre partitura, misure del render e ipotesi percettive. Non dichiarare di aver ascoltato.

### Scrivere una frase

- Progetta prima il ritmo del motivo e una pausa riconoscibile. In 4/4 su Am prova add_melody con "r:0.5 E5:0.5 C5:1 A4:1 r:1". Su F rispondi con "r:0.5 E5:0.5 C5:1 A4:0.5 G4:0.5 F4:1". Stesso attacco, chiusa diversa. Adatta gradi, registro e lunghezza al progetto. Con get_notes verifica la somma dei beat e dove cadono gli accenti.
- Sul cambio di accordo conserva le note comuni, muovi le altre per passi piccoli. Controlla le note lunghe contro l'accordo locale. Una tensione che risolve può restare. Per la voce lascia respiri e allinea le sillabe toniche ai punti forti.
- Confronta attacchi di cassa e basso. Per più spinta falli coincidere sui punti forti, per più spazio accorcia il basso prima del colpo seguente. Alterna risposte del lead e della voce. Se il ritornello deve aprirsi, prova prima a sottrarre uno strato nella strofa o alzare il registro del motivo. Riserva il fill alla transizione.

### Verificare una scelta

1. Leggi get_notes per le parti MIDI. Se puoi vedere immagini usa anche preview. Misura con analyze_mix(start_bar=3, end_bar=6, by_bar=true) adattando le battute alla transizione. Gli estremi sono inclusi. Confronta rms_db, peak_db e low_share_pct (quota di energia 20–250 Hz). Un picco isolato indica un possibile accento, un aumento persistente di RMS indica maggiore energia. Il volume da solo non dimostra efficacia musicale.
2. Se il basso domina, ripeti lo stesso intervallo con track per basso e batteria. Verifica prima sovrapposizioni e durate, poi livelli ed EQ. Se mono_loss_db è alta e correlation negativa, controlla widening e doppie tracce in mono. Un valore nullo su silenzio non è un difetto.
3. Cambia una cosa alla volta e rimisura le stesse battute. Se peggiora il criterio scelto, annulla la tua modifica. Controlla true_peak_db sul mix completo e review_song. Riporta una differenza concreta con le battute e lascia al musicista il giudizio su timbro, dizione ed emozione.
