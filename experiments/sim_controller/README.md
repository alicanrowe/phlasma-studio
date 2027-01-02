# Sim-trained controllers as a judge layer (4 Dec 2026)

**Question.** Can PHLASMA put a controller trained in randomized physics simulation *inside* the judge, so a design passes only if a control policy can do the task under payload, friction, motor-strength and sensor-noise variation, and report the robustness margin? Scope: platforms and arms; no munitions.

**Setup.** SO-ARM101 (Apache-2.0 URDF, read as data at run time; one of the five arms in the open-robots calibration). MuJoCo 4.1 (Apache-2.0), CPU, 4 cores. Servo model: position target, PD (Kp 12, Kd 0.6), torque clipped to 0.8 x stall (the same overload-protection number the static judge uses). Two design variants: 7.4 V (16.5 kg.cm) and 12 V (30 kg.cm). Randomized per episode: payload, motor strength (0.8 to 1.0 x), joint damping and friction, start pose, joint-sensor noise (0.01 rad). Learning: evolution strategies on a 16-unit MLP residual over a plain servo command. This is the CPU stand-in; the same loop moves to MJX/PPO on the 4090 or the Spark with thousands of parallel environments.

## Task 1: pick-and-hold (stretched-out poses, hold 1.5 s within 2 cm)
Held-out episodes (60 per cell, seeds not used in training). Success vs payload; `static` = share of the same episodes the static torque judge calls feasible.

| payload kg | 0 | 0.05 | 0.10 | 0.15 | 0.20 | 0.30 | 0.35 | 0.40 | 0.50 |
|---|---|---|---|---|---|---|---|---|---|
| 7.4 V static | 1.00 | 1.00 | 0.93 | 0.70 | 0.58 | 0.30 | 0.23 | 0.15 | 0.10 |
| 7.4 V integral law (k=0.02) | 1.00 | 1.00 | 0.97 | 0.75 | 0.53 | 0.17 | 0.08 | 0.07 | 0.03 |
| 12 V static | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.93 | 0.77 | 0.62 |
| 12 V integral law (k=0.02) | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.97 | 0.82 | 0.60 |

Findings, including the unflattering ones:
1. **The dynamic sim reproduces the static judge** to within a few points at every payload, for both servo variants. For holds, the static judge was already right; the sim confirms it rather than adds a new verdict. 12 V buys roughly 3.5 x the payload ceiling of 7.4 V at the stretched pose.
2. **The ES-trained MLP did not beat a one-parameter law.** Plain servo command: 32 % at no load (gravity sag > 2 cm). Trained MLP: 55 to 77 % (7.4 V, light loads) and up to 83 % (12 V, 0.2 kg), poor off its training range. An integral law (target integrates the joint error, gain 0.02) reaches the static ceiling with 100 % up to it. Gain matters: 0.01 never converges in 5 s, 0.08 loses margin through overshoot under torque saturation. So at this scale the "learned controller" is not what carries the result, the randomized sim is.
3. Margin to report per design: payload at which success drops below 95 %: 7.4 V about 0.10 kg (0.97 at 0.10, 0.75 at 0.15), 12 V about 0.35 kg (0.97 at 0.35, 0.82 at 0.40). Not checked against a real arm.

## Task 2: blind peg-in-slot (joint feedback only, no vision or force sensing)
Planar slot with 6 mm peg radius, hole position error 3 mm sd and wrist calibration error 0.015 rad, both unknown to the policy. Success = peg 11 mm in the slot at 5 s. 89 held-out episodes per cell. Policy trained on clearance {0.3, 1, 2 mm} x chamfer {0, 2 mm}; 4 mm chamfer and the stiffness sweep are unseen.

| clearance | chamfer | plain servo | trained policy |
|---|---|---|---|
| 0.3 mm | 0 / 2 / 4 mm | 0.53 / 0.54 / 0.61 | 0.88 / 0.89 / 0.90 |
| 1 mm | 0 / 2 / 4 mm | 0.60 / 0.65 / 0.66 | 0.90 / 0.91 / 0.92 |
| 2 mm | 0 / 2 / 4 mm | 0.72 / 0.78 / 0.83 | 0.93 / 0.92 / 0.93 |

Servo stiffness (1 mm clearance, 2 mm chamfer), Kp 4 / 8 / 12 / 24 / 48: plain servo 1.00 / 0.79 / 0.65 / 0.44 / 0.34; trained policy 0.99 / 0.93 / 0.91 / 0.88 / 0.82.

Reading: success rises with clearance and chamfer and falls with arm stiffness, in the direction contact intuition says. A compliant arm (low Kp) inserts almost blind; a stiff one needs the learned search. The policy lifts every cell by roughly 10 to 35 points (least where the plain servo is already good). These are design-sensitivity numbers from a simplified model, so they rank designs; they are not predictions of real success rates.

## Limits (read before quoting)
* Simulation only. Nothing here is a measured or real-world result, and no real SO-101 was tested. The Stinger staged tests remain the evidence that counts (calibration, step 6).
* Planar slot, not a 3D hole; pan and wrist roll locked. Contact softness (solref 0.004), friction 0.3 and rotor armature 0.02 kg.m2 are assumptions, not vendor numbers. Controller gains (Kp 12, Kd 0.6) are assumed. URDF link masses may leave motors out.
* ES on CPU, 150 to 300 generations, one seed per policy: no confidence intervals on the training, only on the held-out episodes.
* The first peg runs had a contact bug (chamfer geometry added material instead of cutting a corner) and a payload bug in task 1 (mass overwritten); both were found because results did not move when they should, fixed, and everything above is from the fixed code.

## How this plugs into the judge (proposal, not built)
Step 3 stays "validated physics is the judge": a design emits an MJCF (here from URDF), the sim-in-the-loop layer returns success rate and margin per task under randomization, and the evidence record stores payload ceiling, robustness margin and the assumptions above. Hard rules stay out; where sim and the static judge disagree, the next measured test calibrates the sim (step 6). Next steps: MJX/PPO on the 4090 (thousands of environments), 3D hole and pan, then the Stinger and VEIN models.

Files: `arm_env.py`, `train.py`, `evaluate.py`, `eval_integral.py` (task 1); `peg_env.py`, `peg_train.py`, `peg_eval.py` (task 2); `eval_summary.json`, `eval_integral.json`, `peg_eval.json`, `policy_*.npy` (results and weights; training logs untracked). Run: `python3 train.py so101_12v 300 0.6`, `python3 evaluate.py`, `python3 eval_integral.py`, `python3 peg_train.py 150`, `python3 peg_eval.py`.

## Task 3: blind peg-in-hole in 3D (pan joint added, square hole, x and y error)
Same SO-ARM101, same servo model; now 4 driven joints (pan, lift, elbow, wrist), a square hole with four walls and 45-degree chamfers, hole position error 3 mm sd in x and y, wrist calibration error, joint-feedback only. Success = peg 11 mm deep and centred within clearance + 0.7 mm. 91 held-out episodes per cell, MLP trained on clearance {0.3, 1, 2 mm} x chamfer {0, 2 mm}; the 4 mm chamfer and the stiffness sweep are unseen. Policy: ES, 150 generations (about 20 min on 4 CPU cores).

| clearance | chamfer | plain servo | trained policy |
|---|---|---|---|
| 0.3 mm | 0 / 2 / 4 mm | 0.12 / 0.22 / 0.34 | 0.45 / 0.77 / 0.86 |
| 1 mm | 0 / 2 / 4 mm | 0.20 / 0.43 / 0.53 | 0.76 / 0.88 / 0.92 |
| 2 mm | 0 / 2 / 4 mm | 0.38 / 0.59 / 0.70 | 0.86 / 0.95 / 0.98 |

Stiffness at 1 mm clearance, 2 mm chamfer, Kp 4 / 8 / 12 / 24 / 48: plain servo 0.86 / 0.57 / 0.43 / 0.20 / 0.09; trained policy 0.91 / 0.86 / 0.88 / 0.75 / 0.73.

Reading: the design levers all move the result the right way and by a lot: bigger chamfer, more clearance and a softer arm each raise success; the trained policy adds 25 to 45 points over a plain servo and cuts the penalty of a stiff arm. This answers the "can the assembly be learned from the design" question as a ranking tool: a 0.3 mm clearance with no chamfer is poor even with the policy (0.45), while a 2 mm chamfer lifts it to 0.77. It does not predict real success rates.

Limits: simulation only; contact softness, friction 0.3 and the servo gains are assumptions; planar-rigid arm, no link flexibility; round peg in square hole only; the holes are fixed-orientation. The first 3D run had a sign bug in my pan inverse kinematics (tip landed on the opposite side of the hole, success about 0 to 5 %); it was found because nominal runs failed, fixed, and everything above is from the fixed code. Files: `peg3d_env.py`, `peg3d_train.py`, `peg3d_eval.py`, `peg3d_eval.json`, `policy_peg3d.npy`.

## MJX + PPO (ready for the Spark or a 4090)
`mjx_ppo.py`: the pick-and-hold task in MJX with PPO in plain jax. CPU smoke only (32 envs, 3 iterations, ~3 s per iteration, `mjx_smoke.json`); reward moves slightly, nothing is trained and there is no GPU result. On a GPU: `pip install -U "jax[cuda12]" mujoco-mjx`, then `python mjx_ppo.py --envs 4096 --iters 300 --stall 1.62`. Not yet ported to MJX: the peg tasks (contact and chamfer geometry), the 12 V design needs `--stall 2.94`.

CPU sanity run (60 iterations, 128 envs, 8 minutes, `mjx_cpu_sanity.json`): mean reward -0.31 -> -0.08, mean hold error 0.30 m -> 0.15 m, **0% of episodes within 2 cm**. So the loop learns, the task is not solved; that needs the Spark's scale (thousands of envs, hundreds of iterations).

### MJX env check and the baseline to beat (6 Dec)
`mjx_check.py` drives the MJX env with the hand-written integral law (k=0.02): 50% of episodes hold within 2 cm at 7.4 V with payload 0.05 to 0.40 kg, against 48% for the CPU env on the same law, so the MJX env matches (a first version of that check used too high a gain and looked broken; it was the controller, not the env). `mjx_ppo.py --residual` starts PPO from that law. After 40 CPU iterations (128 envs) the deterministic held-out score is **49% trained vs 57% for the plain law** on the same 256 episodes: PPO at CPU scale does not beat the baseline, and plain PPO from scratch reaches 0%. The Spark run is the real test: `python mjx_ppo.py --envs 4096 --iters 300 --residual`; the number to beat is the law's 57%.

## Peg-in-hole in MJX (6 Dec, `mjx_peg.py`)
MJX has no cylinder-box contact, so the round peg of `peg3d_env.py` cannot be run there. Two substitutes were tried, plain servo policy, same episodes:

| design | original CPU (cylinder) | CPU capsule | CPU square bar | MJX square bar |
|---|---|---|---|---|
| 1 mm clear, no chamfer | 0.198 | 0.75 | 0.083 | 0.093 |
| 1 mm clear, 2 mm chamfer | 0.429 | 0.75 | 0.111 | 0.116 |
| 2 mm clear, 2 mm chamfer | 0.593 | n/a | 0.306 | 0.372 |

(40 to 43 episodes each, so +/- 0.07.) A capsule's rounded tip inserts far too easily and is not comparable; a square bar is a harder, different task. **MJX matches the CPU engine on the same geometry** (0.093 vs 0.083, 0.116 vs 0.111, 0.372 vs 0.306: close within noise) but the ported task is the square-bar variant, not the round peg, so its numbers must not be compared with the earlier peg results. Episodes are set up on the CPU with the same random draws; physics runs under vmap.

`python mjx_peg.py --es GENS POP EPISODES` runs evolution strategies on it (residual MLP on the servo law). Smoke only: 8 generations, 8 candidates, about 20 episodes each, 30 minutes on 4 CPU cores, no learning visible (success 5 to 21%, noise level). It runs end to end; it is not a trained policy. For the Spark use thousands of episodes and a few hundred candidates.

## Hand-designed spiral search vs the trained policy (6 Dec, `peg_spiral.py`, `peg_spiral.json`)
A non-learned comparator for the 3D round-peg task: the goal is moved on an expanding horizontal spiral (radius ramps to 6 mm, one turn per 160 control steps, starting at the descent), mapped to joint offsets by a Jacobian from finite-difference IK at a nominal hole. It uses no extra sensing and no knowledge of the true hole offset. Radius and period were tuned on separate seeds (12 configurations, 144 episodes each, so tuning noise is about +/-0.04); results are on the held-out seeds 50_000+ (91 valid episodes per design, +/-0.05), the same episodes as `peg3d_eval.json`.

Mean over the 9 designs: plain servo 0.39, **spiral 0.60**, trained policy 0.82. The spiral beats the servo on 8 of 9 designs and ties on the ninth (2 mm clearance, 4 mm chamfer). The trained policy beats the spiral by 15 to 50 points on 8 designs; the exception is 0.3 mm clearance with no chamfer, where the spiral (0.67) beats the trained policy (0.45). So most of the learned policy's gain over the servo is not just "dither", but a hand-designed search recovers about half of it for free, and any Spark-trained policy should be compared with the spiral, not only the servo. Simulation only; the peg is the round cylinder of the CPU task.

## Stress test: shifted conditions (6 Dec, `peg_stress.py`, `peg_stress.json`)
Same episodes for every controller (1 mm and 0.3 mm clearance, 2 mm chamfer, pooled, about 120 episodes per cell, +/-0.05). The trained policy was trained only at the baseline conditions; the spiral was tuned there too.

| condition | plain servo | spiral | trained policy |
|---|---|---|---|
| baseline | 0.36 | 0.62 | 0.84 |
| hole offset 5 mm (was 3) | 0.18 | 0.51 | 0.65 |
| wrist calibration 0.03 rad (was 0.015) | 0.36 | 0.58 | 0.78 |
| sensor noise x3 | 0.36 | 0.54 | 0.77 |
| motor torque x0.6 | 0.36 | 0.46 | 0.84 |
| all together | 0.20 | 0.58 | 0.59 |

The trained policy stays ahead of the spiral in every single-factor case, but it loses the most (0.84 to 0.59 when everything shifts) and ties with the spiral there. The spiral degrades gracefully, except under weak motors (0.46). The plain servo's results are identical, episode by episode, under calibration, noise and torque changes: its target integrates the error, which cancels a constant offset (checked: identical per-episode outcomes, not a missing parameter). So a Spark-trained policy should be trained with these conditions randomised wider, and judged on this table, not only on baseline numbers.

## Training with wider randomisation (6 Dec, `peg_wide_train.py`, `policy_peg3d_wide.npy`, `peg_stress_wide.json`)
Warm-start ES from `policy_peg3d.npy` with hole offset sd 3 to 6 mm, wrist calibration 0.015 to 0.035 rad, sensor noise x1 to x3 and motor torque x0.6 to x1 randomised per episode; the checkpoint with the best score on 48 fixed validation episodes is kept (it was found at generation 10 of 60; later generations drifted lower, 0.44 down to 0.33 against 0.39 for the starting policy: this ES is not improving robustly). A first attempt (80 generations, 8 episodes per candidate, no validation) made the policy worse everywhere (baseline 0.84 to 0.68) and was discarded.

Stress table, same episodes as before (+/-0.05): baseline 0.87 (was 0.84), wrist calibration 0.86 (0.78), sensor noise 0.87 (0.77), motor torque 0.87 (0.84), hole offset 5 mm 0.63 (0.65), all together 0.57 (0.59). So the gains are on the single-factor shifts (up to +0.1) and there is **no gain where it matters most** (large hole offset, everything together), where it still only matches the spiral (0.58). Honest reading: CPU-scale ES with 24 episodes per candidate is too noisy to fix this; that is a job for the Spark with thousands of episodes, evaluated on this table.

## Hybrid: trained policy plus spiral (10 Dec)

`peg_hybrid.py` adds the hand-designed spiral offset (peg_spiral.py, 160-step period) on top of the wide-trained policy's action. No new training. The spiral radius was picked on the stress-test episodes (seeds 50,000+) and then checked on fresh episodes (seeds 90,000+) that were not used to pick it. About 120 episodes per cell, so plus or minus 5 points. Simulation only, 3D round peg, 1 mm and 0.3 mm clearance with 2 mm chamfer pooled.

| Condition | Policy alone (fresh) | Policy + spiral 10 mm (fresh) | Spiral alone (stress test) |
|---|---|---|---|
| baseline | 0.81 | 0.90 | 0.62 |
| hole offset 5 mm | 0.60 | 0.84 | 0.51 |
| all shifts together | 0.62 | 0.86 | 0.58 |

13 mm is as good at baseline and 16 mm is worse everywhere, so 10 mm is near the peak. The spiral rescues the policy exactly where the trained policy alone had no answer, and neither part alone gets there. Result files: peg_hybrid_seed50000.json (tuning) and peg_hybrid_seed90000.json (fresh).
