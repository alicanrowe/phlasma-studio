// How each kind of part is said. {key} is a live quantity; `main` holds what the part must do, `tail` the finer points.
// Anything the catalog lists that a template leaves out is added at the end, so a new input is never hidden.
import { inWriting, num, scaleOf, shown, shownUnit, unit } from './format.js';

const T = {
  clamp: { main: 'A C-clamp that opens {opening_mm}, reaches {throat_mm} deep and squeezes with {force_n} {~force_n}', tail: 'Tightened by hand with {hand_torque_nm} {~hand_torque_nm}, built to hold {n_frame} the load, and cut from {frame_material}' },
  stage: { main: 'A two-axis stage with {x_travel_mm} by {y_travel_mm} of travel, carrying {payload_kg} at {max_speed_mm_s}',
    tail: 'Speeding up at {accel_mm_s2}, against {process_force_n}, in steps of {resolution_mm}, with motors {required_margin} as strong as needed' },
  spring: { main: 'A compression spring that pushes {force_n} {~force_n} at {deflection_mm} and fits a {max_od_mm} hole', tail: 'Held between {end_support}, with {min_id_mm} kept clear inside for a rod' },
  shaft_bearing: { main: 'A shaft on two bearings {span_mm} apart, carrying {radial_load_n} {~radial_load_n} at {rpm} for {required_life_h}',
    tail: 'Turning against {torque_nm}, loaded {load_position} along, at least {min_bore_mm} thick, in {shaft_material}' },
  screw_jack: { main: 'A screw jack that lifts {load_n} {~load_n} through {stroke_mm} at {speed_mm_s}', tail: 'With the screw {end_condition} and its thread {lubrication}, built to hold {strength_factor} the load, with a motor {margin} as strong as needed, in {screw_material}' },
  spur_gear: { main: 'A {ratio} gear pair for {torque_nm} {?torque_nm:on the small gear} at {pinion_rpm}', tail: 'Built so the teeth, keys and shafts hold {design_factor} that torque, in {material}' },
  pressure_vessel: { main: 'A pressure tube for {pressure_mpa}, {inner_diameter_mm} inside and {length_mm} long', tail: 'Built for {yield_factor} the pressure, with walls at least {min_wall_mm} thick, in {material}' },
  vest: { main: 'A sleeveless vest for a {chest_mm} chest, {length_mm} long, on a {form} body form', tail: 'In {colour} {material}, with a {neckline} neckline {neck_drop_mm} deep, {shoulder_mm} across the shoulders, {waist_mm} at the waist and {hip_mm} at the hips, {ease_mm} of room at the chest, and {allowance_mm} of seam allowance. Cut from cloth {width_mm} wide' },
  skirt: { main: 'An A-line skirt for a {waist_mm} waist, {length_mm} long, on a {form} body form', tail: 'In {colour} {material}, for {hip_mm} hips, with {ease_mm} of room there and {waist_ease_mm} at the waist, an extra flare of {flare_mm}, and {allowance_mm} of seam allowance. Cut from cloth {width_mm} wide' },
  shaft_key: { main: 'A key for a {shaft_diameter_mm} shaft, carrying {torque_nm} in a {hub_length_mm} hub', tail: 'Built for {safety_factor} the load, with a key {min_key_length_mm}' },
};

/** what a quantity says when 0 means it isn't there */
const OFF = { process_force_n: 'no opposing force', resolution_mm: 'any size', min_id_mm: 'no space', torque_nm: 'nothing', min_key_length_mm: 'of any length', flare_mm: 'nothing' };
export const offWord = (i, v) => (v === 0 && ['min_id_mm', 'min_key_length_mm'].includes(i.key) ? OFF[i.key] : v === 0 && i.zero_say ? i.zero_say : i.key === 'load_position' && v === 0.5 ? 'halfway' : v === 0 && (i.zero || i.key === 'flare_mm') ? OFF[i.key] || i.zero : '');

const AFTER = { load_position: 'of the way', min_key_length_mm: 'mm or longer' };

const split = (text) => text.replace(/ (?=\{~)/g, '').split(/(\{\?\w+:[^}]+\}|\{~?\w+\})/).filter(Boolean).map((t) => (t[0] !== '{' ? { text: t } : t[1] === '?' ? { place: t.slice(t.indexOf(':') + 1, -1), of: t.slice(2, t.indexOf(':')) } : t[1] === '~' ? { feel: t.slice(2, -1) } : { key: t.slice(1, -1) }));
/** small counts are words, so "four 5 mm holes" never reads as 45 */
export const inWords = ['', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve'];
/** what an amount feels like, said right after it in the sentence */
const LOADS = ['force_n', 'radial_load_n', 'load_n'];
export const feel = (k, v, as, arm) => (k === 'hand_torque_nm' && v > 0 ? ` (${push(v, as, arm)})` : (LOADS.includes(k) || /^load\d+$/.test(k)) && v >= 5 && !(as && as !== 'N' && as !== 'kN') ? ` (about ${num(Number((v / 9.81).toPrecision(v < 50 ? 1 : 2)))}\u00a0kg)` : '');
/** a turning force as a push: on the handle the part has (`arm` mm from the screw), or before there is one on a plain lever */
const push = (v, as, arm) => { const lb = /^lb/.test(as || ''), m = (arm || (lb ? 101.6 : 100)) / 1000, f = v / m / (lb ? 4.448 : 9.81); return `${num(Number(f.toPrecision(f < 1 ? 1 : 2)))}\u00a0${lb ? 'lb' : 'kg'} ${arm ? 'on one end of its handle' : lb ? '4\u00a0in from the screw' : '10\u00a0cm from the screw'}`; };
const low = (t) => (/^[A-Z][a-z]/.test(t) ? t.charAt(0).toLowerCase() + t.slice(1) : t);

function listed(inputs, lead) {
  const out = [];
  inputs.forEach((i, n) => {
    const join = n === 0 ? lead : n === inputs.length - 1 ? ' and ' : ', ';
    out.push({ text: `${join}${low(i.label)} ` }, { key: i.key });
  });
  return out;
}

/** -> {main: [token], tail: [token]} where a token is {text} or {key} */
export function compose(verb, title, inputs) {
  const t = inputs[0]?.sentence || T[verb], by = new Map(inputs.map((i) => [i.key, i])); // a made part brings the words round its own values
  if (!t) {
    const first = inputs.filter((i) => i.required), rest = inputs.filter((i) => !i.required);
    const lead = first.length ? first : rest, tail = first.length ? rest : [];
    const name = title || 'Part';
    return { main: [{ text: `${/^[aeiou]/i.test(name) ? 'An' : 'A'} ${low(name)}` }, ...listed(lead, ' with ')], tail: tail.length ? listed(tail, 'With ') : [] };
  }
  const hide = by.get('material')?.value === 'leather'; // leather is bought by the hide, cloth off a roll
  const main = split(t.main), tail = split(hide ? t.tail.replace('Cut from cloth', 'Cut from hides') : t.tail);
  const ok = (toks) => toks.every((k) => !k.key || by.has(k.key));
  if (!ok(main)) return compose(null, title, inputs);
  const shown = new Set([...main, ...tail].map((k) => k.key));
  const extra = inputs.filter((i) => !shown.has(i.key));
  const good = drop(tail, by);
  return { main, tail: [...good, ...listed(extra, good.length ? ', with ' : 'With ')] };
}

/** leave out the clauses whose input this version of the catalog doesn't have */
function drop(toks, by) {
  const out = []; let gone = false;
  for (const t of toks.map((x) => ({ ...x }))) {
    if (t.feel && !by.has(t.feel)) continue;
    if (t.key && !by.has(t.key)) { const l = out.at(-1); if (l?.text) { l.text = l.text.includes(',') ? l.text.slice(0, l.text.lastIndexOf(',')) : ''; if (!l.text) out.pop(); } gone = true; continue; }
    if (gone && t.text) { const n = t.text.indexOf(','); t.text = n < 0 ? '' : t.text.slice(n); gone = false; if (!t.text) continue; } // the rest of a clause goes with its quantity
    out.push(out.length || !t.text ? t : { text: t.text.replace(/^[\s,]*(?:and\s)?(.)/, (_, c) => c.toUpperCase()) });
  }
  return out;
}

/** the words after a number */
export function unitText(input) {
  if (input.type === 'choice') return '';
  return AFTER[input.key] || unit(shownUnit(input));
}

export function choiceLabel(input, v) {
  const t = (input.choices || []).find((c) => c.value === v)?.label ?? String(v ?? 'not said');
  return input.key === 'material' && !/^(Leather|Cotton)/.test(t) ? t : low(t); // a trade name keeps its capital
}

/** the sentence as plain text, kept as the request of an edited run */
export function plainSentence(verb, title, inputs, only = 'main') {
  const by = new Map(inputs.map((i) => [i.key, i])), c = compose(verb, title, inputs);
  const say = (t) => { if (t.text) return t.text; if (t.place) return by.get(t.of)?.placed ? t.place : ''; if (t.feel) return ''; // said on the page only: in the request it would be read as another number
    const i = by.get(t.key); return i.type === 'choice' ? choiceLabel(i, i.value) : offWord(i, i.value) || (i.count && inWords[i.value]) || [inWriting(i, i.value), unitText(i)].filter(Boolean).join(' '); };
  return (only === 'all' ? [...c.main, ...(c.tail.length ? [{ text: '. ' }, ...c.tail] : [])] : c.main).map(say).join('').replace(/ {2,}/g, ' ').replace(/ ([,.])/g, '$1');
}

/** what a word or a unit means, said where it is used: on hover, and in the note under a value */
const MEANS = {
  throat_mm: 'How far in from the edge of the work the clamp can reach.', opening_mm: 'The widest thing that fits between the jaws.', force_n: '', span_mm: 'The distance between the two bearings.',
  hand_torque_nm: 'How hard you turn the handle.', pinion_rpm: 'The small gear is the one that’s driven.', torque_nm: 'How hard it’s turned.', ratio: 'How many turns of the small gear make one turn of the large one.',
  process_force_n: 'Any push against the moving plate, like a cutter or a pen.', resolution_mm: 'The smallest move it has to be able to make.', min_id_mm: 'Room left up the middle of the spring.', load_position: 'Where the load sits between the two bearings: 0.5 is halfway.',
  form: 'The shape of the tailor\u2019s form it is cut for and hung on: straight, or curved at the bust and hips. Every size stays as given.',
  ease_mm: 'How much bigger the piece is than the body inside it.', waist_ease_mm: 'How much bigger the waist is than the body inside it.', allowance_mm: 'The strip outside the stitch line on every edge.', flare_mm: 'Extra width added at the hem.', neck_drop_mm: 'How far down the front the neckline goes.',
  end_condition: 'How the far end of the screw is held.', end_support: 'What the spring sits against.', hub_length_mm: 'The hub is the part that slides over the shaft.', lubrication: 'Grease makes the screw easier to turn.',
  n_frame: 'How many times the load the frame could take before it stays bent.', design_factor: 'How many times the torque the teeth, keys and shafts could take before they stay bent. Wear of the tooth faces has a margin of its own.', yield_factor: 'How many times the pressure it could take before it stays bent.', safety_factor: 'How many times the load it could take before it stays bent.', strength_factor: 'How many times the load the screw could take before it stays bent.', margin: 'How many times more turning force the motor must have than lifting needs.', required_margin: 'How many times more turning force the motors must have than the move needs.',
};
const FEEL = {
  'N m': (v, arm) => (v <= 8 ? `${num(v)} N m is ${v < 1 ? 'a fingertip twist' : v < 3 ? 'a light twist of the wrist' : 'a firm pull'}: ${push(v, '', arm)}.` : `${num(v)} N m is ${num(Number((v / 9.81 / 0.5).toPrecision(2)))} kg hanging from a half-metre spanner.`),
  N: (v) => (v >= 5 ? `${num(v)} N is the weight of about ${num(Number((v / 9.81).toPrecision(2)))} kg.` : ''), MPa: (v) => (v ? `${num(v)} MPa is ${num(v * 10)} bar. A car tyre holds about 2.4.` : ''),
};
export const means = (i, v) => [i.hint || i.help || MEANS[i.key], typeof v === 'number' && i.type !== 'choice' && scaleOf(i) === 1 ? FEEL[i.unit]?.(v, i.arm_mm) : ''].filter(Boolean).join(' ');
