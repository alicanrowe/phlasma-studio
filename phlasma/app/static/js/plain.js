// What each check is called and what it means, in plain English. The numbers always come from the check itself.
// A check with no entry here keeps its own name, tidied of raw figures.
import { num, nice, regroup, withUnit } from './format.js';

const R = [
  // connected, moving, colliding: the yes-or-no checks
  [/^parts are connected/i, 'Every part is held by another', 'No part is loose or floating.'],
  [/^moves only where it should/i, 'Moves only where it should', 'Nothing can slip or turn in a direction it isn’t meant to.'],
  [/^nothing collides/i, 'Nothing collides as it moves', 'The parts were moved through their whole travel and never ran into each other.'],
  [/^reaches both ends/i, 'Reaches both ends of its travel', 'It gets all the way from one end to the other.'],
  [/^does its job at both ends/i, 'Works at both ends of its travel', 'It still does what it’s for when fully open and fully closed.'],
  [/^fits have/i, 'Sliding and tight fits are right', 'Parts that slide have room to slide, and parts that grip do grip.'],
  [/^no wall too thin/i, 'No wall is too thin', 'Every wall is thick enough to make and to last.'],
  [/^parts can be bought|^bought parts are/i, 'Everything can be made or bought', 'Each part is a stock size or can be cut and machined.'],
  // clamp
  [/spine bending|frame spine/i, 'The back of the frame', 'Squeezing tries to bend the frame open, and its back takes most of that. This asks how many times the load it could take before bending for good.'],
  [/(top )?arm bending|top arm holds/i, 'The arm that holds the screw', 'The screw pushes this arm away from the other one. This asks how many times the load it could take before bending for good.'],
  [/hand torque makes the force/i, 'Your hand can make the force', 'Turning the screw by hand has to produce at least the squeeze you asked for.'],
  [/screw proof load|survives a hard twist/i, 'The screw survives a hard turn', 'If someone tightens it as hard as they can, the screw must not stretch for good.'],
  [/thread stripping|threads don.t strip/i, 'The thread holds in the frame', 'The screw’s thread must not tear out of the softer frame when it’s fully tightened.'],
  [/wall beside the screw|metal beside the screw/i, 'Metal beside the screw hole', 'There has to be enough metal left on each side of the hole for the screw.'],
  [/arm wide enough to cut|frame wide enough/i, 'The arm is wide enough to cut', 'A strip narrower than the plate is thick can’t be cut cleanly.'],
  [/screw reaches the full/i, 'The screw reaches all the way', 'The screw must be long enough to close the whole opening.'],
  [/clamp screw, 0 to rated|screw survives repeated/i, 'The screw lasts through repeated use', 'Tightening and loosening it again and again must not crack it.'],
  // stage
  [/^x axis: the motor|^x motor is strong/i, 'The X motor is strong enough', 'The motor has to start, move and stop the load at the speed you asked for.'],
  [/^y axis: the motor|^y motor is strong/i, 'The Y motor is strong enough', 'The motor has to start, move and stop the load at the speed you asked for.'],
  [/^([xy]) step(?: resolution|s are fine)/i, (m) => `${m[1].toUpperCase()} moves in fine enough steps`, 'The smallest movement the motor and screw can make.'],
  [/^([xy]) carriage (?:plate sag|stays flat)/i, (m) => `The ${m[1].toUpperCase()} plate stays flat`, 'How far the moving plate bends under the load at its middle.'],
  [/^base plate (sag|stays)/i, 'The base stays flat', 'How far the base bends under everything it carries.'],
  [/^([xy]) guide blocks? (?!resist)/i, (m) => `The ${m[1].toUpperCase()} guides carry the load`, 'How much of what the sliding guides are rated for is being used.'],
  [/([xy]) motor (?:winding|stays cool)/i, (m) => `The ${m[1].toUpperCase()} motor stays cool enough`, 'How hot the motor gets when it’s held on for a long time.'],
  // spring
  [/shear stress at solid|squeezed shut/i, 'Survives being squeezed flat', 'Even pressed until its coils touch, the wire must spring back to its full length.'],
  [/absolute stability|^doesn.t buckle/i, 'Doesn’t bow sideways', 'A spring that’s too long for its width buckles when it’s squeezed.'],
  [/outside diameter within|^fits the hole/i, 'Fits in the hole', 'The spring’s outside must be smaller than the space it goes in.'],
  [/soft end of the modulus|softest wire/i, 'Pushes hard enough with soft wire', 'Real wire varies. Even the softest batch must push about as hard as you asked.'],
  [/stiff end of the modulus|stiffest wire/i, 'Doesn’t push too hard with stiff wire', 'Real wire varies. Even the stiffest batch must not push much harder than you asked.'],
  // shaft
  [/^bearing '.*L10h|basic rating life|^bearings last/i, 'The bearings last', 'How long nine bearings in ten would run at this load and speed.'],
  [/static yield factor|^shaft is strong/i, 'The shaft doesn’t bend for good', 'How many times the load it could take before staying bent.'],
  [/shaft slope|^shaft stays straight/i, 'The shaft stays straight in its bearings', 'A shaft that tilts too much inside its bearings wears them out.'],
  [/grease limit|^bearings can run/i, 'The bearings aren’t spun too fast', 'How far below the fastest safe speed for greased bearings it runs.'],
  [/rotating bending|^shaft survives turning/i, 'The shaft lasts as it turns', 'Each turn bends the shaft back and forth. It must not crack over its life.'],
  // jack
  [/screw root|^screw is strong/i, 'The screw is strong enough', 'The thinnest part of the screw carries the whole load and the twist that turns it.'],
  [/euler|column buckling|^screw doesn.t buckle/i, 'The screw doesn’t bow under load', 'A long thin screw pushed from its end can suddenly bend sideways.'],
  [/pull.?out torque|^motor is strong/i, 'The motor can lift the load', 'The motor’s turning force at this speed against what lifting needs.'],
  [/self.?locks?|power off/i, 'The load stays up when power is off', 'Friction in the thread must stop the load from driving the screw backwards.'],
  // gears
  [/pinion lewis|^pinion teeth/i, 'The small gear’s teeth are strong enough', 'One tooth can carry the whole load. It must not bend for good.'],
  [/gear lewis|^gear teeth/i, 'The large gear’s teeth are strong enough', 'One tooth can carry the whole load. It must not bend for good.'],
  [/contact ratio|teeth hand over/i, 'A tooth is always touching', 'The next pair of teeth has to meet before the last pair lets go, or it runs rough.'],
  [/outlines do not overlap|mesh without clash/i, 'The teeth mesh without jamming', 'The gears were turned through a full tooth and their shapes never cut into each other.'],
  [/tooth thickness|right thickness/i, 'The teeth are the right thickness', 'Measured where the two gears roll on each other.'],
  [/at least 17 teeth|has enough teeth/i, 'The small gear has enough teeth', 'Fewer than 17 teeth weakens each tooth at its root.'],
  [/at least 3 circular|gears are wide enough/i, 'The gears are wide enough', 'Gears that are too narrow wear quickly.'],
  [/at most 5 circular|gears are not too wide/i, 'The gears aren’t too wide', 'Gears that are too wide carry the load on one edge.'],
  [/tooth ratio within|^ratio is what/i, 'The ratio is what you asked for', 'The number of teeth on each gear sets the ratio.'],
  // vessel
  [/^bolted joint .*proof|^bolts hold the caps/i, 'The bolts don’t stretch', 'Tightened up and under pressure, the bolts must spring back when they’re undone.'],
  [/^bolted joint .*separation|^caps stay shut/i, 'The caps stay pressed on', 'The pressure pushes the caps away. The bolts must hold them shut.'],
  [/^bolted joint .*slip|^caps don.t slide/i, 'The joint doesn’t slide', 'The bolts must press hard enough to stop the parts slipping.'],
  [/von mises stress at the bore|tube.*bore|^tube wall holds/i, 'The tube holds the pressure', 'The inside of the wall is stretched hardest. It must not stretch for good.'],
  [/flat cap bending|^end caps hold/i, 'The caps don’t bulge', 'The pressure bends each flat cap outwards. It must not stay bent.'],
  [/bolt count fits|^bolts have room/i, 'There’s room for the bolts', 'Each bolt needs space around it for a spanner.'],
  // key
  [/key shear|shear .*key|key doesn.t shear/i, 'The key doesn’t shear', 'The turning force tries to cut the key in half along its length.'],
  [/crush|bearing stress/i, 'The key doesn’t get crushed', 'The turning force presses the key’s side into the shaft and the hub.'],
  [/hub wall/i, 'The hub is thick enough', 'The groove for the key must leave enough metal in the hub.'],
  [/key length|^key fits/i, 'The key fits in the hub', 'The key can’t be longer than the hub it sits in.'],
];

const tidy = (name) => nice(String(name)
  .replace(/^(Section|Thermal|Bolted joint|Bearing|Fatigue) '([^']+)'/i, '$2')
  .replace(/:\s*(stress|safety factor|[-\d.]).*$/i, '')
  .replace(/\s*(<=|>=|<|>).*$/, ''));

/** names straight from the sealed record carry figures and quotes; the plain ones don't, and are kept */
const RAW = /[:'<>=]\s*[\d'"a-z]|_|modulus|Lewis|von Mises|static yield|pitch-?circle|circular pitch|plate sag|parts can be bought/;
export function checkWords(c) {
  for (const [re, name, why] of R) {
    const m = re.exec(c.name || '');
    if (m) return { name: RAW.test(c.name) ? (typeof name === 'function' ? name(m) : name) : c.name, why };
  }
  return { name: tidy(c.name || c.id), why: /^Is .* within its limit\?$|^Does the mechanism pass/.test(c.question || '') ? '' : (c.question || '') };
}

/** value against limit, 1 is exactly at the limit, more is better; null when there is nothing to divide */
export function ratio(c) {
  if (c.yes_no) return c.status === 'fail' ? 0 : 1;
  if (typeof c.margin === 'number' && isFinite(c.margin)) return c.margin;
  if (typeof c.value !== 'number' || typeof c.limit !== 'number') return null;
  const r = c.op?.startsWith('<') ? (c.value === 0 ? Infinity : c.limit / c.value) : c.limit === 0 ? Infinity : c.value / c.limit;
  return isNaN(r) ? null : r;
}

const times = (u) => /^x\b/.test(u || '');
const two = (v) => (Math.abs(v) < 10 ? String(Number(v.toFixed(2))) : num(v));
const fig = (v, u) => (times(u) ? `${two(v)}×` : withUnit(v, u));
/** units that come with a tail of words ("% of rated load") keep only the unit */
const bare = (u) => ((u || '').length > 7 && !times(u) ? u.replace(/^(%|mm|N m|N|MPa|h)?(\s.*)?$/, '$1') || u : u);

/** one plain distance from the limit, the same kind for every check */
export function short(c) {
  if (c.short) return c.short;
  if (c.status === 'open') return 'not settled';
  const r = ratio(c);
  if (c.yes_no || r == null) return c.status === 'fail' ? 'no' : 'yes';
  const most = c.op?.startsWith('<'), past = most && r > 0 ? 1 / r - 1 : 1 - r;
  if (c.status === 'fail') return `${past < 0.01 ? 'just' : `${num(Math.round(past * 100))}%`} ${most ? 'over' : 'short'}`;
  if (r > 1e5) return /ratio|match|closed|clash|jam|mesh/i.test(c.name) ? 'exact' : 'far clear';
  if (r < 1.005) return 'right at its limit';
  return r < 4 ? `${Math.max(1, Math.round((r - 1) * 100))}% clear` : r > 100 ? 'over 100× clear' : `${num(Math.round(r))}× clear`;
}

/** the answer to the check's own question, in one sentence */
export function answer(c) {
  if (c.status === 'open') return 'There isn’t enough information to settle this one.';
  const yes = c.status === 'pass' ? 'Yes.' : 'No.', r = ratio(c);
  if (c.yes_no || r == null || typeof c.value !== 'number') return yes;
  if (r > 1e5) return `${yes} There’s nothing to measure between the two.`;
  const most = c.op?.startsWith('<'), u = bare(c.unit);
  if (!c.unit && most && c.limit === 1) return `${yes} It uses ${num(c.value * 100)}% of what it can take.`;
  if (most) return `${yes} It comes to ${fig(c.value, u)}, and up to ${fig(c.limit, u)} is allowed.`;
  return times(c.unit) && /strong|hold|surviv|last|strip|bend|shear|crush|flat|load/i.test(`${c.name} ${c.question}`) ? `${yes} It could take ${two(c.value)} times the load, and ${two(c.limit)} times is asked for.` : `${yes} It comes to ${fig(c.value, u)}, and needs at least ${fig(c.limit, u)}.`;
}

/** the generator's reason for refusing, tidied; the facts are left as they are */
export function reason(text) {
  let t = String(text || '').replace(/^[a-z_]+:\s+/, '').replace(/(\d)\.0\b(?!\d)/g, '$1').replace(/\bM(\d+)-M(\d+)\b/g, 'M$1 to M$2').replace(/(\d)x\b/g, '$1 times').replace(/; see .*\.json$/, '').trim();
  t = t.replace(/and survives the hand overload at ([\d.]+) times proof/, 'and still survives being overtightened by hand');
  if (!t) return '';
  t = t.replace(/(\d) (N m|N|mm|MPa|rpm|h|kg|times|hours)\b/g, '$1\u00a0$2').replace(/\u00a0N m/g, '\u00a0N\u00a0m');
  t = regroup(t.charAt(0).toUpperCase() + t.slice(1));
  return /[.!?]$/.test(t) ? t : `${t}.`;
}

/** the quantities a refusal mentions, so their words in the sentence can light up */
export function namedIn(text, inputs) {
  const found = new Set((String(text || '').match(/\d+(?:\.\d+)?/g) || []).map(Number));
  return inputs.filter((i) => i.type !== 'choice' && typeof i.value === 'number' && i.value !== 1 && found.has(i.value)).map((i) => i.key);
}

const STAGE = { queued: 'Waiting for its turn', search: 'Trying sizes until every check has room', solve: 'Working out the sizes', size: 'Working out the sizes', sketch: 'Drawing the outline', build: 'Building the solid', solid: 'Building the solid', check: 'Checking it', checks: 'Checking it', verify: 'Checking it', fea: 'Working out the stress', stress: 'Working out the stress', drape: 'Draping the cloth', export: 'Writing the files', view: 'Getting it ready to look at', mesh: 'Getting it ready to look at', seal: 'Sealing the record' };
export const stageWords = (x) => STAGE[String(x || '').toLowerCase()] || nice(x);

const PART = { ycar: 'Y carriage', xcar: 'X carriage', ymove: 'Y axis', xmove: 'X axis' };
export const partName = (x) => PART[String(x).toLowerCase()] || nice(x);

const KIND = { step: ['Solid model', 'Opens in any CAD program, and is what a machine shop asks for'], stl: ['Mesh', 'For a 3D printer'], glb: ['3D model', 'For viewing and rendering'], nc: ['Machine instructions', 'For a CNC machine'], svg: ['Drawing', 'With its sizes, to print or send'], pdf: ['Drawing', 'With its sizes, to print or send'], html: ['Report', 'Every check, with its working'], json: ['Sealed record', 'Shows if the results are ever changed'] };
const SHEET = { dxf: ['Cutting outline', 'Full size, for a laser, waterjet or router'] };
/** what a file is, whose it is, and what to do with it. Only an outline made for cutting is called one. */
export function fileWords(f, view) {
  const ext = f.name.split('.').pop().toLowerCase(), stem = f.name.slice(0, -ext.length - 1), up = f.path.split('/').slice(-2)[0];
  const parts = (view?.parts || []).filter((p) => !p.context), cut = /\/cut\//.test(f.path) || /pattern/.test(stem), flat = parts.filter((p) => p.step);
  const own = parts.find((p) => p.id === stem) || (stem === 'profile' ? parts.find((p) => p.id === up) || flat[0] : null);
  const [what, use] = f.use ? [f.label, f.use] : ext === 'dxf' ? (cut ? SHEET.dxf : ['Flat views', 'To scale, to open in a drawing program']) : KIND[ext] || [f.label, ''];
  return { who: f.part || (own ? partName(own.name) : ''), what: /pattern|vest|skirt|garment/.test(stem) && !f.use ? f.label : what, use, ext: ext.toUpperCase(), cut };
}
