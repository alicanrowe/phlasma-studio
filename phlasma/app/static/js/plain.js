// What sits behind each check, in plain English. Its name, its question and its figures come with the view (words.py).
import { nice, regroup } from './format.js';

const WHY = [
  // connected, moving, colliding: the yes-or-no checks
  [/^parts are connected/i, 'No part is loose or floating.'],
  [/^every part is a whole/i, 'The drawing has no holes in its skin, so what was checked is what a machine would cut.'],
  [/^moves only where it should/i, 'Nothing can slip or turn in a direction it isn’t meant to.'],
  [/^nothing collides/i, 'The parts were moved through their whole travel and never ran into each other.'],
  [/^reaches both ends/i, 'It gets all the way from one end to the other.'],
  [/^does its job at both ends/i, 'It still does what it’s for when fully open and fully closed.'],
  [/^fits have/i, 'Parts that slide have room to slide, and parts that grip do grip.'],
  [/^no wall too thin/i, 'Every wall is thick enough to make and to last.'],
  [/^parts can be bought|^bought parts are/i, 'Each part is a stock size or can be cut and machined.'],
  // clamp
  [/survives? over-tightening|holds a hard twist/i, 'A hand can squeeze harder than you asked for. Even then nothing must stay bent.'],
  [/^inside corners/i, 'Stress crowds into an inside corner, so that is where a frame like this starts to bend or crack. The rounding spreads it out.'],
  [/^full opening with the pad/i, 'The pad on the end of the screw takes up room. What’s left has to be the opening you asked for.'],
  [/^back of the frame/i, 'Squeezing tries to bend the frame open, and its back takes most of that.'],
  [/^handle is short/i, 'A longer handle would let a hand turn harder than the screw can take.'],
  [/^handle doesn.t bend/i, 'The bar you turn it with must spring back straight.'],
  [/^[xy] guide blocks? resist/i, 'The load sits off to one side of the guides, so it also tries to tip them.'],
  [/^doesn.t ring/i, 'A spring worked at close to its own natural beat shakes itself apart.'],
  [/^survives repeated squeezing/i, 'Squeezed and let go again and again, the wire must not crack.'],
  [/^shaft doesn.t sag/i, 'A shaft that sags runs out of line with what it turns.'],
  [/^shaft step/i, 'The corner where the shaft gets thinner is where it would crack first.'],
  [/gear shaft holds the twist/i, 'The torque twists the shaft. It must spring back. Bending isn’t counted.'],
  [/shaft is strong enough/i, 'The shaft is bent and twisted at once. It must spring back.'],
  [/key holds$/i, 'The key passes all of the turning force between the gear and its shaft.'],
  [/metal under (?:its|the) teeth/i, 'The groove for the key cuts into the gear from inside. What’s left under the teeth must carry them.'],
  [/^tooth faces don.t pit/i, 'The teeth press on each other along a thin line. Too hard, and small pits break out of their faces.'],
  [/^gear width suits/i, 'Gears that are too wide carry the load on one edge.'],
  [/^wall holds where/i, 'The bolts sit outside the wall, so the pressure tips each rim and bends the wall beside it. It must not stay bent.'],
  [/^flanges hold/i, 'The pressure pulls on the rims through the bolts. They must not stay bent.'],
  [/nut.*(?:holds|strong|strip|thread|wear|press)/i, 'The nut’s thread carries the whole load. It’s softer than the screw, so it goes first.'],
  [/^cloth stays outside/i, 'If the cloth sank into the body, the shape on screen would be smaller than the one you’d sew.'],
  [/^cloth has come to rest/i, 'The sizes are only read once the cloth hangs still.'],
  [/^cloth isn.t stretched/i, 'Leather and cloth give a little. Past that they pull at the seams.'],
  [/^seams are closed/i, 'A gap here would mean the pieces can’t be sewn together as drawn.'],
  [/^length is what|^room round the/i, 'Measured on the finished piece as it hangs, not on the flat pattern.'],
  [/^there is room round the hips/i, 'Without it the skirt would ride up when you walk.'],
  [/spine (?:at the force|holds a hard twist)/i, 'A hand can squeeze harder than you asked for. Even then the back of the frame must not stay bent.'],
  [/top arm (?:at the force|holds a hard twist)/i, 'A hand can squeeze harder than you asked for. Even then the top arm must not stay bent.'],
  [/spine bending|frame spine/i, 'Squeezing tries to bend the frame open, and its back takes most of that. This asks how many times the load it could take before it stays bent.'],
  [/(top )?arm bending|top arm holds/i, 'The screw pushes this arm away from the other one. This asks how many times the load it could take before it stays bent.'],
  [/hand torque makes the force/i, 'Turning the screw by hand has to produce at least the squeeze you asked for.'],
  [/screw proof load|survives a hard twist/i, 'If someone tightens it as hard as they can, the screw must not stay stretched.'],
  [/thread stripping|threads don.t strip/i, 'The screw’s thread must not tear out of the softer frame when it’s fully tightened.'],
  [/wall beside the screw|metal beside the screw/i, 'There has to be enough metal left on each side of the hole for the screw.'],
  [/arm wide enough to cut|frame wide enough/i, 'A strip narrower than the plate is thick can’t be cut cleanly.'],
  [/screw reaches the full/i, 'The screw must be long enough to close the whole opening.'],
  [/clamp screw, 0 to rated|(?:screw|frame) survives repeated/i, 'Tightening and loosening it again and again must not crack it.'],
  // stage
  [/^x axis: the motor|^x motor is strong/i, 'The motor has to start, move and stop the load at the speed you asked for.'],
  [/^y axis: the motor|^y motor is strong/i, 'The motor has to start, move and stop the load at the speed you asked for.'],
  [/^([xy]) step(?: resolution|s are fine)/i, 'The smallest movement the motor and screw can make.'],
  [/^([xy]) carriage (?:plate sag|stays flat)/i, 'How far the moving plate bends under the load at its middle.'],
  [/^base plate (sag|stays)/i, 'How far the base bends under everything it carries.'],
  [/^([xy]) guide blocks? (?!resist)/i, 'How much of what the sliding guides are rated for is being used.'],
  [/([xy]) motor (?:winding|stays cool)/i, 'How hot the motor gets when it’s held on for a long time.'],
  // spring
  [/shear stress at solid|squeezed shut/i, 'Even pressed until its coils touch, the wire must spring back to its full length.'],
  [/absolute stability|^doesn.t buckle/i, 'A spring that’s too long for its width buckles when it’s squeezed.'],
  [/outside diameter within|^fits the hole/i, 'The spring’s outside must be smaller than the space it goes in.'],
  [/soft end of the modulus|softest wire/i, 'Real wire varies. Even the softest batch must push about as hard as you asked.'],
  [/stiff end of the modulus|stiffest wire/i, 'Real wire varies. Even the stiffest batch must not push much harder than you asked.'],
  // shaft
  [/static factor|^bearings don.t dent/i, 'Pressed too hard, the balls leave small dents in their tracks, and the bearing runs rough from then on.'],
  [/^bearing '.*L10h|basic rating life|^bearings last/i, 'How long nine bearings in ten would run at this load and speed.'],
  [/static yield factor|^shaft is strong/i, 'How many times the load it could take before staying bent.'],
  [/shaft slope|^shaft stays straight/i, 'A shaft that tilts too much inside its bearings wears them out.'],
  [/grease limit|^bearings can run/i, 'How far below the fastest safe speed for greased bearings it runs.'],
  [/rotating bending|^shaft survives turning/i, 'Each turn bends the shaft back and forth. It must not crack over its life.'],
  // jack
  [/^thrust bearing/i, 'The whole load comes down through the screw. This bearing takes it, so the motor’s own small bearings carry none.'],
  [/screw root|^screw is strong/i, 'The thinnest part of the screw carries the whole load and the twist that turns it.'],
  [/euler|column buckling|^screw doesn.t buckle/i, 'A long thin screw pushed from its end can suddenly bend sideways.'],
  [/pull.?out torque|^motor is strong/i, 'The motor’s turning force at this speed against what lifting needs.'],
  [/self.?locks?|power off/i, 'Friction in the thread must stop the load from driving the screw backwards.'],
  // gears
  [/pinion lewis|^pinion teeth|^small gear.s teeth/i, 'One tooth can carry the whole load. It must not stay bent.'],
  [/gear lewis|^gear teeth|^large gear.s teeth/i, 'One tooth can carry the whole load. It must not stay bent.'],
  [/contact ratio|teeth hand over|teeth overlap|next teeth meet/i, 'The next pair of teeth has to meet before the last pair lets go, or it runs rough.'],
  [/outlines do not overlap|mesh without clash/i, 'The gears were turned through a full tooth and their shapes never cut into each other.'],
  [/tooth thickness|right thickness/i, 'Measured where the two gears roll on each other.'],
  [/at least 17 teeth|has enough teeth/i, 'Fewer than 17 teeth weakens each tooth at its root.'],
  [/at least 3 circular|gears are wide enough/i, 'Gears that are too narrow wear quickly.'],
  [/at most 5 circular|gears are not too wide/i, 'Gears that are too wide carry the load on one edge.'],
  [/tooth ratio within|^ratio is what/i, 'The number of teeth on each gear sets the ratio.'],
  // vessel
  [/^bolted joint .*proof|^bolts hold the caps/i, 'Tightened up and under pressure, the bolts must spring back when they’re undone.'],
  [/^bolted joint .*separation|^caps stay shut/i, 'The pressure pushes the caps away. The bolts must hold them shut.'],
  [/^bolted joint .*slip|^caps don.t slide/i, 'The bolts must press hard enough to stop the parts slipping.'],
  [/von mises stress at the bore|tube.*bore|^tube wall holds/i, 'The inside of the wall is stretched hardest. It must not stay stretched.'],
  [/flat cap bending|^end caps hold/i, 'The pressure bends each flat cap outwards. It must not stay bent.'],
  [/bolt count fits|^bolts have room/i, 'Each bolt needs space around it for a spanner.'],
  // key
  [/key shear|shear .*key|key doesn.t shear/i, 'The turning force tries to cut the key in half along its length.'],
  [/screws? (?:don.t )?crush|crush the hole/i, 'The load pushes each screw sideways against the wall of its hole.'],
  [/hold in the (?:stud|timber)|out of the (?:stud|timber)/i, 'The load tries to turn the bracket off the wall, which pulls the top screws straight out of the wood behind it.'],
  [/crush|bearing stress/i, 'The turning force presses the key’s side into the shaft and the hub.'],
  [/hub wall/i, 'The groove for the key must leave enough metal in the hub.'],
  [/key length|^key fits/i, 'The key can’t be longer than the hub it sits in.'],
];
export const checkWords = (c) => ({ name: c.name, why: WHY.find(([re]) => re.test(c.name))?.[1] || '' });

/** how far along its bar a check gets: 1 is exactly at the limit, more is better */
export function ratio(c) {
  if (c.yes_no) return c.status === 'fail' ? 0 : 1; if (typeof c.margin === 'number') return c.margin; if (typeof c.value !== 'number' || typeof c.limit !== 'number') return null;
  const [a, b] = c.op?.startsWith('<') ? [c.limit, c.value] : [c.value, c.limit]; return b === 0 ? (a >= 0 ? Infinity : 0) : a / b;
}

/** the answer to the check's own question, in one sentence */
export function answer(c) {
  if (c.status === 'open') return /^not run/i.test(c.method || '') ? 'Not worked out yet. Something before it has to pass first.' : 'There isn’t enough information to settle this one.';
  const yes = c.status === 'pass' ? 'Yes.' : 'No.', lim = regroup(c.limit_text), now = regroup(c.value_text);
  if (c.answer) return `${yes} ${regroup(c.answer)}`; if (c.kind === 'match' && c.actual_text) return `${yes} It’s ${regroup(c.actual_text)}${c.asked_text ? `, where the limit is ${regroup(c.asked_text)}` : ''}.`; if (c.yes_no || !lim || !now) return yes;
  if (c.scale_text) return `${yes} It has ${regroup(c.scale_text)}.`; // one scale: what it comes to, what was asked, and the share that is
  if (c.unit === 'x' && typeof c.limit === 'number') return c.limit === 1 ? yes : `${yes} It comes to ${now}, and ${lim} is asked for.`;
  return `${yes} It’s ${now}, and ${/^at most/.test(lim) ? `${lim} is allowed` : /^at least/.test(lim) ? `${lim} is needed` : `it has to be ${lim}`}.`;
}

/** a formula as it would be printed: Greek letters, powers, roots and real multiplication signs */
const SYM = { sigma: 'σ', tau: 'τ', alpha: 'α', mu: 'μ', nu: 'ν', phi: 'φ', theta: 'θ', pi: 'π', rho: 'ρ', eta: 'η' };
export const typeset = (x) => String(x || '').replace(/\b(sigma|tau|alpha|mu|nu|phi|theta|pi|rho|eta)\b/g, (w) => SYM[w]).replace(/\b(Sy|Sp|Ssy|Sut|Se|At|Fh|Th|Wt|Kv|Ks|Na|L0|C0|P_cr)(?:_(\w+))?\b/g, (_, a, b) => (a === 'P_cr' ? 'Pcr' : a) + (b ? ` ${b}` : ''))
  .replace(/\bum\/m K\b/g, 'µm/m·K').replace(/\b(mm|m|cm)([234])(?!\d)/g, (_, u, n) => u + { 2: '²', 3: '³', 4: '⁴' }[n]).replace(/\s?\*\*\s?(\d)/g, (_, n) => ({ 2: '²', 3: '³', 4: '⁴' }[n] || `^${n}`)).replace(/\^([234])(?![\d.])/g, (_, n) => ({ 2: '²', 3: '³', 4: '⁴' }[n])).replace(/\s*\*\s*/g, ' × ').replace(/\bsqrt\b/g, '√').replace(/>=/g, '≥').replace(/<=/g, '≤').replace(/\b(\d+(?:\.\d+)?)e([+-]?)0*(\d+)\b/g, (_, a, s, b) => (Number(a) === 0 ? '0' : `${a} × 10${(s === '-' ? '⁻' : '') + [...b].map((d) => '⁰¹²³⁴⁵⁶⁷⁸⁹'[d]).join('')}`)).replace(/(\d)\s?x\b/g, '$1×').replace(/\bW\/m²K\b/g, 'W/m²·K');

const ADDRESS = /https?:\/\/[^\s),;]+/g;
/** -> {lines: [text], link}: how a check was worked out, without the notes its makers left themselves */
export function working(c) {
  if (c.sources) return { lines: [c.method, c.assumes].filter(Boolean).flatMap((x) => typeset(regroup(x)).split('\n')).map((x) => x.trim()).filter(Boolean), sources: c.sources };
  const link = ((c.source_url && [c.source_url]) || String(`${c.method || ''} ${c.source || ''}`).match(ADDRESS) || [])[0], given = String(c.assumes || '');
  let how = String(c.method || '').replace(/;\s*material data:[\s\S]*$/, '').replace(ADDRESS, '').replace(/,?\s*(?:as printed in|not in that sheet’?'?s search excerpt|as quoted|table not read|as summarised in a study guide)\b/g, '').replace(/\s+\(\s*\)/g, '').replace(/^(?:[A-Za-z_0-9.]+ )(?=\* )/, (x) => x);
  const code = /^([\s\S]*?): (?=[a-z])/.exec(how); // "formula: what it says" reads better the other way round
  if (code && /[*/]/.test(code[1])) how = `${how.slice(code[0].length)}\n${code[1]}`;
  const take = given.replace(/^inputs are the manifest's$/, '').replace(/; taken by default because the manifest does not give it: [\s\S]*$/, '').replace(/are the manifest's/g, 'are as entered').replace(/the manifest's/g, 'as entered').replace(/in the manifest/g, 'as entered').replace(/\bmanifest\b/g, 'design').replace(/^the geometry.*$/i, '').trim();
  const cap = (x) => x.charAt(0).toUpperCase() + x.slice(1), end = (x) => (/[.!?]$/.test(x) ? x : `${x}.`);
  return { lines: [...how.split('\n').map((x) => typeset(x).trim()).filter(Boolean).map((x, n) => (n || /^[a-zA-Zσττ]\w? ?=/.test(x) ? x : end(cap(x)))), take ? end(`Taken as given: ${typeset(take)}`) : ''].filter(Boolean), source: String(c.source || '').replace(ADDRESS, '').trim(), link, sources: c.source ? [{ title: String(c.source).replace(ADDRESS, '').trim(), url: link }] : [] };
}

/** what the sealed record says it leaves out, in plain words */
const LIMITS = [[/only as good as its calibration|marked assumption/i, 'The metal’s strength comes from published figures. Nobody has tested the piece you’ll use.'], [/bench test/i, 'It hasn’t been built or tried. A real one should be tested before you rely on it.'], [/imported numbers|earlier solver runs/i, 'Figures brought in from earlier calculations weren’t worked out again.']];
export const uncovered = (x) => LIMITS.find(([re]) => re.test(x))?.[1] || typeset(x).replace(/\bmanifest\b/g, 'design');

const STAGE = { queued: 'Waiting for its turn', search: 'Trying sizes until every check has room', solve: 'Working out the sizes', size: 'Working out the sizes', sketch: 'Drawing the outline', build: 'Building the solid', solid: 'Building the solid', check: 'Checking it', checks: 'Checking it', verify: 'Checking it', fea: 'Working out the stress', stress: 'Working out the stress', drape: 'Draping the cloth', export: 'Writing the files', view: 'Getting it ready to look at', mesh: 'Getting it ready to look at', seal: 'Sealing the record' };
export const stageWords = (x) => STAGE[String(x || '').toLowerCase()] || nice(x);

const PART = { ycar: 'Y carriage', xcar: 'X carriage', ymove: 'Y axis', xmove: 'X axis' };
export const partName = (x) => PART[String(x).toLowerCase()] || nice(x);

/** what the checks leave out, in one line that opens the rest. must: an instruction that stays in sight. open: the words on the fold. rest: the full sentences, for inside it */
export function brief(v) {
  const t = regroup(v.caveat), rest = [t, regroup(v.caveat_more)].filter(Boolean), [one] = t.match(/^.*?[.](?=\s|$)/) || [t], plug = /^Wall plugs aren’t checked: (.*?)[.]?$/.exec(one), q = (x) => ({ must: '', open: `Not checked: ${x}`, rest });
  if (v.unchecked) return q(`${v.unchecked}, as no load was given`);
  if (plug) return q(`wall plugs, ${plug[1].replace(/ \([^)]*\)$/, '').replace(/^each must hold (.*)$/, '$1 on each')}`);
  if (/^Checked on flat work/.test(t)) return q('sloping or sliding work');
  if (/twist only/.test(t) && /Cracks at the root/.test(t)) return q('shaft bending, tooth fatigue');
  const must = /(?:^|\. )((?:Use|Test|The nut must)\b[^.]*(?:\.\d[^.]*)*\.)/.exec(t)?.[1] || one, not = /^Use #?[\w.]+ screws/.test(t) ? 'how sound your wall is' : /pressure vessel code/.test(t) ? 'to a pressure vessel code' : /plate and posts/.test(t) ? 'the plate and posts' : '';
  return t ? { must, open: not ? `Not checked: ${not}` : 'What isn’t checked', rest } : { must: '', open: v.module === 'garment' ? 'Not checked: how it wears and moves' : 'What isn’t checked', rest };
}
