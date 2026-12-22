# Radio playlists by country

Internet radio playlists for MotionTV and other M3U players, rebuilt daily from
[Radio Browser](https://www.radio-browser.info). Every station's category (`group-title`) is its country.

## Global playlist

**Direct link: [https://oaatiq.github.io/radio-playlists/world.m3u](https://oaatiq.github.io/radio-playlists/world.m3u)**

All countries in one playlist. To copy it into MotionTV or any M3U player:

```
https://oaatiq.github.io/radio-playlists/world.m3u
```

About 3,800 stations in 234 countries and territories: up to 25 per country, countries in alphabetical order.

## One country

Up to 100 stations each. Use the country's two-letter code in small letters:

```
https://oaatiq.github.io/radio-playlists/countries/ma.m3u
```

`ma` is Morocco, `fr` France, `us` the United States. Every country's link, name and station count is in
[`index.json`](https://oaatiq.github.io/radio-playlists/index.json).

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
- `extra_stations.json`: stations Radio Browser does not have. Each needs a new `id` (a UUID), `name`, `country` code
  and `url`; `logo`, `tags` and `source` are optional. They are tested daily like the others and always get a place
  in both playlists. Only add streams the broadcaster leaves open, without a login or token.
- `blocklist.txt`: stations or hosts to leave out, for example when a station asks.

## Publishing your own copy

In a public repository, set **Settings → Pages → Source** to **GitHub Actions**, then run **Update playlists** once
from the Actions tab. It runs daily after that, and the global playlist is at
`https://<owner>.github.io/<repository>/world.m3u`.

## Rights

Radio Browser declares its station data public domain. Station names, logos and audio belong to the stations. These
files only link to them; nothing is copied or restreamed.
