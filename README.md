# Radio playlists by country

Internet radio playlists for MotionTV and other M3U players, rebuilt daily from
[Radio Browser](https://www.radio-browser.info). Every station's category (`group-title`) is its country.

| File | Contents |
|---|---|
| `world.m3u` | Every country in one list, in alphabetical order, up to 25 stations each |
| `countries/<code>.m3u` | One country, up to 100 stations (`ma.m3u`, `fr.m3u`…) |
| `index.json` | The list of all playlists, with names, flags and station counts |

## Build

Python 3.13, nothing to install:

```
python -m unittest discover -s tests
python scripts/build.py               # full build into dist/, about 4 minutes
python scripts/build.py --skip-probe  # without testing streams
```

## How it stays clean

- Only stations that passed Radio Browser's own check, without duplicates, video or unusable addresses.
- Every published stream is tested daily. A station goes after 3 failed days in a row and returns once it plays.
  Refusals and timeouts are not counted: stations often refuse data centres or other countries.
- A result more than 15% smaller than the last one is not published, and neither is anything if Radio Browser
  is unreachable. The playlists already online stay.
- `state/` remembers failed days and which stations are listed, so lists stay steady from day to day.

## Settings

- `config.json`: stations per country, logos on or off, failed days before removal.
- `blocklist.txt`: stations or hosts to leave out, for example when a station asks.

## Publishing on GitHub

In a public repository, set **Settings → Pages → Source** to **GitHub Actions**, then run **Update playlists** once
from the Actions tab. It runs daily after that. The address to add in MotionTV is
`https://<owner>.github.io/<repository>/world.m3u`.

## Rights

Radio Browser declares its station data public domain. Station names, logos and audio belong to the stations. These
files only link to them; nothing is copied or restreamed.
