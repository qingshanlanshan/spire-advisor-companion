# Third-party notices

## SpireAdvisor

This project works with the [SpireAdvisor](https://github.com/YuuLuo/spire-advisor) mod. At run time it
loads the mod's own Python code (frame format, tokenizer, model) from **your installed copy of the mod**;
none of that code is included here.

Two parts of this project are derived from SpireAdvisor's source code:

- `whatif/maproute.py`: a Python port of the mod's map-route summary (`CalcRoute` in
  `ObsEncoder.Calc.cs`).
- `whatif/route.py`, `_refresh_map_trailers`: an approximation of the mod's `?`-room odds encoding
  (`EncodePubMapNodeOdds` in `ObsEncoder.PublicV2.cs`).

SpireAdvisor is distributed under the MIT License:

```
MIT License

Copyright (c) 2026 YuuLuo

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Slay the Spire 2

Slay the Spire 2 is a game by Mega Crit. This project is not affiliated with or endorsed by Mega Crit or
the SpireAdvisor author. Chinese names of cards, relics and events are read at run time from your installed
copy of the game (`SlayTheSpire2.pck`, read-only); no game files are included in this repository.
