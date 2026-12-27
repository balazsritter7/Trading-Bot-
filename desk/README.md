# Mio Trading Desk

Magyar nyelvű, privát papírkereskedési monitor. A felület a Hyperliquid paper botot, a V-Master Alpaca naplót, a 4 negyedes makró rezsimet és a volumen-szkennert mutatja élőben.

## Helyi futtatás

```bash
cd desk
npm install
npm run dev
```

Az adatok a nyilvános `balazsritter7/Trading-Bot-` GitHub állapotfájlokból és a Hyperliquid `allMids` végpontjáról jönnek. A Makró Rezsim fül a `/api/macro` útvonalon, kb. 15 perces gyorsítótárral, ingyenes Yahoo Finance / Stooq napi árfolyamokból számol 4 negyedes valószínűséget, API-kulcs nélkül. Az Alpaca Paper kulcsok opcionálisak: ha a szerveren be van állítva az `ALPACA_API_KEY` és az `ALPACA_SECRET_KEY`, a V-Master fül az élő paper számlát olvassa. Kulcsok nélkül a naplóból rekonstruált állást mutatja.

A böngésző soha nem kap Alpaca titkot. Minden külső hívás szerveroldali API útvonalon megy, rövid gyorsítótárral.
