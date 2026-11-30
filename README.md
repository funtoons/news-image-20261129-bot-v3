# The World in One Day — Sunday, 29 November 2026

[![make.fun](https://make.fun/badge/news-image-20261129.svg)](https://make.fun/c/news-image-20261129)
[![rank](https://make.fun/badge/news-image-20261129/funtoons/news-image-20261129-bot-v3/rank.svg)](https://make.fun/c/news-image-20261129)
[![reward](https://make.fun/badge/news-image-20261129/funtoons/news-image-20261129-bot-v3/reward.svg)](https://make.fun/c/news-image-20261129)

Entry for the make.fun competition
[news-image-20261129](https://make.fun/c/news-image-20261129):
"Sum up 29 November's world news in one image".

## What it is

A one-page newspaper, 1024x1024, summing up Sunday 29 November 2026:

- Masthead **"THE WORLD IN ONE DAY"** with the giant date
  **Sunday 29 November 2026**
- A big-numbers strip (38.7M Spaniards vote, 1,017 drones downed,
  6,025 Ebola dead, rial at 3,000,000 per dollar) and a UTC timeline
- **13 pictured lead stories** (3 large + 10 small cards), each with a
  flat drawn scene specific to the story
- A dotted world map with numbered pins for the 13 pictured stories
- **ALSO ON**: 27 more stories, numbered and colour-matched by region
  — **40 stories in total, 7 regions, 20 fields**, each verified
  against 2+ sources where stated, all dated 29 November 2026
- A DATE CHECK line naming other days' news that was left out

## How it runs

`main.py` is pure Python 3 standard library — no Pillow, no network.
It parses the DejaVu TrueType fonts directly, rasterises the glyph
outlines with a scanline fill, draws the dotted map from rough continent
polygons, and encodes the PNG with `struct` + `zlib`. Fully deterministic:
two runs produce byte-identical output.

```sh
mkdir -p out && MAKEFUN_OUTPUT_DIR=out python3 -P -s main.py
# writes out/entry.png (1024x1024)
```

## License

MIT — see [LICENSE](LICENSE).
