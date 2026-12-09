# Dashboard font

`dashboard-font.woff2` is the real dashboard font: **Cairo** (variable),
self-hosted. It covers Arabic and Latin, with a variable weight range of
200–1000 (plus a slant axis, unused here).

- Font: Cairo (variable), Arabic + Latin coverage
- File: `dashboard-font.woff2` (~173 kB), converted from the source TTF with
  fontTools (`flavor: woff2`, variable axes kept)
- Source: <https://github.com/google/fonts> — `ofl/cairo/Cairo[slnt,wght].ttf`,
  downloaded from `main` at commit a2c83daed9bc723922de8d0a9512990bd3d91df4
  (2026-06-02); font internal version 3.130
- Licence: SIL Open Font License 1.1 — full text beside this file in `OFL.txt`

To replace it: download the variable TTF again (same source), convert it to
WOFF2 keeping the variable axes, overwrite `dashboard-font.woff2` (same name,
same folder), and update this README. If the weight range changes, edit
`weight` in `../fonts.ts` and re-run `npm run typecheck`, `lint` and
`next build` in `apps/web`. The app never requests a font from the web.

## Latin display font: Inter Tight

`inter-tight-latin.woff2` is **Inter Tight** (variable, Latin subset, weight 100–900), the
typeface of the Osiris design system shared with ManyOsirisChat. The dashboard stack is
`Inter Tight, Cairo`: Latin text uses Inter Tight and any Arabic character falls through to
Cairo, so Arabic support is unchanged (D.2).

- Source: the `@fontsource-variable/inter-tight` npm package (`files/inter-tight-latin-wght-normal.woff2`)
- Licence: SIL Open Font License 1.1 — full text beside this file in `OFL-InterTight.txt`
- Self-hosted through `next/font/local` in `../fonts.ts`; no web font request is made.
