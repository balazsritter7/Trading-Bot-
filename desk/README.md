# Mio Trading Desk

Magyar nyelvű, privát papírkereskedési monitor. A felület három, egyenként 10 000 USD-s papírstratégiát mutat: Hyperliquid, V-Master Alpaca Paper és a volumen-szkenner papírkönyve. Az összesített induló tőke 30 000 USD. Emellett látszik a 4 negyedes makró rezsim és a volumen-szkenner élőben.

## Helyi futtatás

```bash
cd desk
npm install
npm run dev
```

Az adatok a nyilvános `balazsritter7/Trading-Bot-` GitHub állapotfájlokból és a Hyperliquid `allMids` végpontjáról jönnek. A Makró Rezsim fül a `/api/macro` útvonalon, kb. 15 perces gyorsítótárral, ingyenes Yahoo Finance / Stooq napi árfolyamokból számol 4 negyedes valószínűséget, API-kulcs nélkül. Az Alpaca Paper kulcsok opcionálisak: ha a szerveren be van állítva az `ALPACA_API_KEY` és az `ALPACA_SECRET_KEY`, a V-Master fül az élő paper számlát olvassa. Kulcsok nélkül a mentett, egyeztetett Alpaca pillanatképet mutatja, ha az egyenlegtörténet 10 000 USD-s alapról indul és nincs igazolatlan töréspont.

A böngésző soha nem kap Alpaca titkot. Minden külső hívás szerveroldali API útvonalon megy, rövid gyorsítótárral.

A pozíciók, kötések és trade setupok kattinthatók. A Szkenner fülön a papírkönyv tőkegörbéje az induló 10 000 USD alapvonallal jelenik meg, a volumen-kiugrások és a legnagyobb forgalmú sorok pedig megnyitják ugyanazt a TradingView gyertyapanelt. A megnyíló panel TradingView `lightweight-charts` gyertyákat mutat belépő, kilépő, stop és cél szintekkel. A gyertyák a `/api/candles` útvonalon jönnek: kriptóra Hyperliquid `candleSnapshot` (Binance tartalék), részvényre és ETF-re Yahoo Finance (napi tartaléknak Stooq). API-kulcs nem kell.
