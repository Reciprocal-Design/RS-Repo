/*
 * Animation 6 — Holiday post (LinkedIn portrait, 4:5).
 *
 * The cooling-grains effect from tab 2, pointed at a Christmas tree (the
 * outline is taken from the supplied reference artwork). A matrix
 * of dots fills a 1080x1350 frame and jitters like a liquid; it settles, then
 * crystals nucleate and grow. Dots inside the tree silhouette crystallize into
 * Voronoi grains (a faceted, crystal-cut look: each grain is a slightly
 * different brightness and the seams between them stay empty), while every dot
 * outside the tree drains away. The star crowns the tree last. Then it melts
 * back into the liquid field and loops.
 *
 * The greeting sits under the tree. Once per cycle each letter rolls up out of
 * its cell and the same letter rolls in from below, letters staggered left to
 * right and each letter cut into horizontal slats that lag each other, so it
 * reads as a shutter. The letter swapped in is always the one swapped out, so
 * the line stays readable throughout.
 *
 * Everything is a pure function of the cycle time (`te`), and every periodic
 * motion uses a whole number of cycles per loop, so the last frame meets the
 * first frame exactly and the loop is seamless.
 *
 * The composition is laid out in a fixed 1080x1350 space and scaled to fit
 * the stage, so it looks the same at any window size.
 */
const HOLIDAY_FRAME = { w: 1080, h: 1350 };

// The tree outline, measured from the reference artwork (units are pixels of
// that image, centred on x = 106). One continuous silhouette: a tall, narrow
// fir whose three tiers share almost the same slope, joined by short inward
// ledges, with a flat base and a squarish trunk. [halfWidth, y] pairs, apex
// first, running down the right-hand side.
const HOLIDAY_TREE_REF = {
  cx: 106,
  apexY: 20,
  baseY: 290,
  right: [[55, 121], [35.5, 123], [89, 214], [64, 216], [106, 290]],
  trunk: { halfW: 21.5, top: 289, bottom: 319 },
};
// Where the tree sits in the 1080x1350 frame: scale (frame px per reference
// px) and the y of the apex.
const HOLIDAY_TREE_FIT = { k: 2.815, apexY: 200 };
const HOLIDAY_STAR = { cx: 540, cy: 138, outer: 54, inner: 22 };

function holidayTreePolys() {
  const R = HOLIDAY_TREE_REF, { k, apexY } = HOLIDAY_TREE_FIT, cx = 540;
  const X = (hw) => hw * k;
  const Y = (y) => apexY + (y - R.apexY) * k;
  const rightSide = R.right.map(([hw, y]) => [cx + X(hw), Y(y)]);
  const leftSide = R.right.map(([hw, y]) => [cx - X(hw), Y(y)]).reverse();
  const body = [[cx, Y(R.apexY)], ...rightSide, ...leftSide];
  const t = R.trunk;
  const trunk = [
    [cx - X(t.halfW), Y(t.top)], [cx + X(t.halfW), Y(t.top)],
    [cx + X(t.halfW), Y(t.bottom)], [cx - X(t.halfW), Y(t.bottom)],
  ];
  return [body, trunk];
}

// Light falling on the tree, as a 0..1 tone per point, so the crystals can be
// drawn as a halftone and the flat silhouette reads as a rounded fir. Each tier
// is treated as a cone lit from one side (lightSide: -1 left .. 1 right), the
// top of each lower tier sits in the shadow of the tier above, branches catch
// more light toward their drooping tips, and a soft, clumpy texture breaks the
// tone into separate boughs. `noise` is a function of (x, y) in 0..1.
const HOLIDAY_TIERS = [[20, 122], [122, 215], [215, 290]];
function holidayTreeTone(x, y, lightSide, noise, texture) {
  const R = HOLIDAY_TREE_REF, { k, apexY } = HOLIDAY_TREE_FIT, cx = 540;
  const yr = R.apexY + (y - apexY) / k;
  let hw, v, tier;
  if (yr >= R.trunk.top + 1) {
    tier = 3;
    hw = R.trunk.halfW;
    v = (yr - R.trunk.top) / (R.trunk.bottom - R.trunk.top);
  } else {
    tier = HOLIDAY_TIERS.findIndex(([, b]) => yr < b);
    if (tier < 0) tier = 2;
    const [top, bot] = HOLIDAY_TIERS[tier];
    v = clamp((yr - top) / (bot - top), 0, 1);
    // Half width along this tier, from the outline points.
    const pts = [[0, R.apexY], ...R.right];
    const a = tier === 0 ? pts[0] : pts[tier * 2];
    const b = pts[tier * 2 + 1];
    hw = lerp(a[0], b[0], clamp((yr - a[1]) / (b[1] - a[1]), 0, 1));
  }
  const u = clamp((x - cx) / (Math.max(hw, 4) * k), -1, 1);
  // Cone normal facing the viewer, light from the side and front.
  const nz = Math.sqrt(1 - u * u);
  const lx = 0.72 * lightSide, lz = Math.sqrt(1 - lx * lx);
  const lambert = Math.max(0, u * lx + nz * lz);
  let tone = 0.28 + 0.72 * lambert;
  // Brighter toward the branch tips at each tier's lower edge.
  tone *= 0.5 + 0.5 * Math.pow(v, 0.7) + 0.25 * Math.pow(Math.abs(u), 3) * v;
  // The tier above (or the lowest tier, over the trunk) casts a shadow.
  if (tier > 0) tone *= tier === 3 ? 0.55 + 0.25 * v : 0.35 + 0.65 * smoothstepT(v / 0.4);
  // Boughs sweep out and down from a recessed central spine.
  const au = Math.abs(u);
  if (tier < 3) tone *= 0.3 + 0.7 * smoothstepT((au - 0.04) / 0.3);
  const bough = 0.5 + 0.5 * Math.sin(Math.PI * 2 * (v * 1.5 - au * 0.8) + noise(x * 0.7, y) * 3);
  tone *= 1 - texture + texture * (0.25 + 0.9 * noise(x, y) + 0.45 * bough);
  // More contrast, so lit boughs read solid and shadows thin right out.
  return smoothstepT((tone - 0.18) / 0.6);
}
function smoothstepT(t) { t = clamp(t, 0, 1); return t * t * (3 - 2 * t); }

function holidayPointInPoly(x, y, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

class HolidayAnimation {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.rafId = null;
    this.startTime = null;
    this.greeting = 'Happy Holidays';
    this.textHeading = 'Greeting';

    this.params = {
      matrixSpacing: 9,
      grainSeedCount: 60,
      meltDuration: 2200,
      settleDuration: 800,
      growDuration: 3600,
      holdDuration: 3200,
      resetDuration: 1400,
      pointSize: 1.6,
      grainExpandScale: 1.9,
      liquidOpacity: 0.75,
      grainOpacity: 1,
      facetVariation: 0.22,
      depthShading: 0.85,
      lightSide: 0.6,
      branchTexture: 0.55,
      boundaryGap: 10,
      revealSoftness: 10,
      jitterAmount: 3,
      snowDrift: 9,
      shimmerAmount: 0.14,
      shimmerSpeed: 0.5,
      shimmerBoost: 1.6,
      starDelay: 0.5,
      textWidth: 0.8,
      textY: 0.88,
      textWeight: 400,
      textWaveOffset: 1400,
      letterStagger: 110,
      letterRollDuration: 520,
      shutterSlices: 4,
      shutterSpread: 0.4,
      frameGuide: true,
    };

    this.schema = [
      { key: 'matrixSpacing', label: 'Matrix Spacing (px)', min: 6, max: 18, step: 1, needsReset: true },
      { key: 'grainSeedCount', label: 'Crystal Sections', min: 12, max: 120, step: 1, needsReset: true },
      { key: 'meltDuration', label: 'Melt Duration (ms)', min: 500, max: 6000, step: 100 },
      { key: 'settleDuration', label: 'Settle Duration (ms)', min: 200, max: 3000, step: 100 },
      { key: 'growDuration', label: 'Crystal Growth Duration (ms)', min: 500, max: 8000, step: 100 },
      { key: 'holdDuration', label: 'Hold Duration (ms)', min: 500, max: 8000, step: 100 },
      { key: 'resetDuration', label: 'Melt-Back Duration (ms)', min: 300, max: 3000, step: 100 },
      { key: 'pointSize', label: 'Dot Size', min: 0.6, max: 3.5, step: 0.1 },
      { key: 'grainExpandScale', label: 'Crystal Dot Scale', min: 1, max: 3, step: 0.1 },
      { key: 'liquidOpacity', label: 'Snow Brightness', min: 0, max: 1, step: 0.02 },
      { key: 'grainOpacity', label: 'Crystal Opacity', min: 0.3, max: 1, step: 0.02 },
      { key: 'facetVariation', label: 'Facet Brightness Variation', min: 0, max: 0.7, step: 0.02 },
      { key: 'depthShading', label: '3D Shading', min: 0, max: 1, step: 0.05 },
      { key: 'lightSide', label: 'Light Direction (left / right)', min: -1, max: 1, step: 0.05, needsReset: true },
      { key: 'branchTexture', label: 'Branch Texture', min: 0, max: 1, step: 0.05, needsReset: true },
      { key: 'boundaryGap', label: 'Seam Gap (px)', min: 2, max: 30, step: 1 },
      { key: 'revealSoftness', label: 'Reveal Softness (px)', min: 2, max: 40, step: 1 },
      { key: 'jitterAmount', label: 'Liquid Jitter (px)', min: 0, max: 10, step: 0.5 },
      { key: 'snowDrift', label: 'Snow Drift (px)', min: 0, max: 30, step: 1 },
      { key: 'shimmerAmount', label: 'Shimmer Amount (share of dots)', min: 0, max: 0.5, step: 0.01 },
      { key: 'shimmerSpeed', label: 'Shimmer Speed (twinkles/s)', min: 0.1, max: 2, step: 0.05 },
      { key: 'shimmerBoost', label: 'Shimmer Dot Size', min: 1, max: 3, step: 0.1 },
      { key: 'starDelay', label: 'Star Delay (fraction of growth)', min: 0, max: 0.9, step: 0.05 },
      { key: 'textWidth', label: 'Greeting Width', min: 0.4, max: 0.95, step: 0.01 },
      { key: 'textY', label: 'Greeting Vertical Position', min: 0.7, max: 0.96, step: 0.005 },
      { key: 'textWeight', label: 'Greeting Weight', min: 200, max: 700, step: 100 },
      { key: 'textWaveOffset', label: 'Shutter Wave Start (ms from growth)', min: -3000, max: 6000, step: 100 },
      { key: 'letterStagger', label: 'Letter Stagger (ms)', min: 20, max: 250, step: 5 },
      { key: 'letterRollDuration', label: 'Letter Roll Duration (ms)', min: 250, max: 1800, step: 50 },
      { key: 'shutterSlices', label: 'Shutter Slats', min: 1, max: 10, step: 1 },
      { key: 'shutterSpread', label: 'Shutter Lag', min: 0, max: 0.9, step: 0.05 },
      { key: 'frameGuide', label: 'Show Frame Guide', type: 'checkbox' },
    ];

    this.textFields = [{ key: 'greeting', label: 'Greeting Text' }];

    this.reset();
  }

  getText(key) { return key === 'greeting' ? this.greeting : ''; }
  setText(key, value) { if (key === 'greeting') this.greeting = value; }

  reset() {
    const p = this.params;
    const rng = makeRng(1225);
    const { w: FW, h: FH } = HOLIDAY_FRAME;
    const bodyPolys = holidayTreePolys();

    const star = HOLIDAY_STAR;
    const starPoly = [];
    for (let i = 0; i < 10; i++) {
      const a = -Math.PI / 2 + (i * Math.PI) / 5;
      const r = i % 2 ? star.inner : star.outer;
      starPoly.push([star.cx + Math.cos(a) * r, star.cy + Math.sin(a) * r]);
    }

    const sp = p.matrixSpacing;
    const cols = Math.floor(FW / sp) + 1, rows = Math.floor(FH / sp) + 1;
    const ox = (FW - (cols - 1) * sp) / 2, oy = (FH - (rows - 1) * sp) / 2;

    // comp: 0 = star, 1 = tree body + trunk, -1 = outside (drains away).
    const atoms = [];
    for (let row = 0; row < rows; row++) {
      for (let col = 0; col < cols; col++) {
        const x = ox + col * sp, y = oy + row * sp;
        let comp = -1;
        if (holidayPointInPoly(x, y, starPoly)) comp = 0;
        else if (bodyPolys.some((poly) => holidayPointInPoly(x, y, poly))) comp = 1;
        atoms.push({
          x, y, comp,
          phase: rng() * Math.PI * 2,
          fx: 0.3 + rng() * 0.4,
          fy: 0.3 + rng() * 0.4,
          fadeAt: rng() * 0.65,
          g1: 0, g2: 0, facetR: 0,
          tone: 1, dither: rng(),
        });
      }
    }

    const bodyDots = atoms.filter((a) => a.comp === 1);

    // Clumpy texture: a few long sine waves at random angles, summed.
    const waves = [];
    for (let i = 0; i < 6; i++) {
      const ang = rng() * Math.PI, len = 40 + rng() * 90;
      waves.push([Math.cos(ang) * (Math.PI * 2) / len, Math.sin(ang) * (Math.PI * 2) / len, rng() * Math.PI * 2]);
    }
    const noise = (x, y) => {
      let n = 0;
      for (const [dx, dy, ph] of waves) n += Math.sin(dx * x + dy * y + ph);
      return clamp(0.5 + n / (waves.length * 0.9), 0, 1);
    };
    for (const a of bodyDots) a.tone = holidayTreeTone(a.x, a.y, p.lightSide, noise, p.branchTexture);
    const starDots = atoms.filter((a) => a.comp === 0);

    // Evenly spread seeds inside the tree: best-candidate sampling, then a few
    // Lloyd passes so the crystal sections come out close to the same size.
    const bodySeeds = [];
    for (let i = 0; i < p.grainSeedCount; i++) {
      let best = null, bestD = -1;
      const tries = i === 0 ? 1 : 14;
      for (let t = 0; t < tries; t++) {
        const d = bodyDots[Math.floor(rng() * bodyDots.length)];
        const x = d.x + (rng() - 0.5) * sp, y = d.y + (rng() - 0.5) * sp;
        let md = Infinity;
        for (const s of bodySeeds) md = Math.min(md, Math.hypot(s.x - x, s.y - y));
        if (md > bestD) { bestD = md; best = { x, y }; }
      }
      bodySeeds.push(best);
    }
    for (let iter = 0; iter < 3; iter++) {
      const sum = bodySeeds.map(() => ({ x: 0, y: 0, n: 0 }));
      for (const a of bodyDots) {
        let bi = 0, bd = Infinity;
        for (let i = 0; i < bodySeeds.length; i++) {
          const d = Math.hypot(a.x - bodySeeds[i].x, a.y - bodySeeds[i].y);
          if (d < bd) { bd = d; bi = i; }
        }
        sum[bi].x += a.x; sum[bi].y += a.y; sum[bi].n++;
      }
      bodySeeds.forEach((s, i) => {
        if (sum[i].n) { s.x = sum[i].x / sum[i].n; s.y = sum[i].y / sum[i].n; }
      });
    }

    // The star is cut like a gem: one facet per arm plus the centre.
    const starSeeds = [{ x: star.cx, y: star.cy }];
    for (let i = 0; i < 5; i++) {
      const a = -Math.PI / 2 + (i * 2 * Math.PI) / 5;
      starSeeds.push({ x: star.cx + Math.cos(a) * star.outer * 0.55, y: star.cy + Math.sin(a) * star.outer * 0.55 });
    }
    for (const s of bodySeeds) s.r = rng();
    for (const s of starSeeds) s.r = rng();

    const assign = (dots, seeds) => {
      let maxG1 = 0;
      for (const a of dots) {
        let d1 = Infinity, d2 = Infinity, o = null;
        for (const s of seeds) {
          const d = Math.hypot(a.x - s.x, a.y - s.y);
          if (d < d1) { d2 = d1; d1 = d; o = s; }
          else if (d < d2) { d2 = d; }
        }
        a.g1 = d1; a.g2 = d2; a.facetR = o.r;
        if (d1 > maxG1) maxG1 = d1;
      }
      return maxG1 || 1;
    };
    this.maxG1Body = assign(bodyDots, bodySeeds);
    this.maxG1Star = assign(starDots, starSeeds);
    // Snow drift and shimmer use their own random stream so the grain layout
    // above stays the same.
    const rng2 = makeRng(4242);
    for (const a of atoms) {
      a.drift = rng2() * Math.PI * 2;
      a.driftF = 0.18 + rng2() * 0.2;
      a.spark = rng2();
      a.sparkPhase = rng2();
      a.sparkF = 0.6 + rng2() * 0.8;
    }
    this.atoms = atoms;
  }

  start() {
    this.startTime = performance.now();
    const loop = (now) => {
      this.render(now - this.startTime);
      this.rafId = requestAnimationFrame(loop);
    };
    this.rafId = requestAnimationFrame(loop);
  }

  stop() {
    if (this.rafId) cancelAnimationFrame(this.rafId);
    this.rafId = null;
  }

  resize() { /* laid out in a fixed frame space and scaled at draw time */ }

  render(elapsed) {
    const { ctx, canvas } = this;
    const { w, h } = cssSize(canvas);
    const p = this.params;
    const { w: FW, h: FH } = HOLIDAY_FRAME;

    ctx.fillStyle = AppTheme.bgColor;
    ctx.fillRect(0, 0, w, h);

    const pad = 24;
    const s = Math.min((w - pad * 2) / FW, (h - pad * 2) / FH);
    const fw = FW * s, fh = FH * s;
    const fx = (w - fw) / 2, fy = (h - fh) / 2;
    this._frame = { fy, s, dpr: canvas.width / w };

    if (p.frameGuide) {
      ctx.fillStyle = 'rgba(0,0,0,0.45)';
      ctx.beginPath();
      ctx.rect(0, 0, w, h);
      ctx.rect(fx, fy, fw, fh);
      ctx.fill('evenodd');
    }

    const tMeltEnd = p.meltDuration;
    const tSettleEnd = tMeltEnd + p.settleDuration;
    const tGrowEnd = tSettleEnd + p.growDuration;
    const tHoldEnd = tGrowEnd + p.holdDuration;
    const total = tHoldEnd + p.resetDuration;
    const te = elapsed % total;

    // prog: linear 0..1 growth progress. grainFade: 1 while crystallized,
    // easing to 0 as it melts back, so the end of a cycle equals its start.
    let jitterAmp, prog, grainFade = 1;
    if (te < tMeltEnd) {
      jitterAmp = 1; prog = 0;
    } else if (te < tSettleEnd) {
      jitterAmp = 1 - easeInOutCubic((te - tMeltEnd) / p.settleDuration); prog = 0;
    } else if (te < tGrowEnd) {
      jitterAmp = 0; prog = (te - tSettleEnd) / p.growDuration;
    } else if (te < tHoldEnd) {
      jitterAmp = 0; prog = 1;
    } else {
      const localT = (te - tHoldEnd) / p.resetDuration;
      jitterAmp = easeInCubic(localT); prog = 1; grainFade = 1 - easeInCubic(localT);
    }

    const frontBody = easeOutQuad(prog) * (this.maxG1Body + p.revealSoftness);
    const starProg = clamp((prog - p.starDelay) / Math.max(0.05, 1 - p.starDelay), 0, 1);
    const frontStar = easeOutQuad(starProg) * (this.maxG1Star + p.revealSoftness);

    ctx.save();
    ctx.beginPath();
    ctx.rect(fx, fy, fw, fh);
    ctx.clip();
    ctx.translate(fx, fy);
    ctx.scale(s, s);

    // Whole-number cycles per loop keep the jitter exactly periodic.
    const loopSeconds = total / 1000;
    const TAU = Math.PI * 2;
    const BUCKETS = 24;
    const buckets = Array.from({ length: BUCKETS + 1 }, () => []);
    const squares = Array.from({ length: BUCKETS + 1 }, () => []);
    const hasJitter = jitterAmp > 0.001;
    // Rasterising ~18k arcs a frame is the expensive part. A dot under about
    // 1.5 device pixels in radius is indistinguishable from a square of the
    // same area, and fillRect is several times cheaper, so only the larger
    // dots are drawn as true circles.
    const smallDot = 1.5 / (s * this._frame.dpr);

    for (const a of this.atoms) {
      let x = a.x, y = a.y;
      if (hasJitter) {
        const kx = Math.max(1, Math.round(a.fx * loopSeconds));
        const ky = Math.max(1, Math.round(a.fy * loopSeconds));
        x += Math.sin((TAU * kx * te) / total + a.phase) * p.jitterAmount * jitterAmp;
        y += Math.cos((TAU * ky * te) / total + a.phase * 1.4) * p.jitterAmount * jitterAmp;
        // Slow, wide swirl, like snow blowing about the frame.
        const kd = Math.max(1, Math.round(a.driftF * loopSeconds));
        const ang = (TAU * kd * te) / total + a.drift;
        x += Math.sin(ang) * p.snowDrift * jitterAmp;
        y += Math.sin(ang * 2 + a.phase) * p.snowDrift * 0.6 * jitterAmp;
      }

      let opacity, size;
      if (a.comp < 0) {
        const fadeU = clamp((prog - a.fadeAt) / 0.35, 0, 1);
        const f = fadeU * fadeU * (3 - 2 * fadeU) * grainFade;
        opacity = p.liquidOpacity * (1 - f);
        size = p.pointSize;
      } else {
        const front = a.comp === 0 ? frontStar : frontBody;
        const revealT = clamp((front - a.g1) / p.revealSoftness, 0, 1);
        const boundaryT = clamp((a.g2 - a.g1) / p.boundaryGap, 0, 1);
        let bright = 1 - p.facetVariation * a.facetR;
        // Halftone: a dot survives only where the tree is lit enough, so
        // shadowed areas thin out and lit boughs stay dense.
        if (a.comp === 1 && p.depthShading > 0) {
          const tone = lerp(1, a.tone, p.depthShading);
          bright *= tone >= a.dither ? lerp(1, 0.55 + 0.45 * tone, p.depthShading) : 0;
        }
        const crystalOpacity = lerp(0, p.grainOpacity * bright, boundaryT);
        const crystalSize = lerp(p.pointSize, p.pointSize * p.grainExpandScale, boundaryT);
        const k = revealT * grainFade;
        opacity = lerp(p.liquidOpacity, crystalOpacity, k);
        size = lerp(p.pointSize, crystalSize, k);
        // Shimmer: a share of the crystal dots twinkle, each with a short,
        // sharp flare at its own whole-number rate per loop.
        if (a.spark < p.shimmerAmount && k > 0.01) {
          const ks = Math.max(1, Math.round(p.shimmerSpeed * a.sparkF * loopSeconds));
          const ph = ((ks * te) / total + a.sparkPhase) % 1;
          const flare = Math.pow(Math.max(0, Math.sin(ph * TAU)), 6) * k;
          if (flare > 0.002) {
            opacity = lerp(opacity, 1, flare);
            size *= lerp(1, p.shimmerBoost, flare);
          }
        }
      }
      if (opacity <= 0.01) continue;
      (size < smallDot ? squares : buckets)[Math.round(opacity * BUCKETS)].push(x, y, size);
    }

    for (let i = 1; i <= BUCKETS; i++) {
      const sq = squares[i];
      const pts = buckets[i];
      if (!sq.length && !pts.length) continue;
      ctx.fillStyle = `rgba(255,255,255,${i / BUCKETS})`;
      for (let j = 0; j < sq.length; j += 3) {
        const d = sq[j + 2] * 1.7725;
        ctx.fillRect(sq[j] - d / 2, sq[j + 1] - d / 2, d, d);
      }
      if (!pts.length) continue;
      ctx.beginPath();
      for (let j = 0; j < pts.length; j += 3) {
        const x = pts[j], y = pts[j + 1], r = pts[j + 2];
        ctx.moveTo(x + r, y);
        ctx.arc(x, y, r, 0, TAU);
      }
      ctx.fill();
    }

    this._drawGreeting(te, total, tSettleEnd);
    ctx.restore();

    if (p.frameGuide) {
      ctx.strokeStyle = 'rgba(255,255,255,0.18)';
      ctx.lineWidth = 1;
      ctx.strokeRect(fx - 0.5, fy - 0.5, fw + 1, fh + 1);
    }
  }

  _drawGreeting(te, total, tSettleEnd) {
    const { ctx } = this;
    const p = this.params;
    const text = this.greeting;
    if (!text) return;
    const { w: FW, h: FH } = HOLIDAY_FRAME;

    const family = '"Helvetica Neue", Helvetica, Arial, sans-serif';
    const tracking = 0.03;
    const probe = 100;
    ctx.font = `${p.textWeight} ${probe}px ${family}`;
    const probeW = ctx.measureText(text).width + (text.length - 1) * tracking * probe;
    const fs = Math.min(220, (probe * p.textWidth * FW) / Math.max(1, probeW));
    ctx.font = `${p.textWeight} ${fs}px ${family}`;
    const trackPx = tracking * fs;
    const totalW = ctx.measureText(text).width + (text.length - 1) * trackPx;
    const x0 = (FW - totalW) / 2;
    const baseline = p.textY * FH;

    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = '#fff';

    const waveStart = tSettleEnd + p.textWaveOffset;
    let letterIdx = 0;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (ch === ' ') continue;
      const x = x0 + ctx.measureText(text.slice(0, i)).width + i * trackPx;
      const startAt = waveStart + letterIdx * p.letterStagger;
      letterIdx++;
      // Modulo the loop so a roll that straddles the end of the cycle
      // carries on into the start of the next one.
      const local = (((te - startAt) % total) + total) % total;
      if (local >= p.letterRollDuration) {
        ctx.fillText(ch, x, baseline);
        continue;
      }
      this._drawRollingLetter(ch, x, baseline, fs, local / p.letterRollDuration);
    }
  }

  // The letter rolls up out of its cell while the identical letter rolls in
  // from below. The cell is cut into slats whose roll lags top to bottom.
  // Slat edges are snapped to whole device pixels so neighbouring clips meet
  // exactly: no anti-aliased seam, and no overlap to double-draw the glyph.
  _drawRollingLetter(ch, x, baseline, fs, u) {
    const { ctx } = this;
    const p = this.params;
    const f = this._frame;
    const snap = (y) => (Math.round((f.fy + f.s * y) * f.dpr) / f.dpr - f.fy) / f.s;
    const adv = ctx.measureText(ch).width;
    const cellTop = baseline - 0.78 * fs;
    const cellH = 1.04 * fs;
    const n = Math.max(1, Math.round(p.shutterSlices));
    const spread = n > 1 ? p.shutterSpread : 0;

    for (let k = 0; k < n; k++) {
      const delay = n > 1 ? (k / (n - 1)) * spread : 0;
      const uk = easeInOutCubic(clamp((u - delay) / (1 - spread), 0, 1));
      const y0 = snap(cellTop + (k * cellH) / n);
      const y1 = snap(cellTop + ((k + 1) * cellH) / n);
      if (y1 <= y0) continue;
      ctx.save();
      ctx.beginPath();
      ctx.rect(x - 0.2 * fs, y0, adv + 0.4 * fs, y1 - y0);
      ctx.clip();
      ctx.fillText(ch, x, baseline - uk * cellH);
      ctx.fillText(ch, x, baseline + (1 - uk) * cellH);
      ctx.restore();
    }
  }
}
