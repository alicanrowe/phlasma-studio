# The PHLASMA window

A page in your browser, served by a small program on your own machine. Nothing leaves the machine (unless you set up an outside reader, below) and the page works with the network unplugged. Everything it shows comes from simulation; nothing it designs has been built.

## Install, open, close

| | Mac and Linux | Windows (PowerShell) |
|---|---|---|
| Install or upgrade | `curl -fsSL https://raw.githubusercontent.com/alicanrowe/phlasma-studio/main/installer/install.sh \| sh` | `irm https://raw.githubusercontent.com/alicanrowe/phlasma-studio/main/installer/install.ps1 \| iex` |
| Open | PHLASMA in `~/Applications`, or your app menu, or `phlasma app` | PHLASMA in the Start menu |
| Close | `phlasma app --stop` | `phlasma app --stop` |

It needs Python 3.11 or newer. Download the script first to see what it would do (`--dry-run`) or to take it away again (`--uninstall`; on Windows `-DryRun`, `-Uninstall`). Uninstalling removes the program, its icon and its entry in your LLM clients. Your runs stay.

Closing the browser tab leaves PHLASMA running in the background, so it opens at once the next time. There is one per person and machine: opening it again brings up the same one.

On Linux with an ARM processor there is no ready-made mesher (and one solver package has to be compiled), so stress maps are unavailable there. The rest works.

## What you can ask for

Ten kinds of machine and garment have their own generator. Anything else is read as one part out of one piece of material: brackets, plates, flanges, spacers, tubes, pipe holders, hooks, boxes, motor plates. It reads best in this order: the part, its sizes, its holes or screws, then the load and where it acts.

- "An aluminium plate 100 by 60 mm, 6 mm thick, with four M5 clearance holes 80 by 40 mm apart"
- "An L bracket in 6061 that holds 200 N at 80 mm from the wall, two M6 bolts"
- "A PLA holder for a 32 mm tube, two M4 screws"

What you said is underlined, what was assumed has a dashed line, and both can be changed. A part without a load takes about ten seconds. With a load it takes one to five minutes, because its strength is worked out for every size that is tried. A request that isn't understood is refused, with the words that were in the way.

### An outside reader for free wording

The built-in reader is plain code and knows a limited set of phrases. If you have a language model with a command line, PHLASMA can ask it about the requests the built-in reader can't read. This is off until you name the command, which must take a prompt on its standard input and print the answer:

```
PHLASMA_READER="claude -p" phlasma app
```

The window then offers it beside a refusal, and says so when a part was read that way. Your request goes to that program, and from there wherever it sends things. It is asked twice: one answer describes the part, the other lists what must be true of it without having seen the first. The part is checked against both, by the same code as any other part. The model never designs, and never decides whether something passes.

## Where things are

`~/.phlasma/app-data` (or `PHLASMA_APP_HOME`):

- `runs/ID/` is one run: `app.json` what was asked, `out/` the ordinary PHLASMA run folder with the files to make the part and the sealed record, `view/` what the window draws. Nothing is ever deleted for you. Delete a run by deleting its folder.
- `window.json`, `window.lock`, `window.log`: the open window's address, and its log when it was started from the icon.

Each run is its own process, so a crash can't take the window down and Stop really stops. At most half your processor cores (and no more than four) are used at once; `--workers N` changes that. If PHLASMA is closed in the middle of a run, that run is marked as stopped.

## Agents

Runs an agent makes over MCP go to the same place and appear in the window while they happen. An agent can also list the runs, read one, change one input and run it again, and open the window for you (`app_runs`, `app_view`, `app_edit`, `app_open`). When an agent or a script names an output folder, the run goes there and not into the window.

## A tower, read from your laptop

Run PHLASMA on the tower as usual (`phlasma app --no-open`), and open a tunnel from the laptop:

```
ssh -N -L 8760:127.0.0.1:8760 you@your-tower
```

Then open http://127.0.0.1:8760 on the laptop. If PHLASMA is open on the laptop too, use another number on the left: `-L 8770:127.0.0.1:8760`, and http://127.0.0.1:8770. This is the safest way: the tower answers nobody but itself.

On a private network such as a VPN you can skip the tunnel: `phlasma app --no-open --host ADDRESS`, with the tower's own address on that network. It prints an address with a key in it. Open that once per browser; the key is kept after that and stays the same after a restart (delete `key` in the data folder to change it). Whoever has the key can run jobs on the tower. The connection itself is not encrypted, so never do this on a network you share with strangers, or on the internet.

To keep it running on an Ubuntu tower, `tower/phlasma-app.service` is a service for your own user. Its first lines say how to turn it on. Nothing turns it on for you.

## What the server refuses

Requests that name another host (so a web page can't reach it by renaming itself to your machine), changes that come from another site, anything that is not JSON or is over 4 MB, and every path outside the run or the page, links included. With `--host`, everything without the key. `tests/test_app_server.py` checks each of these.
