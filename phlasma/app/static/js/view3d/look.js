// How sizes look over the picture. Kept with the code that places them, because each measurement of a label is made with these rules.
const css = new CSSStyleSheet();
css.replaceSync(`
.dim-lines path{fill:none;stroke:#fff;stroke-width:1;stroke-linecap:round}
.dim-lines .under{stroke:#000;stroke-opacity:.45;stroke-width:3.5}
.dim-lines .ext{stroke-opacity:.34}.dim-lines .lead{stroke-opacity:.34}.dim-lines .run{stroke-opacity:.82}.dim-lines .ticks{stroke-width:1.5}
.dim-lines .was{stroke-opacity:.5}.dim-labels .dim.was{color:#a6a6a6}
.dim-lines .hid{stroke-opacity:.3;stroke-dasharray:2 5}
.dim-lines .tape{stroke-opacity:0;transition:stroke-opacity .18s}.dim-lines .tape.inner{stroke-dasharray:4 4}.dim-lines .tape.girth{stroke-opacity:.34}.dim-lines .hot .tape,.dim-lines .lit .tape{stroke-opacity:.9}
.dim-lines .behind .run,.dim-lines .behind .ticks{stroke-opacity:.28}.dim-lines .behind .under{stroke-opacity:0}
.dim-lines .lit .run,.dim-lines .lit .ticks{stroke-opacity:1;stroke-width:2}
.dim-labels .dim{position:absolute;left:0;top:0;display:block;white-space:nowrap;margin:0;border:0;font:400 .88rem/1.25 var(--text);padding:3px 5px;border-radius:4px;color:#b9b9b9;background:none;text-shadow:0 0 3px #000,0 0 6px #000,0 0 10px #000;transition:background .15s,color .15s}
.dim-labels .dim.slid{transition:background .15s,color .15s,transform .22s cubic-bezier(.2,.7,.2,1)}
.dim-labels .dim b{font:500 .95rem/1.25 var(--text);font-variant-numeric:tabular-nums lining-nums;color:#fff;letter-spacing:.002em}
.dim-labels .dim s{font:400 .88rem/1.25 var(--text);font-variant-numeric:tabular-nums lining-nums;color:#8f8f8f;margin:0 .4em 0 0}
.dim-labels .dim em{font:400 .8rem/1.25 var(--text);color:#8f8f8f;margin-left:.45em}
.dim-labels .dim.live{pointer-events:auto;cursor:pointer}
.dim-labels .dim.live b{border-bottom:1px solid #8a8a8a;padding-bottom:1px}
.dim-labels .dim.live:hover b,.dim-labels .dim.lit b,.dim-labels .dim.live:focus-visible b{border-bottom-color:#fff;box-shadow:0 1px 0 #fff}
.dim-labels .dim.live:hover,.dim-labels .dim.lit,.dim-labels .dim.live:focus-visible{background:none;color:#fff}
.dim-labels .dim.live:hover b,.dim-labels .dim.lit b{color:#fff}.dim-labels .dim.lit s,.dim-labels .dim.live:hover s{color:#a8a8a8}
.dim-labels .dim.editing{color:#fff}
.dim-lines,.dim-labels{transition:opacity .16s}.dim-lines.away,.dim-labels.away{opacity:0;transition-duration:.08s}
.stage .shade{position:absolute;left:0;top:0;background:#000;box-shadow:0 0 34px 26px #000;border-radius:2px;pointer-events:none}
.pin{display:none}
@media (prefers-reduced-motion:reduce){.dim-labels .dim.slid{transition:none}}
`);
document.adoptedStyleSheets = [...document.adoptedStyleSheets, css];
